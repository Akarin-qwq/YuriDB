/**
 * search_works：全文/标题关键词 + 结构化过滤。
 * 默认 purity_status='keep'、yuri_confidence high+medium、dedupe_by_entity=true。
 */
import type BetterSqlite3 from "better-sqlite3";
import { ftsWorksSearch } from "../query.js";
import { getWorkTags, truncate, nVal, safeJsonParse } from "../util.js";

type Db = BetterSqlite3.Database;

export interface SearchWorksParams {
  query?: string;
  media_type?: string;
  region?: string;
  yuri_confidence?: string[];
  tags?: string[];
  exclude_tags?: string[];
  year_min?: number;
  year_max?: number;
  min_score?: number;
  dedupe_by_entity?: boolean;
  sort_by?: "relevance" | "score" | "popularity" | "year";
  limit?: number;
  offset?: number;
}

export interface SearchWorksHit {
  entity_id: string | null;
  id: string;
  title: string | null;
  media_type: string | null;
  year: number | null;
  score: number | null;
  yuri_confidence: string | null;
  top_tags: string[];
  short_desc: string | null;
  sources: string[];
  cover_url: string | null;
}

export interface SearchWorksResult {
  total: number;
  items: SearchWorksHit[];
}

export interface WorkRow {
  rowid: number;
  id: string;
  entity_id: string | null;
  source: string;
  media_type: string | null;
  region: string | null;
  title: string | null;
  title_original: string | null;
  title_en: string | null;
  year: number | null;
  score: number | null;
  votes: number | null;
  popularity: number | null;
  yuri_confidence: string | null;
  purity_status: string | null;
  cover_url: string | null;
  description: string | null;
}

const WORK_COLS =
  "w.rowid, w.id, w.entity_id, w.source, w.media_type, w.region, w.title, w.title_original, " +
  "w.title_en, w.year, w.score, w.votes, w.popularity, w.yuri_confidence, w.purity_status, " +
  "w.cover_url, w.description";

/** 结构化过滤（works 表别名 w）。purity=keep 恒定。 */
function buildFilters(p: SearchWorksParams): { clauses: string[]; params: unknown[] } {
  const clauses: string[] = [];
  const params: unknown[] = [];

  clauses.push(`w.purity_status = 'keep'`);

  if (p.media_type) {
    clauses.push(`w.media_type = ?`);
    params.push(p.media_type);
  }
  if (p.region) {
    clauses.push(`w.region = ?`);
    params.push(p.region);
  }
  const conf =
    p.yuri_confidence && p.yuri_confidence.length ? p.yuri_confidence : ["high", "medium"];
  clauses.push(`w.yuri_confidence IN (${conf.map(() => "?").join(",")})`);
  params.push(...conf);

  if (p.year_min != null) {
    clauses.push(`w.year >= ?`);
    params.push(p.year_min);
  }
  if (p.year_max != null) {
    clauses.push(`w.year <= ?`);
    params.push(p.year_max);
  }
  if (p.min_score != null) {
    clauses.push(`w.score IS NOT NULL AND w.score >= ?`);
    params.push(p.min_score);
  }
  return { clauses, params };
}

/** tags / exclude_tags（normalized_tag 任一命中 / 任一命中即排除）。 */
function buildTagFilters(p: SearchWorksParams): { clauses: string[]; params: unknown[] } {
  const clauses: string[] = [];
  const params: unknown[] = [];

  if (p.tags && p.tags.length) {
    const ph = p.tags.map(() => "?").join(",");
    clauses.push(
      `EXISTS (SELECT 1 FROM work_tags t WHERE t.work_id = w.id AND t.normalized_tag IN (${ph}))`
    );
    params.push(...p.tags);
  }
  if (p.exclude_tags && p.exclude_tags.length) {
    const ph = p.exclude_tags.map(() => "?").join(",");
    clauses.push(
      `NOT EXISTS (SELECT 1 FROM work_tags t2 WHERE t2.work_id = w.id AND t2.normalized_tag IN (${ph}))`
    );
    params.push(...p.exclude_tags);
  }
  return { clauses, params };
}

/** 候选行选取：有 query 走 FTS 契约（粗筛+精校后逐行套过滤），无 query 纯结构化。 */
function selectCandidateRows(db: Db, p: SearchWorksParams): WorkRow[] {
  const { clauses, params } = buildFilters(p);
  const tagF = buildTagFilters(p);
  clauses.push(...tagF.clauses);
  params.push(...tagF.params);
  const where = clauses.length ? `AND ${clauses.join(" AND ")}` : "";

  if (p.query && p.query.trim()) {
    const candidates = ftsWorksSearch(db, p.query.trim());
    const filterStmt = db.prepare(
      `SELECT ${WORK_COLS} FROM works w WHERE w.rowid = ? ${where}`
    );
    const out: WorkRow[] = [];
    for (const cand of candidates) {
      const row = filterStmt.get(cand.rowid, ...params) as WorkRow | undefined;
      if (row) out.push(row);
    }
    return out;
  }

  const whereAll = clauses.length ? `WHERE ${clauses.join(" AND ")}` : "";
  return db
    .prepare(`SELECT ${WORK_COLS} FROM works w ${whereAll}`)
    .all(...params) as WorkRow[];
}

/** 排序（relevance = score 降序 + 人气/年份 tie-break；FTS rank 无区分度见 query.ts 注记）。 */
function sortRows(rows: WorkRow[], sortBy: SearchWorksParams["sort_by"]): WorkRow[] {
  const cmp: Record<string, (a: WorkRow, b: WorkRow) => number> = {
    relevance: (a, b) =>
      nVal(b.score) - nVal(a.score) ||
      nVal(b.popularity) - nVal(a.popularity) ||
      nVal(b.year) - nVal(a.year),
    score: (a, b) => nVal(b.score) - nVal(a.score) || nVal(b.year) - nVal(a.year),
    popularity: (a, b) =>
      nVal(b.popularity) - nVal(a.popularity) || nVal(b.score) - nVal(a.score),
    year: (a, b) => nVal(b.year) - nVal(a.year) || nVal(b.score) - nVal(a.score),
  };
  const fn = cmp[sortBy ?? "relevance"] ?? cmp.relevance;
  return rows.sort(fn);
}

/** 实体级来源列表：entities.sources_json.sources；无实体映射时回退 [work.source]。 */
function entitySources(db: Db, r: WorkRow): string[] {
  if (r.entity_id) {
    const row = db
      .prepare(`SELECT sources_json FROM entities WHERE entity_id = ?`)
      .get(r.entity_id) as { sources_json: string | null } | undefined;
    const parsed = safeJsonParse<{ sources?: string[] }>(row?.sources_json);
    if (parsed?.sources?.length) return parsed.sources;
  }
  return r.source ? [r.source] : [];
}

export function searchWorks(db: Db, p: SearchWorksParams): SearchWorksResult {
  let rows = selectCandidateRows(db, p);
  rows = sortRows(rows, p.sort_by);

  // 实体去重：同一 entity_id 只留排序最前的一条
  const dedupe = p.dedupe_by_entity !== false;
  const seen = new Set<string>();
  const deduped: WorkRow[] = [];
  for (const r of rows) {
    if (dedupe && r.entity_id) {
      if (seen.has(r.entity_id)) continue;
      seen.add(r.entity_id);
    }
    deduped.push(r);
  }

  const total = deduped.length;
  const offset = Math.max(0, p.offset ?? 0);
  const limit = Math.min(Math.max(1, p.limit ?? 10), 30);
  const page = deduped.slice(offset, offset + limit);

  const items: SearchWorksHit[] = page.map((r) => ({
    entity_id: r.entity_id,
    id: r.id,
    title: r.title,
    media_type: r.media_type,
    year: r.year,
    score: r.score,
    yuri_confidence: r.yuri_confidence,
    top_tags: getWorkTags(db, r.id)
      .slice(0, 5)
      .map((t) => t.normalized_tag),
    short_desc: truncate(r.description, 150),
    sources: entitySources(db, r),
    cover_url: r.cover_url,
  }));

  return { total, items };
}
