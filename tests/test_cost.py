"""成本计算与 CSV 写入测试。"""

from __future__ import annotations

from pathlib import Path

from industry_weekly.cost import (
    COST_FIELDS,
    append_cost_row,
    estimate_cost,
    summarize_costs,
)


class TestEstimate:
    def test_zero_tokens(self):
        est = estimate_cost(0, 0, 2.0, 8.0)
        assert est.total_tokens == 0
        assert est.total_cost_cny == 0.0

    def test_one_million_input(self):
        est = estimate_cost(1_000_000, 0, 2.0, 8.0)
        assert est.input_cost_cny == 2.0
        assert est.output_cost_cny == 0.0
        assert est.total_cost_cny == 2.0

    def test_mixed_tokens(self):
        est = estimate_cost(500_000, 250_000, 2.0, 8.0)
        assert est.input_cost_cny == 1.0
        assert est.output_cost_cny == 2.0
        assert est.total_tokens == 750_000
        assert est.total_cost_cny == 3.0

    def test_rounding_precision(self):
        est = estimate_cost(1234, 567, 2.0, 8.0)
        assert est.input_cost_cny == round(1234 / 1_000_000 * 2.0, 6)


class TestCsv:
    def _row(self, client="demo", week="2026年第49周", cost="0.0321") -> dict:
        return {
            "date": "2026-12-08",
            "client": client,
            "week": week,
            "mode": "llm",
            "model": "deepseek-chat",
            "llm_calls": 2,
            "prompt_tokens": 12000,
            "completion_tokens": 3000,
            "total_tokens": 15000,
            "input_cost_cny": "0.024",
            "output_cost_cny": "0.024",
            "total_cost_cny": cost,
            "items_collected": 120,
            "items_kept": 18,
            "duration_sec": "42.5",
            "cost_per_report_cny": cost,
            "cost_per_item_cny": "0.0018",
        }

    def test_creates_file_with_header(self, tmp_path: Path):
        target = tmp_path / "cost.csv"
        append_cost_row(target, self._row())
        text = target.read_text(encoding="utf-8-sig")
        assert all(field in text for field in COST_FIELDS)

    def test_appends_new_row(self, tmp_path: Path):
        target = tmp_path / "cost.csv"
        append_cost_row(target, self._row(week="第48周"))
        append_cost_row(target, self._row(week="第49周"))
        assert summarize_costs(target)["reports"] == 2.0

    def test_same_key_overwrites(self, tmp_path: Path):
        target = tmp_path / "cost.csv"
        append_cost_row(target, self._row(cost="0.01"))
        append_cost_row(target, self._row(cost="0.05"))
        stats = summarize_costs(target)
        assert stats["reports"] == 1.0
        assert stats["total_cost_cny"] == 0.05

    def test_different_clients_kept(self, tmp_path: Path):
        target = tmp_path / "cost.csv"
        append_cost_row(target, self._row(client="a"))
        append_cost_row(target, self._row(client="b"))
        assert summarize_costs(target)["reports"] == 2.0

    def test_summarize_missing_file(self, tmp_path: Path):
        stats = summarize_costs(tmp_path / "nope.csv")
        assert stats["reports"] == 0.0

    def test_sum_accumulates(self, tmp_path: Path):
        target = tmp_path / "cost.csv"
        append_cost_row(target, self._row(week="W48", cost="0.02"))
        append_cost_row(target, self._row(week="W49", cost="0.03"))
        stats = summarize_costs(target)
        assert stats["total_cost_cny"] == 0.05
        assert stats["avg_cost_cny"] == 0.025
