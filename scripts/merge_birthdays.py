#!/usr/bin/env python3
"""把 data/raw/enrich_birthday/ 里的生日按角色名并入 works.jsonl。
已有记录只补缺失字段：角色有 birthday 就不覆盖（skill：只增不删）。
输出 birthday 字段："YYYY-MM-DD" 或 "MM-DD"（VNDB 无年份）。"""
import json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "corpus" / "works.jsonl"
RAW = ROOT / "data" / "raw" / "enrich_birthday"


def norm(b):
    """[mo, day] 或 'YYYY-MM-DD' -> 统一字符串"""
    if isinstance(b, list) and len(b) == 2:
        return f"{int(b[0]):02d}-{int(b[1]):02d}"
    return b


def main(dry=False):
    works = [json.loads(l) for l in open(CORPUS, encoding="utf-8")]
    n_works = n_chars = 0
    for w in works:
        src = w["source"]
        wid = w["id"].split(":", 1)[1]
        f = RAW / src / f"{wid}.json"
        if not f.exists():
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not data:
            continue
        changed = False
        for c in w.get("characters") or []:
            b = data.get(c.get("name")) or data.get(c.get("original") or "")
            if b:
                v = norm(b)
                if v and not c.get("birthday"):
                    c["birthday"] = v
                    changed = True
                    n_chars += 1
        if changed:
            n_works += 1
    print(f"works updated: {n_works}, characters got birthday: {n_chars}")
    if dry:
        return
    tmp = CORPUS.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for w in works:
            f.write(json.dumps(w, ensure_ascii=False) + "\n")
    tmp.replace(CORPUS)
    print("written", CORPUS)


if __name__ == "__main__":
    main(dry="--dry" in sys.argv)
