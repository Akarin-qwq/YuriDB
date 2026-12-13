/**
 * SQLite 打开与路径解析。
 *
 * - 数据库路径优先取环境变量 YURIDB_DB；
 * - 否则按相对路径回退：默认 <仓库根>/dist/yuridb.sqlite
 *   （仓库根 = 本包目录向上逐级找到含 dist/yuridb.sqlite 的祖先目录；
 *     可用 YURIDB_ROOT 显式指定仓库根）。
 * - 只读模式打开（readonly: true，fileMustExist），绝不写库。
 */
import path from "node:path";
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { log } from "./log.js";

// better-sqlite3 原生模块，编译失败时的回退见 fallback.js
let Database: typeof import("better-sqlite3");
try {
  Database = (await import("better-sqlite3")).default;
} catch {
  Database = (await import("./fallback.js")).DatabaseSync as unknown as typeof import("better-sqlite3");
}

export interface DbHandle {
  db: import("better-sqlite3").Database;
  path: string;
}

const DB_FILENAME = "yuridb.sqlite";

/** 从本文件位置向上找仓库根（含 dist/yuridb.sqlite 的目录）。src 运行与 dist 运行都要兼容。 */
function findRepoRoot(startDir: string): string | null {
  let dir = startDir;
  for (let i = 0; i < 10; i++) {
    const candidate = path.join(dir, "dist", DB_FILENAME);
    if (fs.existsSync(candidate)) return dir;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return null;
}

/** 解析数据库路径：YURIDB_DB > YURIDB_ROOT/dist > 向上探测 */
export function resolveDbPath(): string {
  const envDb = process.env.YURIDB_DB;
  if (envDb) return path.resolve(envDb);

  const envRoot = process.env.YURIDB_ROOT;
  if (envRoot) return path.join(path.resolve(envRoot), "dist", DB_FILENAME);

  // ESM 下兼容 tsx/src 运行（src/db.ts）与编译后运行（dist/db.js）
  const here = fileURLToPath(import.meta.url);
  const startDirs = [path.dirname(here), process.cwd()];
  for (const d of startDirs) {
    const root = findRepoRoot(d);
    if (root) return path.join(root, "dist", DB_FILENAME);
  }
  // 探测失败，给出默认相对路径（保持任务规格的语义）
  return path.resolve("dist", DB_FILENAME);
}

/** 只读打开 yuridb.sqlite。找不到文件时抛出带指引的错误。 */
export function openDb(dbPath?: string): DbHandle {
  const p = dbPath ?? resolveDbPath();
  if (!fs.existsSync(p)) {
    throw new Error(
      `yuridb.sqlite 不存在: ${p}\n` +
        `请先运行 pipeline 构建（make build 或 pipeline/build/build_sqlite.py），\n` +
        `或用环境变量 YURIDB_DB=<路径> 指定数据库位置。`
    );
  }
  const db = new Database(p, { readonly: true, fileMustExist: true });
  // 只读库上无害的读优化
  db.pragma("query_only = 1");
  db.pragma("cache_size = -64000"); // 64MB 页缓存
  log(`db opened (readonly): ${p}`);
  return { db, path: p };
}
