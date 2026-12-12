#!/usr/bin/env python3
"""v2 封面补抓：VNDB cover image。
对 works.jsonl 全部 vndb 条目（2440）POST https://api.vndb.org/kana/vn，
fields = id, image{url}, screenshots{url}（只取 image.url，screenshots 不入库）。
chunk 100，1s 限速，重试 3 次（退避 3/6/9s），断点续跑。
输出 data/raw/vndb_covers.jsonl（每行 {id, cover_url}）。"""
import json, sys, time, urllib.request, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKS = ROOT / "data" / "canonical" / "works.jsonl"
OUT = ROOT / "data" / "raw" / "vndb_covers.jsonl"
API = "https://api.vndb.org/kana/vn"
FIELDS = "id, image{url}, screenshots{url}"


def post(payload, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(API, data=json.dumps(payload).encode(), method="POST",
                headers={"Content-Type": "application/json", "User-Agent": "yuri-corpus/0.1 (local research)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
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
    ids = []
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            w = json.loads(line)
            if w.get("source") == "vndb":
                ids.append(w["id"].split(":", 1)[1])
    total = len(ids)
    done = load_done()
    pending = [i for i in ids if i not in done]
    print(f"vndb 条目: {total}  已抓: {len(done & set(ids))}  待抓: {len(pending)}")
    if not pending:
        print("全部已抓，无需请求。")
        return

    fetched = 0
    CHUNK = 100
    mode = "a" if OUT.exists() else "w"
    with open(OUT, mode, encoding="utf-8", newline="\n") as w:
        for ci_, start in enumerate(range(0, len(pending), CHUNK), 1):
            chunk = pending[start:start + CHUNK]
            page = 1
            while True:
                d = post({"filters": ["or", *[["id", "=", i] for i in chunk]],
                          "fields": FIELDS, "sort": "id", "results": 100, "page": page})
                for r in d.get("results") or []:
                    if r["id"] in done:
                        continue
                    url = (r.get("image") or {}).get("url")
                    w.write(json.dumps({"id": r["id"], "cover_url": url}, ensure_ascii=False) + "\n")
                    done.add(r["id"])
                    fetched += 1
                n = len(d.get("results") or [])
                print(f"chunk {ci_}/{(len(pending)+CHUNK-1)//CHUNK} p{page}: +{n} (本轮 {fetched})", flush=True)
                if not d.get("more"):
                    break
                page += 1
                time.sleep(1.0)
            time.sleep(1.0)

    still = [i for i in ids if i not in done]
    print(f"\n== 抓取统计 ==\n  目标 {total}  已抓 {total - len(still)}  本轮 {fetched}  缺失 {len(still)}")
    if still:
        print(f"  缺失 id（前 20）: {still[:20]}\n  重跑本脚本可续抓。")
        sys.exit(2)
    print("DONE")


if __name__ == "__main__":
    main()
