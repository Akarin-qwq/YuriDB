/**
 * 核心查询契约测试（真实 dist/yuridb.sqlite，只读）。
 * 覆盖任务书要求的三语检索/百合命中/去重/purity/截断/双入口/推荐分数/标签频次。
 */
import { describe, it, expect } from "vitest";
import { DB_AVAILABLE, DB_PATH, getDb } from "./helpers.js";
import { ftsWorksSearch, ftsCharactersSearch, queryTokens, buildFtsMatchExpr } from "../src/query.js";
import { searchWorks } from "../src/tools/search_works.js";
import { getWorkDetail } from "../src/tools/get_work_detail.js";
import { searchCharacters, normalizeBirthday } from "../src/tools/search_characters.js";
import { listTags } from "../src/tools/list_tags.js";
import { recommendSimilar } from "../src/tools/recommend_similar.js";
import { getDbStats } from "../src/tools/get_db_stats.js";

type Db = ReturnType<typeof getDb>;
const d = () => getDb() as Db;

describe.skipIf(!DB_AVAILABLE)("query.ts: FTS 契约", () => {
  it("queryTokens：CJK 逐字、ASCII 整词序列逐字（与 split_chars 同规则）", () => {
    expect(queryTokens("魔法少女")).toEqual(["魔", "法", "少", "女"]);
    expect(queryTokens("citrus")).toEqual(["c", "i", "t", "r", "u", "s"]);
    expect(queryTokens("百合")).toEqual(["百", "合"]);
    expect(queryTokens("a b")).toEqual(["a", "b"]);
    expect(queryTokens("  ")).toEqual([]);
  });

  it("buildFtsMatchExpr：AND 连接 + 引号转义", () => {
    expect(buildFtsMatchExpr("百合")).toBe(`"百" AND "合"`);
    // 引号字面量成独立 token，FTS5 内部双写转义
    expect(buildFtsMatchExpr('a"b')).toBe(`"a" AND """" AND "b"`);
    expect(buildFtsMatchExpr(" ")).toBeNull();
  });

  it("中文 FTS（魔法少女）契约检索有结果", () => {
    const hits = ftsWorksSearch(d(), "魔法少女");
    expect(hits.length).toBeGreaterThan(0);
    // 精校后每条标题三列之一应含原文
    for (const h of hits.slice(0, 5)) {
      const hay = [h.title, h.title_original, h.title_en]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      expect(hay).toContain("魔法少女");
    }
  });

  it("日文 FTS（やがて君になる）有结果且首条合理", () => {
    const hits = ftsWorksSearch(d(), "やがて君になる");
    expect(hits.length).toBeGreaterThan(0);
    const first = hits[0];
    const hay = [first.title, first.title_original, first.title_en]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    expect(hay).toContain("やがて君になる");
  });

  it("英文 FTS（citrus）有结果且首条合理", () => {
    const hits = ftsWorksSearch(d(), "citrus");
    expect(hits.length).toBeGreaterThan(0);
    const hay = [hits[0].title, hits[0].title_original, hits[0].title_en]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    expect(hay).toContain("citrus");
  });

  it("「百合」二字查询命中（契约关键场景）", () => {
    const hits = ftsWorksSearch(d(), "百合");
    expect(hits.length).toBeGreaterThan(0);
  });

  it("characters FTS（七海灯子）有结果", () => {
    const hits = ftsCharactersSearch(d(), "七海灯子");
    expect(hits.length).toBeGreaterThan(0);
    expect(hits[0].name).toContain("七海灯子");
  });
});

describe.skipIf(!DB_AVAILABLE)("search_works", () => {
  it("中文关键词返回紧凑摘要结构，top_tags≤5、short_desc≤150字", () => {
    const r = searchWorks(d(), { query: "魔法少女", limit: 5 });
    expect(r.items.length).toBeGreaterThan(0);
    expect(r.items.length).toBeLessThanOrEqual(5);
    for (const it of r.items) {
      expect(it).toHaveProperty("entity_id");
      expect(it).toHaveProperty("id");
      expect(it.top_tags.length).toBeLessThanOrEqual(5);
      if (it.short_desc) {
        expect(Array.from(it.short_desc).length).toBeLessThanOrEqual(153); // 150+省略号
      }
      expect(it).not.toHaveProperty("raw_json");
      expect(it).not.toHaveProperty("description");
    }
  });

  it("「百合」查询经 searchWorks（FTS+精校）命中且默认只含 keep", () => {
    const r = searchWorks(d(), { query: "百合", limit: 30 });
    expect(r.items.length).toBeGreaterThan(0);
    for (const it of r.items) {
      // searchWorks 的结构化过滤对 FTS 候选同样生效
      const row = d()
        .prepare(`SELECT yuri_confidence, purity_status FROM works WHERE id = ?`)
        .get(it.id) as { yuri_confidence: string; purity_status: string };
      expect(row.purity_status).toBe("keep");
      expect(["high", "medium"]).toContain(row.yuri_confidence);
    }
  });

  it("日文关键词（やがて君になる）返回结果且首条含关键词", () => {
    const r = searchWorks(d(), { query: "やがて君になる", limit: 5 });
    expect(r.items.length).toBeGreaterThan(0);
    const w = d()
      .prepare(`SELECT title, title_original, title_en FROM works WHERE id = ?`)
      .get(r.items[0].id) as { title: string; title_original: string; title_en: string };
    const hay = [w.title, w.title_original, w.title_en].filter(Boolean).join(" ");
    expect(hay).toContain("やがて君になる");
  });

  it("英文关键词（citrus）返回结果", () => {
    const r = searchWorks(d(), { query: "citrus", limit: 5 });
    expect(r.items.length).toBeGreaterThan(0);
  });

  it("dedupe_by_entity=true 时无同实体重复；=false 时可重复", () => {
    // 确定性场景：「终将成为你」实体 anilist:101573 有 3 个 keep/high 成员，≥2 个标题含原文
    const q = "终将成为你";
    const eid = "anilist:101573";
    const noDedupe = searchWorks(d(), { query: q, limit: 30, dedupe_by_entity: false });
    const yesDedupe = searchWorks(d(), { query: q, limit: 30, dedupe_by_entity: true });
    const nNo = noDedupe.items.filter((x) => x.entity_id === eid).length;
    const nYes = yesDedupe.items.filter((x) => x.entity_id === eid).length;
    expect(nNo).toBeGreaterThanOrEqual(2); // 未去重：同实体多源同时出现
    expect(nYes).toBe(1); // 去重后只剩一条
    expect(yesDedupe.total).toBeLessThan(noDedupe.total);
    // 去重结果面无任何重复实体
    const seen = new Set<string>();
    for (const it of yesDedupe.items) {
      if (it.entity_id) {
        expect(seen.has(it.entity_id)).toBe(false);
        seen.add(it.entity_id);
      }
    }
  });

  it("purity 默认过滤：excluded 作品不出现", () => {
    // vndb:v16266 (Rondo Duo) 是 excluded，其标题查询不应出现在默认面
    const r = searchWorks(d(), { query: "Rondo Duo", limit: 30 });
    // FTS 契约可能命中（works_fts 全量入库），但结构化过滤必须把 excluded 滤掉
    expect(r.items).toHaveLength(0);
    // 而放宽 purity 语义不存在于参数面——直接 DB 层确认该作品确实 excluded
    const row = d()
      .prepare(`SELECT purity_status FROM works WHERE id = 'vndb:v16266'`)
      .get() as { purity_status: string };
    expect(row.purity_status).toBe("excluded");
  });

  it("结构化过滤：media_type + year 区间 + exclude_tags 生效", () => {
    const r = searchWorks(d(), {
      media_type: "anime",
      year_min: 2010,
      year_max: 2020,
      limit: 30,
    });
    expect(r.items.length).toBeGreaterThan(0);
    for (const it of r.items) {
      expect(it.media_type).toBe("anime");
      expect(it.year).not.toBeNull();
      expect(it.year! >= 2010 && it.year! <= 2020).toBe(true);
    }
    const r2 = searchWorks(d(), { tags: ["百合"], exclude_tags: ["百合"], limit: 5 });
    expect(r2.items).toHaveLength(0); // 含又排除同一 tag -> 空
  });

  it("limit 上限 30、offset 翻页不重叠", () => {
    const p1 = searchWorks(d(), { limit: 30, offset: 0, sort_by: "score" });
    expect(p1.items.length).toBeLessThanOrEqual(30);
    const p2 = searchWorks(d(), { limit: 30, offset: 30, sort_by: "score" });
    const ids1 = new Set(p1.items.map((x) => x.id));
    for (const x of p2.items) expect(ids1.has(x.id)).toBe(false);
  });
});

describe.skipIf(!DB_AVAILABLE)("get_work_detail", () => {
  it("entity_id 与 work_id 双入口解析到同一实体", () => {
    const byEnt = getWorkDetail(d(), { id: "anilist:101573", sections: ["meta"] });
    const byWork = getWorkDetail(d(), { id: "yuri-archive:yagate_kimi_ni_naru_tv_2018", sections: ["meta"] });
    expect(byEnt).not.toBeNull();
    expect(byWork).not.toBeNull();
    expect(byEnt!.resolved.entity_id).toBe("anilist:101573");
    expect(byWork!.resolved.entity_id).toBe("anilist:101573");
    const entIds = byEnt!.resolved.members.map((m) => m.id);
    expect(entIds).toContain("yuri-archive:yagate_kimi_ni_naru_tv_2018");
  });

  it("未知 id 返回 null", () => {
    expect(getWorkDetail(d(), { id: "bangumi:not_exist_999999" })).toBeNull();
  });

  it("大条目截断：max_chars 生效且带 ...[截断] 标记", () => {
    // 库内 raw_json 最大条目 bangumi:227043（17.8KB，enrichments 字段为主体）
    const r = getWorkDetail(d(), {
      id: "bangumi:227043",
      sections: ["meta", "summary", "tags", "enrichments"],
      max_chars: 500,
    });
    expect(r).not.toBeNull();
    const enrText = JSON.stringify(r!.enrichments);
    expect(enrText).toContain("...[截断]");
    expect(enrText.length).toBeLessThan(900); // 500 + JSON 转义/引号余量
    expect(r!._truncated_fields?.length ?? 0).toBeGreaterThan(0);
    // 默认 max_chars=4000 时 summary 一般不截断
    const r2 = getWorkDetail(d(), { id: "bangumi:227043", sections: ["summary"] });
    expect(r2!.summary === null || !r2!.summary!.includes("...[截断]")).toBe(true);
  });

  it("sections=all_sources 聚合多源成员并标注 source", () => {
    const r = getWorkDetail(d(), {
      id: "anilist:101573",
      sections: ["all_sources", "meta"],
    });
    expect(r!.all_sources!.length).toBeGreaterThanOrEqual(2);
    const sources = r!.all_sources!.map((s) => s.source);
    expect(sources).toContain("yuri-archive");
    expect(sources).toContain("anilist");
  });

  it("tags section 聚合实体成员 tag 且不含重复", () => {
    const r = getWorkDetail(d(), { id: "anilist:101573", sections: ["tags"] });
    const all = [...r!.tags!.general, ...r!.tags!.ending, ...r!.tags!.plot];
    expect(new Set(all).size).toBe(all.length); // 聚合去重
    expect(all.length).toBeGreaterThan(0);
  });
});

describe.skipIf(!DB_AVAILABLE)("search_characters", () => {
  it("角色名检索：返回所属作品且只含 keep 作品角色", () => {
    const r = searchCharacters(d(), { query: "七海灯子", limit: 5 });
    expect(r.items.length).toBeGreaterThan(0);
    const hit = r.items[0];
    expect(hit.work_title).toBeTruthy();
    expect(hit.work_id).toBeTruthy();
    const w = d()
      .prepare(`SELECT purity_status FROM works WHERE id = ?`)
      .get(hit.work_id) as { purity_status: string };
    expect(w.purity_status).toBe("keep");
  });

  it("cv 模糊 + birthday MM-DD 过滤", () => {
    expect(normalizeBirthday("3-4")).toBe("03-04");
    expect(normalizeBirthday("1999-03-04")).toBe("03-04");
    expect(normalizeBirthday("13-40")).toBeNull();
    const r = searchCharacters(d(), { cv: "寿美菜子", limit: 10 });
    expect(r.items.length).toBeGreaterThan(0);
    expect(r.items[0].cv).toContain("寿美菜子");
  });

  it("description 截到 100 字内", () => {
    const r = searchCharacters(d(), { query: "七海灯子", limit: 10 });
    for (const it of r.items) {
      if (it.description) expect(Array.from(it.description).length).toBeLessThanOrEqual(103);
    }
  });
});

describe.skipIf(!DB_AVAILABLE)("list_tags", () => {
  it("频次倒序 + category/prefix 过滤", () => {
    const tags = listTags(d(), { limit: 50 });
    expect(tags.length).toBeGreaterThan(0);
    for (let i = 1; i < tags.length; i++) {
      expect(tags[i - 1].count).toBeGreaterThanOrEqual(tags[i].count);
    }
    expect(tags[0].normalized_tag).toBe("百合"); // 全库最高频
    const plotOnly = listTags(d(), { category: "plot", limit: 20 });
    for (const t of plotOnly) expect(t.tag_kind).toBe("plot");
    const prefixed = listTags(d(), { prefix: "百合", limit: 10 });
    for (const t of prefixed) expect(t.normalized_tag.startsWith("百合")).toBe(true);
  });
});

describe.skipIf(!DB_AVAILABLE)("recommend_similar", () => {
  it("分数范围 [0,1]、排序正确、不含同实体成员", () => {
    const r = recommendSimilar(d(), { id: "anilist:97832", limit: 5 }); // citrus
    expect(r).not.toBeNull();
    expect(r!.items.length).toBeGreaterThan(0);
    for (let i = 1; i < r!.items.length; i++) {
      expect(r!.items[i - 1].score).toBeGreaterThanOrEqual(r!.items[i].score);
    }
    for (const it of r!.items) {
      expect(it.score).toBeGreaterThan(0);
      expect(it.score).toBeLessThanOrEqual(1);
      expect(it.shared_tags).toBeGreaterThan(0);
    }
    // 同实体（citrus 的 entity anilist:97832 成员）不出现
    const entityWorks = d()
      .prepare(`SELECT id FROM works WHERE entity_id = ?`)
      .all("anilist:97832") as { id: string }[];
    const ids = new Set(entityWorks.map((w) => w.id));
    for (const it of r!.items) expect(ids.has(it.id)).toBe(false);
  });

  it("same_media_only=true 时全为同媒介", () => {
    const r = recommendSimilar(d(), { id: "anilist:97832", limit: 10, same_media_only: true });
    expect(r!.items.length).toBeGreaterThan(0);
    for (const it of r!.items) {
      const w = d()
        .prepare(`SELECT media_type FROM works WHERE id = ?`)
        .get(it.id) as { media_type: string };
      expect(w.media_type).toBe(r!.target.media_type);
    }
  });
});

describe.skipIf(!DB_AVAILABLE)("get_db_stats", () => {
  it("manifest + 实时分布，counts 与已知构建数一致", () => {
    const s = getDbStats(d(), DB_PATH);
    expect(s.manifest).not.toBeNull();
    expect((s.manifest as { counts?: { works?: number } }).counts?.works).toBe(14270);
    expect(s.sqlite.counts.works).toBe(14270);
    expect(s.sqlite.by_purity_status["keep"]).toBe(12070);
    expect(s.sqlite.by_purity_status["excluded"]).toBe(1450);
    expect(s.sqlite.keep_counts.works).toBe(12070);
    const mediaSum = Object.values(s.sqlite.by_media_type).reduce((a, b) => a + b, 0);
    expect(mediaSum).toBe(14270);
    expect(Object.keys(s.sqlite.by_source)).toContain("bangumi");
  });
});
