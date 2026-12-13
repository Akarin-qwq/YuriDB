/**
 * works_fts / characters_fts 查询契约实现（与 pipeline/build/build_sqlite.py 头部注释一致）：
 *
 * FTS 粗筛：<query> 按字拆成单字 token，AND 连接（魔法少女 -> "魔" AND "法" AND "少" AND "女"）；
 * 命中候选后用 works 标题列 LIKE '%query%' 精校（title/title_original/title_en 任一含子串即算过）。
 * <2 字符或需精确子串时直接 LIKE。
 *
 * characters_fts 同理（name/original/cv）。
 *
 * 实测注记：works_fts tokenize='unicode61' 在 Python 3.49.1 与 better-sqlite3 下均把
 * ASCII 词拆成单字 token（"citrus" 整词 MATCH 仅 5 命中，逐字 AND 有 830），
 * 与 build_sqlite.py split_chars 注释一致；因此 ASCII 查询也走逐字 AND。
 */
import type BetterSqlite3 from "better-sqlite3";

type Db = BetterSqlite3.Database;

export interface WorkCandidateRow {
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
  "rowid, id, entity_id, source, media_type, region, title, title_original, title_en, " +
  "year, score, votes, popularity, yuri_confidence, purity_status, cover_url, description";

/** 查询词 -> token 列表：所有非空白字符逐字拆分（与 build_sqlite.py split_chars 同规则）。 */
export function queryTokens(q: string): string[] {
  return Array.from(q).filter((c) => !/\s/.test(c));
}

/** 单个查询词 -> FTS MATCH 表达式（无有效 token 时返回 null）。 */
export function buildFtsMatchExpr(q: string): string | null {
  const tokens = queryTokens(q);
  if (tokens.length === 0) return null;
  return tokens.map((t) => `"${t.replace(/"/g, '""')}"`).join(" AND ");
}

/** FTS 粗筛（不精校）。q 为空或无 token 时返回空数组。 */
function ftsCandidateRowids(db: Db, table: "works_fts" | "characters_fts", q: string): number[] {
  const match = buildFtsMatchExpr(q);
  if (!match) return [];
  try {
    return (
      db
        .prepare(`SELECT rowid FROM ${table} WHERE ${table} MATCH ?`)
        .all(match) as { rowid: number }[]
    ).map((r) => r.rowid);
  } catch {
    // FTS 语法异常等情况下退化为空候选（调用方有 LIKE 兜底）
    return [];
  }
}

/** 表名 -> 精校用的文本列 */
const WORK_TEXT_COLS = ["title", "title_original", "title_en"] as const;
const CHAR_TEXT_COLS = ["name", "original", "cv"] as const;

/**
 * works FTS 契约检索：粗筛 + LIKE 精校。
 * 与 verify_sqlite.py 的 fts_works_search 行为一致（三标题列拼接小写后做子串校验）。
 */
export function ftsWorksSearch(db: Db, q: string): WorkCandidateRow[] {
  const needle = q.toLowerCase();
  const rowids = ftsCandidateRowids(db, "works_fts", q);
  if (rowids.length === 0) return [];
  const stmt = db.prepare(`SELECT ${WORK_COLS} FROM works WHERE rowid = ?`);
  const hits: WorkCandidateRow[] = [];
  for (const rid of rowids) {
    const row = stmt.get(rid) as WorkCandidateRow | undefined;
    if (!row) continue;
    const hay = WORK_TEXT_COLS.map((c) => row[c] ?? "")
      .join(" ")
      .toLowerCase();
    if (hay.includes(needle)) hits.push(row);
  }
  return hits;
}

export interface CharacterCandidateRow {
  rowid: number;
  id: string;
  work_id: string;
  entity_id: string | null;
  name: string | null;
  original: string | null;
  role: string | null;
  cv: string | null;
  position: string | null;
  explicitness: string | null;
  mutuality: string | null;
  birthday: string | null;
  description: string | null;
}

const CHAR_COLS =
  "rowid, id, work_id, entity_id, name, original, role, cv, position, explicitness, mutuality, birthday, description";

/** characters FTS 契约检索：粗筛 + LIKE 精校（name/original/cv）。 */
export function ftsCharactersSearch(db: Db, q: string): CharacterCandidateRow[] {
  const needle = q.toLowerCase();
  const rowids = ftsCandidateRowids(db, "characters_fts", q);
  if (rowids.length === 0) return [];
  const stmt = db.prepare(`SELECT ${CHAR_COLS} FROM characters WHERE rowid = ?`);
  const hits: CharacterCandidateRow[] = [];
  for (const rid of rowids) {
    const row = stmt.get(rid) as CharacterCandidateRow | undefined;
    if (!row) continue;
    const hay = CHAR_TEXT_COLS.map((c) => row[c] ?? "")
      .join(" ")
      .toLowerCase();
    if (hay.includes(needle)) hits.push(row);
  }
  return hits;
}

/** LIKE 值转义（% _ \），配合 ESCAPE '\' 使用。 */
export function likeEscape(s: string): string {
  return s.replace(/[\\%_]/g, (c) => "\\" + c);
}
