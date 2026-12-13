# -*- coding: utf-8 -*-
"""
Phase 2 发布：dist/ -> Cloudflare R2（S3 兼容 API）

【注意】本脚本需要 R2 凭据才能执行（当前仅交付代码，未实际运行）：
  环境变量：
    R2_ACCOUNT_ID          Cloudflare 账户 ID（endpoint 用）
    R2_ACCESS_KEY_ID       R2 API Token 生成的 Access Key ID
    R2_SECRET_ACCESS_KEY   R2 API Token 生成的 Secret Access Key
  bucket 用 --bucket 指定，默认 yuridb。
  endpoint: https://<R2_ACCOUNT_ID>.r2.cloudflarestorage.com

上传逻辑（幂等，增量发布）：
  1. 读本地 dist/manifest.json（version + files[].sha256）
  2. GET 远端 latest/manifest.json（404 视为首次发布）
  3. diff：只上传 sha256 变化（或远端不存在）的文件
     - 内容文件 -> v<version>/<path>（Immutable, Cache-Control: max-age=31536000）
     - latest/manifest.json 最后更新（Cache-Control: max-age=300，供客户端快速发现新版本）
  4. --dry-run 只打印计划，不上传
  5. --all 忽略 diff 强制全量上传

R2 布局（todo-gemini.md 3.3 节）：
  latest/manifest.json                        max-age=300
  v2026-12-13/manifest.json                   Immutable
  v2026-12-13/yuridb.sqlite.gz                Immutable
  v2026-12-13/index/catalog.min.json.gz       Immutable
  v2026-12-13/index/tags.json.gz              Immutable
  v2026-12-13/details/shards/shard_<xx>.json.gz  Immutable

配套配置文档：docs/R2_SPEC.md
"""
import argparse
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST_PATH = os.path.join(ROOT, "dist", "manifest.json")

LATEST_KEY = "latest/manifest.json"


def get_s3_client(bucket_env_warn=True):
    """boto3 S3 兼容客户端，endpoint 指向 R2。凭据缺失时给出明确报错。"""
    try:
        import boto3
    except ImportError:
        sys.exit("[FAIL] boto3 未安装：pip install boto3")
    account = os.environ.get("R2_ACCOUNT_ID")
    key_id = os.environ.get("R2_ACCESS_KEY_ID")
    secret = os.environ.get("R2_SECRET_ACCESS_KEY")
    missing = [n for n, v in (("R2_ACCOUNT_ID", account), ("R2_ACCESS_KEY_ID", key_id),
                              ("R2_SECRET_ACCESS_KEY", secret)) if not v]
    if missing:
        sys.exit(f"[FAIL] 缺少环境变量: {', '.join(missing)}（配置方法见 docs/R2_SPEC.md）")
    endpoint = f"https://{account}.r2.cloudflarestorage.com"
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=key_id,
        aws_secret_access_key=secret,
        region_name="auto",
    )


def load_local_manifest():
    if not os.path.exists(MANIFEST_PATH):
        sys.exit(f"[FAIL] 未找到 {MANIFEST_PATH}，先跑 build_web_bundle.py")
    with open(MANIFEST_PATH, encoding="utf-8") as f:
        return json.load(f)


def fetch_remote_manifest(s3, bucket):
    """远端 latest/manifest.json；不存在返回 None。"""
    try:
        resp = s3.get_object(Bucket=bucket, Key=LATEST_KEY)
        return json.loads(resp["Body"].read().decode("utf-8"))
    except s3.exceptions.NoSuchKey:
        return None
    except Exception as e:
        # ClientError 404 也视作首次发布
        code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
        if code in ("NoSuchKey", "404"):
            return None
        raise


def upload_file(s3, bucket, key, local_path, immutable):
    cc = "public, max-age=31536000, immutable" if immutable else "public, max-age=300"
    ctype = {
        ".json": "application/json",
        ".gz": "application/gzip",
        ".sqlite": "application/x-sqlite3",
    }
    ext = os.path.splitext(key)[1].lower()
    s3.upload_file(
        local_path, bucket, key,
        ExtraArgs={
            "CacheControl": cc,
            "ContentType": ctype.get(ext, "application/octet-stream"),
        },
    )


def main():
    ap = argparse.ArgumentParser(description="publish dist/ -> Cloudflare R2")
    ap.add_argument("--bucket", default="yuridb", help="R2 bucket 名（默认 yuridb）")
    ap.add_argument("--dry-run", action="store_true", help="只打印上传计划，不实际执行")
    ap.add_argument("--all", action="store_true", help="忽略 diff，强制全量上传")
    args = ap.parse_args()

    manifest = load_local_manifest()
    version = manifest["version"]
    prefix = f"v{version}/"
    print(f"local manifest: version={version}  files={len(manifest['files'])}")

    s3 = get_s3_client()
    remote = fetch_remote_manifest(s3, args.bucket)
    if remote is None:
        print(f"remote: latest/manifest.json 不存在（首次发布到 {args.bucket}）")
        remote_hashes = {}
    else:
        print(f"remote: version={remote.get('version')}  files={len(remote.get('files', []))}")
        remote_hashes = {f["path"]: f["sha256"] for f in remote.get("files", [])}

    local_hashes = {f["path"]: f["sha256"] for f in manifest["files"]}

    to_upload = []
    for f in manifest["files"]:
        if args.all or remote_hashes.get(f["path"]) != f["sha256"]:
            to_upload.append(f)
    skipped = len(manifest["files"]) - len(to_upload)
    print(f"plan: {len(to_upload)} 个文件待上传, {skipped} 个未变化跳过")
    for f in to_upload:
        size_mb = f["bytes"] / 1048576
        print(f"  {prefix}{f['path']}  ({size_mb:.2f} MB)")

    if args.dry_run:
        print("dry-run: 不实际上传；最后将更新 latest/manifest.json (Cache-Control: max-age=300)")
        return

    import tempfile

    ok = fail = 0
    for f in to_upload:
        local_path = os.path.join(ROOT, "dist", f["path"])
        key = prefix + f["path"]
        try:
            upload_file(s3, args.bucket, key, local_path, immutable=True)
            ok += 1
        except Exception as e:
            fail += 1
            print(f"  [FAIL] {key}: {e}")

    # 版本化 manifest（Immutable）
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
        json.dump(manifest, tf, ensure_ascii=False, indent=2)
        tmp_manifest = tf.name
    upload_file(s3, args.bucket, f"{prefix}manifest.json", tmp_manifest, immutable=True)
    os.unlink(tmp_manifest)

    # latest 指针最后更新（客户端从这里发现新版本）
    upload_file(s3, args.bucket, LATEST_KEY, MANIFEST_PATH, immutable=False)

    print(f"done: 上传 {ok} 个文件, 失败 {fail}, latest/manifest.json 已更新")


if __name__ == "__main__":
    main()
