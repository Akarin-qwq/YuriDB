#!/usr/bin/env python3
"""v2 Step2a：Bangumi book 条目 platform 细分映射（零网络）。
重读 data/raw/bgm_archive/dump-latest.zip 内的 subject.jsonlines（zip 直读不解压），
为 works.jsonl 中 source==bangumi 且 media_type==book 的条目生成 {subject_id: platform}，
输出 data/raw/bgm_archive/book_platform.json，打印分类统计。幂等可重跑。"""
import json, zipfile, pathlib, collections

ROOT = pathlib.Path(__file__).resolve().parent.parent
ZIP = ROOT / "data" / "raw" / "bgm_archive" / "dump-latest.zip"
WORKS = ROOT / "data" / "corpus" / "works.jsonl"
OUT = ROOT / "data" / "raw" / "bgm_archive" / "book_platform.json"

LABEL = {
    1001: "manga",        # 漫画
    1002: "light_novel",  # 小说/轻小说
    1003: "artbook",      # 画集
    1006: "doujinshi",    # 同人志
    4001: "game",         # 游戏
}

def main():
    book_ids = set()
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            w = json.loads(line)
            if w.get("source") == "bangumi" and w.get("media_type") == "book":
                book_ids.add(int(w["id"].split(":", 1)[1]))
    print(f"works.jsonl 中 bangumi book 条目: {len(book_ids)}")

    plat = {}
    with zipfile.ZipFile(ZIP) as z:
        with z.open("subject.jsonlines") as f:
            for line in f:
                d = json.loads(line)
                if d["id"] in book_ids:
                    p = d.get("platform")
                    plat[d["id"]] = p if isinstance(p, int) else 0
    missing = sorted(book_ids - set(plat))

    OUT.write_text(json.dumps({str(k): v for k, v in sorted(plat.items())},
                              ensure_ascii=False, indent=0), encoding="utf-8")

    c = collections.Counter(LABEL.get(p, "other" if p else "unknown") for p in plat.values())
    print("\n== 分类统计 ==")
    for k in ("manga", "light_novel", "artbook", "doujinshi", "game", "other", "unknown"):
        print(f"  {k:12s} {c.get(k, 0)}")
    print(f"  missing {len(missing)}  coverage {len(plat)}/{len(book_ids)} = {len(plat)/len(book_ids)*100:.2f}%")
    if missing:
        print(f"  missing ids: {missing}")

if __name__ == "__main__":
    main()
