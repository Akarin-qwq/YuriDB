#!/usr/bin/env node
/**
 * yuridb-mcp：本地 stdio MCP 服务入口。
 *
 * 启动流程：解析 DB 路径 -> 只读打开 -> R2 检查（可选，默认关闭）-> 注册六工具 ->
 * StdioServerTransport 连接。日志全部走 stderr。
 *
 * 运行：npm run build && node dist/index.js
 */
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { openDb } from "./db.js";
import { log } from "./log.js";
import { startR2Check } from "./r2check.js";
import { searchWorks, type SearchWorksParams } from "./tools/search_works.js";
import { getWorkDetail, type GetWorkDetailParams, type Section } from "./tools/get_work_detail.js";
import { searchCharacters, type SearchCharactersParams } from "./tools/search_characters.js";
import { listTags, type ListTagsParams, type TagCategory } from "./tools/list_tags.js";
import { recommendSimilar, type RecommendSimilarParams } from "./tools/recommend_similar.js";
import { getDbStats } from "./tools/get_db_stats.js";

async function main(): Promise<void> {
  const { db, path: dbPath } = openDb();

  // R2 manifest 检查：有凭据才启用，绝不阻塞/抛错
  startR2Check();

  const server = new McpServer(
    { name: "yuridb-mcp", version: "0.1.0" },
    { instructions: "YuriDB 百合作品库本地查询服务。默认只返回 purity_status='keep' 的作品。" }
  );

  // ---------- search_works ----------
  server.registerTool(
    "search_works",
    {
      title: "检索作品",
      description:
        "全文/标题关键词检索 + 多维过滤。默认 purity=keep、yuri_confidence=high+medium、按实体去重。" +
        "返回紧凑摘要（top_tags≤5、short_desc≤150字），不要期望长文。",
      inputSchema: {
        query: z.string().optional().describe("关键词，触发 FTS 契约检索（中/日/英标题与 tag）"),
        media_type: z
          .enum(["anime", "manga", "game", "vn", "light_novel", "other"])
          .optional()
          .describe("媒介类型"),
        region: z.string().optional().describe("地区（如 japan/china，按库内值）"),
        yuri_confidence: z
          .array(z.enum(["high", "medium", "low"]))
          .optional()
          .describe("百合置信度，默认 ['high','medium']"),
        tags: z.array(z.string()).optional().describe("包含 tag（normalized_tag，任一命中）"),
        exclude_tags: z.array(z.string()).optional().describe("排除 tag（normalized_tag）"),
        year_min: z.number().int().optional(),
        year_max: z.number().int().optional(),
        min_score: z.number().optional().describe("最低评分（库内 0~10 或 0~100，按源）"),
        dedupe_by_entity: z.boolean().optional().describe("按实体去重，默认 true"),
        sort_by: z.enum(["relevance", "score", "popularity", "year"]).optional().describe("默认 relevance"),
        limit: z.number().int().min(1).max(30).optional().describe("默认 10，上限 30"),
        offset: z.number().int().min(0).optional(),
      },
    },
    async (args: SearchWorksParams) => ({
      content: [{ type: "text", text: JSON.stringify(searchWorks(db, args)) }],
    })
  );

  // ---------- get_work_detail ----------
  server.registerTool(
    "get_work_detail",
    {
      title: "作品详情",
      description:
        "按 entity_id 或单源 work_id 取详情。sections 渐进展开（默认 meta+summary+tags）。" +
        "单字段超过 max_chars 会截断并加 ...[截断] 标记。",
      inputSchema: {
        id: z.string().describe("entity_id 或单源 work_id（如 bangumi:365720）"),
        sections: z
          .array(
            z.enum(["meta", "summary", "tags", "characters", "enrichments", "all_sources"])
          )
          .optional()
          .describe("默认 ['meta','summary','tags']"),
        max_chars: z.number().int().min(1).optional().describe("单字段截断阈值，默认 4000"),
      },
    },
    async (args: GetWorkDetailParams) => ({
      content: [{ type: "text", text: JSON.stringify(getWorkDetail(db, args)) }],
    })
  );

  // ---------- search_characters ----------
  server.registerTool(
    "search_characters",
    {
      title: "检索角色",
      description:
        "角色名/CV/生日等检索。默认只返回 keep 作品的角色。description 仅前 100 字。",
      inputSchema: {
        query: z.string().optional().describe("角色名（触发 characters_fts 契约检索）"),
        cv: z.string().optional().describe("声优名模糊匹配"),
        role: z.string().optional().describe("角色定位（MAIN/SUPPORTING/main/配角 等，按库内值）"),
        explicitness: z.string().optional().describe("百合明确度（明确交往/潜在恋爱/非恋爱 等）"),
        mutuality: z.string().optional().describe("相互性（双向/单向/不适用 等）"),
        birthday: z.string().optional().describe("生日 MM-DD（如 02-16）"),
        limit: z.number().int().min(1).max(50).optional().describe("默认 10"),
      },
    },
    async (args: SearchCharactersParams) => ({
      content: [{ type: "text", text: JSON.stringify(searchCharacters(db, args)) }],
    })
  );

  // ---------- list_tags ----------
  server.registerTool(
    "list_tags",
    {
      title: "Tag 词表",
      description: "按频次倒序列出 normalized_tag（默认 keep 作品面），用于筛选前确认合法 tag。",
      inputSchema: {
        category: z.enum(["general", "ending", "plot"]).optional(),
        prefix: z.string().optional().describe("前缀过滤"),
        limit: z.number().int().min(1).max(500).optional().describe("默认 50"),
      },
    },
    async (args: ListTagsParams) => ({
      content: [{ type: "text", text: JSON.stringify(listTags(db, args)) }],
    })
  );

  // ---------- recommend_similar ----------
  server.registerTool(
    "recommend_similar",
    {
      title: "相似推荐",
      description:
        "基于 normalized_tags+plot_tags 加权 Jaccard（general=1、plot=2）的相似作品推荐，" +
        "score ∈ [0,1]，默认同实体成员不参与。",
      inputSchema: {
        id: z.string().describe("entity_id 或单源 work_id"),
        limit: z.number().int().min(1).max(30).optional().describe("默认 5"),
        same_media_only: z.boolean().optional().describe("仅同媒介，默认 false"),
      },
    },
    async (args: RecommendSimilarParams) => ({
      content: [{ type: "text", text: JSON.stringify(recommendSimilar(db, args)) }],
    })
  );

  // ---------- get_db_stats ----------
  server.registerTool(
    "get_db_stats",
    {
      title: "库状态",
      description: "manifest 版本信息 + SQLite 实时分布（媒介/置信度/纯度/来源计数）。",
      inputSchema: {},
    },
    async () => ({
      content: [{ type: "text", text: JSON.stringify(getDbStats(db, dbPath)) }],
    })
  );

  const transport = new StdioServerTransport();
  await server.connect(transport);
  log(`yuridb-mcp ready (stdio), tools: 6`);
}

main().catch((e) => {
  log("fatal:", e instanceof Error ? (e.stack ?? e.message) : String(e));
  process.exit(1);
});
