"""打分器测试：规则模式、LLM 输出解析、事实校验。"""

from __future__ import annotations

import pytest

from industry_weekly.config import ClientConfig, LLMConfig
from industry_weekly.models import NewsItem
from industry_weekly.scorer import (
    apply_llm_payload,
    filter_by_score,
    numbers_in,
    parse_llm_json,
    rule_score,
    rule_summary,
    score_items,
    verify_against_source,
)


@pytest.fixture
def client() -> ClientConfig:
    return ClientConfig(
        client_id="t",
        name="测试客户",
        industry="五金",
        keywords=["钢材", "出口", "关税"],
        exclude_keywords=["娱乐", "明星"],
        competitors=[{"name": "巨星科技"}],
        score_threshold=3,
    )


def make(title: str, snippet: str = "", hint: str = "market") -> NewsItem:
    return NewsItem(
        title=title,
        url="https://a.com/1",
        source_id="s",
        source_name="测试源",
        snippet=snippet,
        category_hint=hint,
    )


class TestRuleScore:
    def test_high_score_with_keywords_and_competitor(self, client):
        item = make("巨星科技宣布钢材出口新订单", "钢材出口关税调整")
        score, category, reason, flags = rule_score(item, client)
        assert score >= 4
        assert category in {"policy", "market", "competitor", "raw_material", "overseas_demand"}
        assert "巨星科技" in reason
        assert isinstance(flags, list)

    def test_low_score_unrelated(self, client):
        item = make("某明星演唱会门票售罄", "娱乐新闻")
        score, _, _, _ = rule_score(item, client)
        assert score <= 2

    def test_exclusion_drops_score(self, client):
        with_exclude = make("钢材出口 娱乐 明星", "")
        without = make("钢材出口", "")
        s1, _, _, _ = rule_score(with_exclude, client)
        s2, _, _, _ = rule_score(without, client)
        assert s1 < s2

    def test_score_bounded_1_to_5(self, client):
        item = make("钢材 出口 关税 巨星科技 五金 紧固件 螺丝", "全部关键词")
        score, _, _, _ = rule_score(item, client)
        assert 1 <= score <= 5

    def test_policy_category_detected(self, client):
        item = make("商务部发布出口退税新政策通知", "")
        _, category, _, _ = rule_score(item, client)
        assert category == "policy"

    def test_no_snippet_flags(self, client):
        item = make("钢材出口", "")
        _, _, _, flags = rule_score(item, client)
        assert any("无摘要" in f for f in flags)


class TestRuleSummary:
    def test_two_sentences_max(self, client):
        item = make("标题", "第一句。第二句。第三句。第四句。")
        summary, impact = rule_summary(item)
        assert summary.count("。") <= 2
        assert impact

    def test_fallback_to_title(self, client):
        item = make("只有标题没有摘要", "")
        summary, _ = rule_summary(item)
        assert "只有标题" in summary


class TestFactCheck:
    def test_numbers_present_passes(self):
        ok, flags = verify_against_source("出口增长5.2%", "影响有限", "本月出口增长5.2%，环比持平")
        assert ok
        assert flags == []

    def test_number_absent_flagged(self):
        ok, flags = verify_against_source("出口增长9.9%", "影响", "本月出口增长5.2%")
        assert not ok
        assert any("9.9" in f for f in flags)

    def test_empty_source_flagged(self):
        ok, flags = verify_against_source("摘要", "影响", "")
        assert not ok
        assert flags

    def test_numbers_in_extracts(self):
        assert numbers_in("增长5.2%和12个点") == {"5.2%", "12"}


class TestParseLlmJson:
    def test_plain_json(self):
        assert parse_llm_json('{"items": []}')["items"] == []

    def test_fenced_json(self):
        raw = '```json\n{"items": [{"index": 0}]}\n```'
        assert parse_llm_json(raw)["items"][0]["index"] == 0

    def test_json_with_prefix_text(self):
        raw = '好的，结果如下：{"items": [], "trends": []}'
        assert parse_llm_json(raw)["trends"] == []

    def test_invalid_raises(self):
        with pytest.raises(ValueError):
            parse_llm_json("完全不是 JSON")


class TestApplyPayload:
    def test_valid_payload_applied(self, client):
        items = [make("钢材出口增长5.2%", "原文说出口增长5.2%")]
        payload = {
            "items": [
                {
                    "index": 0,
                    "score": 4,
                    "category": "overseas_demand",
                    "summary": "出口增长5.2%。",
                    "impact": "利好排产。",
                    "confidence": "high",
                    "unsupported": [],
                }
            ],
            "trends": [{"text": "外需回暖", "basis": [0]}],
        }
        out, problems, trends = apply_llm_payload(payload, items, client)
        assert out[0].score == 4
        assert out[0].category == "overseas_demand"
        assert trends == ["外需回暖（依据条目 [0]）"]
        assert problems == []

    def test_out_of_range_score_clamped(self, client):
        items = [make("标题", "原文")]
        payload = {
            "items": [
                {"index": 0, "score": 99, "category": "market", "summary": "s", "impact": "i"}
            ]
        }
        out, problems, _ = apply_llm_payload(payload, items, client)
        assert 1 <= out[0].score <= 5
        assert any("越界" in p["issue"] for p in problems)

    def test_invalid_category_falls_back(self, client):
        items = [make("标题", "原文")]
        payload = {
            "items": [{"index": 0, "score": 3, "category": "随便写", "summary": "s", "impact": "i"}]
        }
        out, problems, _ = apply_llm_payload(payload, items, client)
        assert out[0].category in {
            "policy",
            "market",
            "competitor",
            "raw_material",
            "overseas_demand",
        }
        assert any("category 非法" in p["issue"] for p in problems)

    def test_missing_item_marked_review(self, client):
        items = [make("标题一", "原文"), make("标题二", "原文")]
        payload = {
            "items": [{"index": 0, "score": 3, "category": "market", "summary": "s", "impact": "i"}]
        }
        out, problems, _ = apply_llm_payload(payload, items, client)
        assert out[1].needs_review
        assert any("未返回" in p["issue"] for p in problems)

    def test_unsupported_claim_flagged(self, client):
        items = [make("标题", "原文没有数字")]
        payload = {
            "items": [
                {
                    "index": 0,
                    "score": 3,
                    "category": "market",
                    "summary": "增长88%。",
                    "impact": "影响",
                    "confidence": "high",
                    "unsupported": ["增长88%"],
                }
            ]
        }
        out, _, _ = apply_llm_payload(payload, items, client)
        assert out[0].needs_review
        assert any("88" in f for f in out[0].review_flags)

    def test_trend_without_basis_dropped(self, client):
        items = [make("标题", "原文")]
        payload = {
            "items": [],
            "trends": [{"text": "无依据的判断", "basis": []}],
        }
        _, problems, trends = apply_llm_payload(payload, items, client)
        assert trends == []
        assert any("缺少依据" in p["issue"] for p in problems)


class TestFilterByScore:
    def test_threshold_filter(self):
        a, b = make("A"), make("B")
        a.score, b.score = 4, 2
        kept, dropped = filter_by_score([a, b], 3)
        assert [i.title for i in kept] == ["A"]
        assert [i.title for i in dropped] == ["B"]
        assert any("低于阈值" in f for f in dropped[0].review_flags)


class TestScoreItemsRuleMode:
    def test_rule_mode_without_llm(self, client):
        items = [make("钢材出口关税新政", "影响钢材出口")]
        out, trends, stats = score_items(items, client, llm_cfg=None, week_label="2026年第49周")
        assert stats.mode == "rule"
        assert out[0].score >= 1
        assert out[0].summary
        assert trends == []

    def test_llm_config_but_no_key_uses_rule(self, client):
        cfg = LLMConfig(base_url="https://x", api_key="", model="m")
        items = [make("钢材出口", "")]
        _, _, stats = score_items(items, client, llm_cfg=cfg)
        assert stats.mode == "rule"
        assert not cfg.enabled
