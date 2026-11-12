#!/usr/bin/env python3
"""CnGal 角色生日+年龄+身高：从本地 raw 缓存（cngal_ref/，复用旧项目抓取）
按角色名精确匹配并入 works.jsonl 的 cngal 条目。只补缺失字段。
生日格式同 Bangumi infobox（X月X日 -> MM-DD），age 需为纯数字。"""
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "corpus" / "works.jsonl"
RAW = ROOT / "data" / "raw" / "cngal_ref"

DATE_RE = re.compile(r"(?:(\d{4})\s*年)?\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*[日号])?")


def norm_date(v):
    m = DATE_RE.search(v or "")
    if not m:
        return None
    y, mo, d = m.group(1), m.group(2), m.group(3)
    if not mo:
        return None
    mo = int(mo)
    if not (1 <= mo <= 12):
        return None
    parts = []
    if y and (v or "").strip().startswith(y):
        parts.append(f"{int(y):04d}")
    parts.append(f"{mo:02d}")
    if d and 1 <= int(d) <= 31:
        parts.append(f"{int(d):02d}")
    return "-".join(parts)


def main(dry=False):
    works = [json.loads(l) for l in open(CORPUS, encoding="utf-8")]
    n_works = n_chars = 0
    for w in works:
        if w["source"] != "cngal" or not w.get("characters"):
            continue
        eid = w["id"].split(":", 1)[1]
        f = RAW / f"{eid}.json"
        if not f.exists():
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        by_name = {r.get("name"): r for r in (d.get("roles") or []) if r.get("name")}
        changed = False
        for c in w["characters"]:
            r = by_name.get(c.get("name"))
            if not r:
                continue
            if not c.get("birthday"):
                b = norm_date(r.get("birthday"))
                if b:
                    c["birthday"] = b
                    changed = True
                    n_chars += 1
            age = r.get("age")
            if age and isinstance(age, str) and age.isdigit() and not c.get("age"):
                c["age"] = int(age)
                changed = True
            if r.get("height") and not c.get("height"):
                c["height"] = r["height"]
                changed = True
        if changed:
            n_works += 1
    print(f"works updated: {n_works}, characters enriched: {n_chars}")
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
