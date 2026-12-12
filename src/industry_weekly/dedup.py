"""去重：URL 归一化精确匹配 + 标题相似度（rapidfuzz token_set_ratio）。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from rapidfuzz import fuzz

from industry_weekly.models import NewsItem

_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "spm",
    "from",
    "share_token",
    "share_source",
    "fbclid",
    "gclid",
    "ref",
    "scene",
    "clicktime",
    "sessionid",
    "ivk_sa",
}
_PUNCT_RE = re.compile(
    r"[\s\u3000!-/:-@\[-`{-~，。！？；：、（）【】《》\u201c\u201d\u2018\u2019—…·]+"
)


def normalize_url(url: str) -> str:
    """去掉 www 前缀、tracking 参数、末尾斜杠，统一 scheme。"""
    parsed = urlparse((url or "").strip())
    scheme = (parsed.scheme or "http").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((scheme, netloc, path, "", urlencode(query_pairs), ""))


def normalize_title(title: str) -> str:
    return _PUNCT_RE.sub("", (title or "")).lower()


@dataclass
class DedupResult:
    kept: list[NewsItem] = field(default_factory=list)
    dropped: list[dict[str, str]] = field(default_factory=list)

    @property
    def removed_count(self) -> int:
        return len(self.dropped)


def _preference(item: NewsItem) -> tuple:
    """同一事件保留优先级：发布更早 -> 摘要更长 -> 标题更短。"""
    published = item.published or datetime.max
    return (published, -len(item.snippet or ""), len(item.title))


def deduplicate(items: list[NewsItem], title_threshold: int = 90) -> DedupResult:
    result = DedupResult()

    # 阶段一：URL 归一化去重
    by_url: dict[str, NewsItem] = {}
    for item in items:
        if not item.is_valid():
            result.dropped.append(
                {
                    "title": (item.title or "")[:80],
                    "url": item.url or "",
                    "reason": "字段缺失（标题或 URL 非法）",
                }
            )
            continue
        norm = normalize_url(item.url)
        existing = by_url.get(norm)
        if existing is None:
            by_url[norm] = item
        else:
            keep, drop = (
                (item, existing) if _preference(item) < _preference(existing) else (existing, item)
            )
            by_url[norm] = keep
            result.dropped.append(
                {"title": (drop.title or "")[:80], "url": drop.url, "reason": "URL 重复"}
            )

    # 阶段二：标题相似度去重
    ordered = sorted(by_url.values(), key=_preference)
    accepted: list[NewsItem] = []
    accepted_norm: list[tuple[str, str]] = []

    for item in ordered:
        norm_title = normalize_title(item.title)
        if not norm_title:
            result.dropped.append({"title": "（空标题）", "url": item.url, "reason": "标题为空"})
            continue

        dup: str | None = None
        for other_norm, other_url in accepted_norm:
            # 长度差过大直接跳过，省算力
            if abs(len(norm_title) - len(other_norm)) > max(8, len(norm_title) // 2):
                continue
            if fuzz.token_set_ratio(norm_title, other_norm) >= title_threshold:
                dup = other_url
                break

        if dup:
            result.dropped.append(
                {
                    "title": item.title[:80],
                    "url": item.url,
                    "reason": f"标题相似（判定与 {dup} 同一事件）",
                }
            )
            continue

        accepted.append(item)
        accepted_norm.append((norm_title, item.url))

    accepted.sort(key=lambda i: i.published or datetime.min, reverse=True)
    result.kept = accepted
    return result
