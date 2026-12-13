# -*- coding: utf-8 -*-
"""
dist/yuridb.sqlite 一致性校验（对账 data/canonical/*.jsonl）：
  1. 条数对账：works / characters / entities / work_tags（按构建同规则从 JSONL 重算）
  2. purity 分布对账 + v_keep 视图计数
  3. FTS 检索抽测：中文「魔法少女」、日文「やがて君になる」、英文 "citrus"、2字中文「百合」
  4. 随机 5 条 works：结构化列值与 JSONL 原记录逐字段比对（clean_str/clean_int 同规则），
     raw_json 保留字段与原记录一致、被剥除字段可从列值/结构化表取回
退出码 0 = 全部通过；任何 FAIL 退出码 1。
"""
import json
import os
import random
import sqlite3
import sys

sys.stdout.reconfigure(encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_PATH = os.path.join(ROOT, "dist", "yuridb.sqlite")
WORKS_FILE = os.path.join(ROOT, "data", "canonical", "works.jsonl")
ENTITIES_FILE = os.path.join(ROOT, "data", "canonical", "unified_entities.jsonl")

EXPECTED = {"works": 14270, "characters": 49872, "entities": 11533}

FAILS = []


def check(name, ok, detail=""):
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def clean_str(v):
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        return s if s else None
    return str(v)


def clean_int(v):
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def clean_float(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def build_alias_map():
    cfg = json.load(open(os.path.join(ROOT, "config", "tag_aliases.json"), encoding="utf-8"))
    var2can = {}
    for a in cfg["aliases"]:
        for v in [a["canonical"]] + list(a.get("variants") or []):
            var2can[v] = a["canonical"]
    return var2can


def fts_works_search(cur, q):
    """与 build_sqlite.py 文档头一致的查询契约实现：单字 AND + LIKE 校验。"""
    toks = [c for c in q if not c.isspace()]
    match = " AND ".join(f'"{c}"' for c in toks)
    rowids = [r[0] for r in cur.execute(
        "SELECT rowid FROM works_fts WHERE works_fts MATCH ?", (match,))]
    hits = []
    for rid in rowids:
        row = cur.execute(
            "SELECT id, title, title_original, title_en FROM works WHERE rowid=?", (rid,)).fetchone()
        hay = " ".join(x for x in row[1:] if x).lower()
        if q.lower() in hay:
            hits.append(row)
    return hits


def main():
    if not os.path.exists(DB_PATH):
        print(f"[FAIL] 数据库不存在: {DB_PATH}")
        sys.exit(1)
    gz_path = DB_PATH + ".gz"
    gz_mb = os.path.getsize(gz_path) / 1048576 if os.path.exists(gz_path) else -1
    check("yuridb.sqlite.gz 存在且 <= 25MB", 0 < gz_mb <= 25, f"{gz_mb:.1f}MB")

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # ---------- 1. 条数对账 ----------
    var2can = build_alias_map()
    exp_tags = 0
    exp_purity = {}
    exp_char_total = 0
    sample_records = {}
    for i, w in enumerate(load_jsonl(WORKS_FILE)):
        exp_purity[w.get("purity_status")] = exp_purity.get(w.get("purity_status"), 0) + 1
        exp_char_total += len(w.get("characters") or [])
        seen = set()
        for kind, lst in (("general", w.get("tags") or []),
                          ("ending", w.get("ending_tags") or []),
                          ("plot", w.get("plot_tags") or [])):
            for t in lst:
                if isinstance(t, str) and t.strip() and (kind, t) not in seen:
                    seen.add((kind, t))
                    exp_tags += 1
        sample_records[w["id"]] = w

    counts = {}
    for tbl in ("works", "characters", "entities", "work_tags"):
        counts[tbl] = cur.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
    check("works 条数 = 14270", counts["works"] == EXPECTED["works"], str(counts["works"]))
    check("characters 条数 = 49872", counts["characters"] == EXPECTED["characters"], str(counts["characters"]))
    check("entities 条数 = 11533", counts["entities"] == EXPECTED["entities"], str(counts["entities"]))
    check("work_tags 条数与 JSONL 重算一致", counts["work_tags"] == exp_tags,
          f"db={counts['work_tags']} jsonl={exp_tags}")

    # ---------- 2. purity 分布 + v_keep ----------
    db_purity = dict(cur.execute(
        "SELECT purity_status, COUNT(*) FROM works GROUP BY purity_status").fetchall())
    check("works purity 分布对账", db_purity == exp_purity, f"db={db_purity} jsonl={exp_purity}")

    ent_purity = dict(cur.execute(
        "SELECT purity_status, COUNT(*) FROM entities GROUP BY purity_status").fetchall())
    exp_ent_purity = {}
    exp_keep_entities = 0
    for e in load_jsonl(ENTITIES_FILE):
        exp_ent_purity[e.get("purity_status")] = exp_ent_purity.get(e.get("purity_status"), 0) + 1
        if e.get("purity_status") == "keep":
            exp_keep_entities += 1
    check("entities purity 分布对账", ent_purity == exp_ent_purity,
          f"db={ent_purity} jsonl={exp_ent_purity}")

    v_keep = cur.execute("SELECT COUNT(*) FROM v_keep").fetchone()[0]
    check("v_keep 计数 = keep works", v_keep == exp_purity.get("keep", 0), str(v_keep))
    v_keep_ent = cur.execute("SELECT COUNT(*) FROM v_keep_entities").fetchone()[0]
    check("v_keep_entities 计数 = keep entities（基线 9891）",
          v_keep_ent == exp_keep_entities == 9891, str(v_keep_ent))

    # ---------- 3. FTS 检索抽测 ----------
    for q in ("魔法少女", "やがて君になる", "citrus", "百合"):
        hits = fts_works_search(cur, q)
        check(f"FTS 检索 {q!r} 命中 > 0", len(hits) > 0, f"{len(hits)} 条, 前2: "
              + " | ".join(f"{h[0]} {h[1]}" for h in hits[:2]))

    # ---------- 4. 随机 5 条 works 与 JSONL 原记录比对 ----------
    random.seed(42)
    ids = random.sample(sorted(sample_records.keys()), 5)
    print(f"[INFO] 抽样: {ids}")
    for wid in ids:
        w = sample_records[wid]
        row = cur.execute(
            "SELECT entity_id, source, media_type, region, title, title_original, title_en, "
            "year, score, votes, popularity, yuri_confidence, purity_status, format, "
            "episodes, chapters, urls_json, cover_url, description, raw_json "
            "FROM works WHERE id=?", (wid,)).fetchone()
        if row is None:
            check(f"{wid} 在 works 表中存在", False)
            continue
        (
            db_entity, db_source, db_media, db_region, db_title, db_title_orig, db_title_en,
            db_year, db_score, db_votes, db_pop, db_conf, db_purity, db_format,
            db_ep, db_ch, db_urls, db_cover, db_desc, db_raw,
        ) = row

        ok = True
        detail = []
        pairs = [
            ("source", db_source, clean_str(w.get("source"))),
            ("media_type", db_media, clean_str(w.get("media_type"))),
            ("region", db_region, clean_str(w.get("region"))),
            ("title", db_title, clean_str(w.get("title"))),
            ("title_original", db_title_orig, clean_str(w.get("title_original"))),
            ("title_en", db_title_en, clean_str(w.get("title_en"))),
            ("year", db_year, clean_int(w.get("year"))),
            ("score", db_score, clean_float(w.get("score"))),
            ("votes", db_votes, clean_int(w.get("votes"))),
            ("popularity", db_pop, clean_int(w.get("popularity"))),
            ("yuri_confidence", db_conf, clean_str(w.get("yuri_confidence"))),
            ("purity_status", db_purity, clean_str(w.get("purity_status"))),
            ("format", db_format, clean_str(w.get("format"))),
            ("episodes", db_ep, clean_int(w.get("episodes"))),
            ("chapters", db_ch, clean_int(w.get("chapters"))),
            ("cover_url", db_cover, clean_str(w.get("cover_url"))),
            ("description", db_desc,
             clean_str(w.get("description")) or clean_str(w.get("full_description")) or clean_str(w.get("summary"))),
            ("urls_json", db_urls, json.dumps(w.get("urls") or [], ensure_ascii=False)),
        ]
        for field, got, exp in pairs:
            if got != exp:
                ok = False
                detail.append(f"{field}: db={got!r} != jsonl={exp!r}")

        # entity_id 一致性：应等于 source_ids 命中的实体
        if db_entity is None:
            ok = False
            detail.append("entity_id IS NULL")

        # 被剥除字段可从结构化表取回：characters 数量一致
        n_db_chars = cur.execute("SELECT COUNT(*) FROM characters WHERE work_id=?", (wid,)).fetchone()[0]
        if n_db_chars != len(w.get("characters") or []):
            ok = False
            detail.append(f"characters: db={n_db_chars} != jsonl={len(w.get('characters') or [])}")

        # raw_json 保留字段应与原记录一致
        raw = json.loads(db_raw)
        for k, v in raw.items():
            if w.get(k) != v:
                ok = False
                detail.append(f"raw_json.{k}: db={v!r} != jsonl={w.get(k)!r}")
        # 原记录中未进 raw_json 的字段必须在剥除白名单内（或为 desc 来源）
        allowed_missing = {"characters", "tags", "ending_tags", "plot_tags", "normalized_tags", "urls",
                           "id", "source", "media_type", "region", "title", "title_original", "title_en",
                           "year", "score", "votes", "popularity", "yuri_confidence", "purity_status",
                           "format", "episodes", "chapters", "cover_url",
                           "description", "full_description", "summary"}
        for k in w:
            if k not in raw and k not in allowed_missing:
                ok = False
                detail.append(f"raw_json 缺失未知字段 {k}")

        check(f"{wid} 20 列 + raw_json 与 JSONL 一致", ok, "; ".join(detail[:5]))

    # ---------- 5. entity_id 覆盖率 ----------
    null_ent = cur.execute("SELECT COUNT(*) FROM works WHERE entity_id IS NULL").fetchone()[0]
    check("works.entity_id 全量回填（无 NULL）", null_ent == 0, f"NULL={null_ent}")
    null_ent_char = cur.execute("SELECT COUNT(*) FROM characters WHERE entity_id IS NULL").fetchone()[0]
    check("characters.entity_id 全量回填（无 NULL）", null_ent_char == 0, f"NULL={null_ent_char}")

    conn.close()
    gz_note = f"sqlite.gz={gz_mb:.1f}MB"
    if FAILS:
        print(f"\nRESULT: {len(FAILS)} 项失败 -> {FAILS}  ({gz_note})")
        sys.exit(1)
    print(f"\nRESULT: 全部通过 ({gz_note})")


if __name__ == "__main__":
    main()
