# YuriDB 流水线入口（Gemini 演进方案 Phase 1 + Phase 2）
# 顺序依据 README「重建 / 更新（v2 流水线）」段落

PY := python
COLLECT := pipeline/collect
TRANSFORM := pipeline/transform
BUILD := pipeline/build

# README「重建 / 更新」全链路：采集层 -> v2 增补层 -> 清洗融合层
.PHONY: update
update:
	$(PY) $(COLLECT)/collect_vndb_full.py both
	$(PY) $(COLLECT)/collect_anilist_deep.py
	$(PY) $(COLLECT)/enrich_vndb.py
	$(PY) $(COLLECT)/enrich_wikipedia.py 500
	$(PY) $(COLLECT)/collect_bgm_archive.py
	$(PY) $(COLLECT)/collect_cngal.py
	$(PY) $(COLLECT)/collect_birthdays.py both
	$(PY) $(TRANSFORM)/v2_bgm_book_platform.py
	$(PY) $(TRANSFORM)/v2_collect_vndb_titles.py
	$(PY) $(TRANSFORM)/v2_fetch_vndb_tags.py
	$(PY) $(TRANSFORM)/v2_fetch_anilist_tags.py
	$(PY) $(TRANSFORM)/v2_normalize.py
	$(PY) $(TRANSFORM)/v2_entity_resolve.py
	# ⚠ entity_resolve 输出只是自动融合基线，必须紧跟 apply_verdicts 落地人工判定（612 组）
	$(PY) $(TRANSFORM)/v2_apply_verdicts.py
	$(PY) $(TRANSFORM)/v2_stats.py

# 覆盖统计（等价于 v2_stats.py 单独跑）
.PHONY: stats
stats:
	$(PY) $(TRANSFORM)/v2_stats.py

# Phase 2：构建 dist/ 产物（sqlite + 校验 + 静态包）
.PHONY: build
build:
	$(PY) $(BUILD)/build_sqlite.py
	$(PY) $(BUILD)/verify_sqlite.py
	$(PY) $(BUILD)/build_web_bundle.py

# 只跑 sqlite 构建与校验
.PHONY: build-sqlite
build-sqlite:
	$(PY) $(BUILD)/build_sqlite.py
	$(PY) $(BUILD)/verify_sqlite.py

# 只跑静态包（依赖已有 dist/yuridb.sqlite.gz 生成 manifest 的 sqlite 条目）
.PHONY: build-web
build-web:
	$(PY) $(BUILD)/build_web_bundle.py

# 发布到 R2（需配置 R2_* 环境变量，见 docs/R2_SPEC.md；先 dry-run 核对）
.PHONY: publish
publish:
	$(PY) $(BUILD)/publish_r2.py --dry-run

# 只打印将要执行的命令，不实际运行（核对用）
.PHONY: dry
dry:
	@echo "--- make update will run:"
	@$(MAKE) --no-print-directory -n update
	@echo "--- make stats will run:"
	@$(MAKE) --no-print-directory -n stats
