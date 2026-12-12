# -*- coding: utf-8 -*-
"""
P1-4：生成全量逻辑实体表 data/canonical/unified_entities.jsonl
组成：
1) 多源组：复用 entities.jsonl 的 2426 组（canonical_id / source_ids / sources / confidence 直接继承）
   - 主源优先级 anilist > bangumi > vndb > yuri-archive > cngal（同源重复取组内首个该源成员）
   - title / title_original / title_en / year / score / media_type 取主源 works 记录
   - region：主源非空则用主源，否则组内第一个非空 region（CN 传播），否则 None
   - yuri_confidence：组内成员最高档（high > medium > low）
   - purity_status：keep > suspect > excluded（任一成员 keep 即 keep；全 suspect → suspect；否则 excluded）
   - cover_url：组内第一个非空 cover_url
   - brief_summary：主源 description 前 200 字
2) split（entities_split.jsonl 25 组 87 成员）与 review（entities_review.jsonl 131 组 321 成员）成员
   不聚合，各自包装为单成员实体。
3) 其余 works（不在 entities/source_ids 中的单源作品）各自包装为单成员实体。

覆盖校验：实体成员 id 全集 == works id 全集（无缺无重），不满足则 exit 1。
输出字段：entity_id, media_type, region, title, title_original, title_en, year, score,
          yuri_confidence, purity_status, source_ids, sources, cover_url, brief_summary
幂等：输出文件整体重建。
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # pipeline/transform/ -> 仓库根
WORKS = os.path.join(ROOT, "data", "canonical", "works.jsonl")
ENTS = os.path.join(ROOT, "data", "canonical", "entities.jsonl")
SPLIT = os.path.join(ROOT, "data", "canonical", "entities_split.jsonl")
REVIEW = os.path.join(ROOT, "data", "canonical", "entities_review.jsonl")
OUT = os.path.join(ROOT, "data", "canonical", "unified_entities.jsonl")

PRIORITY = ["anilist", "bangumi", "vndb", "yuri-archive", "cngal"]
CONF_RANK = {"high": 2, "medium": 1, "low": 0}
PURITY_RANK = {"keep": 2, "suspect": 1, "excluded": 0}
FIELDS = ["entity_id", "media_type", "region", "title", "title_original", "title_en", "year",
          "score", "yuri_confidence", "purity_status", "source_ids", "sources", "cover_url",
          "brief_summary"]


def brief(desc):
    if not isinstance(desc, str):
        return ""
    return desc.strip()[:200]


def pick_primary(source_ids):
    """主源成员 id：按 PRIORITY 选组内最高优先级源；同源多成员取组内第一个该源成员。"""
    for src in PRIORITY:
        for sid in source_ids:
            if sid.split(":", 1)[0] == src:
                return sid
    return source_ids[0]  # 兜底：未知源取第一个（并如实报告）


def main():
    works = []
    with open(WORKS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                works.append(json.loads(line))
    wmap = {w["id"]: w for w in works}

    ents = []
    with open(ENTS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                ents.append(json.loads(line))

    # split / review 成员（不聚合，各自单成员包装）
    split_members = []
    with open(SPLIT, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                split_members.extend(json.loads(line)["members"])
    review_members = []
    with open(REVIEW, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                review_members.extend(m["id"] for m in json.loads(line)["members"])
    special = set(split_members) | set(review_members)
    overlap = special & {i for e in ents for i in e["source_ids"]}
    if overlap:
        print(f"[FAIL] split/review 成员与 entities 重叠: {sorted(overlap)[:10]}")
        sys.exit(1)

    rows = []
    member_covered = set()
    fallback_primary = 0

    # 1) 多源组
    for e in ents:
        sids = list(e["source_ids"])
        missing = [i for i in sids if i not in wmap]
        if missing:
            print(f"[FAIL] 组 {e['canonical_id']} 成员不在 works: {missing}")
            sys.exit(1)
        pid = pick_primary(sids)
        pw = wmap[pid]
        confs = [wmap[i].get("yuri_confidence") for i in sids]
        top_conf = max((c for c in confs if c in CONF_RANK), key=lambda c: CONF_RANK[c], default="low")
        psts = [wmap[i].get("purity_status") for i in sids]
        top_purity = max((s for s in psts if s in PURITY_RANK), key=lambda s: PURITY_RANK[s], default="excluded")
        region = pw.get("region")
        if not region:
            region = next((wmap[i].get("region") for i in sids if wmap[i].get("region")), None)
        cover = next((wmap[i].get("cover_url") for i in sids if wmap[i].get("cover_url")), None)
        primary_src = pid.split(":", 1)[0]
        if primary_src not in PRIORITY:
            fallback_primary += 1
        rows.append({
            "entity_id": e["canonical_id"],
            "media_type": pw.get("media_type"),
            "region": region,
            "title": pw.get("title"),
            "title_original": pw.get("title_original"),
            "title_en": pw.get("title_en"),
            "year": pw.get("year"),
            "score": pw.get("score"),
            "yuri_confidence": top_conf,
            "purity_status": top_purity,
            "source_ids": sids,
            "sources": list(e["sources"]),
            "cover_url": cover,
            "brief_summary": brief(pw.get("description")),
        })
        member_covered.update(sids)

    # 2) split / review 成员 → 单成员实体
    n_special = 0
    for sid in list(split_members) + list(review_members):
        w = wmap[sid]
        rows.append({
            "entity_id": sid,
            "media_type": w.get("media_type"),
            "region": w.get("region"),
            "title": w.get("title"),
            "title_original": w.get("title_original"),
            "title_en": w.get("title_en"),
            "year": w.get("year"),
            "score": w.get("score"),
            "yuri_confidence": w.get("yuri_confidence"),
            "purity_status": w.get("purity_status"),
            "source_ids": [sid],
            "sources": [sid.split(":", 1)[0]],
            "cover_url": w.get("cover_url"),
            "brief_summary": brief(w.get("description")),
        })
        member_covered.add(sid)
        n_special += 1

    # 3) 其余单源作品 → 单成员实体
    n_single = 0
    for w in works:
        wid = w["id"]
        if wid in member_covered:
            continue
        rows.append({
            "entity_id": wid,
            "media_type": w.get("media_type"),
            "region": w.get("region"),
            "title": w.get("title"),
            "title_original": w.get("title_original"),
            "title_en": w.get("title_en"),
            "year": w.get("year"),
            "score": w.get("score"),
            "yuri_confidence": w.get("yuri_confidence"),
            "purity_status": w.get("purity_status"),
            "source_ids": [wid],
            "sources": [wid.split(":", 1)[0]],
            "cover_url": w.get("cover_url"),
            "brief_summary": brief(w.get("description")),
        })
        member_covered.add(wid)
        n_single += 1

    # 覆盖校验
    works_ids = set(wmap)
    missing = works_ids - member_covered
    extra = member_covered - works_ids
    dup_entities = len(rows) - len({r["entity_id"] for r in rows})

    print(f"works ids: {len(works_ids)}")
    print(f"entities groups: {len(ents)} (members {sum(len(e['source_ids']) for e in ents)})")
    print(f"split members: {len(split_members)}  review members: {len(review_members)} (单独包装 {n_special})")
    print(f"single-source entities: {n_single}")
    print(f"unified entities total: {len(rows)}")
    print(f"member coverage: covered {len(member_covered & works_ids)} / {len(works_ids)}")
    if missing:
        print(f"[FAIL] works 有而实体未覆盖: {len(missing)} 示例 {sorted(missing)[:10]}")
    if extra:
        print(f"[FAIL] 实体成员不在 works: {len(extra)} 示例 {sorted(extra)[:10]}")
    if dup_entities:
        print(f"[FAIL] entity_id 重复 {dup_entities} 个")
    if missing or extra or dup_entities:
        print("[ABORT] 覆盖校验不通过，不写出文件。")
        sys.exit(1)
    if fallback_primary:
        print(f"[WARN] {fallback_primary} 组主源不在已知优先级列表（兜底取首成员）")

    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("written:", OUT, f"({len(rows)} rows, fields={FIELDS})")


if __name__ == "__main__":
    main()
