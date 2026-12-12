#!/usr/bin/env python3
"""v2 封面补抓：AniList cover_image。
对 works.jsonl 全部 anilist 条目（3002）按 media_type 分流 GraphQL 查询：
anime → type ANIME；manga/light_novel → type MANGA。
每批 50 id，1.2s 限速，重试 3 次（退避 3/6/9s），断点续跑。
输出 data/raw/anilist_covers.jsonl（每行 {id, cover_url, color}，
cover_url 优先 extraLarge，回退 large，再回退 medium）。"""
import json, sys, time, urllib.request, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKS = ROOT / "data" / "canonical" / "works.jsonl"
OUT = ROOT / "data" / "raw" / "anilist_covers.jsonl"
API = "https://graphql.anilist.co"
F = 'id coverImage { extraLarge large medium color }'
Q = ('query ($page: Int, $type: MediaType, $ids: [Int]) { Page(page: $page, perPage: 50) { '
     'pageInfo { hasNextPage } media(id_in: $ids, type: $type) { %s } } }' % F)


def post(v, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(API, data=json.dumps({"query": Q, "variables": v}).encode(),
                method="POST", headers={"Content-Type": "application/json", "User-Agent": "yuri-corpus/0.1"})
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.load(r)
            if d.get("errors"):
                raise RuntimeError(d["errors"])
            return d["data"]["Page"]
        except Exception as e:
            last = e
            wait = 3 * (i + 1)
            print(f"  请求失败({i+1}/{retries}): {e} -> {wait}s 后重试", flush=True)
            time.sleep(wait)
    raise last


def load_done():
    done = set()
    if OUT.exists():
        with open(OUT, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        done.add(json.loads(line)["id"])
                    except Exception:
                        pass
    return done


def main():
    # media_type 分流：anime → ANIME；manga / light_novel → MANGA
    groups = {"ANIME": [], "MANGA": []}
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            w = json.loads(line)
            if w.get("source") != "anilist":
                continue
            aid = int(w["id"].split(":", 1)[1])
            groups["ANIME" if w.get("media_type") == "anime" else "MANGA"].append(aid)
    done = load_done()
    todo_total = sum(len(x) for x in groups.values())
    print(f"anilist 条目: ANIME {len(groups['ANIME'])} + MANGA {len(groups['MANGA'])} = {todo_total}  已抓: {len(done)}")

    fetched = 0
    mode = "a" if OUT.exists() else "w"
    with open(OUT, mode, encoding="utf-8", newline="\n") as w:
        for typ, ids in groups.items():
            pending = [i for i in ids if i not in done]
            for bi, start in enumerate(range(0, len(pending), 50), 1):
                batch = pending[start:start + 50]
                page = 1
                while True:
                    d = post({"page": page, "type": typ, "ids": batch})
                    rows = d.get("media") or []
                    for r in rows:
                        if r["id"] in done:
                            continue
                        ci = r.get("coverImage") or {}
                        url = ci.get("extraLarge") or ci.get("large") or ci.get("medium")
                        w.write(json.dumps({"id": r["id"], "cover_url": url,
                                            "color": ci.get("color")}, ensure_ascii=False) + "\n")
                        done.add(r["id"])
                        fetched += 1
                    print(f"{typ} batch {bi}/{(len(pending)+49)//50} p{page}: +{len(rows)} (本轮 {fetched})", flush=True)
                    if not d.get("pageInfo", {}).get("hasNextPage"):
                        break
                    page += 1
                    time.sleep(1.2)
                time.sleep(1.2)

    # 缺失统计（按源站无返回也算缺失）
    all_ids = set(groups["ANIME"]) | set(groups["MANGA"])
    still = sorted(all_ids - done)
    print(f"\n== 抓取统计 ==\n  目标 {len(all_ids)}  已抓 {len(done & all_ids)}  本轮 {fetched}  缺失 {len(still)}")
    if still:
        print(f"  缺失 id（前 20）: {still[:20]}\n  重跑本脚本可续抓。")
        sys.exit(2)
    print("DONE")


if __name__ == "__main__":
    main()
