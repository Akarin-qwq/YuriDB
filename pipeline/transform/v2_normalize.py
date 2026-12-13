#!/usr/bin/env python3
"""v2 Step3：normalize 清洗分级拆库（幂等，重建输出目录）。
输入 data/corpus/works.jsonl（v1，只读）+ 分级缓存（vndb_tags/anilist_tags/book_platform）。
输出 data/canonical/works.jsonl + data/by_source/*.jsonl + data/by_type/*.jsonl。
口径见 docs/SCHEMA_V2.md：
- media_type 6 值枚举（bangumi book 按 platform 细分；cngal→vn+region CN；archive_*→anime/other+format）
- region：cngal→CN；其余源 tags 含国产信号词（国产/中国/中国大陆/中国漫画）→CN（修复A）
- yuri_confidence 分源规则 + yuri_signal（VNDB 按 tag id：g97/g1986；AniList 按 Yuri rank 80/60）
- enrichments 命名空间迁移；VNDB BBCode 清洗；bangumi score==0→null；数字 role 1→主角 4→客串
- id 一律不变；每条记录带 media_type_v1 追溯字段"""
import json, re, pathlib, collections, shutil

ROOT = pathlib.Path(__file__).resolve().parents[2]
CORPUS = ROOT / "data" / "corpus" / "works.jsonl"
CANON = ROOT / "data" / "canonical" / "works.jsonl"
BY_SOURCE = ROOT / "data" / "by_source"
BY_TYPE = ROOT / "data" / "by_type"
PLATFORM = ROOT / "data" / "raw" / "bgm_archive" / "book_platform.json"
VNDB_TAGS = ROOT / "data" / "raw" / "vndb_tags.jsonl"
ANILIST_TAGS = ROOT / "data" / "raw" / "anilist_tags.jsonl"

ARCHIVE_MV = "archive_music_video"  # MV → other

# 修复A（2026-12-13）：国产作品 region 缺失补齐。
# 任何源的作品若 tags 含下列国产信号词之一 → region="CN"；cngal 原有全源→CN 规则保留在前，
# 本规则只补 region 为空的记录（含 115 条 bangumi 国产漫画/动画等，如 bangumi:139827）。
CN_TAG_SIGNALS = ("国产", "中国", "中国大陆", "中国漫画")

def clean_bbcode(s):
    """去 VNDB BBCode（[url=...]、[/xx]、末尾悬挂 [url=）。仅当真的变化才计清洗。"""
    if not s:
        return s, False
    out = re.sub(r"\[url=[^\]]*\]", "", s)
    out = re.sub(r"\[/\w+\]", "", out)
    out = re.sub(r"\s*\[url=$", "", out)  # 末尾悬挂未闭合兜底（如 v25872 截断）
    out = re.sub(r"[ \t]{2,}", " ", out).strip()
    return (out, True) if out != s else (s, False)

def bangumi_conf(w):
    v = w.get("yuri_tag_votes")
    v = v if isinstance(v, int) else 0
    conf = "high" if v >= 20 else ("medium" if v >= 5 else "low")
    return conf, {"yuri_tag_votes": v}

def vndb_conf(w, tagmap):
    sig = {}
    native = w["id"].split(":", 1)[1]
    for key, tid in (("g97", "g97"), ("g1986", "g1986")):
        t = tagmap.get(native, {}).get(tid)
        if t is not None:
            sig[key] = t
    conf = "high" if "g1986" in sig else ("medium" if "g97" in sig else "low")
    return conf, sig

def anilist_conf(w, rankmap):
    r = rankmap.get(w["id"].split(":", 1)[1])
    sig = {"yuri_tag_rank": r} if r is not None else {}
    conf = "high" if (r is not None and r >= 80) else ("medium" if (r is not None and r >= 60) else "low")
    return conf, sig

def archive_conf(w):
    chars = w.get("characters") or []
    sig = {"pairs_total": len(chars),
           "pairs_romantic": sum(1 for c in chars if c.get("explicitness") in ("明确交往", "明确欲望")),
           "pairs_mutual": sum(1 for c in chars if c.get("mutuality") == "双向"),
           "pairs_main": sum(1 for c in chars if c.get("position") == "主线")}
    conf = "high" if (sig["pairs_main"] and sig["pairs_romantic"] and sig["pairs_mutual"]) \
         else ("medium" if sig["pairs_romantic"] else "low")
    return conf, sig

def cngal_conf(w):
    return "high", {"basis": "GL_tag"}



def main():
    # 1) 分级数据源
    platform = json.load(open(PLATFORM, encoding="utf-8")) if PLATFORM.exists() else {}
    vtag = {}
    if VNDB_TAGS.exists():
        for line in open(VNDB_TAGS, encoding="utf-8"):
            r = json.loads(line)
            vtag[r["id"]] = {t["id"]: t.get("rating") for t in r.get("tags", [])
                             if t.get("id") in ("g97", "g1986")}
    arank = {}
    if ANILIST_TAGS.exists():
        for line in open(ANILIST_TAGS, encoding="utf-8"):
            r = json.loads(line)
            y = [t for t in r.get("tags", []) if t.get("name") == "Yuri"]
            arank[str(r["id"])] = y[0].get("rank") if y else None

    conf_fn = {"bangumi": bangumi_conf,
               "vndb": lambda x: vndb_conf(x, vtag),
               "anilist": lambda x: anilist_conf(x, arank),
               "yuri-archive": archive_conf, "cngal": cngal_conf}

    # 2) 逐条转换
    final, stats = [], collections.Counter()
    for line in open(CORPUS, encoding="utf-8"):
        w = json.loads(line)
        w["media_type_v1"] = w["media_type"]
        src, mt = w["source"], w["media_type"]

        # --- media_type 收敛 ---
        if src == "cngal":
            w["media_type"] = "vn"
            w["region"] = "CN"
        elif src == "bangumi" and mt == "book":
            p = platform.get(w["id"].split(":", 1)[1], 0)  # dump 缺失按 unknown(0)
            w["media_type"] = {1001: "manga", 1002: "light_novel", 1003: "other",
                               1006: "other", 4001: "game"}.get(p, "other")
            fmt = {1003: "artbook", 1006: "doujinshi"}.get(p)
            if fmt and not w.get("format"):
                w["format"] = fmt
            stats["book_" + ("unknown" if not p else str(p))] += 1
        elif mt.startswith("archive_"):
            if mt == ARCHIVE_MV:
                w["media_type"] = "other"
                w["format"] = "music_video"
            else:
                w["media_type"] = "anime"
                if not w.get("format"):
                    w["format"] = mt[len("archive_"):]
        # 其余（vn/anime/manga/light_novel/game）不变

        # --- region：国产信号词补齐（修复A；cngal 规则在前已置 CN，此处只补空）---
        if not w.get("region") and any(t in CN_TAG_SIGNALS for t in (w.get("tags") or [])):
            w["region"] = "CN"
            stats["region_cn_signal"] += 1

        # --- 清洗：BBCode / score==0 / 数字 role ---
        if src == "vndb":
            for k in ("description", "full_description"):
                if w.get(k):
                    nv, changed = clean_bbcode(w[k])
                    if changed:
                        w[k] = nv
                        stats["bbcode_" + k] += 1
        if src == "bangumi" and w.get("score") == 0:
            w["score"] = None
            stats["score0_null"] += 1
        for c in (w.get("characters") or []):
            r = c.get("role")
            if isinstance(r, int):
                c["role"] = {1: "主角", 4: "客串"}.get(r, "客串")
                stats["role_num"] += 1

        # --- enrichments 命名空间（决策C）---
        en = {}
        mc, mp, mu = w.pop("moegirl_chars", None), w.pop("moegirl_plot", None), w.pop("moegirl_url", None)
        if mc is not None or mp is not None or mu is not None:
            en["moegirl"] = {"chars": mc, "plot": mp, "url": mu}
            stats["enrich_moegirl"] += 1
        wt, wx, wu = w.pop("wiki_title", None), w.pop("wiki_extract", None), w.pop("wiki_url", None)
        if wt is not None or wx is not None or wu is not None:
            en["wikipedia"] = {"title": wt, "extract": wx, "url": wu}
            stats["enrich_wiki"] += 1
        if en:
            w["enrichments"] = en

        # --- yuri_confidence / yuri_signal（决策B）---
        conf, sig = conf_fn[src](w)
        w["yuri_confidence"], w["yuri_signal"] = conf, sig
        stats[f"conf_{src}_{conf}"] += 1
        final.append(w)

    # 3) 落盘：canonical + by_source + by_type
    CANON.parent.mkdir(parents=True, exist_ok=True)
    with open(CANON, "w", encoding="utf-8", newline="\n") as f:
        for w in final:
            f.write(json.dumps(w, ensure_ascii=False) + "\n")

    by_source, by_type = collections.defaultdict(list), collections.defaultdict(list)
    for w in final:
        by_source[w["source"]].append(w)
        by_type[w["media_type"]].append(w)
    for d in (BY_SOURCE, BY_TYPE):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    for src, rows in by_source.items():
        with open(BY_SOURCE / f"{src}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for w in rows:
                f.write(json.dumps(w, ensure_ascii=False) + "\n")
    for mt, rows in by_type.items():
        with open(BY_TYPE / f"{mt}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for w in rows:
                f.write(json.dumps(w, ensure_ascii=False) + "\n")

    # 4) 统计
    print(f"读入 v1 语料 {len(final)} 条，转换完成\n")
    print("== media_type 计数 ==")
    for k, v in sorted(collections.Counter(w["media_type"] for w in final).items()):
        print(f"  {k:12s} {v}")
    print("== source 计数 ==")
    for k, v in sorted(collections.Counter(w["source"] for w in final).items()):
        print(f"  {k:12s} {v}")
    print("== yuri_confidence 分源×档位 ==")
    for k, v in sorted(stats.items()):
        if k.startswith("conf_"):
            print(f"  {k[5:]:26s} {v}")
    print("== 清洗计数 ==")
    for k in ("bbcode_description", "bbcode_full_description", "score0_null", "role_num", "enrich_moegirl", "enrich_wiki", "region_cn_signal"):
        if stats.get(k):
            print(f"  {k:26s} {stats[k]}")
    print("== book platform 细分 ==")
    for k, v in sorted(stats.items()):
        if k.startswith("book_"):
            print(f"  {k[5:]:12s} {v}")
    print(f"\ncanonical 总数: {len(final)}  输出: {CANON}")

if __name__ == "__main__":
    main()
