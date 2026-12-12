"""成本核算：token 用量 -> 人民币成本，追加写入 reports/cost.csv。"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

COST_FIELDS = [
    "date",
    "client",
    "week",
    "mode",
    "model",
    "llm_calls",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "input_cost_cny",
    "output_cost_cny",
    "total_cost_cny",
    "items_collected",
    "items_deduped",
    "items_kept",
    "requests_made",
    "qa_sampled",
    "qa_passed",
    "qa_rate",
    "duration_sec",
    "cost_per_report_cny",
    "cost_per_item_cny",
]


@dataclass
class CostEstimate:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    input_cost_cny: float = 0.0
    output_cost_cny: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def total_cost_cny(self) -> float:
        return round(self.input_cost_cny + self.output_cost_cny, 6)


def estimate_cost(
    prompt_tokens: int, completion_tokens: int, price_in: float, price_out: float
) -> CostEstimate:
    """价格单位为「元 / 百万 token」。"""
    input_cost = prompt_tokens / 1_000_000 * price_in
    output_cost = completion_tokens / 1_000_000 * price_out
    return CostEstimate(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        input_cost_cny=round(input_cost, 6),
        output_cost_cny=round(output_cost, 6),
    )


def append_cost_row(csv_path: Path, row: dict[str, object]) -> Path:
    """幂等追加：同一 (date, client, week) 不重复写，改为覆盖该行。"""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    existing: list[dict[str, object]] = []
    if csv_path.exists():
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            existing = [r for r in csv.DictReader(fh) if r.get("date") and r.get("client")]

    key = (str(row.get("date")), str(row.get("client")), str(row.get("week")))
    kept = [
        r for r in existing if (str(r.get("date")), str(r.get("client")), str(r.get("week"))) != key
    ]
    kept.append({k: row.get(k, "") for k in COST_FIELDS})

    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COST_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for r in kept:
            writer.writerow({k: r.get(k, "") for k in COST_FIELDS})
    return csv_path


def summarize_costs(csv_path: Path) -> dict[str, float]:
    if not csv_path.exists():
        return {"reports": 0.0, "total_cost_cny": 0.0, "avg_cost_cny": 0.0}
    rows: list[dict[str, str]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    total = 0.0
    for r in rows:
        try:
            total += float(r.get("total_cost_cny") or 0)
        except ValueError:
            continue
    count = len(rows)
    return {
        "reports": float(count),
        "total_cost_cny": round(total, 4),
        "avg_cost_cny": round(total / count, 4) if count else 0.0,
    }


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")
