#!/usr/bin/env python3
"""把萌百缓存里的角色档案作为独立字段 moegirl_chars 并入 works.jsonl
（不覆盖主 characters，只增不删；描述/CV 二次清洗模板垃圾）。
过滤伪角色：名字以组群后缀结尾、'歌：'等非角色行。"""
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "corpus" / "works.jsonl"
OUT = ROOT / "data" / "raw" / "enrich_moegirl"
GROUP_KW = ("家", "居民", "学生会", "其他人物", "结局角色", "其他角色", "组", "会", "社", "相关", "登场人物")


def clean(s):
    if not s:
        return ""
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"&nbsp;?", " ", s)
    s = re.sub(r"\|\s*$", "", s).strip()
    return re.sub(r"\s+", " ", s)[:400]


def good_name(n):
    if not n or len(n) < 2 or len(n) > 25:
        return False
    if any(n.endswith(k) and len(n) <= 5 for k in GROUP_KW):
        return False
    if n.endswith(("：", ":", "）", ")")):
        return False
    return True


def main(dry=False):
    works = [json.loads(l) for l in open(CORPUS, encoding="utf-8")]
    by_id = {e["id"]: e for e in works}
    n_works = n_chars = 0
    for f in OUT.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("miss"):
            continue
        e = by_id.get(d.get("work_id"))
        if not e or e.get("moegirl_chars"):
            continue
        chars = []
        for c in (d.get("moegirl_chars") or []):
            name = clean(c.get("name"))
            if not good_name(name):
                continue
            desc = clean(c.get("description"))
            cv = clean(c.get("cv") or "").strip("（）() :：")
            chars.append({"name": name, "cv": cv[:60], "description": desc})
        if chars:
            e["moegirl_chars"] = chars
            n_works += 1
            n_chars += len(chars)
    print(f"works got moegirl_chars: {n_works}, moegirl char profiles: {n_chars}")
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
