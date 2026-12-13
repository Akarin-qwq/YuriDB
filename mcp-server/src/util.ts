/**
 * 共享小工具：文本截断、safe JSON、tag 查询。
 */
import type BetterSqlite3 from "better-sqlite3";

type Db = BetterSqlite3.Database;

/** 按显示字符数截断（超过 max 加省略标记）。max<=0 时直接返回原文。 */
export function truncate(
  s: string | null | undefined,
  max: number,
  marker = "..."
): string | null {
  if (s == null) return null;
  if (max <= 0) return s;
  const chars = Array.from(s);
  if (chars.length <= max) return s;
  return chars.slice(0, max).join("") + marker;
}

/** get_work_detail 单字段截断标记 */
export const CUT_MARKER = "...[截断]";

export function cutField(s: string | null | undefined, maxChars: number): string | null {
  return truncate(s, maxChars, CUT_MARKER);
}

/** 解析 JSON 列，失败返回 null。 */
export function safeJsonParse<T>(s: string | null | undefined): T | null {
  if (!s) return null;
  try {
    return JSON.parse(s) as T;
  } catch {
    return null;
  }
}

export interface TagRow {
  tag: string;
  normalized_tag: string;
  tag_kind: string;
}

/** 取一个 work 的 tags，按 general > ending > plot 稳定排序。 */
export function getWorkTags(db: Db, workId: string): TagRow[] {
  return db
    .prepare(
      `SELECT tag, normalized_tag, tag_kind FROM work_tags
       WHERE work_id = ?
       ORDER BY CASE tag_kind WHEN 'general' THEN 0 WHEN 'ending' THEN 1 ELSE 2 END, tag`
    )
    .all(workId) as TagRow[];
}

/** work 的 normalized_tag 集合（全部 kind 合并，去重） */
export function normalizedTagSet(db: Db, workId: string): Set<string> {
  const rows = db
    .prepare(`SELECT DISTINCT normalized_tag FROM work_tags WHERE work_id = ?`)
    .all(workId) as { normalized_tag: string }[];
  return new Set(rows.map((r) => r.normalized_tag));
}

/** 排序用数值化（null -> 负无穷） */
export function nVal(v: number | null | undefined): number {
  return typeof v === "number" && Number.isFinite(v) ? v : Number.NEGATIVE_INFINITY;
}
