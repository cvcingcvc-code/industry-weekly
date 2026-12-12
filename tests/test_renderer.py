"""模板渲染测试。"""

from __future__ import annotations

from datetime import datetime

import pytest

from industry_weekly.config import Branding, ClientConfig
from industry_weekly.models import (
    DATE_ASSUMED,
    DATE_EXACT,
    NewsItem,
    ReportBundle,
    Signal,
    TrendItem,
)
from industry_weekly.renderer import (
    logo_data_uri,
    render_all,
    render_html,
    render_markdown,
    render_social,
)


@pytest.fixture
def branding() -> Branding:
    return Branding(
        company_name="示例情报工作室",
        tagline="行业情报 · 每周一封",
        website="https://example.com",
        contact_email="hello@example.com",
        unsubscribe_url="https://example.com/unsub",
    )


@pytest.fixture
def client() -> ClientConfig:
    return ClientConfig(
        client_id="demo",
        name="华鑫五金",
        industry="五金工具",
        keywords=["钢材"],
        competitors=[{"name": "巨星科技"}],
    )


def make_item(title="钢材价格上涨3%", cat="raw_material", score=4) -> NewsItem:
    return NewsItem(
        title=title,
        url="https://example.com/news/1",
        source_id="s1",
        source_name="我的钢铁网",
        published=datetime(2026, 12, 8),
        date_status=DATE_EXACT,
        snippet="原文摘要",
        evidence="本周钢材价格环比上涨3%。",
        score=score,
        category=cat,
        summary="本周钢材价格环比上涨3%。下游采购趋于谨慎。",
        impact="原料成本上升，建议提前锁价。",
        impact_observed="本周钢材价格环比上涨3%。",
        impact_inference="若趋势延续，下一周期原料成本可能同步上升。",
        impact_action="复核当前报价的成本假设与锁价周期。",
        confidence="high",
    )


@pytest.fixture
def bundle(client) -> ReportBundle:
    return ReportBundle(
        client_id=client.client_id,
        client_name=client.name,
        industry=client.industry,
        week_label="2026年第49周",
        period_start=datetime(2026, 12, 1),
        period_end=datetime(2026, 12, 7, 23, 59, 59),
        generated_at=datetime(2026, 12, 8, 9, 0),
        items=[make_item(), make_item("铜价创年内新高", cat="raw_material")],
        trends=[TrendItem(text="原材料成本压力延续", basis="LLM")],
        opportunities=[Signal(text="原料端降价，可考虑补充库存", basis="依据：测试")],
        risks=[Signal(text="铜价上行挤压毛利", basis="依据：测试", severity="high")],
        watch_next=[Signal(text="跟踪钢材价格后续走势", basis="依据：测试")],
        mode="llm",
        stats={"source_stats": [{"name": "我的钢铁网", "count": 2}]},
    )


# 报告必须包含的八个段落标题（顺序即阅读顺序）
REQUIRED_SECTIONS = (
    "一、本周行业核心动态",
    "二、原材料及成本变化",
    "三、政策与市场变化",
    "四、潜在商业机会",
    "五、风险预警",
    "六、对客户业务的具体影响",
    "七、下周值得关注的事项",
    "八、整体趋势判断",
)


class TestMarkdown:
    def test_contains_core_sections(self, bundle, client, branding):
        md = render_markdown(bundle, client, branding)
        assert ">>" not in md
        assert "2026年第49周" in md
        for title in REQUIRED_SECTIONS:
            assert title in md, f"缺少段落：{title}"
        assert "信息来源与核验状态" in md

    def test_sections_in_order(self, bundle, client, branding):
        """八个段落必须按顺序出现，不能错乱。"""
        md = render_markdown(bundle, client, branding)
        positions = [md.index(t) for t in REQUIRED_SECTIONS]
        assert positions == sorted(positions), "段落顺序错乱"

    def test_fact_inference_action_separated(self, bundle, client, branding):
        """事实 / 推测 / 建议 必须分为三行，不能揉成一句。"""
        md = render_markdown(bundle, client, branding)
        assert "- **事实**：" in md
        assert "- **推测**：" in md
        assert "- **建议**：" in md

    def _bundle_with(self, client, item: NewsItem) -> ReportBundle:
        return ReportBundle(
            client_id=client.client_id,
            client_name=client.name,
            industry=client.industry,
            week_label="2026年第49周",
            period_start=datetime(2026, 12, 1),
            period_end=datetime(2026, 12, 7, 23, 59, 59),
            generated_at=datetime(2026, 12, 8, 9, 0),
            items=[item],
            mode="rule",
        )

    def test_item_not_shown_twice_across_sections(self, client, branding):
        """同一篇条目不得同时出现在「核心动态」和「政策与市场」。

        回归事故：core_items 取全量前 N，policy_market_items 又按分类全量输出，
        一篇市场类新闻被展示了两次。
        """
        item = make_item("某行业重磅政策出台", cat="market", score=4)
        item.url = "https://example.com/dup/1"
        b = self._bundle_with(client, item)

        # 模型层：分段互斥
        assert [i.url for i in b.core_items()] == [item.url]
        assert b.policy_market_items() == [], "已被核心动态占用的条目不应再进第三段"
        # 但分类信息仍在，用于区分"没有" vs "已展示"
        assert b.has_category("policy", "market") is True

        md = render_markdown(b, client, branding)
        # 第三段应说明已在上方列示，而不是谎称"无政策变化"
        assert "已在上方「核心动态」中列示" in md
        assert "本期无政策或市场面的显著变化" not in md

    def test_raw_material_not_duplicated(self, client, branding):
        item = make_item("钢材价格环比上涨", cat="raw_material", score=5)
        item.url = "https://example.com/dup/2"
        b = self._bundle_with(client, item)

        assert [i.url for i in b.core_items()] == [item.url]
        assert b.raw_material_items() == []
        assert b.has_category("raw_material") is True

        md = render_markdown(b, client, branding)
        # 六段的顺序 事实→推测→建议
        start = md.index("六、对客户业务的具体影响")
        block = md[start : start + 1200]
        assert block.index("**事实**") < block.index("**推测**") < block.index("**建议**")

    def test_other_category_items_still_listed(self, client, branding):
        """核心动态只取前 5 条，超出的同分类条目仍应在专属段落出现。"""
        b = self._bundle_with(client, make_item("占位条目", cat="market", score=5))
        b.items = []
        for idx in range(6):
            it = make_item(f"钢材行情第{idx}条", cat="raw_material", score=5 - idx * 0)
            it.url = f"https://example.com/rm/{idx}"
            b.items.append(it)

        core = b.core_items(limit=5)
        assert len(core) == 5, "核心动态应只取前 5 条"
        remaining = b.raw_material_items()
        assert len(remaining) == 1, "第 6 条应落到原材料段，不得被丢弃"
        assert remaining[0].url not in {i.url for i in core}

        md = render_markdown(b, client, branding)
        assert remaining[0].title in md

    def test_rule_mode_disclosed(self, client, branding):
        """规则模式必须显式声明不是大模型分析。"""
        rule_bundle = ReportBundle(
            client_id="demo",
            client_name="华鑫五金",
            industry="五金",
            week_label="2026年第49周",
            period_start=datetime(2026, 12, 1),
            period_end=datetime(2026, 12, 7),
            generated_at=datetime(2026, 12, 8),
            items=[make_item()],
            mode="rule",
        )
        md = render_markdown(rule_bundle, client, branding)
        assert "规则模式" in md
        assert "不是大模型深度分析" in md

    def test_assumed_date_flagged(self, client, branding):
        """日期为推定/未知时，报告必须提示不可当作本周新闻。"""
        assumed = make_item()
        assumed.date_status = DATE_ASSUMED
        b = ReportBundle(
            client_id="demo",
            client_name="华鑫五金",
            industry="五金",
            week_label="2026年第49周",
            period_start=datetime(2026, 12, 1),
            period_end=datetime(2026, 12, 7),
            generated_at=datetime(2026, 12, 8),
            items=[assumed],
            mode="rule",
        )
        md = render_markdown(b, client, branding)
        assert "推定" in md
        assert "日期说明" in md

    def test_untrusted_date_summary(self, client, branding):
        """无法确认日期的条目必须在来源清单里单独提醒。"""
        uncertain = make_item()
        uncertain.date_status = "unknown"
        uncertain.published = None
        b = ReportBundle(
            client_id="demo",
            client_name="华鑫五金",
            industry="五金",
            week_label="2026年第49周",
            period_start=datetime(2026, 12, 1),
            period_end=datetime(2026, 12, 7),
            generated_at=datetime(2026, 12, 8),
            items=[uncertain],
            mode="rule",
        )
        md = render_markdown(b, client, branding)
        assert "无法确认精确发布日期" in md
        assert "不应作为「本周新闻」引用" in md

    def test_every_item_has_source_link(self, bundle, client, branding):
        md = render_markdown(bundle, client, branding)
        for item in bundle.items:
            assert item.url in md
            assert item.source_name in md

    def test_no_unrendered_jinja(self, bundle, client, branding):
        md = render_markdown(bundle, client, branding)
        assert "{{" not in md
        assert "{%" not in md

    def test_empty_report_renders(self, client, branding):
        empty = ReportBundle(
            client_id="demo",
            client_name="华鑫五金",
            industry="五金",
            week_label="2026年第49周",
            period_start=datetime(2026, 12, 1),
            period_end=datetime(2026, 12, 7),
            generated_at=datetime(2026, 12, 8),
            items=[],
            trends=[],
            mode="rule",
        )
        md = render_markdown(empty, client, branding)
        assert "无达到阈值" in md
        # 空报告也必须保留全部八段骨架，便于读者确认「是没内容，不是漏了」
        for title in REQUIRED_SECTIONS:
            assert title in md


class TestHtml:
    def test_brand_header_present(self, bundle, client, branding):
        html = render_html(bundle, client, branding)
        assert "示例情报工作室" in html
        assert "2026年第49周" in html
        assert branding.primary_color in html

    def test_links_are_absolute(self, bundle, client, branding):
        html = render_html(bundle, client, branding)
        assert 'href="https://example.com/news/1"' in html

    def test_unsubscribe_link(self, bundle, client, branding):
        html = render_html(bundle, client, branding)
        assert "https://example.com/unsub" in html

    def test_no_unrendered_jinja(self, bundle, client, branding):
        html = render_html(bundle, client, branding)
        assert "{{" not in html

    def test_logo_inlined(self, bundle, client, branding):
        from industry_weekly import paths

        logo = paths.branding_root() / "logo-placeholder.svg"
        assert logo.exists(), "仓库应自带 logo 占位文件"
        from dataclasses import replace

        html = render_html(bundle, client, replace(branding, logo_path=str(logo)))
        assert "data:image/svg+xml;base64," in html


class TestSocial:
    def test_has_hashtags(self, bundle, client, branding):
        md = render_social(bundle, client, branding)
        assert "#" in md
        assert "原文" in md


class TestLogo:
    def test_missing_logo_returns_empty(self):
        assert logo_data_uri("") == ""
        assert logo_data_uri("C:/not/exists.svg") == ""


class TestRenderAll:
    def test_writes_files(self, bundle, client, branding, tmp_path):
        info = render_all(bundle, client, branding, tmp_path)
        assert (tmp_path / "weekly-demo-20261207.md").exists()
        assert (tmp_path / "weekly-demo-20261207.html").exists()
        assert (tmp_path / "weekly-demo-20261207-social.md").exists()
        assert info["markdown"].endswith(".md")
        assert isinstance(info["pdf_error"], str)
