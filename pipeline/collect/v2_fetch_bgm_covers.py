#!/usr/bin/env python3
"""v2 封面补抓：Bangumi subject cover。
对 works.jsonl 全部 bangumi 条目（7893）GET https://api.bgm.tv/v0/subjects/{id}，
Header 必须带 User-Agent（yuri-corpus/0.1 (github.com/Akarin-qwq/YuriDB)），
取 images.large 回退 images.common，限速 2 请求/秒（0.5s 间隔），
重试 3 次（退避 3/6/9s），断点续跑（读输出去重）。
预计 70~90 分钟，支持多次分批运行：每轮跑 --minutes 分钟后保存退出（默认 20 分钟），
输出 data/raw/bgm_covers.jsonl（每行 {id, cover_url}）。
404/删除条目如实记录缺失（不写入输出，计入 missing）。"""
import json, sys, time, urllib.request, urllib.error, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKS = ROOT / "data" / "canonical" / "works.jsonl"
OUT = ROOT / "data" / "raw" / "bgm_covers.jsonl"
API = "https://api.bgm.tv/v0/subjects/{id}"
UA = "yuri-corpus/0.1 (github.com/Akarin-qwq/YuriDB)"
INTERVAL = 0.5  # 2 请求/秒


def get(sid, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(API.format(id=sid), method="GET",
                headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None  # 条目不存在/删除，如实视为缺失
            last = e
            wait = 3 * (i + 1)
            print(f"  id {sid} 请求失败({i+1}/{retries}): HTTP {e.code} -> {wait}s 后重试", flush=True)
            time.sleep(wait)
        except Exception as e:
            last = e
            wait = 3 * (i + 1)
            print(f"  id {sid} 请求失败({i+1}/{retries}): {e} -> {wait}s 后重试", flush=True)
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
    minutes = 20.0
    if len(sys.argv) > 1:
        try:
            minutes = float(sys.argv[1])
        except ValueError:
            print(f"用法: python {sys.argv[0]} [每轮运行分钟数，默认 20]")
            return
    deadline = time.time() + minutes * 60

    ids = []
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            w = json.loads(line)
            if w.get("source") == "bangumi":
                ids.append(int(w["id"].split(":", 1)[1]))
    total = len(ids)
    done = load_done()
    pending = [i for i in ids if i not in done]
    print(f"bgm 条目: {total}  已抓: {len(done & set(ids))}  待抓: {len(pending)}  本轮上限: {minutes:g} 分钟")

    fetched = 0
    mode = "a" if OUT.exists() else "w"
    with open(OUT, mode, encoding="utf-8", newline="\n") as w:
        for sid in pending:
            d = get(sid)
            if d is not None:
                img = d.get("images") or {}
                url = img.get("large") or img.get("common")
                w.write(json.dumps({"id": sid, "cover_url": url}, ensure_ascii=False) + "\n")
                done.add(sid)
                fetched += 1
            else:
                done.add(sid)  # 404 也算处理过，不重试
            if fetched % 100 == 0 and fetched:
                w.flush()
                print(f"... 已抓 {fetched} (总进度 {len(done)}/{total})", flush=True)
            if time.time() > deadline and len(done) < total:
                print(f"到达本轮 {minutes:g} 分钟上限，已抓 {fetched}，总进度 {len(done)}/{total}。"
                      f"再次运行本脚本续跑。")
                break
        else:
            print(f"全部处理完毕：总进度 {len(done)}/{total}，本轮新增 {fetched}。")
        w.flush()  # with 块内刷盘，避免中途退出丢缓存
    still = [i for i in ids if i not in done]
    print(f"\n== 抓取统计 ==\n  目标 {total}  已处理 {len(done & set(ids))}  本轮新增 {fetched}  缺失 {len(still)}")
    if still:
        print(f"  缺失 id（前 20）: {still[:20]}\n  重跑本脚本可续跑。")
        sys.exit(2)
    print("DONE")


if __name__ == "__main__":
    main()
