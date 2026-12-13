#!/usr/bin/env python3
"""v2 Step5：跨源实体对齐（链接式融合）。

╔══════════════════════════════════════════════════════════════════════╗
║ ⚠⚠⚠ 本脚本输出为自动融合基线，必须紧跟运行 v2_apply_verdicts.py         ║
║ ⚠⚠⚠ 落地人工判定（entities_verdicts.jsonl 612 组），否则 entities/     ║
║ ⚠⚠⚠ review/split 三文件会被回退为自动版，人工复核结果丢失！           ║
╚══════════════════════════════════════════════════════════════════════╝


架构决策（已定）：canonical/works.jsonl 保持每源每作品一条不变（14270 条），
实体对齐结果写入独立实体表，下游按 source_ids join。误合并可逆、信息零丢失。

输入（只读）：
  data/canonical/works.jsonl        每源每作品一条
  data/raw/vndb_titles.jsonl        VNDB 多语言标题（取 lang=ja & official=true 的日文原名）
输出（新建，不覆盖任何现有文件）：
  data/canonical/entities.jsonl         高置信融合实体表
  data/canonical/entities_review.jsonl  低置信复核队列（+review_reason，不参与自动合并）

规则（严格按 Step5 规格）：
- 标题归一化：NFKC → 去全部空白 → lowercase → 剥尾部装饰符（!！?？~〜～·・、。,.。:：;；及引号全集）；键长 ≥2。
- 候选键：title_original / title / title_en（vndb 另加日文 official 原名），任一命中即入组（传递闭包，并查集）。
- 媒介约束：同 media_type 才成组；等价组 {vn, game} 仅限 vndb:vn ↔ bangumi:game 互匹，代表 media_type 记 "vn"。
- 年份规则：组内两两可比（双非空）year 差值 >1 → 整组降级 review（reason: year_conflict）。
- 同源多条规则：一个键在同源内命中 ≥2 条记录 → 该键整体作废，涉及记录全部进 review
  （reason: same_source_multi），不参与自动合并（保证 entities/review 成员 id 互不重叠）。
- 主源优先级：anilist > bangumi > vndb > yuri-archive > cngal（取组内实际存在的源）。
- 确定性：全部迭代显式排序，同一输入重跑输出逐字节一致。

口径说明：装饰符集合按规格所列 + 引号全集；'-'/括号不属于装饰符，不剥
（'FLOWERS -Le volume sur printemps-' 类标题靠「去全部空白」后逐字一致匹配）。
"""
import json
import pathlib
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from itertools import combinations

ROOT = pathlib.Path(__file__).resolve().parents[2]
CANON = ROOT / "data" / "canonical" / "works.jsonl"
VNDB_TITLES = ROOT / "data" / "raw" / "vndb_titles.jsonl"
OUT_ENT = ROOT / "data" / "canonical" / "entities.jsonl"
OUT_REV = ROOT / "data" / "canonical" / "entities_review.jsonl"

PRIO = ["anilist", "bangumi", "vndb", "yuri-archive", "cngal"]
PRIO_IDX = {s: i for i, s in enumerate(PRIO)}

# 尾部装饰符（NFKC+lower 之后剥离；含规格所列字符与引号全集）
TRIM = ("!！?？~〜～·・、。，．:：;；,."
        "'‘’‚‛\"“”„‟«»‹›｢｣〝〞〟…‥＇＂`´")

REVIEW_SAME_SOURCE = "same_source_multi"
REVIEW_YEAR = "year_conflict"


def norm(s):
    """标题归一化：NFKC → 去全部空白 → lowercase → 剥尾部装饰符；键长 ≥2 才有效。"""
    if not s or not isinstance(s, str):
        return None
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"\s+", "", s)
    s = s.lower()
    s = s.rstrip(TRIM)
    return s if len(s) >= 2 else None


def cand_keys(w, vndb_ja):
    """一条记录的全部候选归一化键（去重保序）。"""
    cands = [w.get("title_original"), w.get("title"), w.get("title_en")]
    if w["source"] == "vndb":
        cands.extend(vndb_ja.get(w["id"].split(":", 1)[1], []))
    out, seen = [], set()
    for c in cands:
        k = norm(c)
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out


def compatible(a, b):
    """媒介约束：同 media_type；或等价组 {vn, game} 限 vndb↔bangumi。"""
    ma, mb = a["media_type"], b["media_type"]
    if ma == mb:
        return True
    return {a["source"], b["source"]} == {"vndb", "bangumi"} and {ma, mb} == {"vn", "game"}


def rep_media(types):
    """组内 media_type 代表值：等价组 {vn, game} 取 'vn'。"""
    if types == {"vn", "game"}:
        return "vn"
    assert len(types) == 1, f"unexpected media_type mix: {types}"
    return next(iter(types))


def year_conflict(years):
    """组内两两可比（双非空）year 差值 >1。"""
    ys = sorted(y for y in years if isinstance(y, int) and y > 0)
    return any(b - a > 1 for a, b in combinations(ys, 2))


def make_row(rows, members):
    """组 → 输出行骨架（成员 id 列表按源优先级+原生 id 排序，主源取字段）。"""
    members = sorted(members, key=lambda i: (PRIO_IDX[rows[i]["source"]], rows[i]["id"]))
    main = rows[members[0]]
    ids = [rows[i]["id"] for i in members]
    srcs = list(dict.fromkeys(rows[i]["source"] for i in members))  # 已按优先级序
    return {
        "canonical_id": main["id"],
        "media_type": rep_media({rows[i]["media_type"] for i in members}),
        "title": main.get("title"),
        "title_original": main.get("title_original"),
        "year": main.get("year"),
        "source_ids": ids,
        "sources": srcs,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # 1) 读入
    rows = [json.loads(l) for l in open(CANON, encoding="utf-8")]
    vndb_ja = defaultdict(list)
    for l in open(VNDB_TITLES, encoding="utf-8"):
        r = json.loads(l)
        for t in r.get("titles", []):
            if t.get("lang") == "ja" and t.get("official") and t.get("title"):
                vndb_ja[r["id"]].append(t["title"])
    src_cnt = Counter(w["source"] for w in rows)

    # 2) 建键索引：key -> 命中记录下标集合
    keymap = defaultdict(set)
    rec_keys = defaultdict(set)
    for i, w in enumerate(rows):
        for k in cand_keys(w, vndb_ja):
            keymap[k].add(i)
            rec_keys[i].add(k)

    # 3) 坏键识别（同源 ≥2 条）→ 涉及记录整体进 review 池
    bad_keys = set()
    for k in sorted(keymap):
        c = Counter(rows[i]["source"] for i in keymap[k])
        if any(v >= 2 for v in c.values()):
            bad_keys.add(k)
    pool = set()
    for k in bad_keys:
        pool |= keymap[k]
    pool_keys = set().union(*(rec_keys[i] for i in pool)) if pool else set()

    # 4) 并查集
    parent = list(range(len(rows)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    def union_key_group(idxs):
        """同键命中记录两两尝试 union（锚点法会漏 vn↔game 交叉对，故全对尝试）。"""
        for a, b in combinations(idxs, 2):
            if find(a) != find(b) and compatible(rows[a], rows[b]):
                union(a, b)

    # 4a) 高置信通道：好键，且跳过池内记录
    good_keys = [k for k in sorted(keymap) if k not in bad_keys]
    for k in good_keys:
        idxs = sorted(i for i in keymap[k] if i not in pool)
        if len(idxs) >= 2:
            union_key_group(idxs)
    # 4b) review 通道：池内记录用其全部键在池内闭包（坏键 + 好键），同样受媒介约束
    for k in sorted(pool_keys):
        idxs = sorted(i for i in keymap[k] if i in pool)
        if len(idxs) >= 2:
            union_key_group(idxs)

    # 5) 分组 → 分流
    groups = defaultdict(list)
    for i in range(len(rows)):
        groups[find(i)].append(i)

    ent_rows, rev_rows = [], []
    n_single = 0
    rev_reason_cnt, rev_member_cnt = Counter(), 0
    ent_member_cnt = 0
    combo_cnt = Counter()
    ent_media_cnt = Counter()

    for root in sorted(groups):
        mem = groups[root]
        if len(mem) < 2:
            n_single += 1
            continue
        in_pool = mem[0] in pool  # 组内成员池属性一致（池内记录从不与池外 union）
        row = make_row(rows, mem)
        if in_pool:
            row["confidence"] = "review"
            row["review_reason"] = REVIEW_SAME_SOURCE
            rev_rows.append(row)
            rev_reason_cnt[REVIEW_SAME_SOURCE] += 1
            rev_member_cnt += len(mem)
        elif year_conflict(rows[i]["year"] for i in mem):
            row["confidence"] = "review"
            row["review_reason"] = REVIEW_YEAR
            rev_rows.append(row)
            rev_reason_cnt[REVIEW_YEAR] += 1
            rev_member_cnt += len(mem)
        else:
            row["confidence"] = "high"
            ent_rows.append(row)
            ent_member_cnt += len(mem)
            combo_cnt["+".join(sorted(row["sources"], key=PRIO_IDX.get))] += 1
            ent_media_cnt[row["media_type"]] += 1

    # 6) 落盘（确定性：按 canonical_id 排序）
    for path, data in ((OUT_ENT, ent_rows), (OUT_REV, rev_rows)):
        data.sort(key=lambda r: r["canonical_id"])
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            for r in data:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 7) 统计
    total_groups = len(ent_rows) + len(rev_rows)
    print("=" * 62)
    print("v2 Step5 跨源实体对齐（链接式融合）统计")
    print("=" * 62)
    print(f"读入记录: {len(rows)}  " + "  ".join(f"{s} {src_cnt[s]}" for s in PRIO))
    print(f"候选键: {len(keymap)}  （其中同源撞车坏键 {len(bad_keys)} 个作废）")
    print("-" * 62)
    print(f"总组数（≥2 成员）: {total_groups}")
    print(f"  自动合并（entities.jsonl）: {len(ent_rows)} 组，覆盖 {ent_member_cnt} 条记录")
    print(f"  复核（entities_review.jsonl）: {len(rev_rows)} 组，覆盖 {rev_member_cnt} 条记录")
    print(f"  未成组单条记录（不产出任何行）: {n_single}")
    print(f"总覆盖记录数: {ent_member_cnt + rev_member_cnt} / {len(rows)}")
    print("-" * 62)
    print("各源组合分布（entities）:")
    for combo, n in sorted(combo_cnt.items(), key=lambda x: (-x[1], x[0])):
        print(f"  {combo:32s} {n} 组")
    print("entities media_type 代表值分布:")
    for mt, n in sorted(ent_media_cnt.items(), key=lambda x: (-x[1], x[0])):
        print(f"  {mt:12s} {n} 组")
    print("-" * 62)
    print("复核原因分布（review 组数 / 涉及记录数）:")
    for reason, n in rev_reason_cnt.most_common():
        members = sum(len(r["source_ids"]) for r in rev_rows if r["review_reason"] == reason)
        print(f"  {reason:20s} {n} 组 / {members} 条")
    print("-" * 62)
    print(f"输出: {OUT_ENT}")
    print(f"      {OUT_REV}")
    print("=" * 62)
    print("⚠⚠⚠ 本脚本输出为自动融合基线，必须紧跟运行:")
    print("⚠⚠⚠   python pipeline/transform/v2_apply_verdicts.py   （落地人工判定 612 组）")
    print("⚠⚠⚠ 否则 entities/review/split 三文件被回退为自动版，人工复核丢失！")
    print("=" * 62)


if __name__ == "__main__":
    main()
