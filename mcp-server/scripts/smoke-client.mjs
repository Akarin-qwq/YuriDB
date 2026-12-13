/**
 * MCP 客户端冒烟脚本：以真实 stdio 子进程方式连接 dist/index.js，
 * 实测三语检索 / 截断 / 去重 / 推荐各 1 次。
 *
 * 运行：node scripts/smoke-client.mjs（需先 npm run build）
 */
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const serverJs = path.join(here, "..", "dist", "index.js");

const short = (v) => {
  const s = typeof v === "string" ? v : JSON.stringify(v);
  return Array.from(s).length > 160 ? Array.from(s).slice(0, 160).join("") + "…" : s;
};

async function main() {
  const transport = new StdioClientTransport({ command: process.execPath, args: [serverJs] });
  const client = new Client({ name: "yuridb-smoke", version: "0.0.1" });
  await client.connect(transport);
  console.log("[1] connected (server stderr 见上方)");

  const tools = await client.listTools();
  console.log(`[2] tools: ${tools.tools.map((t) => t.name).join(", ")}`);

  const call = async (name, args) => {
    const res = await client.callTool({ name, arguments: args });
    return JSON.parse(res.content[0].text);
  };

  // 三语检索
  for (const [label, q] of [
    ["中文", "魔法少女"],
    ["日文", "やがて君になる"],
    ["英文", "citrus"],
  ]) {
    const r = await call("search_works", { query: q, limit: 3 });
    console.log(
      `[3] search_works(${label}:${q}) -> total=${r.total}, first=` +
        short({ id: r.items[0]?.id, title: r.items[0]?.title, year: r.items[0]?.year, score: r.items[0]?.score })
    );
  }

  // 截断：大 enrichments 条目 + 小 max_chars
  const det = await call("get_work_detail", {
    id: "bangumi:227043",
    sections: ["meta", "enrichments"],
    max_chars: 300,
  });
  const enrStr = JSON.stringify(det.enrichments);
  console.log(
    `[4] get_work_detail(max_chars=300) -> truncated_fields=${JSON.stringify(det._truncated_fields)}, ` +
      `enrichments 含截断标记=${enrStr.includes("...[截断]")}, 长度=${Array.from(enrStr).length}`
  );

  // 去重
  const noDedupe = await call("search_works", {
    query: "终将成为你",
    limit: 30,
    dedupe_by_entity: false,
  });
  const yesDedupe = await call("search_works", {
    query: "终将成为你",
    limit: 30,
    dedupe_by_entity: true,
  });
  console.log(
    `[5] dedupe: total(false)=${noDedupe.total} -> total(true)=${yesDedupe.total}, ` +
      `同实体 anilist:101573 命中数 ${noDedupe.items.filter((x) => x.entity_id === "anilist:101573").length} -> ` +
      `${yesDedupe.items.filter((x) => x.entity_id === "anilist:101573").length}`
  );

  // 推荐
  const sim = await call("recommend_similar", { id: "anilist:97832", limit: 3 });
  console.log(
    `[6] recommend_similar(citrus) -> ` +
      short(sim.items.map((x) => `${x.title}(${x.score}, 共${x.shared_tags}tag)`))
  );

  // 库状态
  const stats = await call("get_db_stats", {});
  console.log(
    `[7] get_db_stats -> manifest.version=${stats.manifest?.version}, works=${stats.sqlite.counts.works}, keep=${stats.sqlite.keep_counts.works}`
  );

  await client.close();
  console.log("[8] closed OK");
}

main().then(
  () => process.exit(0),
  (e) => {
    console.error("SMOKE FAILED:", e);
    process.exit(1);
  }
);
