# -*- coding: utf-8 -*-
"""
P1-6：Tag 归一映射
- 读 config/tag_aliases.json（canonical + variants）
- 为 works.jsonl 每条新增 normalized_tags：原始 tags 经映射后的去重列表（保持原顺序，未映射的保留原样）
- 原始 tags 字段不动；其余内容不动
- 幂等：重跑前先剥掉 normalized_tags 再重建；stdout 打印映射命中统计
"""
import json
import os
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # pipeline/transform/ -> 仓库根
WORKS = os.path.join(ROOT, "data", "canonical", "works.jsonl")
CFG = os.path.join(ROOT, "config", "tag_aliases.json")


def main():
    cfg = json.load(open(CFG, encoding="utf-8"))
    aliases = cfg["aliases"]

    # variant -> canonical（冲突检测）
    var2can = {}
    collisions = []
    for a in aliases:
        can = a["canonical"]
        for v in [a["canonical"]] + list(a.get("variants") or []):
            if v in var2can and var2can[v] != can:
                collisions.append((v, var2can[v], can))
            var2can[v] = can
    if collisions:
        print(f"[FAIL] variant 归属冲突: {collisions}")
        sys.exit(1)

    works = []
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                works.append(json.loads(line))

    out_lines = []
    n_tag_instances = 0
    n_tag_hits = 0
    n_works_hit = 0
    can_hits = Counter()      # canonical 命中的作品数
    variant_hits = Counter()  # 具体变体命中次数
    n_unmapped_kept = 0
    for w in works:
        for k in ("normalized_tags",):
            w.pop(k, None)
        raw = w.get("tags") or []
        seen = set()
        norm = []
        hit_any = False
        for t in raw:
            n_tag_instances += 1
            can = var2can.get(t)
            target = can if can is not None else t
            if can is not None:
                n_tag_hits += 1
                hit_any = True
                can_hits[can] += 1
                if t != can:
                    variant_hits[t] += 1
            else:
                n_unmapped_kept += 1
            if target not in seen:
                seen.add(target)
                norm.append(target)
        if hit_any:
            n_works_hit += 1
        w["normalized_tags"] = norm
        out_lines.append(json.dumps(w, ensure_ascii=False))

    tmp = WORKS + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out_lines) + "\n")
    os.replace(tmp, WORKS)

    print("written:", WORKS)
    print(f"alias groups: {len(aliases)}  variant->canonical entries: {len(var2can)}")
    print(f"tag instances total: {n_tag_instances}")
    print(f"mapped instances: {n_tag_hits} ({n_tag_hits / max(n_tag_instances, 1) * 100:.1f}%)")
    print(f"unmapped kept as-is: {n_unmapped_kept}")
    print(f"works with >=1 mapped tag: {n_works_hit} / {len(works)}")
    print("TOP 30 canonical hit counts (works):")
    for can, c in can_hits.most_common(30):
        print(f"  {c:5d}  {can}")
    print("TOP 15 variant->canonical rewires:")
    for v, c in variant_hits.most_common(15):
        print(f"  {c:5d}  {v} -> {var2can[v]}")


if __name__ == "__main__":
    main()
