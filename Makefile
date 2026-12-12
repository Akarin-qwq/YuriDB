# YuriDB 流水线入口（Gemini 演进方案 Phase 1）
# 顺序依据 README「重建 / 更新（v2 流水线）」段落

PY := python
COLLECT := pipeline/collect
TRANSFORM := pipeline/transform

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
	$(PY) $(TRANSFORM)/v2_stats.py

# 覆盖统计（等价于 v2_stats.py 单独跑）
.PHONY: stats
stats:
	$(PY) $(TRANSFORM)/v2_stats.py

# 只打印将要执行的命令，不实际运行（核对用）
.PHONY: dry
dry:
	@echo "--- make update will run:"
	@$(MAKE) --no-print-directory -n update
	@echo "--- make stats will run:"
	@$(MAKE) --no-print-directory -n stats
