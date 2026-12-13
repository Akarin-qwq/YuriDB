/**
 * recommend_similar：目标作品的 normalized_tags 集合（全部 kind）与库内其他 keep 作品
 * 算加权 Jaccard：normalized_tag 权重 1，plot_tag 权重 2。取 top N。
 *
 * 实现：一次性载入 keep 作品的 (work_id, normalized_tag, kind) 集合（约 12k 行），
 * 逐作品计算加权交集/并集。score = weightedIntersect / weightedUnion ∈ [0,1]。
 */
import type BetterSqlite3 from "better-sqlite3";
import { resolveWorkId } from "./get_work_detail.js";
import { nVal } from "../util.js";

type Db = BetterSqlite3.Database;

export interface RecommendSimilarParams {
  id: string;
  limit?: number;
  same_media_only?: boolean;
}

export interface SimilarHit {
  id: string;
  entity_id: string | null;
  title: string | null;
  score: number;
  shared_tags: number;
  cover_url: string | null;
}

export interface RecommendSimilarResult {
  target: { id: string; entity_id: string | null; title: string | null; media_type: string | null };
  items: SimilarHit[];
}

const GENERAL_WEIGHT = 1;
const PLOT_WEIGHT = 2;

export function recommendSimilar(db: Db, p: RecommendSimilarParams): RecommendSimilarResult | null {
  const limit = Math.min(Math.max(1, p.limit ?? 5), 30);
  const resolved = resolveWorkId(db, p.id);
  if (!resolved) return null;

  const targetWorkId = resolved.members[0]?.id;
  if (!targetWorkId) return null;

  const target = db
    .prepare(`SELECT id, entity_id, title, media_type FROM works WHERE id = ?`)
    .get(targetWorkId) as
    | { id: string; entity_id: string | null; title: string | null; media_type: string | null }
    | undefined;
  if (!target) return null;

  // 目标 tag 权重表：normalized_tag -> weight（plot 翻倍，取 max 防同 tag 多 kind 重复累计）
  const targetWeights = new Map<string, number>();
  const tagRows = db
    .prepare(`SELECT normalized_tag, tag_kind FROM work_tags WHERE work_id = ?`)
    .all(targetWorkId) as { normalized_tag: string; tag_kind: string }[];
  for (const t of tagRows) {
    const w = t.tag_kind === "plot" ? PLOT_WEIGHT : GENERAL_WEIGHT;
    targetWeights.set(t.normalized_tag, Math.max(targetWeights.get(t.normalized_tag) ?? 0, w));
  }

  // 候选：全部 keep 作品（排除目标实体的所有成员）
  const sameMedia = p.same_media_only === true;
  const candidates = db
    .prepare(
      `SELECT w.id, w.entity_id, w.title, w.media_type, w.cover_url
       FROM works w
       WHERE w.purity_status = 'keep'
         AND w.id != ?`
    )
    .all(targetWorkId) as { id: string; entity_id: string | null; title: string | null; media_type: string | null; cover_url: string | null }[];

  // 同实体成员集合（排除用）
  const targetEntityWorks = resolved.entity_id
    ? new Set(
        (db
          .prepare(`SELECT id FROM works WHERE entity_id = ?`)
          .all(resolved.entity_id) as { id: string }[]).map((r) => r.id)
      )
    : new Set<string>();

  // 载入全部 keep 作品的 tags（plot kind 单独建索引，避免 SQL 里拼 NUL 字面量）
  const plotTagMap = new Map<string, Set<string>>();
  for (const r of db
    .prepare(
      `SELECT wt.work_id, wt.normalized_tag
       FROM work_tags wt JOIN works w ON w.id = wt.work_id
       WHERE wt.tag_kind = 'plot' AND w.purity_status = 'keep'`
    )
    .all() as { work_id: string; normalized_tag: string }[]) {
    let s = plotTagMap.get(r.work_id);
    if (!s) {
      s = new Set<string>();
      plotTagMap.set(r.work_id, s);
    }
    s.add(r.normalized_tag);
  }
  const allTags = db
    .prepare(
      `SELECT wt.work_id, wt.normalized_tag
       FROM work_tags wt JOIN works w ON w.id = wt.work_id
       WHERE w.purity_status = 'keep'`
    )
    .all() as { work_id: string; normalized_tag: string }[];

  const candTags = new Map<string, Map<string, number>>();
  for (const r of allTags) {
    if (r.work_id === targetWorkId) continue;
    let m = candTags.get(r.work_id);
    if (!m) {
      m = new Map<string, number>();
      candTags.set(r.work_id, m);
    }
    const w = plotTagMap.get(r.work_id)?.has(r.normalized_tag) ? PLOT_WEIGHT : GENERAL_WEIGHT;
    m.set(r.normalized_tag, Math.max(m.get(r.normalized_tag) ?? 0, w));
  }

  // 加权 Jaccard
  const scored: SimilarHit[] = [];
  for (const cand of candidates) {
    if (targetEntityWorks.has(cand.id)) continue;
    if (sameMedia && cand.media_type !== target.media_type) continue;
    const weights = candTags.get(cand.id);
    if (!weights || weights.size === 0) continue;

    let inter = 0;
    let unionW = 0;
    // 并集 = 目标权重和 + 候选权重和 - 交集权重和（同 tag 双向取 max 才是并集权重）
    // 更简单：遍历并集键
    const keys = new Set<string>([...targetWeights.keys(), ...weights.keys()]);
    for (const k of keys) {
      const tw = targetWeights.get(k);
      const cw = weights.get(k);
      if (tw != null && cw != null) {
        inter += Math.min(tw, cw);
        unionW += Math.max(tw, cw);
      } else {
        unionW += tw ?? cw ?? 0;
      }
    }
    if (unionW <= 0) continue;
    const score = inter / unionW;
    if (score <= 0) continue;
    const shared = [...keys].filter(
      (k) => targetWeights.has(k) && weights.has(k)
    ).length;
    scored.push({
      id: cand.id,
      entity_id: cand.entity_id,
      title: cand.title,
      score: Math.round(score * 10000) / 10000,
      shared_tags: shared,
      cover_url: cand.cover_url,
    });
  }

  scored.sort(
    (a, b) =>
      b.score - a.score ||
      b.shared_tags - a.shared_tags ||
      nVal(0) ||
      (a.id < b.id ? -1 : 1)
  );

  return {
    target: {
      id: target.id,
      entity_id: target.entity_id,
      title: target.title,
      media_type: target.media_type,
    },
    items: scored.slice(0, limit),
  };
}
