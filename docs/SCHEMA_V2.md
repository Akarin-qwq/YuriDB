# Schema v2（目标版）

> **⚠ 本文档为目标 Schema（v2）**，用于落定重构决策、指导后续迁移。v1 主语料（`data/corpus/works.jsonl`）已迁移至 `data/canonical/works.jsonl`；本仓库 git 不存数据本体，留档见 Release `v0.1-schema-archive`。

## 统一 schema v2（works.jsonl 每行，目标态）

```jsonc
{
  "id": "vndb:v3144 | anilist:12345 | bangumi:12345 | cngal:24 | yuri-archive:slug",
  "source": "vndb | anilist | bangumi | cngal | yuri_archive",
  "media_type": "vn | anime | manga | light_novel | game | other",   // 严格 6 值枚举（决策A）
  "media_type_v1": "book | cn_galgame | archive_* | ...",            // 迁移追溯字段
  "region": "CN",                    // 可选，目前仅 CnGal 条目设置（决策A）
  "title": "主标题（中文优先）", "title_original": "原文名", "title_en": "英文名",
  "year": 2020, "score": 8.1, "votes": 678, "popularity": 1234,
  "tags": ["百合", "..."], "description": "简介（去 HTML/BBCode）", "urls": ["来源页"],

  "yuri_confidence": "high | medium | low",   // 统一枚举（决策B）
  "yuri_signal": { /* 源内原始依据，结构按 source 定（决策B） */ },

  "characters": [
    {
      "name": "角色名", "original": "中文名/原文名",
      "role": "main|primary|side|appears (VNDB) / 主角|配角|客串 (Bangumi) / MAIN|SUPPORTING (AniList)",
      "cv": "中文配音演员 (仅 CnGal)", "description": "角色描述",
      "position": "主线|副线", "explicitness": "恋爱|非恋爱", "mutuality": "双向|单向"  // 仅 yuri-archive
    }
  ],

  "ending_tags": ["Bad Ending(s)", "Only Good Endings", "Multiple Endings"],
  "plot_tags": ["All-girls School", "Assassin Heroine"],
  "full_description": "VNDB 完整故事简介（未截断，去 BBCode）",
  "summary": "Bangumi 中文简介",
  "infobox": [{"key": "中文名", "value": "..."}],
  "format": "TV|MANGA|NOVEL|artbook|doujinshi|tv_anime|...", "episodes": 12, "chapters": 50,
  "main_page": "CnGal 长文剧情介绍", "production_groups": ["白露社"],

  "enrichments": {                    // 增补层命名空间（决策C）
    "moegirl":   { "chars": [...]|null, "plot": "...", "url": "..." },
    "wikipedia": { "title": "...", "extract": "...", "url": "..." }
  }
}
```

---

## 决策A — media_type 收敛

枚举从 v1 的松散集合（`book` / `cn_galgame` / `archive_*`）收敛为**严格 6 值**，细分一律落 `format`：

| 枚举值 | 含义 |
|---|---|
| `vn` | 视觉小说 / galgame |
| `anime` | 动画（TV / OVA / 剧场 / Web） |
| `manga` | 漫画 |
| `light_novel` | 轻小说 / 小说 |
| `game` | 非 VN 类游戏 |
| `other` | 其余（画集、同人志、MV、无法判定的书类等） |

### 各源映射规则（v2）

| 源 | v1 现值 | v2 media_type | 附加字段 |
|---|---|---|---|
| vndb | `vn` | `vn` | 不变 |
| anilist | `anime` / `manga` / `light_novel` | 同名 | 不变 |
| bangumi | `anime` / `game` | 同名 | 不变 |
| bangumi | `book` | **按 platform 细分**（见下表） | `format` 记细分 |
| cngal | `cn_galgame` | **`vn`** | `region: "CN"` |
| yuri-archive | `archive_*` | **`anime`** | `format` 记原类型（去 `archive_` 前缀）；`archive_music_video` → `other` + `format: "music_video"` |

### bangumi book 细分表

platform 取自 Bangumi 官方 dump `subject.jsonlines` 顶层整型字段，映射缓存 `data/raw/bgm_archive/book_platform.json`（由 `pipeline/transform/v2_bgm_book_platform.py` 生成）：

| platform | 含义 | v2 media_type | format |
|---|---|---|---|
| 1001 | 漫画 | `manga` | — |
| 1002 | 小说/轻小说 | `light_novel` | — |
| 1003 | 画集 | `other` | `"artbook"` |
| 1006 | 同人志 | `other` | `"doujinshi"` |
| 4001 | 游戏 | `game` | — |
| 0 / 缺失 / 其他值 | unknown | `other` | — |

实测分布（2026-12，5465 条 bangumi book）：manga 4332 · light_novel 1087 · artbook 25 · doujinshi 10 · unknown 10 · dump 缺失 1。

### id 稳定性约定

- `id` = `<source>:<native_id>`，**一经生成永不改写、永不复用**，跨重建 / 迁移 / 拆库保持不变；
- 分源层内的**源站原生 id 一律不动**，不做重排 / 重编号；
- 跨源指向同一作品的互链，未来以可选 `xref` 数组记录，**不以改 id 为代价**；
- 拆库（by_source / by_type）只是同一 id 的物理分布变化，id 语义不变。

---

## 决策B — yuri_confidence 分级

```jsonc
"yuri_confidence": "high | medium | low",
"yuri_signal": { /* 源内原始依据 */ }
```

- 统一枚举 `high / medium / low`；**low 条目只降级不隔离**——保留在语料中，靠 `yuri_confidence` 过滤，不删除、不另存。
- `yuri_signal` 保留源内原始依据（票数 / tag 权重 / 关系对计数），规则升级时**无需重抓数据即可重算** confidence。
- confidence 由各源规则从 `yuri_signal` 推导，跨源不做归一换算。

### 分源规则表

| 源 | yuri_signal 结构 | high | medium | low |
|---|---|---|---|---|
| bangumi | `{"yuri_tag_votes": N}` | **≥ 20** | **5–19** | **1–4**（含 0 / 缺失） |
| vndb | `{"g97": rating, "g1986": rating}`（tag **id** 匹配：g97 = Girl x Girl Romance；g1986 = **Girl x Girl Romance Only**；rating 取 tag rating，缺失不写键） | 有 **g1986** | 仅 **g97** | 两通道皆无 |
| anilist | `{"yuri_tag_rank": N}`（Yuri tag rank，0–100） | ≥ 80 | 60–79 | < 60（含仅凭 genres 收录） |
| yuri-archive | `{"pairs_total": N, "pairs_romantic": N, "pairs_mutual": N, "pairs_main": N}`（characters 关系对计数；romantic = explicitness ∈ {明确交往, 明确欲望}） | 主线 + 恋爱 + 双向齐备 | 有恋爱对（其余组合） | 仅非恋爱对 |
| cngal | `{"basis": "GL_tag"}` | 全部（默认 high） | — | — |

> Bangumi 的 20/5/1 阈值为已拍板决策；AniList 的 80/60 档位为 v2 初版拟定值（可后续微调，不动 `yuri_signal`）。

---

## 决策C — enrichments 增补层

百科类增补字段从顶层收进命名空间，**与主记录弱耦合**：缺失不阻塞、按 id join；新百科类源一律开新命名空间。

```jsonc
"enrichments": {
  "moegirl":   { "chars": [...]|null, "plot": "...", "url": "https://zh.moegirl.org.cn/..." },
  "wikipedia": { "title": "...", "extract": "...", "url": "https://zh.wikipedia.org/..." }
}
```

| v1 字段 | v2 位置 |
|---|---|
| `moegirl_chars` | `enrichments.moegirl.chars` |
| `moegirl_plot` | `enrichments.moegirl.plot` |
| `moegirl_url` | `enrichments.moegirl.url` |
| `wiki_extract` | `enrichments.wikipedia.extract` |
| `wiki_url` | `enrichments.wikipedia.url` |
| `wiki_title` | `enrichments.wikipedia.title` |

源本体字段（Bangumi `infobox`、CnGal `main_page` / `production_groups`）属源数据，保持顶层不动。

---

## 决策D — 三层目录

```text
data/
  raw/            # 原始抓取缓存（不入 git，可重抓）
  canonical/      # 层3：统一 schema v2 主语料（works.jsonl），id 唯一键的唯一权威源（不入 git）
  by_source/      # 层1：按源分库 —— vndb / anilist / bangumi / cngal / yuri-archive 各一 .jsonl（不入 git）
  by_type/        # 层2：按媒介分库 —— vn / anime / manga / light_novel / game / other 各一 .jsonl（不入 git）
  corpus/         # v1 遗留：works.jsonl + stats.json（保留只读，待未来退役）
  enrichments/    # 规划中：moegirl / wikipedia 独立文件按 id join
```

- `by_source` 保留各源全字段；`by_type` 是 canonical 按 `media_type` 的物理视图；二者皆可从 canonical 随时重建。
- 语料本体不入 git（体积原因），永久快照见 GitHub Release `v0.1-schema-archive`。

---

## 清洗规则（v2 迁移时执行）

| 项 | 规则 | 实测 |
|---|---|---|
| VNDB BBCode | description/full_description 去 `[url=...]`、`[/xx]` 及末尾悬挂 `[url=` | 254 条 |
| Bangumi score==0 | → `null`（未评分不伪造 0 分） | 733 条 |
| Bangumi 数字 role | 1→`主角`，4→`客串`（Bangumi character type 语义） | 375 条 |
| enrichments 迁移 | moegirl_*/wiki_* 顶层键 → 命名空间 | 2003 条 |

---

## v2 目标示例

```jsonc
// bangumi:561342（v1 为 media_type=book → v2 细分）
{
  "id": "bangumi:561342", "source": "bangumi",
  "media_type": "manga",                      // platform=1001 → manga
  "media_type_v1": "book",
  "yuri_confidence": "high",                  // yuri_tag_votes ≥ 20
  "yuri_signal": { "yuri_tag_votes": 42 },
  "title": "...", "summary": "...", ...
}

// cngal:24（v1 为 media_type=cn_galgame → v2 并入 vn）
{
  "id": "cngal:24", "source": "cngal",
  "media_type": "vn", "region": "CN",
  "yuri_confidence": "high",
  "yuri_signal": { "basis": "GL_tag" },
  "main_page": "...", "production_groups": ["白露社"], ...
}

// vndb:v19273
{
  "id": "vndb:v19273", "source": "vndb", "media_type": "vn",
  "yuri_confidence": "high",                  // 命中 g1986 通道
  "yuri_signal": { "g97": 0.897, "g1986": 2.625 },
  ...
}
```
