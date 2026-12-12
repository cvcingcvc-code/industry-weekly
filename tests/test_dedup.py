"""去重逻辑测试。"""

from __future__ import annotations

from datetime import datetime

from industry_weekly.dedup import deduplicate, normalize_title, normalize_url
from industry_weekly.models import NewsItem


def make(title: str, url: str, snippet: str = "", published=None) -> NewsItem:
    return NewsItem(
        title=title,
        url=url,
        source_id="t",
        source_name="测试源",
        snippet=snippet,
        published=published,
    )


class TestNormalizeUrl:
    def test_strips_www_and_scheme_case(self):
        assert normalize_url("HTTPS://WWW.Example.com/a/b/") == "https://example.com/a/b"

    def test_removes_tracking_params(self):
        got = normalize_url("https://example.com/a?utm_source=x&utm_medium=y&id=7&spm=abc")
        assert "utm_source" not in got
        assert "spm" not in got
        assert "id=7" in got

    def test_keeps_meaningful_query(self):
        got = normalize_url("https://example.com/a?articleId=123")
        assert "articleId=123" in got

    def test_root_path(self):
        assert normalize_url("https://example.com") == "https://example.com/"


class TestNormalizeTitle:
    def test_removes_punctuation_and_space(self):
        assert normalize_title("钢价 上涨，创 新高！") == "钢价上涨创新高"

    def test_lowercase(self):
        assert normalize_title("ABC News") == "abcnews"


class TestDedup:
    def test_exact_url_dedup(self):
        items = [
            make("钢材价格上涨", "https://a.com/1"),
            make("钢材价格上涨", "https://www.a.com/1/"),
        ]
        result = deduplicate(items)
        assert len(result.kept) == 1
        assert result.removed_count == 1

    def test_similar_title_dedup(self):
        items = [
            make("海关总署：11月出口同比增长5.2%", "https://a.com/1"),
            make("海关总署:11月出口同比增长5.2%", "https://b.com/2"),
        ]
        result = deduplicate(items)
        assert len(result.kept) == 1
        assert "标题相似" in result.dropped[0]["reason"]

    def test_different_news_kept(self):
        items = [
            make("钢材价格本周上涨3%", "https://a.com/1"),
            make("纺织出口订单下滑", "https://a.com/2"),
            make("铜价创年内新高", "https://a.com/3"),
        ]
        result = deduplicate(items)
        assert len(result.kept) == 3

    def test_invalid_item_dropped(self):
        items = [make("无链接的标题", ""), make("正常标题", "https://a.com/1")]
        result = deduplicate(items)
        assert len(result.kept) == 1
        assert any("字段缺失" in d["reason"] for d in result.dropped)

    def test_prefers_earlier_and_longer_snippet(self):
        early = make("同一事件", "https://a.com/1", snippet="短", published=datetime(2026, 1, 1))
        late = make(
            "同一事件", "https://a.com/1", snippet="长得多得多", published=datetime(2026, 6, 1)
        )
        result = deduplicate([late, early])
        assert len(result.kept) == 1
        assert result.kept[0].published == datetime(2026, 1, 1)

    def test_empty_input(self):
        result = deduplicate([])
        assert result.kept == []
        assert result.removed_count == 0
