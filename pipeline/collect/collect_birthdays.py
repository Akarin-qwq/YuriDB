#!/usr/bin/env python3
"""为角色收集生日：VNDB birthday + AniList dateOfBirth。
断点续跑：按作品 id 存 data/raw/enrich_birthday/<source>/<id>.json。
输出格式: {"<name>": "<YYYY-MM-DD 或 MM-DD>", ...}（仅含有生日的角色）"""
import json, sys, time, socket, urllib.request, urllib.error, pathlib

# 本机 IPv6 出口不通，强制 IPv4（api.vndb.org 解析出 v6 地址会超时）
_orig_getaddrinfo = socket.getaddrinfo
def _getaddrinfo4(*a, **kw):
    return [r for r in _orig_getaddrinfo(*a, **kw) if r[0] == socket.AF_INET]
socket.getaddrinfo = _getaddrinfo4

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "raw" / "enrich_birthday"
UA = {"User-Agent": "yuri-corpus/0.1 (local research)"}


def post_json(url, payload, retries=6):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                         headers={"Content-Type": "application/json", **UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(65)  # AniList 限速约 30 req/min，429 专等
            else:
                time.sleep(3 * (i + 1))
            last = e
        except Exception as e:
            last = e
            time.sleep(3 * (i + 1))
    raise last


def vndb_ids():
    return sorted({e["id"].split(":", 1)[1] for e in map(json.loads, open(ROOT/"data"/"corpus"/"works.jsonl", encoding="utf-8"))
                   if e["source"] == "vndb"})


def collect_vndb(limit=None):
    d = OUT / "vndb"; d.mkdir(parents=True, exist_ok=True)
    ids = vndb_ids()
    if limit: ids = ids[:limit]
    done = 0
    for vid in ids:
        f = d / f"{vid}.json"
        if f.exists(): continue
        try:
            birthdays, page = {}, 1
            while True:
                resp = post_json("https://api.vndb.org/kana/character", {
                    "filters": ["vn", "=", ["id", "=", vid]],
                    "fields": "name, birthday",
                    "results": 100, "page": page})
                for c in resp["results"]:
                    if c.get("birthday"):
                        birthdays[c["name"]] = c["birthday"]
                if not resp.get("more") or page >= 5: break
                page += 1
                time.sleep(0.6)
            f.write_text(json.dumps(birthdays, ensure_ascii=False), encoding="utf-8")
            done += 1
            if done % 25 == 0: print(f"vndb {done} (last {vid})", flush=True)
            time.sleep(0.6)
        except Exception as e:
            print(f"FAIL vndb {vid}: {e}", flush=True)


ANILIST_QUERY = """query ($page: Int) {
  Page(page: $page, perPage: 50) {
    pageInfo { hasNextPage }
    media(type: ANIME, sort: ID) { ...F } }
}
fragment F on Media { ...G }
"""
# 用分类型两条查询更稳（skill 经验：anime/manga 分开写死）
def anilist_query(mtype):
    return """query ($page: Int, $t: MediaType) {
  Page(page: $page, perPage: 50) {
    pageInfo { hasNextPage }
    media(type: $t, sort: ID) {
      id
      characters(perPage: 25, sort: ROLE) {
        edges { node { name { full } dateOfBirth { year month day } } }
      }
    }
  }
}"""


ANILIST_QUERY = """query ($id: Int, $t: MediaType) {\n  Media(id: $id, type: $t) {\n    id\n    characters(perPage: 25, sort: ROLE) {\n      edges { node { name { full } dateOfBirth { year month day } } }\n    }\n  }\n}"""


def anilist_ids():
    out = []
    for e in map(json.loads, open(ROOT/"data"/"corpus"/"works.jsonl", encoding="utf-8")):
        if e["source"] != "anilist": continue
        aid = int(e["id"].split(":", 1)[1])
        mt = {"anime": "ANIME", "manga": "MANGA", "light_novel": "MANGA"}.get(e.get("media_type"))
        if mt: out.append((aid, mt))
    return sorted(set(out))


def collect_anilist(limit=None):
    d = OUT / "anilist"; d.mkdir(parents=True, exist_ok=True)
    ids = anilist_ids()
    if limit: ids = ids[:limit]
    done = 0
    for aid, mt in ids:
        f = d / f"{aid}.json"
        if f.exists(): continue
        try:
            birthdays = {}
            resp = post_json("https://graphql.anilist.co", {
                "query": ANILIST_QUERY,
                "variables": {"id": aid, "t": mt}})
            m = resp.get("data", {}).get("Media")
            if m:
                for edge in (m.get("characters") or {}).get("edges") or []:
                    node = edge.get("node") or {}
                    dob = node.get("dateOfBirth") or {}
                    try:
                        mo, dy = int(dob.get("month") or 0), int(dob.get("day") or 0)
                    except (TypeError, ValueError):
                        continue  # AniList 偶发字符串日期且无法转换，跳过
                    if mo:
                        name = (node.get("name") or {}).get("full")
                        if name:
                            b = f"{dob.get('year') or ''}-{mo:02d}-{dy:02d}".strip("-")
                            birthdays[name] = b
            f.write_text(json.dumps(birthdays, ensure_ascii=False), encoding="utf-8")
            done += 1
            if done % 25 == 0: print(f"anilist {done} (last {aid})", flush=True)
            time.sleep(2.5)
        except Exception as e:
            print(f"FAIL anilist {aid}: {e}", flush=True)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "both"
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else None
    if what in ("vndb", "both"): collect_vndb(limit)
    if what in ("anilist", "both"): collect_anilist(limit)
    print("done")
