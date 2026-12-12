"""采集器与合规限速测试（使用假 client，不触网）。"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import urlparse

from industry_weekly import net
from industry_weekly.collector import (
    _LISTING_URL_RE,
    Collector,
    _clean,
    _parse_dt,
    _parse_dt_from_text,
    _parse_relative_date,
    _shares_title_token,
    is_keyword_stuffing,
)
from industry_weekly.config import Source
from industry_weekly.models import DATE_ASSUMED, DATE_EXACT


class FakeResponse:
    def __init__(self, status_code=200, content=b"", text=""):
        self.status_code = status_code
        self.content = content
        self.text = text or content.decode("utf-8", "ignore")


class FakeClient:
    def __init__(self, responses: dict[str, FakeResponse]):
        self.responses = responses
        self.calls: list[str] = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            return FakeResponse(404, text="")
        if url in self.responses:
            return self.responses[url]
        return FakeResponse(404, text="not found")


RSS_XML = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>测试源</title>
<item>
  <title>钢材价格上涨3%</title>
  <link>https://a.com/news/1</link>
  <description>本周钢材价格环比上涨3%，下游采购谨慎。</description>
  <pubDate>Mon, 07 Dec 2026 09:00:00 +0800</pubDate>
</item>
<item>
  <title>铜价创年内新高</title>
  <link>https://a.com/news/2</link>
  <description>铜价突破前期高点，现货升水走阔。</description>
  <pubDate>Sun, 06 Dec 2026 10:00:00 +0800</pubDate>
</item>
<item>
  <title>无关的旧闻</title>
  <link>https://a.com/news/3</link>
  <description>这是一条很老的新闻。</description>
  <pubDate>Mon, 01 Jan 2024 09:00:00 +0800</pubDate>
</item>
</channel></rss>
""".encode()

HTML_PAGE = """<html><body>
<ul>
  <li><a href="/xwfb/art/1.html">商务部发布出口退税调整通知</a><span>2026-12-05</span></li>
  <li><a href="/xwfb/art/2.html">关于贸易救济调查的公告</a><span>2026-12-04</span></li>
  <li><a href="javascript:void(0)">更多</a></li>
  <li><a href="https://other.com/a.html">外部链接不应采集</a></li>
</ul>
</body></html>"""


def make_source(**kwargs) -> Source:
    defaults = {
        "id": "test",
        "name": "测试源",
        "kind": "rss",
        "url": "https://a.com/feed",
        "category_hint": "market",
        "max_items": 12,
    }
    defaults.update(kwargs)
    return Source(**defaults)  # type: ignore[arg-type]


class TestCollectRss:
    def test_collects_items(self):
        client = FakeClient({"https://a.com/feed": FakeResponse(200, RSS_XML)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([make_source()], week_end=datetime(2026, 12, 7), days=8)
        assert len(result.items) == 2, "超出时间窗口的条目应被过滤"
        assert result.items[0].title == "钢材价格上涨3%"
        assert result.errors == []

    def test_http_error_recorded_not_raised(self):
        client = FakeClient({"https://a.com/feed": FakeResponse(500, b"")})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([make_source()], week_end=datetime(2026, 12, 7))
        assert result.items == []
        assert len(result.errors) == 1
        assert "500" in result.errors[0]["error"]

    def test_disabled_source_skipped(self):
        client = FakeClient({})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([make_source(enabled=False)], week_end=datetime(2026, 12, 7))
        assert result.items == []
        assert result.skipped[0]["reason"] == "配置中已关闭"
        assert not any("feed" in u for u in client.calls)

    def test_max_items_respected(self):
        client = FakeClient({"https://a.com/feed": FakeResponse(200, RSS_XML)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([make_source(max_items=1)], week_end=datetime(2026, 12, 7))
        assert len(result.items) == 1


class TestCollectHtml:
    def test_extracts_internal_links_only(self):
        src = make_source(kind="html", url="https://a.com/xwfb/", selector="body")
        client = FakeClient({"https://a.com/xwfb/": FakeResponse(200, text=HTML_PAGE)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([src], week_end=datetime(2026, 12, 7), days=30)
        urls = [i.url for i in result.items]
        assert any("a.com/xwfb/art/1.html" in u for u in urls)
        assert not any("other.com" in u for u in urls), "跨域链接必须排除"

    def test_short_titles_filtered(self):
        page = '<html><body><a href="/a.html">更多</a><a href="/b.html">这是一个足够长的新闻标题</a></body></html>'
        src = make_source(kind="html", url="https://a.com/", selector="body", assume_recent=True)
        client = FakeClient({"https://a.com/": FakeResponse(200, text=page)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([src], week_end=datetime(2026, 12, 7), days=30)
        assert len(result.items) == 1
        assert result.items[0].published is None, "无日期源应保留 published 为空，不得伪造"

    def test_undated_links_skipped_without_assume_recent(self):
        """列表页无日期且未声明 assume_recent 时必须跳过，避免把旧闻当新内容。"""
        page = '<html><body><a href="/a.html">这是一个没有日期的新闻标题</a></body></html>'
        src = make_source(kind="html", url="https://a.com/", selector="body", assume_recent=False)
        client = FakeClient({"https://a.com/": FakeResponse(200, text=page)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([src], week_end=datetime(2026, 12, 7), days=30)
        assert result.items == []

    def test_date_from_url_path(self):
        """发改委等站点把日期写在路径里：./202612/t20261211_1410533.html。"""
        page = (
            '<html><body><a href="./202612/t20261211_1410533.html">'
            "国家发改委召开重要工作会议</a></body></html>"
        )
        src = make_source(
            kind="html",
            url="https://www.ndrc.gov.cn/xwdt/xwfb/",
            selector="body",
            assume_recent=False,
        )
        client = FakeClient({"https://www.ndrc.gov.cn/xwdt/xwfb/": FakeResponse(200, text=page)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([src], week_end=datetime(2026, 12, 13), days=8)
        assert len(result.items) == 1
        assert result.items[0].published == datetime(2026, 12, 11)

    def test_url_date_marks_exact(self):
        """从 URL 解析出的日期属于客观记录，date_status 必须是 exact。"""
        page = (
            '<html><body><a href="./202612/t20261211_1410533.html">'
            "国家发改委召开重要工作会议</a></body></html>"
        )
        src = make_source(
            kind="html",
            url="https://www.ndrc.gov.cn/xwdt/xwfb/",
            selector="body",
            assume_recent=False,
        )
        client = FakeClient({"https://www.ndrc.gov.cn/xwdt/xwfb/": FakeResponse(200, text=page)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([src], week_end=datetime(2026, 12, 13), days=8)
        assert result.items[0].date_status == DATE_EXACT

    def test_short_year_url_date(self):
        """隆众资讯形态：/26-1211-11-xxx → 2026-12-11。"""
        page = (
            '<html><body><a href="https://www.oilchem.net/26-1211-11-10b291107ed5b8a">'
            "隆众聚焦：磷酸后市预期承压偏弱</a></body></html>"
        )
        src = make_source(
            kind="html", url="https://www.oilchem.net/", selector="body", assume_recent=False
        )
        client = FakeClient({"https://www.oilchem.net/": FakeResponse(200, text=page)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([src], week_end=datetime(2026, 12, 13), days=8)
        assert len(result.items) == 1
        assert result.items[0].published == datetime(2026, 12, 11)
        assert result.items[0].date_status == DATE_EXACT

    def test_assume_recent_marks_assumed(self):
        """无日期但允许按近期收录时，date_status 必须是 assumed，不能冒充精确日期。"""
        page = '<html><body><a href="/a.html">这是一个没有日期的新闻标题</a></body></html>'
        src = make_source(kind="html", url="https://a.com/", selector="body", assume_recent=True)
        client = FakeClient({"https://a.com/": FakeResponse(200, text=page)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([src], week_end=datetime(2026, 12, 7), days=30)
        assert len(result.items) == 1
        assert result.items[0].date_status == DATE_ASSUMED
        assert result.items[0].published is None, "推定日期不得伪造具体日期值"
        assert "推定" in result.items[0].published_str
        assert "以原文页面的时间为准" in result.items[0].date_note

    def test_relative_date_parsed_as_exact(self):
        """列表页给「1天前」时应换算出真实日期，标 exact 而不是 assumed。

        回归事故：航运界这类垂直站列表页只有相对时间，旧实现直接退回
        assume_recent，把明明有日期的条目降级成「推定近期」。
        """
        page = (
            "<html><body><ul>"
            '<li><a href="/articles/xczdjf">集运需求转负，新船扎堆交付</a>'
            "<span>1天前</span></li>"
            "</ul></body></html>"
        )
        src = make_source(
            kind="html", url="https://www.ship.sh/", selector="body", assume_recent=True
        )
        client = FakeClient({"https://www.ship.sh/": FakeResponse(200, text=page)})
        c = Collector(client=client, respect_robots=False)
        # week_end 覆盖到「1天前」换算出的日期，避免被周期过滤掉
        result = c.collect([src], week_end=datetime(2026, 12, 13), days=30)
        assert len(result.items) == 1
        item = result.items[0]
        assert item.date_status == DATE_EXACT, "相对日期应换算为精确日期"
        assert item.published is not None
        assert "推定" not in item.published_str


class TestParsing:
    def test_clean_strips_html(self):
        assert _clean("<p>钢材 <b>上涨</b></p>") == "钢材 上涨"

    def test_parse_dt_rfc822(self):
        dt = _parse_dt("Mon, 07 Dec 2026 09:00:00 +0800")
        assert dt is not None
        assert dt.year == 2026

    def test_parse_dt_invalid(self):
        assert _parse_dt("不是日期") is None
        assert _parse_dt("") is None

    def test_parse_dt_from_text(self):
        assert _parse_dt_from_text("发布时间 2026-12-05") == datetime(2026, 12, 5)
        assert _parse_dt_from_text("2026年12月5日") == datetime(2026, 12, 5)
        assert _parse_dt_from_text("没有日期") is None

    def test_parse_relative_date(self):
        ref = datetime(2026, 12, 12, 18, 30)
        assert _parse_relative_date("1天前", ref) == datetime(2026, 12, 11)
        assert _parse_relative_date("3天前", ref) == datetime(2026, 12, 9)
        assert _parse_relative_date("5小时前", ref) == datetime(2026, 12, 12)
        assert _parse_relative_date("昨天", ref) == datetime(2026, 12, 11)
        assert _parse_relative_date("刚刚", ref) == datetime(2026, 12, 12)

    def test_keyword_stuffing_detected(self):
        """隆众资讯的站级 SEO 模板句必须被识别（真实事故）。"""
        stuffed = (
            "隆众资讯提供液氯快讯,今日液氯价格,液氯产量,液氯企业价格,液氯市场行情,"
            "液氯进出口数据,液氯库存,液氯价格日报,最新液氯价格走势,"
            "辅助客户了解价格波动原因,研判行情趋势。"
        )
        assert is_keyword_stuffing(stuffed) is True

    def test_normal_summary_not_flagged(self):
        normal = (
            "近期华东液碱行情涨跌互现，江苏区域内部分化明显，部分企业库存承压，"
            "叠加非铝需求疲软，低浓度碱价格承压下行。"
        )
        assert is_keyword_stuffing(normal) is False

    def test_short_text_not_flagged(self):
        assert is_keyword_stuffing("液碱价格上涨") is False
        assert is_keyword_stuffing("") is False

    def test_shares_title_token(self):
        assert (
            _shares_title_token("华东液碱行情涨跌互现，江苏分化明显。", "[液碱]：供应宽松未改")
            is True
        )
        assert (
            _shares_title_token("相关阅读：热门排行 钢材价格指数", "[液碱]：供应宽松未改") is False
        )
        assert _shares_title_token("", "标题") is False


class TestListingUrlFilter:
    """栏目页/索引页不是新闻，必须排除。

    真实事故：SMM 整站用 /list/<id> 做数据看板，
    「光伏组件招标汇总」被当成新闻收进新能源报告，实际是栏目页，
    没有发布日期与正文，QA 判为「正文疑似模板页」。
    """

    def test_list_pages_filtered(self):
        for url in (
            "https://hq.smm.cn/photovoltaic/list/12660",
            "https://hq.smm.cn/copper/list/194",
            "https://www.example.com/category/news",
            "https://www.example.com/tag/steel",
            "https://www.example.com/index.html",
        ):
            assert _LISTING_URL_RE.search(urlparse(url).path), f"应被排除：{url}"

    def test_article_pages_kept(self):
        for url in (
            "https://gc.mysteel.com/a/26121120/811DE6941AE35A10.html",
            "https://www.oilchem.net/26-1211-10-30c220762c57c4de.html",
            "https://www.chinanews.com.cn/cj/2026/12-12/10747549.shtml",
            "https://www.ship.sh/articles/article-3",
        ):
            assert not _LISTING_URL_RE.search(urlparse(url).path), f"不应被排除：{url}"

    def test_listing_link_skipped_in_collection(self):
        page = (
            "<html><body><ul>"
            '<li><a href="/photovoltaic/list/12660">光伏组件招标汇总</a></li>'
            '<li><a href="/news/20261211/abc.html">多晶硅价格上调 2000 元/吨</a></li>'
            "</ul></body></html>"
        )
        src = make_source(
            kind="html", url="https://hq.smm.cn/", selector="body", assume_recent=True
        )
        client = FakeClient({"https://hq.smm.cn/": FakeResponse(200, text=page)})
        c = Collector(client=client, respect_robots=False)
        result = c.collect([src], week_end=datetime(2026, 12, 13), days=30)
        assert len(result.items) == 1
        assert "list/12660" not in result.items[0].url

    def test_parse_relative_date_rejects_absurd(self):
        ref = datetime(2026, 12, 12)
        assert _parse_relative_date("999天前", ref) is None, "异常跨度不应换算"
        assert _parse_relative_date("无关文本", ref) is None

    def test_absolute_date_wins_over_relative(self):
        """同一文本既有绝对日期又有「1天前」时，绝对日期优先。"""
        assert _parse_dt_from_text("2026年11月30日") == datetime(2026, 11, 30)


class TestCompliance:
    def test_min_delay_hard_floor(self, monkeypatch):
        monkeypatch.setenv("IW_MIN_DOMAIN_DELAY", "0.1")
        assert net.min_delay() >= 3.0, "合规下限 3 秒不可突破"

    def test_min_delay_can_increase(self, monkeypatch):
        monkeypatch.setenv("IW_MIN_DOMAIN_DELAY", "8")
        assert net.min_delay() == 8.0

    def test_throttle_waits_per_domain(self, monkeypatch):
        slept: list[float] = []
        throttle = net.DomainThrottle(delay=3.0)
        import time as time_mod

        real_sleep = time_mod.sleep
        monkeypatch.setattr(time_mod, "sleep", lambda s: slept.append(s))
        throttle.wait("https://a.com/1")
        throttle.wait("https://a.com/2")
        monkeypatch.setattr(time_mod, "sleep", real_sleep)
        assert slept and slept[0] > 2.5, "同域名第二次请求应等待约 3 秒"

    def test_robots_disallow_blocked(self):
        robots_txt = "User-agent: *\nDisallow: /private/\n"

        class RobotsClient:
            def get(self, url, **kwargs):
                if url.endswith("robots.txt"):
                    return FakeResponse(200, text=robots_txt)
                return FakeResponse(200, text="<html></html>")

        throttle = net.DomainThrottle(delay=0)
        cache = net.RobotsCache(RobotsClient(), throttle)
        assert cache.allowed("https://a.com/public/1") is True
        assert cache.allowed("https://a.com/private/1") is False
        assert any("Disallow" in s["reason"] for s in cache.skipped)

    def test_robots_404_allows(self):
        class NoRobots:
            def get(self, url, **kwargs):
                return FakeResponse(404, text="<html></html>")

        cache = net.RobotsCache(NoRobots(), net.DomainThrottle(delay=0))
        assert cache.allowed("https://a.com/anything") is True
