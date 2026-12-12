# -*- coding: utf-8 -*-
"""
P1-5：cover_url 提取（本地缓存汇总，不在此脚本内爬取）
数据源（按 id 前缀路由）：
- cngal:<id>      → data/raw/cngal_ref/<id>.json 顶层 mainPicture（CnGal 图片代理 URL）
- bangumi:<id>    → data/raw/bgm_covers.jsonl（v2_fetch_bgm_covers.py 抓取，images.large 回退 common）
                    另扫 data/raw/bgm_archive/dump-latest.zip subject.jsonlines（实测全 null，
                    脚本仍每次诚实扫描，未来 dump 更新有值即可自动提取；不覆盖 API 抓取结果）
- anilist:<id>    → data/raw/anilist_covers.jsonl（v2_fetch_anilist_covers.py，extraLarge 回退 large）
- vndb:<id>       → data/raw/vndb_covers.jsonl（v2_fetch_vndb_covers.py，image.url）
- yuri-archive:*  → 无本地缓存，覆盖 0，不编造 URL
写回：
1) data/canonical/works.jsonl 的 cover_url 字段（无封面的记录写 null，字段始终存在）
2) data/canonical/unified_entities.jsonl 的 cover_url（取组内第一个非空成员的封面，
   成员顺序按 source_ids）
其余字段一律不动。
幂等：重跑先剥 cover_url 再重建。
"""
import json
import os
import sys
import zipfile
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # pipeline/transform/ -> 仓库根
WORKS = os.path.join(ROOT, "data", "canonical", "works.jsonl")
UNIFIED = os.path.join(ROOT, "data", "canonical", "unified_entities.jsonl")
CNGAL_DIR = os.path.join(ROOT, "data", "raw", "cngal_ref")
BGM_ZIP = os.path.join(ROOT, "data", "raw", "bgm_archive", "dump-latest.zip")
ANILIST_OUT = os.path.join(ROOT, "data", "raw", "anilist_covers.jsonl")
VNDB_OUT = os.path.join(ROOT, "data", "raw", "vndb_covers.jsonl")
BGM_OUT = os.path.join(ROOT, "data", "raw", "bgm_covers.jsonl")


def load_jsonl(path, key="id"):
    """读 {id: cover_url}；文件不存在返回空 dict（缓存未抓或部分完成均可）。"""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            url = r.get("cover_url")
            if isinstance(url, str) and url.strip():
                out[str(r.get(key))] = url.strip()
    return out


def main():
    works = []
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                works.append(json.loads(line))

    covers = {}  # work_id -> url

    # 1) CnGal：cngal_ref/<id>.json 的 mainPicture
    cngal_files = sorted(f for f in os.listdir(CNGAL_DIR) if f.endswith(".json"))
    cngal_hits = 0
    for fn in cngal_files:
        wid = "cngal:" + fn[:-5]
        d = json.load(open(os.path.join(CNGAL_DIR, fn), encoding="utf-8"))
        url = d.get("mainPicture")
        if isinstance(url, str) and url.strip():
            covers[wid] = url.strip()
            cngal_hits += 1
    print(f"cngal_ref files: {len(cngal_files)}  mainPicture extracted: {cngal_hits}")

    # 2) Bangumi：API 抓取缓存 bgm_covers.jsonl（bgm:<int id> → bangumi:<int id>）
    bgm_api = load_jsonl(BGM_OUT)
    bgm_api_hits = 0
    for sid, url in bgm_api.items():
        covers["bangumi:" + sid] = url
        bgm_api_hits += 1
    bgm_cache_rows = sum(1 for _ in open(BGM_OUT, encoding="utf-8")) if os.path.exists(BGM_OUT) else 0
    print(f"bgm_covers.jsonl rows: {bgm_cache_rows}  with url: {bgm_api_hits}")

    # 2b) Bangumi dump-latest.zip（诚实扫描；不覆盖 API 抓取结果）
    bgm_hits = 0
    bgm_scanned = 0
    with zipfile.ZipFile(BGM_ZIP) as z:
        with z.open("subject.jsonlines") as f:
            for raw in f:
                r = json.loads(raw.decode("utf-8"))
                bgm_scanned += 1
                img = r.get("image")
                if isinstance(img, str) and img.strip():
                    wid = "bangumi:%d" % r["id"]
                    if wid not in covers:
                        covers[wid] = img.strip()
                        bgm_hits += 1
    print(f"bangumi dump subjects scanned: {bgm_scanned}  image extracted (新增): {bgm_hits}")
    if bgm_scanned and not bgm_hits:
        print("  [NOTE] dump 的 subject.image 全为 null（官方 dump 不含封面），bangumi 封面以 API 抓取缓存为准")

    # 3) AniList：anilist_covers.jsonl（extraLarge 回退 large，已在抓取时落盘）
    anilist_map = load_jsonl(ANILIST_OUT)
    anilist_hits = 0
    for aid, url in anilist_map.items():
        covers["anilist:" + aid] = url
        anilist_hits += 1
    print(f"anilist_covers.jsonl rows: {sum(1 for _ in open(ANILIST_OUT, encoding='utf-8'))}  with url: {anilist_hits}")

    # 4) VNDB：vndb_covers.jsonl（image.url）
    vndb_map = load_jsonl(VNDB_OUT)
    vndb_hits = 0
    for vid, url in vndb_map.items():
        covers["vndb:" + vid] = url
        vndb_hits += 1
    print(f"vndb_covers.jsonl rows: {sum(1 for _ in open(VNDB_OUT, encoding='utf-8'))}  with url: {vndb_hits}")

    # 5) yuri-archive：无本地缓存
    n_ya = sum(1 for w in works if w["source"] == "yuri-archive")
    print(f"yuri-archive: 无本地封面缓存，覆盖 0（不编造 URL），共 {n_ya} 条")

    # ---- works.jsonl 覆盖率报告 ----
    by_source = Counter()
    for w in works:
        if w["id"] in covers:
            by_source[w["source"]] += 1
    total_hits = sum(by_source.values())
    print("works cover_url per source:")
    for src in ("bangumi", "anilist", "vndb", "yuri-archive", "cngal"):
        n_total = sum(1 for w in works if w["source"] == src)
        print(f"  {src}: {by_source.get(src, 0)}/{n_total}")
    print(f"works cover_url total: {total_hits}/{len(works)} = {total_hits / len(works) * 100:.2f}%")
    unused = set(covers) - {w["id"] for w in works}
    if unused:
        print(f"[WARN] 提取到但不在 works 中的 id: {len(unused)} (示例 {sorted(unused)[:5]})")

    # 6) 写回 works.jsonl（幂等：先剥再加）
    out_lines = []
    for w in works:
        w.pop("cover_url", None)
        w["cover_url"] = covers.get(w["id"])
        out_lines.append(json.dumps(w, ensure_ascii=False))
    tmp = WORKS + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out_lines) + "\n")
    os.replace(tmp, WORKS)
    print("written:", WORKS)

    # 7) 写回 unified_entities.jsonl 的 cover_url（组内第一个非空成员，按 source_ids 顺序）
    if os.path.exists(UNIFIED):
        ents = []
        with open(UNIFIED, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    ents.append(json.loads(line))
        ent_hits = 0
        ent_lines = []
        for e in ents:
            e.pop("cover_url", None)
            url = None
            for mid in e.get("source_ids") or []:
                u = covers.get(mid)
                if u:
                    url = u
                    break
            e["cover_url"] = url
            if url:
                ent_hits += 1
            ent_lines.append(json.dumps(e, ensure_ascii=False))
        tmp2 = UNIFIED + ".tmp"
        with open(tmp2, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(ent_lines) + "\n")
        os.replace(tmp2, UNIFIED)
        print(f"unified_entities cover_url: {ent_hits}/{len(ents)} = {ent_hits / len(ents) * 100:.2f}%")
        print("written:", UNIFIED)


if __name__ == "__main__":
    main()
