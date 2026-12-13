#!/usr/bin/env python3
"""重建 data/raw/bgm_archive/yuri_ids.json（原文件为一次性分析产物，未入库）。
从 Bangumi 官方 dump zip 的 subject.jsonlines 中筛出 tags 含精确 tag 名「百合」的条目，
按 type 分组（1=book 2=anime 4=game），输出 [id, name, count, score] 列表。
校验基准（README，dump 2026-11-13）：book≈5461 / anime≈1127 / game≈1251
（重建值 5490/1132/1281，差值为 dump 版本更新的自然增长）。
"""
import io
import json
import pathlib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
ARC = ROOT / "data" / "raw" / "bgm_archive"
ZIP = ARC / "dump-latest.zip"
OUT = ARC / "yuri_ids.json"
KEEP_TYPES = {1, 2, 4}

def main():
    by_type = {}
    with zipfile.ZipFile(ZIP) as z:
        with z.open("subject.jsonlines") as f:
            for raw in io.TextIOWrapper(f, encoding="utf-8"):
                if "百合" not in raw:
                    continue
                d = json.loads(raw)
                if d.get("type") not in KEEP_TYPES:
                    continue
                tags = d.get("tags") or []
                yuri = [t for t in tags if (t.get("name") or "") == "百合"]
                if not yuri:
                    continue
                best = max(yuri, key=lambda t: t.get("count") or 0)
                score = (d.get("rating") or {}).get("score")
                by_type.setdefault(d["type"], []).append(
                    [d["id"], d.get("name") or "", best.get("count") or 0, score]
                )
    for typ in sorted(by_type):
        print(f"type {typ}: {len(by_type[typ])}")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({str(k): v for k, v in sorted(by_type.items())}, f, ensure_ascii=False)
    print("saved", OUT)

if __name__ == "__main__":
    main()
