"""临时诊断：打印某客户全部候选条目的评分与命中词。

用法：python diag_scores.py <client_id> [week]
"""

from __future__ import annotations

import sys
from collections import Counter

from industry_weekly.collector import Collector
from industry_weekly.config import load_client, load_sources
from industry_weekly.dedup import deduplicate
from industry_weekly.pipeline import select_sources
from industry_weekly.scorer import rule_score
from industry_weekly.weeks import week_range


def main() -> None:
    client_id = sys.argv[1] if len(sys.argv) > 1 else "demo-ai-software"
    week = sys.argv[2] if len(sys.argv) > 2 else "2026-W49"
    client = load_client(client_id)
    sources = select_sources(load_sources(), client)
    wr = week_range(week=week)

    result = Collector().collect(sources, week_end=wr.end, days=8)
    dedup = deduplicate(result.items)
    print(f"客户={client_id} 阈值={client.score_threshold}")
    print(f"锚点({len(client.industry_anchors)})={client.industry_anchors}")
    print(f"采集={len(result.items)} 去重={len(dedup.kept)}")
    print()

    rows: list[tuple[int, str, str]] = []
    for item in dedup.kept:
        score, _cat, reason, _hits = rule_score(item, client)
        rows.append((score, item.title, reason))
    rows.sort(key=lambda r: -r[0])

    print(f"{'分':>2} | 标题 | 理由")
    print("-" * 100)
    for score, title, reason in rows:
        mark = "  " if score >= client.score_threshold else "× "
        print(f"{score:>2} | {mark}{title[:52]} | {reason[:38]}")

    print()
    print("分数分布:", sorted(Counter(r[0] for r in rows).items()))
    print("保留:", sum(1 for r in rows if r[0] >= client.score_threshold))


if __name__ == "__main__":
    main()
