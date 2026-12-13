/**
 * 全局测试夹具：只读打开真实 dist/yuridb.sqlite（若存在）。
 * CI/无库环境会跳过（describe.skipIf）。
 */
import path from "node:path";
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import Database from "better-sqlite3";

const here = path.dirname(fileURLToPath(import.meta.url));
// tests/ -> mcp-server/ -> YuriDB 根
export const REPO_ROOT = path.resolve(here, "..", "..");
export const DB_PATH = path.join(REPO_ROOT, "dist", "yuridb.sqlite");

export const DB_AVAILABLE = fs.existsSync(DB_PATH);

let _db: Database.Database | null = null;

export function getDb(): Database.Database {
  if (!_db) {
    _db = new Database(DB_PATH, { readonly: true, fileMustExist: true });
    _db.pragma("query_only = 1");
  }
  return _db;
}
