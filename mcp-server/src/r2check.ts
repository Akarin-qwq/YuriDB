/**
 * R2 manifest 自动检查（可选增强，默认关闭）。
 *
 * 启用条件：以下环境变量全部存在时才启用：
 *   YURIDB_R2_ACCOUNT_ID / YURIDB_R2_ACCESS_KEY_ID / YURIDB_R2_SECRET_ACCESS_KEY / YURIDB_R2_BUCKET
 *
 * 行为：
 * - 凭据不齐：log 一次 "R2 check disabled"，之后完全跳过，绝不抛错、绝不阻塞启动。
 * - 凭据齐全：启动后台比对 R2 latest/manifest.json 与本地 dist/manifest.json 的 version；
 *   任何网络错误都只 log warning，不影响服务。
 *
 * 第一版（Phase 3 v1）仅做"检测+提示"，不自动下载更新。
 */
import { log } from "./log.js";

export interface R2Creds {
  accountId: string;
  accessKeyId: string;
  secretAccessKey: string;
  bucket: string;
}

/** 凭据是否齐全；齐全则返回凭据对象。 */
export function readR2Creds(): R2Creds | null {
  const accountId = process.env.YURIDB_R2_ACCOUNT_ID;
  const accessKeyId = process.env.YURIDB_R2_ACCESS_KEY_ID;
  const secretAccessKey = process.env.YURIDB_R2_SECRET_ACCESS_KEY;
  const bucket = process.env.YURIDB_R2_BUCKET;
  if (!accountId || !accessKeyId || !secretAccessKey || !bucket) return null;
  return { accountId, accessKeyId, secretAccessKey, bucket };
}

const R2_CHECK_TIMEOUT_MS = 5000;

/**
 * 启动时调用：返回是否启用了检查（用于测试注入）。绝不抛错。
 * 检查在后台执行，不阻塞返回。
 */
export function startR2Check(): boolean {
  const creds = readR2Creds();
  if (!creds) {
    log("R2 check disabled");
    return false;
  }
  log("R2 check enabled (credentials present)");
  void runR2VersionCheck(creds).catch(() => {
    /* 已在内部捕获，这里是最后保险 */
  });
  return true;
}

async function runR2VersionCheck(creds: R2Creds): Promise<void> {
  const url = `https://${creds.accountId}.r2.cloudflarestorage.com/${creds.bucket}/latest/manifest.json`;
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), R2_CHECK_TIMEOUT_MS);
    const res = await fetch(url, {
      signal: ctrl.signal,
      headers: {
        // R2 S3 兼容 API 需要 AWS 签名；第一版不引 aws4fetch 依赖，
        // 改走公开读端点假设——若桶非公开读，这里 401/403 时仅提示。
      },
    });
    clearTimeout(timer);
    if (!res.ok) {
      log(`R2 check: latest/manifest.json fetch failed (HTTP ${res.status}), skip`);
      return;
    }
    const remote = (await res.json()) as { version?: string };
    const local = await readLocalManifestVersion();
    if (remote.version && local && remote.version !== local) {
      log(
        `R2 check: newer version available on R2 (${remote.version} > local ${local}); ` +
          `run publish/refresh pipeline to update dist/`
      );
    } else {
      log(`R2 check: local dist is up to date (${local ?? "unknown"})`);
    }
  } catch (e) {
    log(`R2 check: skipped (${e instanceof Error ? e.message : String(e)})`);
  }
}

async function readLocalManifestVersion(): Promise<string | null> {
  try {
    const fs = await import("node:fs");
    const path = await import("node:path");
    const { resolveDbPath } = await import("./db.js");
    const dbPath = resolveDbPath();
    const manifestPath = path.join(path.dirname(dbPath), "manifest.json");
    if (!fs.existsSync(manifestPath)) return null;
    const m = JSON.parse(fs.readFileSync(manifestPath, "utf8")) as { version?: string };
    return m.version ?? null;
    } catch {
    return null;
  }
}
