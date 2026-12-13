# -*- coding: utf-8 -*-
"""
Phase 2 构建：data/canonical/*.jsonl -> dist/ 静态包

产物：
  dist/index/catalog.min.json.gz
      实体级轻量目录：entity_id, title, title_orig, title_en, media_type, region,
      year, score, yuri_confidence, purity_status, top_tags(<=8 个 normalized_tag),
      cover_url, source_count。仅含 purity_status='keep' 的实体，按 year desc 排序。
  dist/index/tags.json.gz
      {normalized_tag: count} —— 全量词表 + 频次（count = 含该 tag 的 works 数，
      覆盖全部 works，不按 purity 过滤；构建时保持"词表全量"）。
  dist/details/shards/shard_<xx>.json.gz   （xx = md5(entity_id) 前 2 位 hex，共 256 片）
      每片 {"entities": [{entity, works, characters}, ...]}：
        entity     = unified_entities.jsonl 原始记录（全字段）
        works      = 该实体全部成员 works 的 works.jsonl 原始记录（含 characters 字段，
                     与 sqlite 里被瘦身剥离的部分在此恢复全量）
        characters = 成员 works 的 characters 展开（附 work_id，便于详情页直取）
      仅覆盖 keep 实体；空分片也写出（{"entities": []}），客户端路径确定性。
  dist/manifest.json
      {version(当天日期), built_at, counts{works,characters,entities,keep_entities},
       files:[{path, sha256, bytes, bytes_raw}], gzip 前后体积在 files 内逐项给出}
      manifest.json 自身不入 files（自引用死循环）。

gzip 全部 -9；JSON 全部 ensure_ascii=False + 紧凑分隔符。
"""
import gzip
import hashlib
import json
import os
import sys
import time
from datetime import date, datetime, timezone

sys.stdout.reconfigure(encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CANONICAL = os.path.join(ROOT, "data", "canonical")
DIST = os.path.join(ROOT, "dist")
INDEX_DIR = os.path.join(DIST, "index")
SHARD_DIR = os.path.join(DIST, "details", "shards")

WORKS_FILE = os.path.join(CANONICAL, "works.jsonl")
ENTITIES_FILE = os.path.join(CANONICAL, "unified_entities.jsonl")

N_SHARDS = 256
TOP_TAGS_LIMIT = 8

shard_hex = lambda i: f"{i:02x}"


def shard_key(entity_id):
    return hashlib.md5(entity_id.encode("utf-8")).hexdigest()[:2]


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def dump_gz(obj, path):
    """紧凑 JSON -> gzip -9，返回（压缩后字节，压缩前字节）"""
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with gzip.GzipFile(path, "wb", compresslevel=9, mtime=0) as f:
        f.write(data)
    return os.path.getsize(path), len(data)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(4 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def main():
    t0 = time.time()
    os.makedirs(INDEX_DIR, exist_ok=True)
    os.makedirs(SHARD_DIR, exist_ok=True)

    # ---------- 读实体 ----------
    entities = list(load_jsonl(ENTITIES_FILE))
    keep_entities = [e for e in entities if e.get("purity_status") == "keep"]
    keep_ids = {e["entity_id"] for e in keep_entities}
    id2ent = {}
    for e in entities:
        for sid in e.get("source_ids") or []:
            id2ent[sid] = e["entity_id"]
    print(f"entities: {len(entities)}  keep: {len(keep_entities)}")

    # ---------- 初始化 256 个分片 ----------
    shards = {shard_hex(i): [] for i in range(N_SHARDS)}
    ent_obj = {}  # entity_id -> detail 对象
    for e in keep_entities:
        eid = e["entity_id"]
        obj = {"entity_id": eid, "entity": e, "works": [], "characters": []}
        ent_obj[eid] = obj
        shards[shard_key(eid)].append(obj)

    # ---------- 流式读 works，装配分片 + tag 频次 ----------
    n_works = n_chars = 0
    works_in_keep = 0
    tag_work_counts = {}  # normalized_tag -> 含该 tag 的 works 数（全量 works）
    for w in load_jsonl(WORKS_FILE):
        n_works += 1
        n_chars += len(w.get("characters") or [])
        nts = w.get("normalized_tags") or []
        for t in set(nts):
            tag_work_counts[t] = tag_work_counts.get(t, 0) + 1
        eid = id2ent.get(w.get("id"))
        if eid is not None and eid in keep_ids:
            works_in_keep += 1
            obj = ent_obj[eid]
            obj["works"].append(w)
            wid = w.get("id")
            for c in w.get("characters") or []:
                row = dict(c)
                row["work_id"] = wid
                obj["characters"].append(row)
    print(f"works: {n_works}  characters: {n_chars}  归属 keep 实体的 works: {works_in_keep}")

    # ---------- catalog ----------
    catalog = []
    for e in keep_entities:
        obj = ent_obj[e["entity_id"]]
        tag_freq = {}
        for w in obj["works"]:
            for t in set(w.get("normalized_tags") or []):
                tag_freq[t] = tag_freq.get(t, 0) + 1
        top_tags = [t for t, _ in sorted(tag_freq.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_TAGS_LIMIT]]
        catalog.append({
            "entity_id": e.get("entity_id"),
            "title": e.get("title"),
            "title_orig": e.get("title_original"),
            "title_en": e.get("title_en") or None,
            "media_type": e.get("media_type"),
            "region": e.get("region"),
            "year": e.get("year"),
            "score": e.get("score"),
            "yuri_confidence": e.get("yuri_confidence"),
            "purity_status": e.get("purity_status"),
            "top_tags": top_tags,
            "cover_url": e.get("cover_url"),
            "source_count": len(e.get("source_ids") or []),
        })
    catalog.sort(key=lambda x: (-(x["year"] or -(1 << 60)), -(x["score"] or 0), x["entity_id"]))
    cat_gz, cat_raw = dump_gz(catalog, os.path.join(INDEX_DIR, "catalog.min.json.gz"))
    print(f"catalog.min.json.gz: {len(catalog)} 实体  raw={cat_raw/1048576:.1f}MB  gz={cat_gz/1048576:.1f}MB")
    catalog = None

    # ---------- tags.json ----------
    tags_obj = dict(sorted(tag_work_counts.items()))
    tags_gz, tags_raw = dump_gz(tags_obj, os.path.join(INDEX_DIR, "tags.json.gz"))
    print(f"tags.json.gz: {len(tags_obj)} 个 normalized_tag  raw={tags_raw/1048576:.1f}MB  gz={tags_gz/1024:.0f}KB")
    tag_work_counts = None

    # ---------- shards ----------
    shard_files = []
    empty_shards = 0
    for i in range(N_SHARDS):
        xx = shard_hex(i)
        objs = shards[xx]
        if not objs:
            empty_shards += 1
        path = os.path.join(SHARD_DIR, f"shard_{xx}.json.gz")
        gz, raw = dump_gz({"entities": objs}, path)
        shard_files.append((f"details/shards/shard_{xx}.json.gz", gz, raw, len(objs)))
        shards[xx] = None
    total_shard_entities = sum(n for *_, n in shard_files)
    shard_gz_total = sum(gz for _, gz, _, _ in shard_files)
    shard_raw_total = sum(raw for _, _, raw, _ in shard_files)
    print(f"shards: {N_SHARDS} 个文件  实体合计 {total_shard_entities}  空分片 {empty_shards}  "
          f"raw={shard_raw_total/1048576:.1f}MB  gz={shard_gz_total/1048576:.1f}MB")

    # ---------- manifest ----------
    files = []
    db_gz = os.path.join(DIST, "yuridb.sqlite.gz")
    if os.path.exists(db_gz):
        files.append({
            "path": "yuridb.sqlite.gz",
            "sha256": sha256_file(db_gz),
            "bytes": os.path.getsize(db_gz),
            "bytes_raw": os.path.getsize(os.path.join(DIST, "yuridb.sqlite")),
        })
    files.append({
        "path": "index/catalog.min.json.gz",
        "sha256": sha256_file(os.path.join(INDEX_DIR, "catalog.min.json.gz")),
        "bytes": cat_gz,
        "bytes_raw": cat_raw,
    })
    files.append({
        "path": "index/tags.json.gz",
        "sha256": sha256_file(os.path.join(INDEX_DIR, "tags.json.gz")),
        "bytes": tags_gz,
        "bytes_raw": tags_raw,
    })
    for path, gz, raw, _n in shard_files:
        files.append({
            "path": path,
            "sha256": sha256_file(os.path.join(DIST, path)),
            "bytes": gz,
            "bytes_raw": raw,
        })

    manifest = {
        "version": date.today().isoformat(),
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "counts": {
            "works": n_works,
            "characters": n_chars,
            "entities": len(entities),
            "keep_entities": len(keep_entities),
        },
        "shards": {"count": N_SHARDS, "empty": empty_shards, "keep_entities_in_shards": total_shard_entities},
        "files": files,
    }
    with open(os.path.join(DIST, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"manifest.json: version={manifest['version']}  files={len(files)}")

    # ---------- 体积汇总 ----------
    total_gz = sum(f["bytes"] for f in files)
    print(f"\ndist 总体积（gzip 后）: {total_gz/1048576:.1f}MB  耗时 {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
