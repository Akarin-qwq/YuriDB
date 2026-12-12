# -*- coding: utf-8 -*-
"""
P1-3：purity 写回 canonical/works.jsonl
- 读 data/purity/{keep,suspect,excluded}.jsonl 得三态 id 全集
- 读 data/purity/{suspect,excluded}_review_list.json 取 reasons（key=id）
- 为 works.jsonl 每条新增 purity_status / purity_reasons 两个字段，其余内容一律不动
- 幂等：重跑前先剥掉已有新字段再重建；三态 id 全集必须精确覆盖 works id 全集，缺失/多余如实报告（exit 1）
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # pipeline/transform/ -> 仓库根
WORKS = os.path.join(ROOT, "data", "canonical", "works.jsonl")
PURITY = os.path.join(ROOT, "data", "purity")
NEW_FIELDS = ("purity_status", "purity_reasons")

NEW_FIELDS_TEXT = ", ".join(NEW_FIELDS)


def main():
    # 1) 读 purity 三表
    status_ids = {}
    for st in ("keep", "suspect", "excluded"):
        path = os.path.join(PURITY, f"{st}.jsonl")
        ids = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    ids.append(json.loads(line)["id"])
        status_ids[st] = ids

    # 2) 读 review_list 的 reasons（suspect/excluded）
    reasons_map = {}
    for st in ("suspect", "excluded"):
        path = os.path.join(PURITY, f"{st}_review_list.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for row in data:
            reasons_map[row["id"]] = list(row.get("reasons") or [])

    # 3) 覆盖校验（精确覆盖，不硬凑）
    works_ids = []
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                works_ids.append(json.loads(line)["id"])
    works_set = set(works_ids)
    purity_map = {}
    dup = []
    for st, ids in status_ids.items():
        for i in ids:
            if i in purity_map:
                dup.append((i, purity_map[i], st))
            purity_map[i] = st
    purity_set = set(purity_map)
    missing = sorted(works_set - purity_set)
    extra = sorted(purity_set - works_set)

    print(f"works: {len(works_ids)} (unique {len(works_set)})")
    for st in ("keep", "suspect", "excluded"):
        print(f"  {st}: {len(status_ids[st])}")
    print(f"purity union unique: {len(purity_set)}")
    if dup:
        print(f"[WARN] id 出现在多个 purity 表: {dup[:10]} (共 {len(dup)})")
    if missing:
        print(f"[FAIL] works 有而 purity 缺失: {len(missing)} 条，示例 {missing[:10]}")
    if extra:
        print(f"[FAIL] purity 有而 works 缺失: {len(extra)} 条，示例 {extra[:10]}")

    # 4) 写回（幂等：先剥掉旧的新字段）
    out_lines = []
    status_count = {"keep": 0, "suspect": 0, "excluded": 0}
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            for k in NEW_FIELDS:
                rec.pop(k, None)
            wid = rec["id"]
            st = purity_map.get(wid)
            rec["purity_status"] = st
            if st == "keep":
                rec["purity_reasons"] = []
            else:
                rec["purity_reasons"] = reasons_map.get(wid, [])
                if not rec["purity_reasons"]:
                    print(f"[WARN] {wid} 状态 {st} 但 reasons 为空")
            status_count[st] += 1
            out_lines.append(json.dumps(rec, ensure_ascii=False))

    if missing or extra:
        print("[ABORT] 覆盖不精确，不写回。")
        sys.exit(1)

    tmp = WORKS + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out_lines) + "\n")
    os.replace(tmp, WORKS)

    print("written:", WORKS)
    print("status counts:", status_count)
    print(f"new fields added: {NEW_FIELDS_TEXT}")


if __name__ == "__main__":
    main()
