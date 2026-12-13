# MCP_SPEC — yuridb-mcp（Phase 3 第一版）

本地 stdio MCP 服务：直接读 `dist/yuridb.sqlite`（只读），不依赖 R2/网络。

## 启动

```bash
cd mcp-server
npm install --include=dev   # 全局 NODE_ENV=production 时必须显式 --include=dev
npm run build               # tsc -> dist/
node dist/index.js          # stdio 运行；stdin 空闲不退出
# 或全局软链：npm link 后 `yuridb-mcp`
```

MCP 客户端配置示例（claude_desktop_config.json / 其他客户端）：

```json
{
  "mcpServers": {
    "yuridb": {
      "command": "node",
      "args": ["D:/workspace/YuriDB/mcp-server/dist/index.js"]
    }
  }
}
```

### 环境变量

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `YURIDB_DB` | sqlite 路径 | 向上探测 `<仓库根>/dist/yuridb.sqlite` |
| `YURIDB_ROOT` | 显式仓库根（在该目录下找 `dist/yuridb.sqlite`） | 自动探测 |
| `YURIDB_R2_ACCOUNT_ID` / `YURIDB_R2_ACCESS_KEY_ID` / `YURIDB_R2_SECRET_ACCESS_KEY` / `YURIDB_R2_BUCKET` | 四者齐全才启用 R2 manifest 版本检查（仅提示，不自动下载） | 缺任一即 `"R2 check disabled"`，不阻塞 |

日志一律走 stderr；stdout 只承载 MCP 协议帧。

## 查询契约（与 pipeline/build/build_sqlite.py 头部注释一致）

- FTS 粗筛：查询词按字拆成单字 token AND 连接（`魔法少女` -> `"魔" AND "法" AND "少" AND "女"`），
  命中候选后用标题列 `LIKE '%query%'` 精校；`<2 字符` 直接 LIKE。
  注：`works_fts` tokenize='unicode61' 实测把 ASCII 词也拆成单字（与 split_chars 一致），故英文同样逐字。
- 默认查询面：`purity_status='keep'`；`yuri_confidence ∈ {high, medium}`（可显式放宽）。
- 默认按 `entity_id` 去重（每实体一条，取排序最前）。
- FTS 为 detail=none，`bm25()/rank` 恒 0 无区分度；`sort_by=relevance` 退化为 score 降序
  （popularity/year 作 tie-break）。

## 工具契约

### search_works

参数：`query`、`media_type`(anime|manga|game|vn|light_novel|other)、`region`、
`yuri_confidence[]`、`tags[]`/`exclude_tags[]`(normalized_tag)、`year_min/max`、`min_score`、
`dedupe_by_entity`(默认 true)、`sort_by`(relevance|score|popularity|year)、
`limit`(默认 10，上限 30)、`offset`。

返回 `{total, items[]}`；item 字段：`entity_id, id, title, media_type, year, score,
yuri_confidence, top_tags(≤5), short_desc(≤150字), sources(实体级来源列表), cover_url`。

### get_work_detail

参数：`id`（entity_id 或单源 work_id 双入口）、`sections`（默认
`["meta","summary","tags"]`；可选 `"characters","enrichments","all_sources"`）、
`max_chars`（默认 4000，单字段截断加 `...[截断]`，`_truncated_fields` 列出被截字段）。

meta 含四标题/年份/评分/置信度/纯度/来源/封面。enrichments 截断后为带标记的字符串
（JSON 已不完整不再还原为对象）。

### search_characters

参数：`query`(角色名)、`cv`、`role`、`explicitness`、`mutuality`、`birthday`(MM-DD，
兼容 M-D / YYYY-MM-DD)、`limit`(默认 10)。**join keep 作品面**，description 截前 100 字。
返回 `work_id/entity_id/work_title/name/original/role/cv/birthday/description`。

### list_tags

参数：`category`(general|ending|plot)、`prefix`、`limit`(默认 50)。
从 work_tags 聚合频次倒序（keep 面）。

### recommend_similar

参数：`id`、`limit`(默认 5)、`same_media_only`(默认 false)。
加权 Jaccard：normalized_tag 权重 1、plot_tag 权重 2（同 tag 多 kind 取最大权重）。
score ∈ [0,1]；同实体成员排除；返回 `{id, entity_id, title, score, shared_tags, cover_url}`。

### get_db_stats

返回 `dist/manifest.json`（存在时）+ SQLite 实时分布
（counts / by_media_type / by_yuri_confidence / by_purity_status / by_source / keep_counts）。

## 测试

```bash
npm test    # vitest，真实 dist/yuridb.sqlite 只读夹具；无库环境自动跳过
```

冒烟（真实 stdio 客户端走完整协议）：`node scripts/smoke-client.mjs`
