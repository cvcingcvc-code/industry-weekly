"""采集器：RSS + 列表页 HTML。

只处理公开可访问的 RSS/页面；每个域名串行限速；robots.txt 不通过则跳过。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urljoin, urlparse

import feedparser
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

from industry_weekly import net
from industry_weekly.config import Source
from industry_weekly.models import DATE_ASSUMED, DATE_EXACT, DATE_UNKNOWN, NewsItem

_WS_RE = re.compile(r"\s+")
_DATE_RE = re.compile(r"(20\d{2})[-/年.]?\s*(\d{1,2})[-/月.]?\s*(\d{1,2})")
# 列表页常见：./202612/t20261211_1410533.html —— 年+月+日嵌在路径里
_URL_DATE_RE = re.compile(r"/(20\d{2})(\d{2})/(?:t)?(20\d{2})(\d{2})(\d{2})[_\.]")
# 两位年份形态：/26-1211-11-xxx（隆众资讯）→ 2026-12-11
_URL_DATE_SHORT_RE = re.compile(r"/(\d{2})-(\d{2})(\d{2})-\d{2}-")
_URL_YM_RE = re.compile(r"/(20\d{2})(\d{2})/")

# 列表页相对日期：「1天前」「3小时前」「昨天」「今天」
_REL_DAY_RE = re.compile(r"(\d{1,2})\s*天前")
_REL_HOUR_RE = re.compile(r"(\d{1,2})\s*(?:小时|分钟|分鐘)前")
_REL_YESTERDAY_RE = re.compile(r"(?:昨天|昨日)")
_REL_TODAY_RE = re.compile(r"(?:今天|今日|刚刚|刚刚)")

# 栏目/索引页路径：这类链接不是新闻正文，是站点的分类聚合页。
# 实例：SMM（hq.smm.cn/photovoltaic/list/12660）整站用 /list/<id> 做数据看板，
# 「光伏组件招标汇总」「多晶硅生产月度库存」这些标题看着像新闻，实际是栏目页，
# 没有发布日期、没有正文，混进报告会被标成「推定近期」并拉低 QA 通过率。
_LISTING_URL_RE = re.compile(
    r"/(?:list|lists|category|categories|channel|channels|tag|tags|topic|topics"
    r"|index|search|special)(?:/|\?|$|\.)",
    re.IGNORECASE,
)

# 带数字的短句优先做「事实引用」，因为数字最可核验
_NUM_SENT_RE = re.compile(r"[^。！？!?；;]*\d[^。！？!?；;]*")


def _clean(text: str, limit: int = 400) -> str:
    text = BeautifulSoup(text or "", "lxml").get_text(" ", strip=True)
    text = _WS_RE.sub(" ", text)
    return text[:limit].strip()


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = dateparser.parse(text, fuzzy=True)
    except (ValueError, OverflowError, TypeError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def _parse_dt_from_text(text: str) -> datetime | None:
    match = _DATE_RE.search(text or "")
    if not match:
        return None
    year, month, day = (int(g) for g in match.groups())
    try:
        return datetime(year, month, day)
    except ValueError:
        return None


def _parse_relative_date(text: str, reference: datetime | None = None) -> datetime | None:
    """解析列表页的相对日期（「1天前」「3小时前」「昨天」「今天」）。

    很多行业垂直站的列表页只写相对时间（如航运界「1天前」），没有绝对日期，
    也不在 URL 里。旧实现只能退回 assume_recent，把明明有日期的条目标成
    「推定近期」，损失了可信度。相对时间在抓取时刻是客观可换算的，按日粒度
    换算后可信度等同精确日期。

    reference 显式传入便于测试；生产环境取抓取时刻。
    """
    body = text or ""
    ref = reference or datetime.now()

    day_match = _REL_DAY_RE.search(body)
    if day_match:
        days = int(day_match.group(1))
        if 0 <= days <= 60:
            return (ref - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
        return None

    hour_match = _REL_HOUR_RE.search(body)
    if hour_match:
        return (ref - timedelta(hours=int(hour_match.group(1)))).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

    if _REL_YESTERDAY_RE.search(body):
        return (ref - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    if _REL_TODAY_RE.search(body):
        return ref.replace(hour=0, minute=0, second=0, microsecond=0)
    return None


def _same_site(link: str, base: str) -> bool:
    """允许同站点及其子域（如 www.smm.cn -> news.smm.cn），仅排除外站。"""

    def registrable(host: str) -> str:
        parts = host.lower().lstrip(".").split(".")
        if len(parts) >= 3 and parts[-2] in {"com", "net", "org", "gov", "edu", "co"}:
            return ".".join(parts[-3:])
        return ".".join(parts[-2:]) if len(parts) >= 2 else host.lower()

    return registrable(urlparse(link).netloc) == registrable(urlparse(base).netloc)


def parse_date_from_url(url: str) -> datetime | None:
    """从列表页链接里提取发布日期。

    支持三种形态：
      /202612/t20261211_1410533.html   完整年月目录 + 完整日期（政府站常见）
      /26-1211-11-10b291107ed5b8a      两位年份 + 月日（隆众资讯等化工站）
    只有年月、没有日时返回 None，避免把「当月 1 号」当成真实日期。
    """
    match = _URL_DATE_RE.search(url or "")
    if match:
        _, _, y, m, d = (int(g) for g in match.groups())
        try:
            return datetime(y, m, d)
        except ValueError:
            return None

    short = _URL_DATE_SHORT_RE.search(url or "")
    if short:
        yy, mm, dd = (int(g) for g in short.groups())
        try:
            return datetime(2000 + yy, mm, dd)
        except ValueError:
            return None
    return None


def extract_evidence(text: str, limit: int = 90) -> str:
    """从原文里挑一句最可核验的话作为「事实引用」。

    优先选含数字/百分比/金额的句子——这类句子最容易被人工核对，
    也最能暴露「摘要凭空编造数字」的问题。找不到含数字的句子就取首句。
    返回空串表示原文太短或没有可用句子。
    """
    body = (text or "").strip()
    if len(body) < 12:
        return ""
    match = _NUM_SENT_RE.search(body)
    raw = match.group(0) if match else body
    raw = raw.strip(" ，,、；;")
    if len(raw) < 8:
        return ""
    return raw[:limit].strip()


# SEO 关键词堆砌句的典型标记词：站点用一段模板句覆盖所有产品页
_STUFFING_MARKERS = (
    "提供",
    "快讯",
    "今日",
    "企业价格",
    "市场行情",
    "进出口数据",
    "价格日报",
    "最新",
    "价格走势",
    "辅助客户",
    "研判行情",
    "尽在",
    "欢迎咨询",
)


# 判断摘要与标题是否相关时忽略的高频词（避免「市场」「价格」这种词造成假匹配）
_COMMON_TOKENS = {
    "市场",
    "价格",
    "行情",
    "今日",
    "最新",
    "中国",
    "公司",
    "行业",
    "数据",
    "分析",
    "报告",
    "发布",
    "同比",
    "环比",
    "增长",
    "下降",
    "聚焦",
    "热点",
    "资讯",
}


def _shares_title_token(text: str, title: str, size: int = 2) -> bool:
    """判断 text 是否与 title 有实质性词汇重合。

    用 CJK 二元组做粗匹配，并剔除高频商业词，避免把侧栏段落误判为正文。
    """
    if not text or not title:
        return False
    title_grams = {
        title[i : i + size]
        for i in range(max(0, len(title) - size + 1))
        if len(title[i : i + size].strip()) == size
    }
    title_grams -= _COMMON_TOKENS
    if not title_grams:
        return False
    return any(gram in text for gram in title_grams)


def is_keyword_stuffing(text: str) -> bool:
    """判断一段文本是否是站点 SEO 关键词堆砌（而非真实摘要）。

    真实事故：隆众资讯的 meta description 是站级模板——
    「隆众资讯提供液氯快讯,今日液氯价格,液氯产量,液氯企业价格,液氯市场行情,
    液氯进出口数据,液氯库存,液氯价格日报,最新液氯价格走势,辅助客户了解价格
    波动原因,研判行情趋势。」
    这段话不仅没有信息量，连品种都写错了（原文讲液碱，模板写液氯），
    直接当摘要会把垃圾内容送进客户报告。

    判定依据：逗号分隔的短语数量多 + 同一个词高频重复（≥4 次）+ 命中模板词。
    """
    body = (text or "").strip()
    if len(body) < 30:
        return False

    separators = body.count(",") + body.count("，") + body.count("、")
    if separators < 4:
        return False

    marker_hits = sum(1 for m in _STUFFING_MARKERS if m in body)
    if marker_hits < 3:
        return False

    # 最高频的双字以上片段重复次数：模板句里同一个品种词会被反复使用
    phrases = [p.strip() for p in re.split(r"[,，、]", body) if len(p.strip()) >= 2]
    if len(phrases) < 5:
        return False
    counter: dict[str, int] = {}
    for phrase in phrases:
        for size in (4, 3, 2):
            for i in range(0, max(1, len(phrase) - size + 1)):
                gram = phrase[i : i + size]
                if len(gram) == size:
                    counter[gram] = counter.get(gram, 0) + 1
    top = max(counter.values()) if counter else 0
    return top >= 4


@dataclass
class CollectResult:
    items: list[NewsItem] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    source_stats: list[dict[str, Any]] = field(default_factory=list)
    requests_made: int = 0

    @property
    def health(self) -> dict[str, int]:
        """数据源健康状态汇总：成功 / 零条 / 失败 / 关闭 / robots 拦截。"""
        ok = sum(1 for s in self.source_stats if s.get("status") == "ok")
        empty = sum(1 for s in self.source_stats if s.get("status") == "ok-empty")
        failed = sum(1 for s in self.source_stats if str(s.get("status", "")).startswith("error"))
        disabled = sum(1 for s in self.skipped if "已关闭" in str(s.get("reason", "")))
        blocked = len(self.skipped) - disabled
        return {
            "ok": ok,
            "empty": empty,
            "failed": failed,
            "disabled": disabled,
            "robots_blocked": max(0, blocked),
        }


class Collector:
    def __init__(
        self,
        client: Any | None = None,
        throttle: net.DomainThrottle | None = None,
        respect_robots: bool = True,
    ) -> None:
        self.throttle = throttle or net.DomainThrottle()
        self.client = client or net.build_client()
        self.robots = net.RobotsCache(self.client, self.throttle) if respect_robots else None
        self.respect_robots = respect_robots
        self._requests = 0

    # ---------- 底层请求 ----------
    def _get(self, url: str) -> Any | None:
        if self.respect_robots and self.robots is not None and not self.robots.allowed(url):
            return None
        self.throttle.wait(url)
        self._requests += 1
        try:
            return self.client.get(url)
        except Exception:
            return None

    # ---------- RSS ----------
    def _collect_rss(self, source: Source, since: datetime) -> list[NewsItem]:
        resp = self._get(source.url)
        if resp is None:
            return []
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} for RSS {source.url}")

        parsed = feedparser.parse(resp.content)
        if not parsed.entries and parsed.bozo:
            raise RuntimeError(f"RSS 解析失败：{parsed.get('bozo_exception')}")

        items: list[NewsItem] = []
        for entry in parsed.entries[: source.max_items * 3]:
            title = _clean(entry.get("title", ""), 200)
            link = str(entry.get("link") or "").strip()
            if not title or not link:
                continue
            published = _parse_dt(entry.get("published") or entry.get("updated"))
            if published is None and getattr(entry, "published_parsed", None):
                try:
                    published = datetime(*entry.published_parsed[:6])
                except (TypeError, ValueError):
                    published = None
            if published is not None and published < since:
                continue

            summary_raw = entry.get("summary") or entry.get("description") or ""
            rss_snippet = _clean(summary_raw, 300)
            if is_keyword_stuffing(rss_snippet):
                rss_snippet = ""
            items.append(
                NewsItem(
                    title=title,
                    url=link,
                    source_id=source.id,
                    source_name=source.name,
                    published=published,
                    # RSS 的 pubDate 是发布方明确给出的，属于可信日期
                    date_status=DATE_EXACT if published is not None else DATE_UNKNOWN,
                    snippet=rss_snippet,
                    category_hint=source.category_hint,
                    region=source.region,
                    lang=source.lang,
                )
            )
            if len(items) >= source.max_items:
                break
        return items

    # ---------- HTML 列表页 ----------
    def _collect_html(self, source: Source, since: datetime) -> list[NewsItem]:
        resp = self._get(source.url)
        if resp is None:
            return []
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} for {source.url}")

        soup = BeautifulSoup(resp.text, "lxml")
        container = soup.select_one(source.selector) if source.selector else soup
        if container is None:
            raise RuntimeError(f"选择器 {source.selector!r} 未匹配到任何元素")

        # 选择器可能直接命中 <a>（如 .title 类），此时不能再往里找 <a>
        if container.name == "a" and container.get("href"):
            anchors = [container]
        else:
            anchors = container.find_all("a", href=True)

        seen_urls: set[str] = set()
        items: list[NewsItem] = []
        for anchor in anchors:
            title = _clean(anchor.get_text(" ", strip=True), 200)
            if len(title) < 8 or title in {"更多", "下一页", "首页"}:
                continue
            href = str(anchor["href"]).strip()
            if href.startswith(("javascript:", "#", "mailto:")):
                continue
            link = urljoin(source.url, href)
            if not link.startswith(("http://", "https://")):
                continue
            if urlparse(link).netloc != urlparse(source.url).netloc and not _same_site(
                link, source.url
            ):
                continue
            if source.url_pattern and source.url_pattern not in link:
                continue
            if _LISTING_URL_RE.search(urlparse(link).path or ""):
                # 栏目页/索引页不是新闻，跳过
                continue
            if link in seen_urls:
                continue
            seen_urls.add(link)

            # 日期从 <li>/<span> 或 title 属性里找
            context_text = ""
            parent = anchor.find_parent(["li", "tr", "div", "p"])
            if parent is not None:
                context_text = parent.get_text(" ", strip=True)
            published = (
                _parse_dt_from_text(context_text)
                or _parse_dt_from_text(str(anchor.get("title") or ""))
                # 列表页只给相对时间（「1天前」）时按抓取时刻换算，
                # 这比标成「推定近期」更可信
                or _parse_relative_date(context_text)
            )
            date_status = DATE_EXACT if published is not None else DATE_UNKNOWN
            if published is None:
                from_url = parse_date_from_url(link)
                if from_url is not None:
                    published = from_url
                    # URL 里嵌的日期是站点发布的客观记录，可信度等同于精确日期
                    date_status = DATE_EXACT
            if published is None and source.assume_recent:
                # 列表页没有日期，配置允许按「近期内容」收录：
                # 日期留空，date_status 标记为 assumed，报告里会明确提示"推定"，
                # 不能当成精确的本周新闻。
                date_status = DATE_ASSUMED
            if published is None and date_status == DATE_UNKNOWN:
                # 列表页没有日期且配置未允许「按近期处理」：跳过，避免误收旧闻
                continue
            if published is not None and published < since:
                continue

            items.append(
                NewsItem(
                    title=title,
                    url=link,
                    source_id=source.id,
                    source_name=source.name,
                    published=published,
                    date_status=date_status,
                    snippet="",
                    category_hint=source.category_hint,
                    region=source.region,
                    lang=source.lang,
                )
            )
            if len(items) >= source.max_items:
                break
        return items

    # ---------- 详情页摘要补抓 ----------
    def enrich_snippets(
        self, items: list[NewsItem], limit: int = 16, preferred: list[str] | None = None
    ) -> int:
        """对缺少 snippet 的条目补抓详情页 meta description。

        列表页通常只有标题，摘要为空会导致「仅凭标题判断」。
        这里只抓 meta/og:description，不抓正文全文（合规：只做摘要）。
        遵守同一套限速与 robots 校验；失败静默跳过，不阻断整体。

        preferred 传入客户关键词：先补抓标题命中关键词的条目，
        保证有限的请求预算花在最可能入选的内容上。
        """
        keys = [k.lower() for k in (preferred or [])]
        targets = [i for i in items if not i.snippet and i.url]
        if keys:

            def priority(item: NewsItem) -> int:
                low = item.title.lower()
                return -sum(1 for k in keys if k in low)

            targets.sort(key=priority)

        filled = 0
        attempted = 0
        for item in targets:
            if filled >= limit:
                break
            attempted += 1
            resp = self._get(item.url)
            if resp is None or resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "lxml")
            candidates: list[str] = []
            for attr in (
                {"name": "description"},
                {"property": "og:description"},
                {"name": "twitter:description"},
            ):
                tag = soup.find("meta", attrs=attr)
                if tag and tag.get("content"):
                    candidates.append(str(tag["content"]).strip())
            # meta 全是站点 SEO 模板时的兜底：取正文前几段里与标题相关的段落。
            # 不校验相关性会把侧栏「相关阅读」「热门排行」抓成摘要，
            # 实测摘要-原文重合度只有 9~15%，比没有摘要更糟。
            for para in soup.find_all("p", limit=6):
                text = para.get_text(" ", strip=True)
                if len(text) >= 40 and _shares_title_token(text, item.title):
                    candidates.append(text)

            for raw in candidates:
                desc = _clean(raw, 400)
                # 站级 SEO 模板不是摘要：跳过它继续找下一个候选，
                # 全部候选都是模板时才留空（宁缺勿滥）
                if len(desc) < 20 or is_keyword_stuffing(desc):
                    continue
                item.snippet = desc
                # 顺手抽出可核验的事实句，报告里作为「原文依据」展示
                item.evidence = extract_evidence(desc)
                filled += 1
                break
        return filled

    # ---------- 对外入口 ----------
    def collect(self, sources: list[Source], week_end: datetime, days: int = 7) -> CollectResult:
        since = week_end - timedelta(days=days)
        result = CollectResult()

        for source in sources:
            if not source.enabled:
                result.skipped.append({"source": source.id, "reason": "配置中已关闭"})
                continue
            try:
                if source.kind == "rss":
                    items = self._collect_rss(source, since)
                else:
                    items = self._collect_html(source, since)
                result.items.extend(items)
                # RSS 摘要本身也是原文片段，给缺 evidence 的条目补上
                for item in items:
                    if not item.evidence and item.snippet:
                        item.evidence = extract_evidence(item.snippet)
                result.source_stats.append(
                    {
                        "id": source.id,
                        "name": source.name,
                        "kind": source.kind,
                        "count": len(items),
                        "status": "ok" if items else "ok-empty",
                    }
                )
            except Exception as exc:
                result.errors.append(
                    {"source": source.id, "name": source.name, "error": str(exc)[:300]}
                )
                result.source_stats.append(
                    {
                        "id": source.id,
                        "name": source.name,
                        "kind": source.kind,
                        "count": 0,
                        "status": f"error: {str(exc)[:120]}",
                    }
                )

        result.requests_made = self._requests
        if self.robots is not None:
            result.skipped.extend(self.robots.skipped)
        return result
