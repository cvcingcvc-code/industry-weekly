"""周次计算与格式化。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class WeekRange:
    year: int
    week: int
    start: datetime  # 周一 00:00
    end: datetime  # 周日 23:59:59

    @property
    def label(self) -> str:
        return f"{self.year}年第{self.week:02d}周"

    @property
    def short_label(self) -> str:
        return f"{self.start:%Y%m%d}-{self.end:%Y%m%d}"

    @property
    def range_text(self) -> str:
        return f"{self.start:%Y-%m-%d} 至 {self.end:%Y-%m-%d}"

    @property
    def folder(self) -> str:
        return f"{self.end:%Y-%m-%d}"


def week_range(ref: datetime | None = None, week: str = "latest") -> WeekRange:
    """week='latest' 取上一自然周；也可传 '2026-W49' 或 '2026-49'。"""
    if week and week != "latest":
        year, num = _parse_week_token(week)
        return _build(year, num)

    base = ref or datetime.now()
    current_monday = base - timedelta(days=base.weekday())
    target_monday = current_monday - timedelta(days=7)
    iso = target_monday.isocalendar()
    return _build(int(iso[0]), int(iso[1]))


def _parse_week_token(token: str) -> tuple[int, int]:
    cleaned = token.upper().replace("W", "-").replace("_", "-")
    parts = [p for p in cleaned.replace("-", " ").split() if p]
    if len(parts) != 2:
        raise ValueError(f"无法解析周次 {token!r}，示例：2026-W49")
    try:
        return int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"无法解析周次 {token!r}，示例：2026-W49") from exc


def _build(year: int, week: int) -> WeekRange:
    if not 1 <= week <= 53:
        raise ValueError(f"周次必须在 1-53 之间，当前 {week}")
    try:
        start = datetime.fromisocalendar(year, week, 1)
    except ValueError as exc:
        raise ValueError(f"{year} 年没有第 {week} 周") from exc
    end = start + timedelta(days=6, hours=23, minutes=59, seconds=59)
    return WeekRange(year=year, week=week, start=start, end=end)
