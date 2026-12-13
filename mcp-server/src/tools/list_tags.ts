/**
 * list_tags：从 work_tags 聚合 tag 频次（默认 keep 作品面），频次倒序。
 */
import type BetterSqlite3 from "better-sqlite3";

type Db = BetterSqlite3.Database;

export type TagCategory = "general" | "ending" | "plot";

export interface ListTagsParams {
  category?: TagCategory;
  prefix?: string;
  limit?: number;
}

export interface TagFreq {
  normalized_tag: string;
  tag_kind: TagCategory;
  count: number;
}

export function listTags(db: Db, p: ListTagsParams): TagFreq[] {
  const limit = Math.min(Math.max(1, p.limit ?? 50), 500);
  const clauses: string[] = [`t.work_id IN (SELECT id FROM works WHERE purity_status = 'keep')`];
  const params: unknown[] = [];
  if (p.category) {
    clauses.push(`t.tag_kind = ?`);
    params.push(p.category);
  }
  if (p.prefix) {
    clauses.push(`t.normalized_tag LIKE ? ESCAPE '\\'`);
    params.push(`${escapeLike(p.prefix)}%`);
  }
  const rows = db
    .prepare(
      `SELECT t.normalized_tag, t.tag_kind, COUNT(*) AS count
       FROM work_tags t
       WHERE ${clauses.join(" AND ")}
       GROUP BY t.normalized_tag, t.tag_kind
       ORDER BY count DESC, t.normalized_tag ASC
       LIMIT ?`
    )
    .all(...params, limit) as TagFreq[];
  return rows;
}

function escapeLike(s: string): string {
  return s.replace(/[\\%_]/g, (c) => "\\" + c);
}
