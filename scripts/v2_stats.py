#!/usr/bin/env python3
"""v2 Step6：统计自动生成（幂等）。
从 data/canonical/works.jsonl + entities.jsonl + entities_review.jsonl 汇总统计，
写入 data/canonical/stats.json。每次重建语料后运行（或由 v2_normalize 调用）。"""
import json, collections, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
CANON = ROOT / "data" / "canonical"
OUT = CANON / "stats.json"

def main():
    works = [json.loads(l) for l in open(CANON / "works.jsonl", encoding="utf-8")]
    ent = [json.loads(l) for l in open(CANON / "entities.jsonl", encoding="utf-8")] \
        if (CANON / "entities.jsonl").exists() else []
    rev = [json.loads(l) for l in open(CANON / "entities_review.jsonl", encoding="utf-8")] \
        if (CANON / "entities_review.jsonl").exists() else []

    stats = {
        "total": len(works),
        "by_media_type": dict(sorted(collections.Counter(w["media_type"] for w in works).items())),
        "by_source": dict(sorted(collections.Counter(w["source"] for w in works).items())),
        "by_confidence": dict(sorted(collections.Counter(w["yuri_confidence"] for w in works).items())),
        "with_characters": sum(1 for w in works if w.get("characters")),
        "character_records": sum(len(w.get("characters") or []) for w in works),
        "with_enrichments": sum(1 for w in works if w.get("enrichments")),
        "entities": {
            "high_confidence": len(ent),
            "review": len(rev),
            "records_linked": sum(len(e.get("source_ids") or [m["id"] if isinstance(m, dict) else m for m in e.get("members", [])]) for e in ent + rev),
        },
    }
    OUT.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"stats -> {OUT}")
    print(json.dumps(stats, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
