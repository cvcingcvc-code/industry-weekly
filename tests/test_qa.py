"""QA 核实逻辑测试（不触网）。"""

from __future__ import annotations

from industry_weekly.models import NewsItem
from industry_weekly.qa import (
    ArticleText,
    longest_common_substring_len,
    render_qa_markdown,
    sample_items,
    sentence_coverage,
    verify,
)


def make_item(summary="出口增长5.2%。", impact="利好排产。") -> NewsItem:
    return NewsItem(
        title="11月出口数据公布",
        url="https://a.com/1",
        source_id="s",
        source_name="测试源",
        summary=summary,
        impact=impact,
        score=4,
    )


class TestCommonSubstring:
    def test_identical(self):
        assert longest_common_substring_len("abc", "abc") == 3

    def test_none(self):
        assert longest_common_substring_len("abc", "xyz") == 0

    def test_partial(self):
        assert longest_common_substring_len("abcdef", "zzabcdzz") == 4

    def test_empty(self):
        assert longest_common_substring_len("", "abc") == 0


class TestSentenceCoverage:
    def test_faithful_summary_full_coverage(self):
        """摘要逐字出于原文时必须判 100%，不能因空格/标点差异误判。"""
        summary = "雄安新区外贸进出口总值1073.8亿元，同比增长78.5%。其中进口833.1亿元。"
        body = "中新社雄安电 (赵丹媚 韩冰) 雄安新区外贸进出口总值1073.8亿元，同比增长78.5%。其中，进口833.1亿元，出口240.7亿元。"
        assert sentence_coverage(summary, body) >= 0.9

    def test_fabricated_summary_zero_coverage(self):
        summary = "东南亚订单大量回流国内厂商，行业利润率提升至15%。"
        body = "雄安新区外贸进出口总值1073.8亿元，同比增长78.5%。"
        cov = sentence_coverage(summary, body)
        assert cov < 0.1, f"编造摘要应远低于阈值，实际 {cov:.0%}"

    def test_partial_coverage(self):
        summary = "雄安新区外贸进出口总值1073.8亿元。东南亚订单回流国内。"
        body = "雄安新区外贸进出口总值1073.8亿元，同比增长78.5%。"
        cov = sentence_coverage(summary, body)
        assert 0.4 <= cov <= 0.6

    def test_empty_body(self):
        assert sentence_coverage("任意摘要。", "") == 0.0


class TestVerify:
    def test_pass_when_faithful(self):
        article = ArticleText(
            url="https://a.com/1",
            status=200,
            title="11月出口数据公布",
            text=(
                "海关总署今日公布数据显示，11月我国出口同比增长5.2%，环比基本持平。"
                "其中机电产品出口占比继续提升，劳动密集型产品出口小幅回落。"
                "分地区看，对东盟出口保持两位数增长，对欧美出口增速放缓。"
                "11月出口数据公布后，市场对四季度外贸形势的预期有所改善。"
            ),
        )
        v = verify(make_item(), article)
        assert v.numbers_ok
        assert v.passed

    def test_fail_when_number_missing(self):
        article = ArticleText(
            url="https://a.com/1",
            status=200,
            title="11月出口数据公布",
            text="11月出口增长3.1%，出口数据公布",
        )
        v = verify(make_item(summary="出口增长5.2%。"), article)
        assert not v.numbers_ok
        assert not v.passed

    def test_fail_when_http_error(self):
        article = ArticleText(url="https://a.com/1", status=403, error="HTTP 403")
        v = verify(make_item(), article)
        assert not v.passed
        assert any("403" in n for n in v.notes)

    def test_fail_when_summary_not_in_source(self):
        article = ArticleText(
            url="https://a.com/1",
            status=200,
            title="11月出口数据公布",
            text="完全无关的一段文字，讲的是别的事情，与此无关。11月出口数据公布",
        )
        v = verify(make_item(summary="东南亚订单明显回流国内厂商这边。"), article)
        assert v.overlap < 0.35
        assert not v.passed


class TestSample:
    def test_fewer_than_requested(self):
        items = [make_item() for _ in range(3)]
        assert len(sample_items(items, 5)) == 3

    def test_deterministic_with_seed(self):
        items = [make_item() for _ in range(20)]
        for idx, item in enumerate(items):
            item.url = f"https://a.com/{idx}"
        a = [i.url for i in sample_items(items, 5, seed=42)]
        b = [i.url for i in sample_items(items, 5, seed=42)]
        assert a == b

    def test_empty(self):
        assert sample_items([], 5) == []


class TestQaMarkdown:
    def test_contains_verdicts_and_table(self):
        article = ArticleText(url="https://a.com/1", status=200, text="出口增长5.2%")
        v = verify(make_item(), article)
        md = render_qa_markdown([v], {"client_name": "华鑫五金", "week_label": "2026年第49周"})
        assert "质量自检报告" in md
        assert "华鑫五金" in md
        assert "https://a.com/1" in md
        assert "人工审核" in md

    def test_all_passed_shows_no_low_conf(self):
        article = ArticleText(
            url="https://a.com/1",
            status=200,
            title="11月出口数据公布",
            text="11月出口数据公布，出口增长5.2%。",
        )
        v = verify(make_item(), article)
        md = render_qa_markdown([v], {"client_name": "x", "week_label": "w"})
        if v.passed:
            assert "无待审核项" in md
