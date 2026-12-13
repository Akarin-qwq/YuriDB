/**
 * get_db_stats：manifest 信息（dist/manifest.json 存在时）+ SQLite 实时分布。
 */
import type BetterSqlite3 from "better-sqlite3";
import fs from "node:fs";
import path from "node:path";
import { safeJsonParse } from "../util.js";

type Db = BetterSqlite3.Database;

export interface DbStats {
  manifest: unknown | null;
  sqlite: {
    counts: { works: number; entities: number; characters: number; work_tags: number };
    by_media_type: Record<string, number>;
    by_yuri_confidence: Record<string, number>;
    by_purity_status: Record<string, number>;
    by_source: Record<string, number>;
    keep_counts: { works: number; entities: number };
  };
}

export function getDbStats(db: Db, dbPath: string): DbStats {
  const count = (sql: string): number =>
    (db.prepare(sql).get() as { c: number }).c;

  const group = (sql: string): Record<string, number> => {
    const rows = db.prepare(sql).all() as { k: string | null; c: number }[];
    const out: Record<string, number> = {};
    for (const r of rows) out[r.k ?? "(null)"] = r.c;
    return out;
  };

  const manifest = readManifest(dbPath);

  return {
    manifest,
    sqlite: {
      counts: {
        works: count(`SELECT COUNT(*) AS c FROM works`),
        entities: count(`SELECT COUNT(*) AS c FROM entities`),
        characters: count(`SELECT COUNT(*) AS c FROM characters`),
        work_tags: count(`SELECT COUNT(*) AS c FROM work_tags`),
      },
      by_media_type: group(`SELECT media_type AS k, COUNT(*) AS c FROM works GROUP BY media_type`),
      by_yuri_confidence: group(
        `SELECT yuri_confidence AS k, COUNT(*) AS c FROM works GROUP BY yuri_confidence`
      ),
      by_purity_status: group(
        `SELECT purity_status AS k, COUNT(*) AS c FROM works GROUP BY purity_status`
      ),
      by_source: group(`SELECT source AS k, COUNT(*) AS c FROM works GROUP BY source`),
      keep_counts: {
        works: count(`SELECT COUNT(*) AS c FROM works WHERE purity_status='keep'`),
        entities: count(`SELECT COUNT(*) AS c FROM entities WHERE purity_status='keep'`),
      },
    },
  };
}

function readManifest(dbPath: string): unknown | null {
  try {
    const p = path.join(path.dirname(dbPath), "manifest.json");
    if (!fs.existsSync(p)) return null;
    return safeJsonParse(fs.readFileSync(p, "utf8"));
  } catch {
    return null;
  }
}
