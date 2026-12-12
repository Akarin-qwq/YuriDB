# -*- coding: utf-8 -*-
"""
v3 内容级纯百合过滤（板卡 c_7g807b）
- 排除主角非 GL、TS 百合（性转/伪娘/跨男）、扶她、男男线、NTR、异性恋主线等百合破坏内容
- 不改动 canonical；产出 data/purity/{keep,excluded,suspect}.jsonl 归档待二次核查
- 每条被清出记录带 _purity_reasons / _purity_hits 证据字段
"""
import json, re, sys, os
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # pipeline/transform/ -> 仓库根
SRC = os.path.join(ROOT, "data", "canonical", "works.jsonl")
OUT = os.path.join(ROOT, "data", "purity")
os.makedirs(OUT, exist_ok=True)

# ---------- R1 硬排除 tag（精确匹配，大小写不敏感） ----------
EXCLUDE_TAGS = {
    # 男主主角 → 主角非 GL
    "male protagonist",
    # 主角可攻略男性 / 恋爱对象性别可选 → 非纯 GL
    "both male and female love interests",
    "love interest's gender choice",
    "mixed gender harem",
    # TS / 性转 / 伪娘 —— TS 百合不算百合
    "gender bending", "ts", "tsf", "性转", "性転換", "性转换", "性转题材",
    "伪娘", "偽娘", "女装", "女装少年", "女装主人公", "伪郎系", "伪娘漫", "伪娘题材", "变身男主",
    "transgender protagonist", "transgender heroine", "transgender",
    "transgender support character", "trans woman on trans woman", "trans woman on female",
    "trans man", "trans man on female",
    # 扶她
    "futanari", "futanari on female", "futanari protagonist", "futanari heroine",
    "futanari protagonist's harem", "futa", "扶她", "扶他", "扶他?", "扶她×女性",
    "dickgirl on female", "dickgirl on dickgirl",
    "sex between a female and a gender non-conforming individual",
    # 男男线 / BL
    "boy x boy romance", "boys' love", "bl", "耽美", "男同", "male homosexual ntr",
    # 百合破坏：NTR
    "netorare", "ntr",
    # 异性恋（AniList 内容标记）
    "heterosexual",
    # 伪百合（官方打脸）
    "伪百合", "偽百合",
    # 群 P 中有男性介入
    "group sex of one female and several males",
    "consensual group sex of one female and several males",
    "group sex of one male and several females",
    "group sex of multiple females and males",
    "clothed male naked female",
}

# 模糊正则兜底（tag 层面）
EXCLUDE_PAT = re.compile(r"futa|扶[她他]|gender[ -]?bend|性転|性转|伪娘|偽娘|女装|男娘|dickgirl|netorare|\bntr\b", re.I)

# 中文吐槽类 / 模糊信号 → 只归 suspect，不硬排除
SUSPECT_TAG_PAT = re.compile(r"男主|男の娘|伪|偽", re.I)
SUSPECT_TAGS = {"agender protagonist", "agender", "male friend"}

# 强纯百合信号：可豁免部分灰色判断
PURE_TAGS = {
    "girl x girl romance only", "gxg only", "纯百合(gxg only)", "纯百合",
    "lesbian sex only", "girl x girl romance", "百合", "yuri", "百合同人",
}

# Bangumi/简介中文关键词（仅 suspect，不硬排除——简介提及可能是吐槽/配角）
DESC_SUSPECT_PAT = re.compile(r"扶她|扶他|伪娘|偽娘|性转|性転換|男の娘|男主|男主角")

def norm_tags(w):
    return [(t, t.strip().lower()) for t in (w.get("tags") or [])]

def match_excludes(w):
    hits = []
    tagset = {lt for _, lt in norm_tags(w)}
    for t, lt in norm_tags(w):
        if lt in EXCLUDE_TAGS:
            hits.append(("tag", t))
    # 正则兜底（排除已精确命中的重复）
    seen = {h[1] for h in hits}
    for t, _ in norm_tags(w):
        if t not in seen and EXCLUDE_PAT.search(t):
            hits.append(("tag~", t))
            seen.add(t)
    return hits

def match_suspects(w):
    hits = []
    tagset = {lt for _, lt in norm_tags(w)}
    pure = bool(tagset & PURE_TAGS)
    # 1) 双性恋主角且无强纯百合信号
    bi = tagset & {"bisexual protagonist", "bisexual heroine", "bisexual"}
    if bi and not (tagset & {"girl x girl romance only", "纯百合(gxg only)", "lesbian sex only", "纯百合"}):
        hits.append(("bi-no-pure", sorted(bi)[0]))
    # 2) 中文吐槽/模糊 tag
    for t, _ in norm_tags(w):
        if t.lower() in SUSPECT_TAGS:
            hits.append(("tag", t))
        elif t.lower() not in EXCLUDE_TAGS and SUSPECT_TAG_PAT.search(t) and t.lower() not in tagset:
            hits.append(("tag?", t))
    # 3) 无性别主角等灰色
    # 4) 简介/描述里的中文可疑词（仅 bangumi/cngal 中文源 + 有 description 的）
    desc = " ".join(filter(None, [w.get("description"), w.get("summary"), w.get("full_description")]))[:4000]
    if desc:
        m = DESC_SUSPECT_PAT.findall(desc)
        if m:
            hits.append(("desc", "x".join(sorted(set(m))[:4])))
    # 5) yuri_confidence=low 且百合票数低 → 社区标注太弱
    #    不适用于 yuri-archive（该源无票数字段，本身即人工分类档案）
    if w.get("yuri_confidence") == "low" and w["source"] != "yuri-archive":
        votes = w.get("yuri_tag_votes") or 0
        if votes < 5 and not pure:
            hits.append(("low-signal", f"votes={votes}"))
    return hits

def main():
    stats = Counter()
    reasons = Counter()
    fk = open(os.path.join(OUT, "keep.jsonl"), "w", encoding="utf-8")
    fe = open(os.path.join(OUT, "excluded.jsonl"), "w", encoding="utf-8")
    fs = open(os.path.join(OUT, "suspect.jsonl"), "w", encoding="utf-8")
    with open(SRC, encoding="utf-8") as f:
        for line in f:
            w = json.loads(line)
            stats["total"] += 1
            ex = match_excludes(w)
            if ex:
                stats["excluded"] += 1
                for kind, h in ex:
                    reasons[f"EXCLUDE {kind}: {h}"] += 1
                w["_purity"] = "excluded"
                w["_purity_reasons"] = [f"{k}:{h}" for k, h in ex]
                fe.write(json.dumps(w, ensure_ascii=False) + "\n")
                continue
            su = match_suspects(w)
            if su:
                stats["suspect"] += 1
                for kind, h in su:
                    reasons[f"SUSPECT {kind}: {h}"] += 1
                w["_purity"] = "suspect"
                w["_purity_reasons"] = [f"{k}:{h}" for k, h in su]
                fs.write(json.dumps(w, ensure_ascii=False) + "\n")
                continue
            stats["keep"] += 1
            fk.write(json.dumps(w, ensure_ascii=False) + "\n")
    fk.close(); fe.close(); fs.close()

    print("== 结果 ==")
    for k in ("total", "keep", "excluded", "suspect"):
        print(f"{k}: {stats[k]}")
    print("\n== 按原因（top 40）==")
    for r, c in reasons.most_common(40):
        print(f"{c:6d}  {r}")

if __name__ == "__main__":
    main()
