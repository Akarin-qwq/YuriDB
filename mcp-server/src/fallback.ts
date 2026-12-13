/**
 * better-sqlite3 不可用时的回退：Node >= 22 内置 node:sqlite（experimental）。
 * 接口对齐 better-sqlite3 的 Statement/Database 常用子集，供 db.ts 在
 * 原生编译失败时无缝降级（行为差异见各方法注释）。
 */
import { DatabaseSync as NodeDatabaseSync } from "node:sqlite";

type SqlValue = string | number | bigint | Buffer | null;

class FallbackStatement {
  constructor(
    private readonly db: NodeDatabaseSync,
    private readonly sql: string
  ) {}
  get(...args: unknown[]): unknown {
    return this.db.prepare(this.sql).get(...(args as SqlValue[]));
  }
  all(...args: unknown[]): unknown[] {
    return this.db.prepare(this.sql).all(...(args as SqlValue[]));
  }
  iterate(...args: unknown[]): IterableIterator<unknown> {
    return this.db.prepare(this.sql).iterate(...(args as SqlValue[]));
  }
}

export class DatabaseSyncWrapper {
  readonly open = true;
  private readonly db: NodeDatabaseSync;

  constructor(filename: string, _options?: { readonly?: boolean }) {
    // node:sqlite 的 DatabaseSync 构造即按调用方传参；只读由 options.readOnly 控制
    this.db = new NodeDatabaseSync(filename, { readOnly: true });
  }

  prepare(sql: string): FallbackStatement {
    return new FallbackStatement(this.db, sql);
  }

  pragma(source: string, _opts?: unknown): unknown {
    // node:sqlite 提供 pragma 方法；读式 pragma 返回行
    const stmt = this.db.prepare(`PRAGMA ${source}`);
    return stmt.get();
  }

  close(): void {
    this.db.close();
  }
}

export const DatabaseSync: unknown = DatabaseSyncWrapper;
