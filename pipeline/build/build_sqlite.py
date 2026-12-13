# -*- coding: utf-8 -*-
"""
Phase 2 构建：data/canonical/*.jsonl -> dist/yuridb.sqlite（+ .gz）

表结构（todo-gemini.md 3.2 节规格，含下述「体积取舍」，均为实测后拍板）：
  entities(entity_id PK, primary_title, title_zh, title_orig, title_en, media_type,
           region, year, score, yuri_confidence, purity_status, source_count,
           sources_json, cover_url, brief_summary)
  works(id PK, entity_id, source, media_type, region, title, title_original, title_en,
        year, score, votes, popularity, yuri_confidence, purity_status, format,
        episodes, chapters, urls_json, cover_url, description, raw_json)
  work_tags(work_id, tag, normalized_tag, tag_kind)  -- PK(work_id, tag_kind, tag)
  characters(id PK "<work_id>::<序号>", work_id, entity_id, name, original, role, cv,
             position, explicitness, mutuality, birthday, description)

【体积取舍】实测全量方案 gzip 后 76.3MB（验收线 25MB），三处收缩：
  1. raw_json 剔除 characters / tags / ending_tags / plot_tags / normalized_tags / urls
     —— 这些字段已 100% 落在结构化表（characters / work_tags / urls_json），jsonl 全量
       原文仍可由 dist/details/shards（build_web_bundle 产物）取回。
  2. FTS 不索引长文本 description（works 3.9MB / characters 7.5MB 字符）：
     description 列保留在表内可 LIKE 检索；FTS 只收短字段。
  3. FTS 分词 = 按字切分 + detail=none + contentless：
     - trigram + detail=full 实测 77MB shadow 表（位置列表是大头）；
     - detail=none 省位置列表，但禁止短语查询 -> 查询契约改为「token AND + LIKE 校验」；
     - 按字切分让 1~2 字符中文查询可命中（trigram 需要 >=3 字符）；
     - content='' 不存原文，查询返回 rowid 再 join 回主表。

FTS 查询契约（MCP/查询端必须遵守）：
  works_fts MATCH：<query> 按字拆成单字 token，AND 连接（如 魔法少女 ->
  魔 AND 法 AND 少 AND 女），命中候选后用 works.title LIKE '%query%' 精确校验子串；
  纯英文单词可整词 MATCH；<2 字符或需精确子串时直接 LIKE。
  characters_fts 同理（name/original/cv）。

works.description 是表列（LIKE 用）；FTS tags 列为 normalized_tags 拼接。
entity_id 由 unified_entities 的 source_ids 映射回填（14270 全命中，构建时校验）。

纯度策略：四表全量入库（不丢数据），视图 v_keep* 只含 purity_status='keep'，默认查询面。
输出：dist/yuridb.sqlite + gzip -9 的 dist/yuridb.sqlite.gz（stdout 打印体积对比）。
"""
import gzip
import hashlib
import json
import os
import sqlite3
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

# pipeline/build/ -> 仓库根（parents[2]）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CANONICAL = os.path.join(ROOT, "data", "canonical")
DIST = os.path.join(ROOT, "dist")
DB_PATH = os.path.join(DIST, "yuridb.sqlite")
GZ_PATH = os.path.join(DIST, "yuridb.sqlite.gz")

WORKS_FILE = os.path.join(CANONICAL, "works.jsonl")
ENTITIES_FILE = os.path.join(CANONICAL, "unified_entities.jsonl")

# raw_json 剔除字段，两条规则（均无损，可从列值/冷字段完整重建原记录）：
#   1. RAW_STRIP：已 100% 结构化落表的字段（characters/tags×3/normalized_tags/urls）
#   2. STRIP_IF_COL：与清洗后列值恒等的字段（id/title/year/.../cover_url），
#      以及 description/full_description/summary 中成为 desc 列值的那个
#      —— raw_json 只保留冷字段/源特有字段（enrichments/yuri_signal/rank/infobox 等）
#      与未知新字段（永不丢失）。重建规则：列值优先，缺失时回退 raw_json 同名字段。
RAW_STRIP = ("characters", "tags", "ending_tags", "plot_tags", "normalized_tags", "urls")
STRIP_IF_COL = (
    "id", "source", "media_type", "region", "title", "title_original", "title_en",
    "year", "score", "votes", "popularity", "yuri_confidence", "purity_status",
    "format", "episodes", "chapters", "cover_url",
)

DDL = """
CREATE TABLE entities (
    entity_id      TEXT PRIMARY KEY,
    primary_title  TEXT,
    title_zh       TEXT,
    title_orig     TEXT,
    title_en       TEXT,
    media_type     TEXT,
    region         TEXT,
    year           INTEGER,
    score          REAL,
    yuri_confidence TEXT,
    purity_status  TEXT,
    source_count   INTEGER,
    sources_json   TEXT,
    cover_url      TEXT,
    brief_summary  TEXT
) WITHOUT ROWID;

CREATE TABLE works (
    id             TEXT PRIMARY KEY,
    entity_id      TEXT,
    source         TEXT,
    media_type     TEXT,
    region         TEXT,
    title          TEXT,
    title_original TEXT,
    title_en       TEXT,
    year           INTEGER,
    score          REAL,
    votes          INTEGER,
    popularity     INTEGER,
    yuri_confidence TEXT,
    purity_status  TEXT,
    format         TEXT,
    episodes       INTEGER,
    chapters       INTEGER,
    urls_json      TEXT,
    cover_url      TEXT,
    description    TEXT,
    raw_json       TEXT
);  -- 保留 rowid（FTS join 用）

CREATE INDEX idx_works_purity ON works(purity_status);
CREATE INDEX idx_works_media  ON works(media_type);
CREATE INDEX idx_works_conf   ON works(yuri_confidence);
CREATE INDEX idx_works_entity ON works(entity_id);

CREATE TABLE work_tags (
    work_id        TEXT NOT NULL,
    tag            TEXT NOT NULL,
    normalized_tag TEXT NOT NULL,
    tag_kind       TEXT NOT NULL CHECK (tag_kind IN ('general','ending','plot')),
    PRIMARY KEY (work_id, tag_kind, tag)
) WITHOUT ROWID;

CREATE INDEX idx_work_tags_norm ON work_tags(normalized_tag, work_id);

CREATE TABLE characters (
    id           TEXT PRIMARY KEY,
    work_id      TEXT NOT NULL,
    entity_id    TEXT,
    name         TEXT,
    original     TEXT,
    role         TEXT,
    cv           TEXT,
    position     TEXT,
    explicitness TEXT,
    mutuality    TEXT,
    birthday     TEXT,
    description  TEXT
);  -- 保留 rowid（FTS join 用）

CREATE INDEX idx_characters_work   ON characters(work_id);
CREATE INDEX idx_characters_entity ON characters(entity_id);
CREATE INDEX idx_characters_bday   ON characters(birthday);

-- contentless + detail=none + 按字切分（插入前由脚本把文本拆成单字空格分隔）
CREATE VIRTUAL TABLE works_fts USING fts5(
    title, title_original, title_en, tags,
    content='', tokenize='unicode61', detail=none
);

CREATE VIRTUAL TABLE characters_fts USING fts5(
    name, original, cv,
    content='', tokenize='unicode61', detail=none
);

CREATE VIEW v_keep AS SELECT * FROM works WHERE purity_status='keep';
CREATE VIEW v_keep_entities AS SELECT * FROM entities WHERE purity_status='keep';
CREATE VIEW v_keep_characters AS SELECT * FROM characters
    WHERE work_id IN (SELECT id FROM works WHERE purity_status='keep');
CREATE VIEW v_keep_tags AS SELECT * FROM work_tags
    WHERE work_id IN (SELECT id FROM works WHERE purity_status='keep');
"""


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def clean_str(v):
    """None -> NULL；其他一律转字符串，避免 SQLite 动态类型坑。"""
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


def split_chars(text):
    """按字切分：每个字符以空格分隔（unicode61 把每个 CJK 字/ASCII 词内字符拆成独立 token）。"""
    return " ".join(text) if text else ""


def build_alias_map():
    """config/tag_aliases.json -> variant -> canonical（与 v2_normalize_tags.py 同逻辑）"""
    cfg = json.load(open(os.path.join(ROOT, "config", "tag_aliases.json"), encoding="utf-8"))
    var2can = {}
    for a in cfg["aliases"]:
        can = a["canonical"]
        for v in [a["canonical"]] + list(a.get("variants") or []):
            var2can[v] = can
    return var2can


def main():
    t0 = time.time()
    os.makedirs(DIST, exist_ok=True)

    for p in (DB_PATH, GZ_PATH):
        if os.path.exists(p):
            os.remove(p)

    conn = sqlite3.connect(DB_PATH)
    conn.executescript("""
    PRAGMA journal_mode = OFF;
    PRAGMA synchronous = OFF;
    PRAGMA cache_size = -262144;  -- 256MB
    """)
    conn.executescript(DDL)
    cur = conn.cursor()

    var2can = build_alias_map()
    print(f"alias map: {len(var2can)} variant->canonical entries")

    # ---------- entities ----------
    # title_zh 取主源 title：unified_entities 的 title 即主源标题（构建时按 sources[0] 对齐），
    # 中文站源（bangumi/cngal）参与对齐时 title 多为中文；直接取 title 最稳定。
    ent_batch = []
    for e in load_jsonl(ENTITIES_FILE):
        sources = e.get("sources") or []
        source_ids = e.get("source_ids") or []
        ent_batch.append((
            e.get("entity_id"),
            clean_str(e.get("title")),
            clean_str(e.get("title")),
            clean_str(e.get("title_original")),
            clean_str(e.get("title_en")),
            clean_str(e.get("media_type")),
            clean_str(e.get("region")),
            clean_int(e.get("year")),
            clean_float(e.get("score")),
            clean_str(e.get("yuri_confidence")),
            clean_str(e.get("purity_status")),
            len(source_ids),
            json.dumps({"sources": sources, "source_ids": source_ids}, ensure_ascii=False),
            clean_str(e.get("cover_url")),
            clean_str(e.get("brief_summary")),
        ))
    cur.executemany(
        "INSERT INTO entities(entity_id, primary_title, title_zh, title_orig, title_en, "
        "media_type, region, year, score, yuri_confidence, purity_status, source_count, "
        "sources_json, cover_url, brief_summary) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ent_batch,
    )
    print(f"entities: {len(ent_batch)}")
    ent_batch = None  # 释放内存

    # ---------- works / work_tags / characters ----------
    n_works = n_tags = n_chars = 0
    w_batch, t_batch, c_batch = [], [], []

    def flush():
        nonlocal w_batch, t_batch, c_batch
        if w_batch:
            cur.executemany("INSERT INTO works VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", w_batch)
        if t_batch:
            cur.executemany("INSERT INTO work_tags VALUES (?,?,?,?)", t_batch)
        if c_batch:
            cur.executemany("INSERT INTO characters VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", c_batch)
        w_batch, t_batch, c_batch = [], [], []

    for w in load_jsonl(WORKS_FILE):
        wid = w.get("id")
        tags = w.get("tags") or []
        ending_tags = w.get("ending_tags") or []
        plot_tags = w.get("plot_tags") or []
        desc = clean_str(w.get("description")) or clean_str(w.get("full_description")) or clean_str(w.get("summary"))

        raw_slim = {k: v for k, v in w.items() if k not in RAW_STRIP}
        # 规则 2a：与清洗后列值恒等的字段剥除（空串/空白 -> NULL 也视为恒等）
        col_vals = {
            "id": wid,
            "source": clean_str(w.get("source")),
            "media_type": clean_str(w.get("media_type")),
            "region": clean_str(w.get("region")),
            "title": clean_str(w.get("title")),
            "title_original": clean_str(w.get("title_original")),
            "title_en": clean_str(w.get("title_en")),
            "year": clean_int(w.get("year")),
            "score": clean_float(w.get("score")),
            "votes": clean_int(w.get("votes")),
            "popularity": clean_int(w.get("popularity")),
            "yuri_confidence": clean_str(w.get("yuri_confidence")),
            "purity_status": clean_str(w.get("purity_status")),
            "format": clean_str(w.get("format")),
            "episodes": clean_int(w.get("episodes")),
            "chapters": clean_int(w.get("chapters")),
            "cover_url": clean_str(w.get("cover_url")),
        }
        for k in STRIP_IF_COL:
            if k not in raw_slim:
                continue
            v = raw_slim[k]
            if v == col_vals[k] or (col_vals[k] is None and (v is None or v == "")):
                raw_slim.pop(k)
        # 规则 2b：desc 列值的来源字段剥除（只剥第一个命中，保留可重建性）
        if desc is not None:
            for k in ("description", "full_description", "summary"):
                if k in raw_slim and clean_str(raw_slim[k]) == desc:
                    raw_slim.pop(k)
                    break
        w_batch.append((
            wid,
            None,  # entity_id 占位，数据插完后按 source_ids 映射回填
            clean_str(w.get("source")),
            clean_str(w.get("media_type")),
            clean_str(w.get("region")),
            clean_str(w.get("title")),
            clean_str(w.get("title_original")),
            clean_str(w.get("title_en")),
            clean_int(w.get("year")),
            clean_float(w.get("score")),
            clean_int(w.get("votes")),
            clean_int(w.get("popularity")),
            clean_str(w.get("yuri_confidence")),
            clean_str(w.get("purity_status")),
            clean_str(w.get("format")),
            clean_int(w.get("episodes")),
            clean_int(w.get("chapters")),
            json.dumps(w.get("urls") or [], ensure_ascii=False),
            clean_str(w.get("cover_url")),
            desc,
            json.dumps(raw_slim, ensure_ascii=False),
        ))

        seen = set()
        for kind, tag_list in (("general", tags), ("ending", ending_tags), ("plot", plot_tags)):
            for t in tag_list:
                if not isinstance(t, str) or not t.strip():
                    continue
                key = (kind, t)
                if key in seen:  # 原始列表内有重复 tag，去重防 PK 冲突
                    continue
                seen.add(key)
                t_batch.append((wid, t, var2can.get(t, t), kind))
                n_tags += 1

        for i, c in enumerate(w.get("characters") or [], 1):
            c_batch.append((
                f"{wid}::{i}",
                wid,
                None,  # entity_id 与 works 一并回填
                clean_str(c.get("name")),
                clean_str(c.get("original")),
                clean_str(c.get("role")),
                clean_str(c.get("cv")),
                clean_str(c.get("position")),
                clean_str(c.get("explicitness")),
                clean_str(c.get("mutuality")),
                clean_str(c.get("birthday")),
                clean_str(c.get("description")) or clean_str(c.get("summary")),
            ))
            n_chars += 1
        n_works += 1

        if len(w_batch) >= 2000:
            flush()
    flush()
    print(f"works: {n_works}  work_tags: {n_tags}  characters: {n_chars}")

    # ---------- 回填 entity_id ----------
    # works.jsonl 不带 entity_id；用实体 source_ids（"源:原生id"）映射 work.id。
    id2ent = {}
    for e in load_jsonl(ENTITIES_FILE):
        for sid in e.get("source_ids") or []:
            id2ent[sid] = e["entity_id"]
    cur.execute("SELECT id FROM works")
    pairs = [(id2ent[wid], wid) for (wid,) in cur.fetchall() if wid in id2ent]
    cur.executemany("UPDATE works SET entity_id=? WHERE id=?", pairs)
    matched = len(pairs)
    print(f"entity_id 回填: {matched}/{n_works} 精确匹配, {n_works - matched} 条无实体映射（entity_id=NULL）")
    pairs = None

    cur.execute("UPDATE characters SET entity_id=(SELECT entity_id FROM works WHERE works.id=characters.work_id)")
    conn.commit()

    # ---------- FTS 一次性重建（contentless：插入分词文本，查询返回 rowid join 主表） ----------
    print("rebuilding FTS index (works)...")
    # Python 侧逐行分词（SQLite 内置无逐字拆分函数，generate_series 扩展不可用）
    # 先建 work_id -> rowid 映射，避免逐行反查
    # tags 列：从 work_tags 聚合 normalized_tags，按 work_id 对齐
    tag_agg = {}
    for wid, norm in cur.execute(
            "SELECT work_id, group_concat(normalized_tag, ' ') FROM work_tags GROUP BY work_id").fetchall():
        tag_agg[wid] = norm
    fts_rows = []
    for rowid, wid, title, title_orig, title_en in cur.execute(
            "SELECT rowid, id, title, title_original, title_en FROM works").fetchall():
        fts_rows.append((
            rowid,
            split_chars(clean_str(title) or ""),
            split_chars(clean_str(title_orig) or ""),
            split_chars(clean_str(title_en) or ""),
            tag_agg.get(wid, ""),
        ))
    cur.executemany("INSERT INTO works_fts(rowid, title, title_original, title_en, tags) VALUES (?,?,?,?,?)", fts_rows)
    fts_rows = None

    print("rebuilding FTS index (characters)...")
    fts_rows = []
    for rowid, name, original, cv in cur.execute(
            "SELECT rowid, name, original, cv FROM characters").fetchall():
        fts_rows.append((
            rowid,
            split_chars(clean_str(name) or ""),
            split_chars(clean_str(original) or ""),
            split_chars(clean_str(cv) or ""),
        ))
    cur.executemany("INSERT INTO characters_fts(rowid, name, original, cv) VALUES (?,?,?,?)", fts_rows)
    fts_rows = None
    conn.commit()

    print("VACUUM...")
    cur.execute("VACUUM")

    counts = {}
    for tbl in ("works", "characters", "entities", "work_tags"):
        counts[tbl] = cur.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
    keep_works = cur.execute("SELECT COUNT(*) FROM works WHERE purity_status='keep'").fetchone()[0]
    keep_entities = cur.execute("SELECT COUNT(*) FROM entities WHERE purity_status='keep'").fetchone()[0]
    conn.close()

    raw_size = os.path.getsize(DB_PATH)
    print(f"sqlite done in {time.time()-t0:.1f}s  raw={raw_size/1048576:.1f}MB")
    print(f"counts: {counts}  keep_works={keep_works}  keep_entities={keep_entities}")

    # ---------- gzip -9 ----------
    sha = hashlib.sha256()
    with open(DB_PATH, "rb") as fin, \
            gzip.GzipFile(GZ_PATH, "wb", compresslevel=9, mtime=0) as fout:
        while chunk := fin.read(4 * 1024 * 1024):
            sha.update(chunk)
            fout.write(chunk)
    gz_size = os.path.getsize(GZ_PATH)
    print(f"gzip done: {GZ_PATH}")
    print(f"  raw : {raw_size:>12,} bytes ({raw_size/1048576:.1f} MB)")
    print(f"  gzip: {gz_size:>12,} bytes ({gz_size/1048576:.1f} MB)  ratio={gz_size/raw_size*100:.1f}%")
    print(f"  sha256: {sha.hexdigest()}")


if __name__ == "__main__":
    main()
