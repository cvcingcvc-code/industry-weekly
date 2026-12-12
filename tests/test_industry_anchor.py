"""行业归属校验测试：防止跨行业新闻混入客户报告。"""

from __future__ import annotations

import pytest

from industry_weekly.config import ClientConfig
from industry_weekly.models import NewsItem
from industry_weekly.scorer import rule_score


def make(title: str, snippet: str = "") -> NewsItem:
    return NewsItem(
        title=title,
        url="https://a.com/1",
        source_id="s",
        source_name="测试源",
        snippet=snippet,
    )


@pytest.fixture
def textile() -> ClientConfig:
    return ClientConfig(
        client_id="t",
        name="纺织客户",
        industry="纺织面料 / 外贸",
        keywords=["纺织", "面料", "涤纶", "棉纱", "出口", "关税"],
        score_threshold=3,
        accept_generic_macro=True,
    )


@pytest.fixture
def hardware() -> ClientConfig:
    return ClientConfig(
        client_id="h",
        name="五金客户",
        industry="五金工具 / 外贸制造",
        keywords=["五金", "手工具", "钢材", "出口", "关税"],
        score_threshold=3,
        accept_generic_macro=True,
    )


@pytest.fixture
def chemical_no_macro() -> ClientConfig:
    """化工客户：不接受宏观数据，必须命中化工锚点。"""
    return ClientConfig(
        client_id="c",
        name="化工客户",
        industry="基础化工 / 原材料",
        keywords=["化工", "MDI", "TDI", "聚氨酯", "价格", "出口", "关税", "开工率"],
        industry_anchors=["化工", "MDI", "TDI", "聚氨酯", "树脂", "纯碱", "甲醇"],
        score_threshold=3,
        accept_generic_macro=False,
    )


class TestIndustryAnchor:
    def test_cross_industry_news_rejected(self, textile):
        """汽车行业谈「可持续发展」，纺织客户不该收。"""
        item = make(
            "国际汽联主席：期待与中国在汽车可持续发展方面展开合作",
            "中国在电动汽车领域取得了很多创新发展，生产的电动汽车质量非常好。",
        )
        score, _, reason, flags = rule_score(item, textile)
        assert score <= 1, f"跨行业噪音应被压到 1 分，实际 {score}"
        assert any("行业锚点" in r for r in [reason, *flags])

    def test_sports_news_rejected(self, hardware):
        item = make("某球队夺冠 球迷狂欢", "体育赛事报道，与制造业无关。")
        score, _, _, _ = rule_score(item, hardware)
        assert score <= 1

    def test_real_textile_news_accepted(self, textile):
        item = make(
            "涤纶长丝价格本周上涨3%",
            "纺织原料涤纶长丝报价上调，面料企业采购成本上升。",
        )
        score, _, _, _ = rule_score(item, textile)
        assert score >= 3, f"真实纺织新闻应 >= 3 分，实际 {score}"

    def test_real_hardware_news_accepted(self, hardware):
        item = make("钢材价格指数下跌6.11元/吨", "五金制造原材料钢材现货价格走低。")
        score, _, _, _ = rule_score(item, hardware)
        assert score >= 3

    def test_export_news_accepted_for_both(self, textile, hardware):
        """开启了 accept_generic_macro 的客户，接受海关宏观出口数据。"""
        item = make("前11月出口同比增长5.2%", "海关总署公布外贸出口数据。")
        assert rule_score(item, textile)[0] >= 3
        assert rule_score(item, hardware)[0] >= 3

    def test_steel_news_rejected_for_chemical(self, chemical_no_macro):
        """核心回归：钢材价格新闻不得进入化工客户报告。

        这是真实运行中发现的缺陷——化工报告里全是 H型钢/螺纹钢内容，
        因为「价格」「开工率」等泛词曾被当作行业锚点。
        """
        steel = make(
            "Mysteel日报：钢材价格指数跌6.11元/吨",
            "12月10日，Myspic普钢绝对价格指数变化：综合指数3346.87，螺纹钢指数3267.44。",
        )
        score, _, _, _ = rule_score(steel, chemical_no_macro)
        assert score <= 1, f"钢材新闻不应进入化工报告，实际得分 {score}"

    def test_chemical_news_accepted(self, chemical_no_macro):
        """真正的化工新闻必须被接受。"""
        item = make(
            "MDI价格本周上调800元/吨",
            "聚氨酯原料MDI现货报价上调，下游树脂企业成本压力增加。",
        )
        score, _, _, _ = rule_score(item, chemical_no_macro)
        assert score >= 3, f"真实化工新闻应 >= 3 分，实际 {score}"

    def test_macro_term_only_counts_once(self, chemical_no_macro):
        """未开启 accept_generic_macro 时，纯宏观数据也不能通过。"""
        macro = make("11月CPI同比上涨0.3%", "国家统计局公布居民消费价格指数。")
        score, _, _, _ = rule_score(macro, chemical_no_macro)
        assert score <= 1, f"未开启宏观开关时不应收录宏观数据，实际 {score}"


class TestBodyAnchorException:
    """标题无锚点、正文有锚点时的放行规则。

    真实事故：36氪这类源标题口语化（「8点1氪丨...李飞飞出任AMD副总裁」），
    行业信息全在摘要里。旧实现要求正文凑够 2 个锚点才放行，与关键词命中
    口径（标题+摘要）不一致，导致这类条目被系统性误杀。
    """

    @pytest.fixture
    def ai_client(self) -> ClientConfig:
        return ClientConfig(
            client_id="ai",
            name="AI 客户",
            industry="人工智能 / 企业软件",
            keywords=["大模型", "算力", "推理", "智能体", "AI应用"],
            industry_anchors=["大模型", "人工智能", "智能体", "算力", "企业软件"],
            score_threshold=3,
        )

    def test_single_body_anchor_with_two_keywords_accepted(self, ai_client):
        """标题无锚点，但摘要含 1 个锚点 + 命中 2 个关键词 → 应放行。"""
        item = make(
            "8点1氪丨李飞飞出任AMD副总裁",
            "公司同时宣布加码推理芯片与算力基础设施建设，投入规模超出市场预期。",
        )
        score, _, reason, _ = rule_score(item, ai_client)
        assert score >= 3, f"正文已明确行业归属，应放行；实际 {score}（{reason}）"

    def test_body_anchor_without_enough_keywords_rejected(self, ai_client):
        """摘要只有 1 个锚点、关键词命中不足 2 个 → 仍应拒绝。"""
        item = make("某公司发布季度财报", "财报提到算力采购支出，其余为财务数据。")
        score, _, _, _ = rule_score(item, ai_client)
        assert score <= 1, f"关键词证据不足时应拒绝，实际 {score}"

    def test_steel_still_rejected_after_relaxation(self, chemical_no_macro):
        """放宽后不得回退：钢材新闻正文没有化工锚点，必须继续被拒。"""
        steel = make(
            "Mysteel日报：钢材价格指数跌6.11元/吨",
            "全国H型钢钢厂周生产情况调查统计，开工率下降，价格承压，库存回升。",
        )
        score, _, _, _ = rule_score(steel, chemical_no_macro)
        assert score <= 1, "放宽 body_exception 不能导致钢材污染回潮"


class TestTitleAnchorScores:
    """标题直接命中行业锚点时，应达到阈值而不是被判弱相关。

    真实事故：「[液碱]：供应宽松未改，华东液碱行情弱平衡」这类纯标题条目，
    锚点只用于准入校验、不参与打分，摘要抓不到时被判 1 分淘汰——
    而「液碱」正是客户声明的行业锚点，这条本来就该收。
    """

    @pytest.fixture
    def chem(self) -> ClientConfig:
        return ClientConfig(
            client_id="c",
            name="化工客户",
            industry="基础化工 / 原材料",
            keywords=["化工", "MDI", "聚氨酯", "价格"],
            industry_anchors=["化工", "MDI", "聚氨酯", "液碱", "磷酸", "纯碱"],
            score_threshold=3,
        )

    def test_title_anchor_alone_reaches_threshold(self, chem):
        """标题含锚点、无摘要、关键词未命中 → 仍应 >= 3 分。"""
        item = make("[液碱]：供应宽松未改，华东液碱行情弱平衡", "")
        score, _, reason, _ = rule_score(item, chem)
        assert score >= 3, f"标题已点名行业品种，应达标；实际 {score}（{reason}）"

    def test_no_anchor_no_boost(self, chem):
        """标题无锚点且无摘要 → 不得被抬高。"""
        item = make("某公司发布季度业绩说明", "")
        score, _, _, _ = rule_score(item, chem)
        assert score <= 1

    def test_anchor_boost_does_not_override_exclusion(self, chem):
        """命中排除词时应被压回去，锚点加分不能抵消排除。"""
        item = make("液碱企业跨界做纺织面料", "液碱厂商宣布进入纺织面料领域。")
        client = ClientConfig(
            client_id="c",
            name="化工客户",
            industry="基础化工",
            keywords=["化工", "价格"],
            industry_anchors=["化工", "液碱"],
            exclude_keywords=["纺织", "面料"],
            score_threshold=3,
        )
        score, _, reason, _ = rule_score(item, client)
        assert score < 3, f"排除词应生效，实际 {score}（{reason}）"


class TestMacroScope:
    """宏观数据的适用范围：不是每个客户都该收外贸数据。

    真实事故：文旅客户的 accept_generic_macro 被误设为 true，
    「广东前11个月外贸进出口10.81万亿」进了文旅报告，同一篇也出现在纺织报告。
    景区运营的收入来自客流与门票，与外贸进出口无关。
    """

    @pytest.fixture
    def tourism_no_macro(self) -> ClientConfig:
        return ClientConfig(
            client_id="t",
            name="文旅客户",
            industry="文化旅游 / 景区运营",
            keywords=["文旅", "景区", "民宿", "客流", "门票", "研学"],
            industry_anchors=["文旅", "景区", "民宿", "旅游", "研学", "客流"],
            score_threshold=3,
            accept_generic_macro=False,
        )

    def test_foreign_trade_data_rejected_for_tourism(self, tourism_no_macro):
        item = make(
            "湾区速评丨三艘船里的外贸新答案",
            "12月11日，根据海关总署广东分署发布的外贸数据，今年前11个月，"
            "广东货物贸易进出口达10.81万亿元，增长25.7%，占全国总值21.7%。",
        )
        score, _, reason, _ = rule_score(item, tourism_no_macro)
        assert score <= 1, f"文旅客户不应收录外贸宏观数据，实际 {score}（{reason}）"

    def test_same_item_allowed_for_exporter(self):
        """同一篇对外贸型客户是合法收录，说明拦截依据是客户画像而非内容。"""
        textile = ClientConfig(
            client_id="x",
            name="纺织外贸",
            industry="纺织面料 / 外贸",
            keywords=["纺织", "面料", "外贸", "出口"],
            score_threshold=3,
            accept_generic_macro=True,
        )
        item = make(
            "湾区速评丨三艘船里的外贸新答案",
            "海关总署广东分署发布外贸数据，前11个月货物贸易进出口10.81万亿元，增长25.7%。",
        )
        score, _, _, _ = rule_score(item, textile)
        assert score >= 3, f"外贸客户应可收录该宏观数据，实际 {score}"
