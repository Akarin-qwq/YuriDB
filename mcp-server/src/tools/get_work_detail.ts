/**
 * get_work_detail：entity_id 或单源 work_id 双入口，sections 拆分渐进展开。
 * max_chars 单字段截断（默认 4000），截断标记 "...[截断]"。
 */
import type BetterSqlite3 from "better-sqlite3";
import { cutField, safeJsonParse, getWorkTags } from "../util.js";

type Db = BetterSqlite3.Database;

export type Section = "meta" | "summary" | "tags" | "characters" | "enrichments" | "all_sources";

export interface GetWorkDetailParams {
  id: string;
  sections?: Section[];
  max_chars?: number;
}

export interface WorkDetailResult {
  resolved: {
    input: string;
    entity_id: string | null;
    members: { id: string; source: string }[];
  };
  meta?: DetailMeta;
  summary?: string | null;
  tags?: {
    general: string[];
    ending: string[];
    plot: string[];
  };
  characters?: CharacterBrief[];
  enrichments?: unknown;
  all_sources?: MemberSource[];
  _truncated_fields?: string[];
}

export interface DetailMeta {
  primary_title: string | null;
  title_zh: string | null;
  title_orig: string | null;
  title_en: string | null;
  media_type: string | null;
  region: string | null;
  year: number | null;
  score: number | null;
  yuri_confidence: string | null;
  purity_status: string | null;
  sources: string[];
  cover_url: string | null;
}

export interface CharacterBrief {
  work_id: string;
  source: string;
  name: string | null;
  original: string | null;
  role: string | null;
  cv: string | null;
  birthday: string | null;
}

export interface MemberSource {
  id: string;
  source: string;
  title: string | null;
  purity_status: string | null;
  urls: unknown;
}

/** id 双入口解析：优先 entity_id 精确命中，否则视为 work_id。 */
export function resolveWorkId(
  db: Db,
  id: string
): { entity_id: string | null; members: { id: string; source: string }[] } | null {
  const ent = db.prepare(`SELECT entity_id FROM entities WHERE entity_id = ?`).get(id) as
    | { entity_id: string }
    | undefined;
  if (ent) {
    const members = db
      .prepare(`SELECT id, source FROM works WHERE entity_id = ? ORDER BY source, id`)
      .all(id) as { id: string; source: string }[];
    return { entity_id: id, members };
  }
  const w = db.prepare(`SELECT id, entity_id, source FROM works WHERE id = ?`).get(id) as
    | { id: string; entity_id: string | null; source: string }
    | undefined;
  if (!w) return null;
  if (w.entity_id) {
    const members = db
      .prepare(`SELECT id, source FROM works WHERE entity_id = ? ORDER BY source, id`)
      .all(w.entity_id) as { id: string; source: string }[];
    return { entity_id: w.entity_id, members };
  }
  return { entity_id: null, members: [{ id: w.id, source: w.source }] };
}

/** 主成员选取：bangumi > yuri-archive > vndb > anilist > cngal（中文描述优先），同分取 id 最小。 */
const SOURCE_PRIORITY: Record<string, number> = {
  bangumi: 0,
  "yuri-archive": 1,
  vndb: 2,
  anilist: 3,
  cngal: 4,
};

function pickPrimary(
  members: { id: string; source: string }[]
): { id: string; source: string } | undefined {
  return [...members].sort(
    (a, b) =>
      (SOURCE_PRIORITY[a.source] ?? 99) - (SOURCE_PRIORITY[b.source] ?? 99) ||
      (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
  )[0];
}

export function getWorkDetail(db: Db, p: GetWorkDetailParams): WorkDetailResult | null {
  const resolved = resolveWorkId(db, p.id);
  if (!resolved) return null;

  const maxChars = p.max_chars ?? 4000;
  const sections = p.sections?.length ? p.sections : (["meta", "summary", "tags"] as Section[]);

  const primary = pickPrimary(resolved.members);
  const primaryRow = primary
    ? (db
        .prepare(
          `SELECT id, source, entity_id, title, title_original, title_en, media_type, region,
                  year, score, yuri_confidence, purity_status, cover_url, description, raw_json, urls_json
           FROM works WHERE id = ?`
        )
        .get(primary.id) as PrimaryRow | undefined)
    : undefined;

  const out: WorkDetailResult = {
    resolved: {
      input: p.id,
      entity_id: resolved.entity_id,
      members: resolved.members,
    },
  };
  const truncated: string[] = [];

  // entity 级元信息（回退主成员行）
  const entRow = resolved.entity_id
    ? (db
        .prepare(
          `SELECT entity_id, primary_title, title_zh, title_orig, title_en, media_type, region,
                  year, score, yuri_confidence, purity_status, sources_json, cover_url
           FROM entities WHERE entity_id = ?`
        )
        .get(resolved.entity_id) as EntityRow | undefined)
    : undefined;

  if (sections.includes("meta")) {
    const sources = safeJsonParse<{ sources?: string[] }>(entRow?.sources_json ?? null)?.sources ?? [];
    out.meta = {
      primary_title: entRow?.primary_title ?? primaryRow?.title ?? null,
      title_zh: entRow?.title_zh ?? null,
      title_orig: entRow?.title_orig ?? primaryRow?.title_original ?? null,
      title_en: entRow?.title_en ?? primaryRow?.title_en ?? null,
      media_type: entRow?.media_type ?? primaryRow?.media_type ?? null,
      region: entRow?.region ?? primaryRow?.region ?? null,
      year: entRow?.year ?? primaryRow?.year ?? null,
      score: entRow?.score ?? primaryRow?.score ?? null,
      yuri_confidence: entRow?.yuri_confidence ?? primaryRow?.yuri_confidence ?? null,
      purity_status: entRow?.purity_status ?? primaryRow?.purity_status ?? null,
      sources,
      cover_url: entRow?.cover_url ?? primaryRow?.cover_url ?? null,
    };
  }

  if (sections.includes("summary")) {
    const desc = primaryRow?.description ?? null;
    const cut = cutField(desc, maxChars);
    if (cut !== desc && desc != null) truncated.push(`summary(${primary?.id})`);
    out.summary = cut;
  }

  if (sections.includes("tags")) {
    const general: string[] = [];
    const ending: string[] = [];
    const plot: string[] = [];
    for (const m of resolved.members) {
      for (const t of getWorkTags(db, m.id)) {
        const bucket = t.tag_kind === "general" ? general : t.tag_kind === "ending" ? ending : plot;
        if (!bucket.includes(t.normalized_tag)) bucket.push(t.normalized_tag);
      }
    }
    out.tags = { general, ending, plot };
  }

  if (sections.includes("characters")) {
    const briefs: CharacterBrief[] = [];
    for (const m of resolved.members) {
      const rows = db
        .prepare(
          `SELECT c.name, c.original, c.role, c.cv, c.birthday
           FROM characters c JOIN works w ON w.id = c.work_id
           WHERE c.work_id = ? AND w.purity_status = 'keep'
           ORDER BY c.rowid`
        )
        .all(m.id) as { name: string | null; original: string | null; role: string | null; cv: string | null; birthday: string | null }[];
      for (const r of rows) {
        briefs.push({
          work_id: m.id,
          source: m.source,
          name: cutField(r.name, maxChars),
          original: cutField(r.original, maxChars),
          role: cutField(r.role, maxChars),
          cv: cutField(r.cv, maxChars),
          birthday: r.birthday,
        });
      }
    }
    out.characters = briefs;
  }

  if (sections.includes("enrichments")) {
    const raw = safeJsonParse<Record<string, unknown>>(primaryRow?.raw_json ?? null);
    const enr = raw?.enrichments ?? null;
    if (enr == null) {
      out.enrichments = null;
    } else {
      const json = JSON.stringify(enr);
      const cut = cutField(json, maxChars);
      if (cut !== json) truncated.push(`enrichments(${primary?.id})`);
      // 未截断给对象；截断后 JSON 已不完整，给带标记的文本字符串
      out.enrichments = cut === json ? enr : cut;
    }
  }

  if (sections.includes("all_sources")) {
    const rows: MemberSource[] = [];
    for (const m of resolved.members) {
      const w = db
        .prepare(`SELECT id, source, title, purity_status, urls_json FROM works WHERE id = ?`)
        .get(m.id) as
        | { id: string; source: string; title: string | null; purity_status: string | null; urls_json: string | null }
        | undefined;
      if (!w) continue;
      rows.push({
        id: w.id,
        source: w.source,
        title: cutField(w.title, maxChars),
        purity_status: w.purity_status,
        urls: safeJsonParse(w.urls_json),
      });
    }
    out.all_sources = rows;
  }

  if (truncated.length) out._truncated_fields = truncated;
  return out;
}

interface PrimaryRow {
  id: string;
  source: string;
  entity_id: string | null;
  title: string | null;
  title_original: string | null;
  title_en: string | null;
  media_type: string | null;
  region: string | null;
  year: number | null;
  score: number | null;
  yuri_confidence: string | null;
  purity_status: string | null;
  cover_url: string | null;
  description: string | null;
  raw_json: string | null;
  urls_json: string | null;
}

interface EntityRow {
  entity_id: string;
  primary_title: string | null;
  title_zh: string | null;
  title_orig: string | null;
  title_en: string | null;
  media_type: string | null;
  region: string | null;
  year: number | null;
  score: number | null;
  yuri_confidence: string | null;
  purity_status: string | null;
  sources_json: string | null;
  cover_url: string | null;
}
