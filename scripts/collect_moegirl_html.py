#!/usr/bin/env python3
"""萌百 HTML 路线采集 v3：api.php 匿名全禁、action=raw 403，普通页面 HTML 可抓（curl 子进程）。
实测：无速率封禁（2s 间隔 8 连发全 404）；403 = 按 URL 敏感词的 WAF 拦截（如「拷问」），
垃圾/占位 UA 也会全 403。因此 403 → 记 waf403 标记文件直接跳过，不做任何冷却。
断点续跑：命中/miss/waf403 都落盘 data/raw/enrich_moegirl_html/<workid>.json。"""
import json, re, subprocess, time, sys, pathlib, urllib.parse, html

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "enrich_moegirl_html"
OUT.mkdir(parents=True, exist_ok=True)
HOST = "https://zh.moegirl.org.cn"
UA = open(pathlib.Path(__file__).parent / 'ua.txt', encoding='utf-8').read().strip()  # 实测可过 WAF 的 UA（bash 实测写入）

HEAD_RE = re.compile(r'<div class="mw-heading mw-heading2"><h2 id="([^"]*)"', re.S)
CHAR_H = ("登场人物", "主要角色", "角色介绍", "人物介绍", "登场角色", "角色简介")
PLOT_H = ("故事简介", "剧情简介", "剧情介绍")
INTERVAL = 3


def curl_once(url):
    p = subprocess.run(
        ["curl", "-4", "-s", "-m", "25", "-H", "User-Agent: " + UA, "-w", "\n%{http_code}", url],
        capture_output=True, encoding="utf-8", errors="ignore")
    body, _, code = p.stdout.rpartition("\n")
    code = code.strip()
    return body, int(code) if code.isdigit() else 0


def fetch_url(url):
    body, code = curl_once(url)
    if code == 0:  # 网络抖动重试一次
        time.sleep(5)
        body, code = curl_once(url)
    return body, code


def strip_tags(s):
    s = re.sub(r"<script.*?</script>|<style.*?</style>", "", s, flags=re.S)
    s = re.sub(r"<ruby>.*?</ruby>", "", s, flags=re.S)  # 注音假名去掉
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"&nbsp;?", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def clean_desc(s):
    s = strip_tags(s)
    s = re.sub(r"（CV[^）]*）|\(CV[^)]*\)", "", s)
    s = re.sub(r"CV[：:].*$", "", s)
    return s[:400]


def pick_cv(text):
    m = re.search(r"CV[：:]\s*([^\s（）()<>]{1,40})", text)
    return m.group(1).strip("，,、") if m else ""


def good_name(n):
    if not n or len(n) < 2 or len(n) > 25:
        return False
    if n.endswith(("家", "会", "社", "组", "居民", "相关", "登场人物", "其他人物")) and len(n) <= 5:
        return False
    if n.endswith(("：", ":", "）", ")")):
        return False
    return True


def parse_chars_section(seg):
    seg = re.sub(r"<script.*?</script>|<style.*?</style>", "", seg, flags=re.S)
    out, seen = [], set()
    for m in re.finditer(r"<b>(.*?)</b>(.*?)(?=<b>|</tr>|\Z)", seg, re.S):
        bm = m.group(1)
        nm = re.search(r'title="([^"]+)"', bm)
        name = (nm.group(1) if nm else strip_tags(bm)).split("(")[0].split("（")[0].strip()
        body = clean_desc(m.group(2))
        cv = pick_cv(strip_tags(m.group(1)) + " " + body[:120])
        if good_name(name) and name not in seen:
            seen.add(name)
            out.append({"name": name, "cv": cv[:60], "description": body})
    for m in re.finditer(r"<dt>(.*?)</dt>\s*(?:<dd>(.*?)</dd>)?", seg, re.S):
        dt_html = m.group(1)
        nm = re.search(r'title="([^"]+)"', dt_html)
        name = (nm.group(1) if nm else strip_tags(dt_html)).split("(")[0].split("（")[0].strip()
        desc = clean_desc(m.group(2) or "")
        cv = pick_cv(strip_tags(dt_html) + " " + desc[:120])
        if good_name(name) and name not in seen:
            seen.add(name)
            out.append({"name": name, "cv": cv[:60], "description": desc})
    return out or None


def parse_page(html):
    parts = HEAD_RE.split(html)
    chars, plot = None, None
    for k in range(1, len(parts) - 1, 2):
        seg = parts[k + 1]
        hm = re.search(r">([^<>]{1,20})</h2>", seg[:300])
        title = hm.group(1).strip() if hm else ""
        if any(t in title for t in CHAR_H) and chars is None:
            chars = parse_chars_section(seg)
        elif any(t in title for t in PLOT_H) and plot is None:
            plot = strip_tags(seg)[:3000]
    return chars, plot


def fetch_work(title):
    """返回 (chars, plot, used) / None（真miss）/ 'waf403'（敏感词拦截）。"""
    url = HOST + "/" + urllib.parse.quote(title, safe="")
    body, code = fetch_url(url)
    if code == 403:
        return "waf403"
    if code == 404 or "wgCurRevisionId" not in body or "没有本页面" in body:
        return None
    chars, plot = parse_page(body)
    if chars or plot:
        return chars, plot, title
    return None


def work_ids():
    works = [json.loads(l) for l in open(ROOT / "data" / "corpus" / "works.jsonl", encoding="utf-8")]
    done = {f.stem for f in OUT.glob("*.json")}
    prio = {"bangumi": 0, "vndb": 1, "anilist": 2}
    queue = []
    for w in works:
        key = w["id"].replace(":", "_")
        if key in done:
            continue
        if w.get("characters") or w.get("moegirl_chars"):
            continue
        t = w.get("title") or w.get("title_original")
        if not t:
            continue
        queue.append((prio.get(w["source"], 9), w))
    queue.sort(key=lambda x: x[0])
    return queue


def main(limit=None):
    queue = work_ids()
    if limit:
        queue = queue[:limit]
    print(f"queue: {len(queue)}", flush=True)
    hit = miss = waf = 0
    for _, w in queue:
        f = OUT / f"{w['id'].replace(':', '_')}.json"
        title = w.get("title") or w.get("title_original")
        try:
            r = fetch_work(title)
        except Exception as ex:
            print(f"ERR {w['id']}: {ex}", flush=True)
            time.sleep(30)
            continue
        if r == "waf403":
            f.write_text(json.dumps({"work_id": w["id"], "waf403": True}, ensure_ascii=False),
                         encoding="utf-8")
            waf += 1
        elif r:
            chars, plot, used = r
            f.write_text(json.dumps({"work_id": w["id"], "moegirl_title": used,
                                     "moegirl_chars": chars or [], "moegirl_plot": plot or ""},
                                    ensure_ascii=False), encoding="utf-8")
            hit += 1
            if hit % 20 == 0:
                print(f"hit {hit} miss {miss} waf {waf} (last {title[:20]})", flush=True)
        else:
            f.write_text(json.dumps({"work_id": w["id"], "miss": True}, ensure_ascii=False), encoding="utf-8")
            miss += 1
        time.sleep(INTERVAL)
    print(f"DONE hit={hit} miss={miss} waf={waf}", flush=True)


if __name__ == "__main__":
    main(limit=int(sys.argv[1]) if len(sys.argv) > 1 else None)
