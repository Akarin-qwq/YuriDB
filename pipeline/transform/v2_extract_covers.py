# -*- coding: utf-8 -*-
"""
P1-5：cover_url 提取（不重爬，只用本地已有缓存）
已知可用源：
- data/raw/cngal_ref/<id>.json 顶层 mainPicture（CnGal 图片代理 URL），112 个文件全量检查
- data/raw/bgm_archive/dump-latest.zip subject.jsonlines 顶层 image 字段（实测全为 null，如实报 0；
  脚本仍每次诚实扫描，未来 dump 更新有值即可自动提取）
- AniList / VNDB / yuri-archive 的原始响应缓存本地不存在 → 覆盖 0，不编造 URL
写回 works.jsonl 的 cover_url 字段（无封面的记录写 null，字段始终存在），其余内容不动。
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
CNGAL_DIR = os.path.join(ROOT, "data", "raw", "cngal_ref")
BGM_ZIP = os.path.join(ROOT, "data", "raw", "bgm_archive", "dump-latest.zip")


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

    # 2) Bangumi：dump-latest.zip subject.jsonlines 的 image 字段
    bgm_hits = 0
    bgm_scanned = 0
    with zipfile.ZipFile(BGM_ZIP) as z:
        with z.open("subject.jsonlines") as f:
            for raw in f:
                r = json.loads(raw.decode("utf-8"))
                bgm_scanned += 1
                img = r.get("image")
                if isinstance(img, str) and img.strip():
                    covers["bangumi:%d" % r["id"]] = img.strip()
                    bgm_hits += 1
    print(f"bangumi dump subjects scanned: {bgm_scanned}  image extracted: {bgm_hits}")
    if bgm_scanned and not bgm_hits:
        print("  [NOTE] dump 的 subject.image 全为 null（官方 dump 不含封面），bangumi 覆盖如实为 0")

    # 3) AniList / VNDB / yuri-archive：无本地原始响应缓存
    print("anilist / vndb / yuri-archive: 原始响应缓存本地不存在，cover_url 覆盖 0（不编造 URL）")

    # 覆盖率报告
    by_source = Counter()
    for w in works:
        if w["id"] in covers:
            by_source[w["source"]] += 1
    total_hits = sum(by_source.values())
    print("cover_url per source:")
    for src in ("bangumi", "anilist", "vndb", "yuri-archive", "cngal"):
        n_total = sum(1 for w in works if w["source"] == src)
        print(f"  {src}: {by_source.get(src, 0)}/{n_total}")
    print(f"cover_url total: {total_hits}/{len(works)} = {total_hits / len(works) * 100:.2f}%")
    unused = set(covers) - {w["id"] for w in works}
    if unused:
        print(f"[WARN] 提取到但不在 works 中的 id: {len(unused)} (示例 {sorted(unused)[:5]})")

    # 4) 写回 works.jsonl（幂等：先剥再加）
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


if __name__ == "__main__":
    main()
