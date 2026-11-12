#!/usr/bin/env python3
"""Bangumi 角色生日：从官方 dump 的 character.jsonlines 解析 infobox「生日」字段，
按 works.jsonl 里已有的 bangumi:c{id} 精确并入。零凭据、零网络。
格式：YYYY-MM-DD / YYYY-MM / MM-DD（能解析到月就保留）。"""
import json, pathlib, re, zipfile, sys, hashlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "corpus" / "works.jsonl"
ARC = ROOT / "data" / "raw" / "bgm_archive"
DUMP = ARC / "dump-latest.zip"

DATE_RE = re.compile(r"(?:(\d{4})\s*年)?\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*[日号])?")


def norm_date(v):
    m = DATE_RE.search(v)
    if not m:
        return None
    y, mo, d = m.group(1), m.group(2), m.group(3)
    if not mo:
        return None
    mo = int(mo)
    if not (1 <= mo <= 12):
        return None
    parts = []
    # 年份仅在值开头紧跟（如 "1990年1月1日"）时才可信，
    # 像「皇历2000年7月10日」这种架空纪年只保留月日
    if y and v.strip().startswith(y):
        parts.append(f"{int(y):04d}")
    parts.append(f"{mo:02d}")
    if d:
        dd = int(d)
        if 1 <= dd <= 31:
            parts.append(f"{dd:02d}")
    return "-".join(parts)


def parse_infobox_field(s, key):
    """infobox 行格式: `|key= value`（CRLF，用 splitlines 兼容）。"""
    for ln in s.splitlines():
        t = ln.strip()
        if t.startswith(f"|{key}=)") or t.startswith(f"|{key}="):
            v = t[len(key) + 2:].strip()
            if v and v != "{" and not v.startswith("{"):
                return v
            return None
    return None


def main(dry=False):
    # 1) 库里需要的角色 id
    works = [json.loads(l) for l in open(CORPUS, encoding="utf-8")]
    need = set()
    for w in works:
        if w["source"] == "bangumi":
            for c in w.get("characters") or []:
                cid = (c.get("id") or "").split("c")[-1]
                if cid.isdigit():
                    need.add(int(cid))
    print(f"需要生日的人物 id: {len(need)}")

    # 2) 从 dump 解析
    with zipfile.ZipFile(DUMP) as z:
        names = [n for n in z.namelist() if "character" in n.lower()]
        print("dump 内文件:", names[:5])
        target = next(n for n in names if n.endswith("character.jsonlines"))
        birthdays = {}
        with z.open(target) as f:
            for raw in f:
                c = json.loads(raw)
                if c["id"] not in need:
                    continue
                v = parse_infobox_field(c.get("infobox") or "", "生日")
                if v:
                    d = norm_date(v)
                    if d:
                        birthdays[c["id"]] = d
    print(f"dump 命中生日: {len(birthdays)}")

    # 3) 并库（只补缺失）
    n_works = n_chars = 0
    for w in works:
        if w["source"] != "bangumi":
            continue
        changed = False
        for c in w.get("characters") or []:
            cid = (c.get("id") or "").split("c")[-1]
            if cid.isdigit() and int(cid) in birthdays and not c.get("birthday"):
                c["birthday"] = birthdays[int(cid)]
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
