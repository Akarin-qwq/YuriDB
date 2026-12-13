/**
 * search_characters：角色检索。默认只查 keep 作品（join v_keep 语义）。
 */
import type BetterSqlite3 from "better-sqlite3";
import { ftsCharactersSearch, likeEscape } from "../query.js";
import { truncate } from "../util.js";

type Db = BetterSqlite3.Database;

export interface SearchCharactersParams {
  query?: string;
  cv?: string;
  role?: string;
  explicitness?: string;
  mutuality?: string;
  birthday?: string;
  limit?: number;
}

export interface SearchCharactersHit {
  work_id: string;
  entity_id: string | null;
  work_title: string | null;
  id: string;
  name: string | null;
  original: string | null;
  role: string | null;
  cv: string | null;
  birthday: string | null;
  description: string | null;
}

export interface SearchCharactersResult {
  total: number;
  items: SearchCharactersHit[];
}

/** birthday 归一：接受 MM-DD / M-D / YYYY-MM-DD，输出零填充 MM-DD；非法返回 null。 */
export function normalizeBirthday(s: string): string | null {
  const t = s.trim();
  const m2 = /^(\d{1,2})-(\d{1,2})$/.exec(t);
  if (m2) {
    const mm = m2[1].padStart(2, "0");
    const dd = m2[2].padStart(2, "0");
    const mi = parseInt(mm, 10);
    const di = parseInt(dd, 10);
    if (mi < 1 || mi > 12 || di < 1 || di > 31) return null;
    return `${mm}-${dd}`;
  }
  const m3 = /^(\d{1,4})-(\d{1,2})-(\d{1,2})$/.exec(t);
  if (!m3) return null;
  const [, y, mo, d] = m3;
  const mm = mo.padStart(2, "0");
  const dd = d.padStart(2, "0");
  const mi = parseInt(mm, 10);
  const di = parseInt(dd, 10);
  if (mi < 1 || mi > 12 || di < 1 || di > 31) return null;
  void y;
  return `${mm}-${dd}`;
}

/** 角色生日在库形如 "0032-03-04"，取后 5 位 MM-DD 匹配。 */
function birthdayFilter(birthday: string): { clause: string; param: string } | null {
  const mmdd = normalizeBirthday(birthday);
  if (!mmdd) return null;
  return { clause: `substr(c.birthday, -5) = ?`, param: mmdd };
}

export function searchCharacters(db: Db, p: SearchCharactersParams): SearchCharactersResult {
  const limit = Math.min(Math.max(1, p.limit ?? 10), 50);
  const filters: string[] = [];
  const params: unknown[] = [];

  if (p.cv) {
    filters.push(`c.cv LIKE ? ESCAPE '\\'`);
    params.push(`%${likeEscape(p.cv)}%`);
  }
  if (p.role) {
    filters.push(`c.role = ?`);
    params.push(p.role);
  }
  if (p.explicitness) {
    filters.push(`c.explicitness = ?`);
    params.push(p.explicitness);
  }
  if (p.mutuality) {
    filters.push(`c.mutuality = ?`);
    params.push(p.mutuality);
  }
  if (p.birthday) {
    const bf = birthdayFilter(p.birthday);
    if (bf) {
      filters.push(bf.clause);
      params.push(bf.param);
    }
  }

  const where =
    filters.length > 0 ? `AND ${filters.join(" AND ")}` : "";

  type FullRow = SearchCharactersHit & { description_full: string | null; sort_key: number | null };

  /** 对一组 characters rowid 套过滤并组装输出 */
  function finalize(rows: { rowid: number }[]): FullRow[] {
    if (rows.length === 0) return [];
    const stmt = db.prepare(
      `SELECT c.rowid, c.id, c.work_id, c.entity_id, c.name, c.original, c.role, c.cv,
              c.birthday, c.description,
              (SELECT w.title FROM works w WHERE w.id = c.work_id) AS work_title,
              (SELECT w.score FROM works w WHERE w.id = c.work_id) AS sort_key
       FROM characters c
       JOIN works w ON w.id = c.work_id
       WHERE c.rowid = ? AND w.purity_status = 'keep' ${where}`
    );
    const out: FullRow[] = [];
    for (const r of rows) {
      const row = stmt.get(r.rowid, ...params) as FullRow | undefined;
      if (row) out.push(row);
    }
    return out;
  }

  let hits: FullRow[];
  if (p.query && p.query.trim()) {
    // FTS 契约路径（keep 过滤在 finalize 内）
    hits = finalize(ftsCharactersSearch(db, p.query.trim()).map((r) => ({ rowid: r.rowid })));
  } else {
    // 无 query：直接查 keep 作品的角色
    const rows = db
      .prepare(
        `SELECT c.rowid FROM characters c
         JOIN works w ON w.id = c.work_id
         WHERE w.purity_status = 'keep' ${where}`
      )
      .all(...params) as { rowid: number }[];
    hits = finalize(rows);
  }

  // 排序：作品 score 降序，null 最后；稳定即可
  hits.sort((a, b) => {
    const av = typeof a.sort_key === "number" ? a.sort_key : Number.NEGATIVE_INFINITY;
    const bv = typeof b.sort_key === "number" ? b.sort_key : Number.NEGATIVE_INFINITY;
    return bv - av;
  });

  const total = hits.length;
  const page = hits.slice(0, limit);
  const items: SearchCharactersHit[] = page.map((r) => ({
    work_id: r.work_id,
    entity_id: r.entity_id,
    work_title: r.work_title,
    id: r.id,
    name: r.name,
    original: r.original,
    role: r.role,
    cv: r.cv,
    birthday: r.birthday,
    description: truncate(r.description_full, 100),
  }));

  return { total, items };
}
