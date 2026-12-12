# YuriDB — 百合作品语料库

为 LLM（百合游戏向创作/分析）收集的百合作品数据库：**14,270 部作品、49,872 条角色档案**，覆盖 galgame、动画、漫画、轻小说、国产 galgame。Schema v2 统一清洗分级 + 跨源实体对齐，规范见 [docs/SCHEMA_V2.md](docs/SCHEMA_V2.md)。

> **语料本体不入 git**（体积原因），永久快照见 [Release v0.1-schema-archive](https://github.com/Akarin-qwq/YuriDB/releases/tag/v0.1-schema-archive)；clone 后按下方「重建 / 更新」从 raw 缓存重建，或直接下载 Release。

## 数据源

| 源 | 覆盖 | 数量 | 说明 |
|---|---|---|---|
| [VNDB](https://api.vndb.org/kana) | galgame / VN | 2440 | tag `g97 Girl x Girl Romance` **全量** + `g1986 Romance Only`；角色表（main/primary/side/appears）+ 完整 tag 体系 + 多语言 titles/extlinks |
| [AniList](https://graphql.anilist.co) | 动画 / 漫画 / 轻小说 | 877 + 2000 + 179 | Yuri tag 全量（按热度），带 15 人主演角色表 |
| [Bangumi 官方 Archive](https://github.com/bangumi/Archive) | 书 / 动画 / 游戏 | 7893 | **百合 tag 全量**（书籍 5461 / 动画 1127 / 游戏 1251），中文名+简介+中文角色档案+`yuri_tag_votes` 百合票数 |
| [CnGal](https://www.cngal.org) | 国产 galgame | 112 | 百合题材（GL）标签全量：中文名+剧情长文+角色档案（**含中文 CV**）+制作组 |
| [yuri-classification-archive](https://github.com/L-M-Sherlock/yuri-classification-archive) | 全媒介 | 823 | 社区维护的女女关系分类档案：主线/副线、恋爱明确度、单向/双向 |
| [中文维基百科](https://zh.wikipedia.org) | 动画 / 漫画 | 988 | 中文摘要+剧情段落（≤6000 字，入 enrichments.wikipedia） |
| 萌娘百科（历史缓存） | 全媒介 | 632 | moegirl_chars/moegirl_plot（入 enrichments.moegirl，源当前不可达） |

## 快速上手

```python
import json

# v2 主语料（media_type 六值枚举 + yuri_confidence 分级 + enrichments 命名空间）
works = [json.loads(l) for l in open("data/canonical/works.jsonl", encoding="utf-8")]

# 高纯度核心集（high 置信）
core = [w for w in works if w["yuri_confidence"] == "high"]

# 按百合浓度排序的国产 galgame（v2 已并入 vn，region=CN 区分）
cn = sorted((w for w in works if w.get("region") == "CN"),
            key=lambda w: len(w.get("characters") or []), reverse=True)

# 有 BE 标注的 galgame
be = [w for w in works if w["media_type"] == "vn" and any("Bad Ending" in t for t in w.get("ending_tags", []))]

# 跨源融合实体（同一作品的多源 id 聚合；误合并候选见 entities_review.jsonl）
entities = [json.loads(l) for l in open("data/canonical/entities.jsonl", encoding="utf-8")]
```

## 统一 schema v2（详见 [docs/SCHEMA_V2.md](docs/SCHEMA_V2.md)）

```jsonc
{
  "id": "vndb:v3144 | anilist:12345 | bangumi:12345 | cngal:24 | yuri-archive:slug",
  "source": "vndb | anilist | bangumi | cngal | yuri-archive",
  "media_type": "vn | anime | manga | light_novel | game | other",  // 严格 6 值枚举
  "region": "CN",                    // 可选（目前仅 CnGal）
  "yuri_confidence": "high | medium | low",   // 分源规则分级，只降级不隔离
  "yuri_signal": { /* 源内原始依据：票数/tag权重/关系对计数 */ },
  "enrichments": { "moegirl": {...}|null, "wikipedia": {...}|null },

  "characters": [ { "name": "...", "role": "...", "cv": "中文CV(仅CnGal)",
                    "position": "主线|副线", "explicitness": "...", "mutuality": "..." } ],

  "ending_tags": [...], "plot_tags": [...],
  "full_description": "VNDB 完整简介（去 BBCode）",
  "main_page": "CnGal 长文剧情", "production_groups": [...],
  "format": "tv|ova|artbook|...", "episodes": 12, "chapters": 50
}
```

## 覆盖统计（自动生成：`python pipeline/transform/v2_stats.py`）

| 维度 | 数量 |
|---|---|
| 作品总数 | 14270 |
| 含角色档案 | 5718 部 / 49872 条角色 |
| 百合置信 high | 4517 部（medium 3926 / low 5827，只降级不隔离） |
| 中文剧情资料（维基/CnGal/Bangumi） | ~10000 部 |
| 增补层记录（moegirl/wikipedia） | 2003 部 |
| 跨源融合实体（高置信） | 1970 组 / 关联 5571 条（另有 612 组待人工复核） |

按媒介：VN 2552（含 CnGal 112）· 动画 2854 · 漫画 6278 · 轻小说 1266 · 游戏 1270 · 其他 50

## 目录结构

```text
pipeline/
  collect/                    数据采集与增补抓取脚本（断点续跑 + 重试）
  transform/                  清洗、分级、实体对齐、统计
  legacy/                     v1 历史脚本归档（add_*/merge_*/moegirl/corpus）
docs/SCHEMA_V2.md            目标 Schema 规范（v2）
data/raw/                    原始抓取缓存（不入 git，可重抓）
data/canonical/
  works.jsonl                v2 主语料（14,270 条，每源每作品一条）
  entities.jsonl             跨源融合实体表（高置信，链接式融合）
  entities_review.jsonl      复核队列（年份冲突/同源撞键，人工抽查用）
  stats.json                 统计（v2_stats.py 自动生成）
data/by_source/              按源分库 ×5（canonical 的物理视图）
data/by_type/                按媒介分库 ×6（canonical 的物理视图）
data/corpus/                 v1 遗留（只读，待退役）
```

**id 稳定性**：`<source>:<native_id>` 一经生成永不改写、永不复用；跨源互链见 `entities.jsonl` 的 `source_ids`。

## 已知边界

- **结局（BE/HE/TE）来自 VNDB tag 体系**，是社区标注而非官方结局清单；动漫/漫画剧情走向看 enrichments.wikipedia。
- **跨源去重为链接式融合**：works.jsonl 不合并，误合并候选集中在 `entities_review.jsonl`（612 组：same_source_multi 505 / year_conflict 107），人工确认后再升级为实体。
- AniList 分级档位（rank ≥80 / 60）为拟定值，规则调整只动 `yuri_signal` 推导，无需重爬。
- CnGal 条目仅 42/112 有完整角色表，无评分数据。
- `characters` 描述可能含剧透（源站如此），使用时注意。

## 重建 / 更新（v2 流水线）

```sh
# 采集（raw 缓存层）
python pipeline/collect/collect_vndb_full.py both     # VNDB g97+g1986 全量
python pipeline/collect/collect_anilist_deep.py       # AniList 全量（带角色）
python pipeline/collect/enrich_vndb.py                # 每部 VN 角色表（断点续跑）
python pipeline/collect/enrich_wikipedia.py 500       # 中文维基摘要
python pipeline/collect/collect_bgm_archive.py        # Bangumi 官方 dump -> 百合条目+角色
python pipeline/collect/collect_cngal.py              # CnGal 百合题材全量
python pipeline/collect/collect_birthdays.py both     # 角色生日
# v2 增补与融合
python pipeline/transform/v2_bgm_book_platform.py     # Bangumi book platform 细分映射（本地 dump）
python pipeline/transform/v2_collect_vndb_titles.py   # VNDB 多语言标题/外链补抓
python pipeline/transform/v2_fetch_vndb_tags.py       # VNDB tag rating 补抓（分级）
python pipeline/transform/v2_fetch_anilist_tags.py    # AniList tag rank 补抓（分级）
# 清洗分级 + 拆库 + 实体对齐 + 统计
python pipeline/transform/v2_normalize.py             # -> data/canonical/ + by_source/ + by_type/
python pipeline/transform/v2_entity_resolve.py        # -> entities.jsonl + entities_review.jsonl
python pipeline/transform/v2_stats.py                 # -> stats.json
```

## 数据来源与许可

各源数据版权归原站：VNDB (CC BY-NC-SA)、AniList (TOU)、Bangumi Archive (CC BY-NC-ND)、CnGal (CC BY-NC-SA)、Wikipedia (CC BY-SA)、yuri-classification-archive (见其 LICENSE)。本仓库仅作研究/语料聚合使用，请遵循各源许可。
