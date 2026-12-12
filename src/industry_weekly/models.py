"""数据模型。

设计原则：
1. 事实、推测、建议必须可区分——报告读者要能一眼看出哪句是原文事实、
   哪句是本系统的推断、哪句是行动建议。因此用 ``Assertion`` 三值枚举，
   而不是把三种东西揉在一句里。
2. 日期可信度必须显式记录——列表页常常没有日期，此时不能把内容当成
   「本周新闻」。``DateStatus`` 把「精确日期」「按近期收录」「未知」分开，
   报告里据此加不同的标注。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

CATEGORIES: tuple[str, ...] = ("policy", "market", "competitor", "raw_material", "overseas_demand")

CATEGORY_LABELS: dict[str, str] = {
    "policy": "政策",
    "market": "市场",
    "competitor": "竞品",
    "raw_material": "原材料价格",
    "overseas_demand": "海外需求",
}

CATEGORY_ORDER: tuple[str, ...] = CATEGORIES

# 事实 / 推测 / 建议 —— 报告里每一句判断都必须归属其中一类。
ASSERTION_FACT = "fact"
ASSERTION_INFERENCE = "inference"
ASSERTION_RECOMMENDATION = "recommendation"
ASSERTION_LABELS: dict[str, str] = {
    ASSERTION_FACT: "事实",
    ASSERTION_INFERENCE: "推测",
    ASSERTION_RECOMMENDATION: "建议",
}

# 日期可信度
DATE_EXACT = "exact"  # RSS / URL / 列表页上下文里拿到的明确日期
DATE_ASSUMED = "assumed"  # 列表页无日期，配置允许按近期收录
DATE_UNKNOWN = "unknown"  # 无从判断


def category_label(key: str) -> str:
    return CATEGORY_LABELS.get(key, key)


def assertion_label(key: str) -> str:
    return ASSERTION_LABELS.get(key, key)


@dataclass
class NewsItem:
    """一条采集到的内容。"""

    title: str
    url: str
    source_id: str
    source_name: str
    published: datetime | None = None
    snippet: str = ""
    category_hint: str = "market"
    region: str = "CN"
    lang: str = "zh"

    # 日期可信度：exact | assumed | unknown
    date_status: str = DATE_UNKNOWN
    # 从原文中摘出的、可作为「事实」引用的短句（含数字优先）
    evidence: str = ""

    # LLM / 规则打分阶段填充
    score: int = 0
    category: str = "market"
    summary: str = ""
    impact: str = ""
    # 三段式影响分析：事实引用 / 推测 / 建议
    impact_observed: str = ""
    impact_inference: str = ""
    impact_action: str = ""
    confidence: str = "medium"
    reason: str = ""
    needs_review: bool = False
    review_flags: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return hashlib.sha1(self.url.strip().encode("utf-8")).hexdigest()[:16]

    @property
    def published_str(self) -> str:
        if self.published is not None:
            text = self.published.strftime("%Y-%m-%d")
            return f"{text}（推定）" if self.date_status == DATE_ASSUMED else text
        # 没有具体日期时，必须把「推定收录」和「完全未知」区分开：
        # 前者是列表页无日期但来源明确在更新，后者连来源时效都无法判断。
        if self.date_status == DATE_ASSUMED:
            return "日期未标注（推定近期）"
        return "日期未标注"

    @property
    def date_note(self) -> str:
        """报告里给读者看的日期说明。"""
        if self.date_status == DATE_ASSUMED:
            return "该源列表页未提供发布日期，按近期收录；请以原文页面的时间为准。"
        if self.date_status == DATE_UNKNOWN or self.published is None:
            return "无法确定发布日期，不能视为本周新闻。"
        return ""

    def is_date_trusted(self) -> bool:
        return self.date_status == DATE_EXACT and self.published is not None

    def is_valid(self) -> bool:
        return bool(self.title.strip()) and self.url.startswith(("http://", "https://"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "source_id": self.source_id,
            "source_name": self.source_name,
            "published": self.published.isoformat() if self.published else None,
            "date_status": self.date_status,
            "snippet": self.snippet,
            "evidence": self.evidence,
            "category_hint": self.category_hint,
            "region": self.region,
            "lang": self.lang,
            "score": self.score,
            "category": self.category,
            "summary": self.summary,
            "impact": self.impact,
            "impact_observed": self.impact_observed,
            "impact_inference": self.impact_inference,
            "impact_action": self.impact_action,
            "confidence": self.confidence,
            "reason": self.reason,
            "needs_review": self.needs_review,
            "review_flags": list(self.review_flags),
        }


@dataclass
class TrendItem:
    text: str
    basis: str = ""
    assertion: str = ASSERTION_INFERENCE


@dataclass
class Signal:
    """报告里的「机会 / 风险 / 下周关注」条目。

    规则模式下这些由条目分布与具体信号归纳而来，不是凭空生成，
    因此 ``basis`` 必填，写明依据了哪几条（用标题或编号）。
    """

    text: str
    basis: str = ""
    assertion: str = ASSERTION_INFERENCE
    severity: str = "medium"  # low | medium | high（仅风险用）


@dataclass
class ReportBundle:
    """一期周报的完整产物。"""

    client_id: str
    client_name: str
    industry: str
    week_label: str
    period_start: datetime
    period_end: datetime
    generated_at: datetime
    items: list[NewsItem] = field(default_factory=list)
    trends: list[TrendItem] = field(default_factory=list)
    opportunities: list[Signal] = field(default_factory=list)
    risks: list[Signal] = field(default_factory=list)
    watch_next: list[Signal] = field(default_factory=list)
    mode: str = "rule"  # rule | llm
    stats: dict[str, Any] = field(default_factory=dict)

    def by_category(self) -> dict[str, list[NewsItem]]:
        grouped: dict[str, list[NewsItem]] = {c: [] for c in CATEGORY_ORDER}
        for item in self.items:
            grouped.setdefault(item.category, []).append(item)
        for bucket in grouped.values():
            bucket.sort(key=lambda i: (-i.score, i.title))
        return grouped

    # ---- 报告八个段落的取数入口 ----

    def core_items(self, limit: int = 5) -> list[NewsItem]:
        """本周行业核心动态：按相关度取前列。"""
        return sorted(self.items, key=lambda i: (-i.score, i.title))[:limit]

    def _core_urls(self, limit: int = 5) -> set[str]:
        """已进入「核心动态」段的条目 URL，用于后续段落去重。

        第一段是全量排序取前 N，不区分分类；若后续段落再按分类全量输出，
        同一篇会被展示两遍（实测出现过：一篇 AI 新闻同时出现在第一段和第三段）。
        """
        return {i.url for i in self.core_items(limit)}

    def raw_material_items(self, exclude_core: bool = True) -> list[NewsItem]:
        """原材料及成本段。默认排除已在上方核心动态出现过的条目。"""
        items = self.by_category().get("raw_material", [])
        if not exclude_core:
            return items
        core = self._core_urls()
        return [i for i in items if i.url not in core]

    def policy_market_items(self, exclude_core: bool = True) -> list[NewsItem]:
        """政策与市场段。默认排除已在上方核心动态出现过的条目。"""
        grouped = self.by_category()
        items = grouped.get("policy", []) + grouped.get("market", [])
        if not exclude_core:
            return items
        core = self._core_urls()
        return [i for i in items if i.url not in core]

    def has_category(self, *names: str) -> bool:
        """该分类是否存在条目（不论是否已被核心动态段占用）。

        用于区分两种"段落为空"：本当没有这类信息 vs 有但已在别处展示。
        """
        grouped = self.by_category()
        return any(grouped.get(name) for name in names)

    def untrusted_date_items(self) -> list[NewsItem]:
        """日期不可信的条目：报告里必须单独列出，不能混进本周动态。"""
        return [i for i in self.items if not i.is_date_trusted()]
