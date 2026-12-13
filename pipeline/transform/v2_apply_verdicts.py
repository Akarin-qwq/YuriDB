#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修复B（流程根缺陷）：把人工判定（entities_verdicts.jsonl）重放到实体产物上。

背景：v2_entity_resolve.py 每次重跑都输出「自动融合基线」（entities 1970 组 +
review 612 组），会把人工复核升级的结果整体冲掉。本脚本紧跟其后运行，把判定重放：
  - merge  组升级 → entities.jsonl（confidence=high + note="human_reviewed_merge (reason: …)"）
  - unsure 组留守 → entities_review.jsonl（members 快照 + human_verdict 字段）
  - split  组销案 → entities_split.jsonl（members + reason + verdict，不聚合）

匹配机制（确定性保证）：
  - 自动基线的 review 行（612 组）与 verdicts 的 612 组按 source_ids **集合**（frozenset）一一对应；
    verdicts 的 source_ids 是权威。集合匹配不上 → 如实报错 exit 1，绝不静默跳过。
  - 匹配成功后还校验 source_ids **顺序**一致（两边都按主源优先级排序），
    顺序不一致同样报错（防止 canonical_id / 字段口径漂移）。

成员快照口径（与人工复核时代的 review_view 同构，逐字节可复现）：
  members 行 = {id, t, o, en, y, mt, tags}，取自 works：
    t = title[:60]   o = title_original 原样   en = (title_en or "")[:40]
    y = year         mt = media_type           tags = (tags or [])[:4]
  （t/en 截断、tags 截断均实测对齐人工复核版产物，1435/1435 全命中。）

产物：
  data/canonical/entities.jsonl        2426 组（1970 自动 + 456 升级）
  data/canonical/entities_review.jsonl 131 组（unsure 留守，行含 members 数组）
  data/canonical/entities_split.jsonl  25 组（split_confirmed）
验收：与人工复核后的当前版本逐字节一致（md5）。
"""
import hashlib
import json
import os
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # pipeline/transform/ -> 仓库根
WORKS = os.path.join(ROOT, "data", "canonical", "works.jsonl")
AUTO_ENT = os.path.join(ROOT, "data", "canonical", "entities.jsonl")          # v2_entity_resolve 输出（自动基线）
AUTO_REV = os.path.join(ROOT, "data", "canonical", "entities_review.jsonl")   # v2_entity_resolve 输出（自动基线）
VERDICTS = os.path.join(ROOT, "data", "canonical", "entities_verdicts.jsonl") # 人工判定（只读）
OUT_ENT = AUTO_ENT
OUT_REV = AUTO_REV
OUT_SPLIT = os.path.join(ROOT, "data", "canonical", "entities_split.jsonl")

EXPECT = {"merge": 456, "unsure": 131, "split": 25}
EXPECT_ENT = 2426
EXPECT_REV = 131
EXPECT_SPLIT = 25


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def view_row(grp, reason, ids, wmap):
    """verdicts 组 → review 行（members 快照 + human_verdict 留待填充）。"""
    members = []
    for wid in ids:
        w = wmap[wid]
        members.append({
            "id": wid,
            "t": (w.get("title") or "")[:60],
            "o": w.get("title_original"),
            "en": (w.get("title_en") or "")[:40],
            "y": w.get("year"),
            "mt": w.get("media_type"),
            "tags": (w.get("tags") or [])[:4],
        })
    return {"grp": grp, "reason": reason, "members": members}


def main():
    # ---- 1) 读入 ----
    works = {}
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                w = json.loads(line)
                works[w["id"]] = w
    auto_ent = [json.loads(l) for l in open(AUTO_ENT, encoding="utf-8")]
    auto_rev = [json.loads(l) for l in open(AUTO_REV, encoding="utf-8")]
    verdicts = [json.loads(l) for l in open(VERDICTS, encoding="utf-8")]
    print(f"works: {len(works)}  auto_entities: {len(auto_ent)}  auto_review: {len(auto_rev)}  verdicts: {len(verdicts)}")

    # ---- 2) verdicts 合法性 ----
    grps = [v["grp"] for v in verdicts]
    if grps != sorted(grps) or len(set(grps)) != len(grps):
        print("[FAIL] verdicts grp 非严格升序，判定文件被污染，拒绝重放。")
        sys.exit(1)
    bad_v = [v["grp"] for v in verdicts if v["verdict"] not in EXPECT or not v.get("source_ids")]
    if bad_v:
        print(f"[FAIL] verdicts 含非法行（verdict 或 source_ids 缺失）: grp {bad_v[:10]}")
        sys.exit(1)
    vc = Counter(v["verdict"] for v in verdicts)
    print(f"verdicts 分布: {dict(vc)}")

    # ---- 3) 自动基线 review 行按 frozenset(source_ids) 建索引，verdicts 全量集合匹配 ----
    rev_by_key = {}
    dup = []
    for r in auto_rev:
        k = frozenset(r["source_ids"])
        if k in rev_by_key:
            dup.append(k)
        rev_by_key[k] = r
    if dup:
        print(f"[FAIL] 自动基线 review 行 source_ids 集合重复 {len(dup)} 组，无法确定性匹配。")
        sys.exit(1)
    matched = {}   # grp -> (verdict, auto_review_row)
    unmatched = []
    order_mismatch = []
    for v in verdicts:
        k = frozenset(v["source_ids"])
        r = rev_by_key.get(k)
        if r is None:
            unmatched.append(v["grp"])
            continue
        if r["source_ids"] != v["source_ids"]:  # 顺序校验（verdicts 为权威）
            order_mismatch.append((v["grp"], v["source_ids"], r["source_ids"]))
            continue
        matched[v["grp"]] = (v, r)
    if unmatched:
        print(f"[FAIL] {len(unmatched)} 组 verdicts 在自动基线 review 中匹配不上（source_ids 集合不一致），"
              f"如实报错退出: grp {sorted(unmatched)[:10]}")
        sys.exit(1)
    if order_mismatch:
        for grp, vseq, rseq in order_mismatch[:3]:
            print(f"  grp {grp}: verdicts={vseq}  auto={rseq}")
        print(f"[FAIL] {len(order_mismatch)} 组 source_ids 顺序不一致（verdicts 为权威），拒绝重放。")
        sys.exit(1)
    print(f"verdicts ↔ 自动基线 review 匹配: {len(matched)}/{len(verdicts)}（集合+顺序全对齐）")

    # 自动基线 entities 中不允许混入 verdict 组（防止上游口径漂移）
    ent_keys = {frozenset(e["source_ids"]) for e in auto_ent}
    leaked = sorted({v["grp"] for v in verdicts if frozenset(v["source_ids"]) in ent_keys})
    if leaked:
        print(f"[FAIL] verdicts 组意外出现在自动基线 entities 中（上游口径漂移）: grp {leaked[:10]}")
        sys.exit(1)

    # ---- 4) 重放 ----
    # 4a) 自动基线 entities 的 1970 组原样直通（未经人工复核，保持自动合并结果）
    #     + merge 升级 456 组（基于自动 review 行骨架，剥 review 字段，加 note）
    ent_rows = [dict(r) for r in auto_ent]
    rev_rows, split_rows = [], []
    n_merge = n_unsure = n_split = 0
    covered = set()
    for grp in sorted(matched):
        v, r = matched[grp]
        ids = v["source_ids"]  # 权威顺序
        if v["verdict"] == "merge":
            row = {k: r[k] for k in ("canonical_id", "media_type", "title", "title_original",
                                     "year", "source_ids", "sources")}
            row["confidence"] = "high"
            row["note"] = f"human_reviewed_merge (reason: {v['reason']})"
            ent_rows.append(row)
            covered.update(ids)
            n_merge += 1
        elif v["verdict"] == "unsure":
            row = view_row(grp, v["reason"], ids, works)
            row["human_verdict"] = "unsure"
            rev_rows.append(row)
            covered.update(ids)
            n_unsure += 1
        else:  # split
            row = {"members": ids, "reason": v["reason"], "verdict": "split_confirmed"}
            split_rows.append(row)
            covered.update(ids)
            n_split += 1

    # 直通行与升级行不允许重叠（canonical_id / source_ids 双重检查）
    passthrough_ids = {e["canonical_id"] for e in auto_ent}
    clash = [r["canonical_id"] for r in ent_rows[len(auto_ent):] if r["canonical_id"] in passthrough_ids]
    if clash:
        print(f"[FAIL] 升级行与自动基线 entities canonical_id 冲突: {clash[:10]}")
        sys.exit(1)

    # ---- 5) 校验 ----
    if (n_merge, n_unsure, n_split) != (EXPECT["merge"], EXPECT["unsure"], EXPECT["split"]):
        print(f"[FAIL] 重放计数不符: merge {n_merge}/{EXPECT['merge']}  unsure {n_unsure}/{EXPECT['unsure']}  split {n_split}/{EXPECT['split']}")
        sys.exit(1)
    if len(ent_rows) != EXPECT_ENT or len(rev_rows) != EXPECT_REV or len(split_rows) != EXPECT_SPLIT:
        print(f"[FAIL] 产物行数不符: ent {len(ent_rows)}/{EXPECT_ENT}  rev {len(rev_rows)}/{EXPECT_REV}  split {len(split_rows)}/{EXPECT_SPLIT}")
        sys.exit(1)
    miss = [i for i in covered if i not in works]
    if miss:
        print(f"[FAIL] 判定组成员不在 works: {miss[:10]}")
        sys.exit(1)
    all_members = [i for e in ent_rows for i in e["source_ids"]] \
        + [m["id"] for r in rev_rows for m in r["members"]] \
        + [i for s in split_rows for i in s["members"]]
    id_dup = len(all_members) - len(set(all_members))
    if id_dup:
        print(f"[FAIL] 三产物成员 id 重复 {id_dup} 个")
        sys.exit(1)

    # ---- 6) 落盘（确定性：entities 按 canonical_id、review 按 grp、split 按成员首 id）----
    ent_rows.sort(key=lambda r: r["canonical_id"])
    rev_rows.sort(key=lambda r: r["grp"])
    split_rows.sort(key=lambda s: s["members"][0])
    for path, rows in ((OUT_ENT, ent_rows), (OUT_REV, rev_rows), (OUT_SPLIT, split_rows)):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---- 7) 报告 ----
    print("=" * 62)
    print("v2_apply_verdicts 重放完成（人工判定落地）")
    print("=" * 62)
    print(f"merge  升级: {n_merge} 组 → entities.jsonl")
    print(f"unsure 留守: {n_unsure} 组 → entities_review.jsonl（含 members + human_verdict）")
    print(f"split  销案: {n_split} 组 → entities_split.jsonl")
    print(f"entities.jsonl        {len(ent_rows)} 组 (md5 {md5(OUT_ENT)})")
    print(f"entities_review.jsonl {len(rev_rows)} 组 (md5 {md5(OUT_REV)})")
    print(f"entities_split.jsonl  {len(split_rows)} 组 (md5 {md5(OUT_SPLIT)})")
    print(f"成员覆盖: {len(covered)} 条 works 记录，id 无重复")
    print("产物已落地人工判定；下次 v2_entity_resolve.py 重跑后必须重新运行本脚本。")


if __name__ == "__main__":
    main()
