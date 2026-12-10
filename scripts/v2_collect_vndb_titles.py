#!/usr/bin/env python3
"""v2 Step2b：VNDB 全部条目标题/外链补抓（POST /kana/vn，断点续跑）。
对 works.jsonl 全部 vndb 条目抓 id/title/alttitle/olang/titles/extlinks，
输出 data/raw/vndb_titles.jsonl（每行 {id, olang, titles, extlinks}）。
断点续跑 + 重试 3 次（退避 3/6/9s）+ 1s 限速。"""
import json, sys, time, urllib.request, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKS = ROOT / "data" / "corpus" / "works.jsonl"
OUT = ROOT / "data" / "raw" / "vndb_titles.jsonl"
API = "https://api.vndb.org/kana/vn"
FIELDS = "id, title, alttitle, olang, titles{lang, title, official, main}, extlinks{url, label, name}"
RESULTS = 100  # VNDB 单页上限；单请求过滤条件数上限实测 100 OK / 2440 拒

def post(payload, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(API, data=json.dumps(payload).encode(), method="POST",
                headers={"Content-Type": "application/json", "User-Agent": "yuri-corpus/0.1 (local research)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode(errors="replace")[:300]
            except Exception:
                pass
            last = RuntimeError(f"HTTP {e.code}: {body}")
            print(f"  请求失败({i+1}/{retries}): {last} -> {3*(i+1)}s 后重试", flush=True)
            time.sleep(3 * (i + 1))
        except Exception as e:
            last = e
            print(f"  请求失败({i+1}/{retries}): {e} -> {3*(i+1)}s 后重试", flush=True)
            time.sleep(3 * (i + 1))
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
        for ci, start in enumerate(range(0, len(pending), CHUNK), 1):
            chunk = pending[start:start + CHUNK]
            page = 1
            while True:
                d = post({"filters": ["or", *[["id", "=", i] for i in chunk]],
                          "fields": FIELDS, "sort": "id", "results": RESULTS, "page": page})
                for r in d.get("results") or []:
                    if r["id"] not in done:
                        w.write(json.dumps({"id": r["id"], "olang": r.get("olang"),
                                            "titles": r.get("titles") or [],
                                            "extlinks": r.get("extlinks") or []},
                                           ensure_ascii=False) + "\n")
                        done.add(r["id"])
                        fetched += 1
                print(f"chunk {ci}/{(len(pending)+CHUNK-1)//CHUNK} p{page}: +{len(d.get('results') or [])} (本轮 {fetched}, more={d.get('more')})", flush=True)
                if not d.get("more"):
                    break
                page += 1
                time.sleep(1.0)
            time.sleep(1.0)

    still_missing = [i for i in ids if i not in done]
    print(f"\n== 抓取统计 ==\n  目标 {total}  已抓 {total - len(still_missing)}  本轮新抓 {fetched}  缺失 {len(still_missing)}")
    if still_missing:
        print(f"  缺失 id（前 20）: {still_missing[:20]}\n  重跑本脚本可续抓。")
        sys.exit(2)
    print("DONE")

if __name__ == "__main__":
    main()
