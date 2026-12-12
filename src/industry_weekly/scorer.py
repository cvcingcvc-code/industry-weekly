"""评分 / 分类 / 摘要。

双模式：
- llm  ：调用云端 OpenAI 兼容接口，要求严格 JSON 输出，逐条校验字段
- rule ：无 key 时的可解释降级（关键词权重 + 原文句提取），输出会明确标注未调用 LLM

无论哪种模式，都执行同一套「事实校验」：摘要中的数字若在原文中找不到，则该条标记 needs_review。
"""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import httpx

from industry_weekly.config import ClientConfig, LLMConfig
from industry_weekly.models import CATEGORIES, NewsItem, category_label

# 句子切分：只在「中文句末标点」或「英文句点后跟空白/结束」处切。
# 不能简单用 \. 切分，否则 1073.8 / 78.5% / 3.14 这类小数会被拦腰截断。
_SENT_SPLIT = re.compile(r"(?<=[。！？!?；])\s*|(?<=\.)\s+(?=[A-Z\u4e00-\u9fff])")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?%?")
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.S)


@dataclass
class ScoreStats:
    mode: str = "rule"
    llm_calls: int = 0
    llm_failures: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    input_chars: int = 0
    output_chars: int = 0
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- 规则模式


def _keyword_hits(text: str, keywords: list[str]) -> list[str]:
    low = text.lower()
    return [k for k in keywords if k.lower() in low]


def _weighted_hits(item: NewsItem, keywords: list[str]) -> tuple[list[str], int]:
    """标题命中权重 2，正文命中权重 1。返回 (命中词, 加权分)。"""
    title_low = item.title.lower()
    body_low = f"{item.title} {item.snippet}".lower()
    hits: list[str] = []
    weight = 0
    for kw in keywords:
        k = kw.lower()
        if k in title_low:
            hits.append(kw)
            weight += 2
        elif k in body_low:
            hits.append(kw)
            weight += 1
    return hits, weight


def _source_category_bonus(hint: str) -> int:
    return {"policy": 1, "competitor": 1}.get(hint, 0)


# 宏观经济数据标识词：只在「客户显式接受宏观数据」时才用。
# 与 GENERIC_INDUSTRY_TERMS 不同——后者用于「加一点分」，
# 这里用于「确认这条确实是宏观统计数据，而不是某个行业的泛泛新闻」。
MACRO_DATA_TERMS: tuple[str, ...] = (
    "海关总署",
    "国家统计局",
    "统计局",
    "海关发布",
    "进出口总值",
    "出口总值",
    "工业增加值",
    "社会消费品零售",
    "固定资产投资",
    "cpi",
    "ppi",
    "pmi",
    "采购经理指数",
    "制造业pmi",
    "汇率中间价",
    "人民币汇率",
    "外汇储备",
    "同比增长",
    "环比增长",
    "外贸进出口",
    "货物贸易",
)


def _macro_hits(item: NewsItem) -> list[str]:
    """判断这条是否属于宏观统计/外贸数据。"""
    joined = f"{item.title} {item.snippet}".lower()
    return [t for t in MACRO_DATA_TERMS if t.lower() in joined]


# 供应链/外贸通用词：即使客户没在 keywords 里写，也能识别出「这条与外贸制造有关」
# 目的：避免因关键词过窄导致整期只剩 1 条。命中这些词最多给到 3 分（阈值线），
# 只有同时命中客户自定义关键词才会升到 4-5 分。
GENERIC_INDUSTRY_TERMS: tuple[str, ...] = (
    "出口",
    "进口",
    "外贸",
    "关税",
    "报关",
    "汇率",
    "人民币",
    "海运费",
    "运价",
    "集装箱",
    "港口",
    "供应链",
    "订单",
    "产能",
    "制造业",
    "工业增加值",
    "ppi",
    "cpi",
    "pmi",
    "采购经理",
    "价格指数",
    "原材料",
    "库存",
    "开工率",
    "东南亚",
    "越南",
    "印度",
    "墨西哥",
    "欧盟",
    "美国",
    "反倾销",
    "贸易壁垒",
)


def rule_score(item: NewsItem, client: ClientConfig) -> tuple[int, str, str, list[str]]:
    """规则打分。

    分档设计（与阈值 3 对齐）：
      1 分：无任何命中
      2 分：只有弱信号（通用词单次命中 / 行业源）
      3 分：明确的行业相关性（客户关键词加权 >= 2，或通用词命中 >= 2）
      4 分：客户关键词强命中（加权 >= 3）或命中竞品
      5 分：命中竞品且客户关键词加权 >= 2
    """
    hits, hit_weight = _weighted_hits(item, client.keywords)
    comp_hits = _keyword_hits(f"{item.title} {item.snippet}", client.competitor_names)
    exclusions = _keyword_hits(f"{item.title} {item.snippet}", client.exclude_keywords)
    generic = _keyword_hits(f"{item.title} {item.snippet}", list(GENERIC_INDUSTRY_TERMS))
    # 锚点只在标题里认：正文里出现的「可持续」「供应链」等泛词不足以判定行业归属
    anchor_list = list(_industry_anchors(client))
    anchors = _keyword_hits(item.title, anchor_list)
    body_anchors = _keyword_hits(item.snippet, anchor_list)

    score = 1
    reasons: list[str] = []
    flags: list[str] = []

    if hits:
        reasons.append(f"命中客户关键词 {len(hits)} 个（{'、'.join(hits[:4])}）")
        if hit_weight >= 4:
            score = 4
        elif hit_weight >= 2:
            score = 3
        else:
            score = 2

    if generic:
        reasons.append(f"命中行业通用词（{'、'.join(generic[:3])}）")
        score = max(score, 3 if len(generic) >= 2 else 2)

    if comp_hits:
        score = max(score, 4) if hit_weight < 2 else 5
        reasons.append(f"命中竞品（{'、'.join(comp_hits[:3])}）")

    # 标题里直接出现行业锚点词：行业归属是明确事实，不只是「擦边相关」。
    # 客户既然把「液碱」「磷酸」写进 industry_anchors，就意味着这类标题就是
    # 他想看的行业新闻；旧实现只用锚点做准入校验、不给分，导致
    # 「[液碱]：供应宽松未改」这类纯标题条目在无摘要时被判 1 分淘汰。
    # 锚点已过泛词黑名单，这里不会引入「价格/出口」类噪音。
    if anchors:
        score = max(score, 3)
        if not hits:
            reasons.append(f"标题命中行业锚点（{'、'.join(anchors[:3])}）")

    # 行业归属校验：标题里没有任何行业锚点 -> 判为跨行业噪音
    # 允许两种例外：
    #   1) 标题无锚点但正文命中行业锚点，且同时命中 >=2 个客户关键词。
    #      原实现要求正文锚点 >=2，与关键词命中口径不一致（关键词看标题+摘要，
    #      锚点却要求摘要里凑够 2 个），实测导致 36氪 这类"标题口语化、摘要才是
    #      正文"的源被系统性误杀：如「李飞飞出任AMD副总裁」标题无锚点，摘要含
    #      「算力」，本来就该收。锚点本身已过黑名单（价格/出口/关税等全被剔除），
    #      因此 1 个正文锚点已足以证明行业归属。
    #   2) 客户显式开启 accept_generic_macro，且这条确实是宏观经济数据
    #      （海关/统计局/CPI/PPI/PMI/汇率等）。出口占比高的客户需要这类数据，
    #      但它不能成为「任何出口新闻都能进」的后门，所以必须同时命中宏观词。
    if not anchors:
        body_exception = len(body_anchors) >= 1 and len(hits) >= 2
        macro_exception = client.accept_generic_macro and bool(_macro_hits(item))
        if not (body_exception or macro_exception):
            if score >= 2:
                flags.append("标题未命中任何行业锚点词，疑似跨行业噪音")
            score = min(score, 1)
            reasons.append("无行业锚点，降为无关")
        elif macro_exception and not body_exception:
            reasons.append("按客户设置接受宏观外贸数据")

    if _source_category_bonus(item.category_hint) and score >= 3:
        score = min(5, score + 1)

    if exclusions:
        score = max(1, score - 2)
        reasons.append(f"命中排除词（{'、'.join(exclusions[:3])}）")

    score = max(1, min(5, score))

    if not item.snippet:
        flags.append("无摘要原文，仅凭标题判断")
    if not hits and generic and anchors:
        flags.append("仅命中行业通用词，未命中客户专属关键词")

    return score, _classify(item, comp_hits), "；".join(reasons) or "仅弱相关", flags


# 分类优先级：政策 > 竞品 > 原材料 > 海外需求 > 市场
# 政策文件常同时提到出口/价格，需优先判定为政策，否则会被误归到海外需求。
_CATEGORY_RULES: tuple[tuple[str, str], ...] = (
    (
        "policy",
        r"(关税|出口退税|商务部|海关总署|政策|办法|条例|通知|征求意见|补贴|配额|"
        r"反倾销|反补贴|管制|清单|税则|自贸协定)",
    ),
    (
        "raw_material",
        r"(铜价|铝价|钢价|锌|镍|塑料|pvc|棉花|棉纱|涤纶|长丝|纱线|坯布|"
        r"原材料|期货|现货|价格指数|库存)",
    ),
    (
        "overseas_demand",
        r"(出口|进口|订单|海外|东南亚|欧美|中东|拉美|航运|海运费|运价|港口|集装箱|外需)",
    ),
    ("market", r"(市场|行业|产能|需求|消费|投资|增长|下滑|涨价|跌价)"),
)


def _classify(item: NewsItem, competitor_hits: list[str]) -> str:
    hint = item.category_hint if item.category_hint in CATEGORIES else "market"
    joined = f"{item.title} {item.snippet}"

    # 命中竞品名称时，若同时出现动作词，判定为竞品动态（优先级高于原材料/市场）
    if competitor_hits and re.search(
        r"(新品|发布|扩产|投产|融资|签约|中标|召回|收购|合作)", joined
    ):
        return "competitor"

    for category, pattern in _CATEGORY_RULES:
        if category == "policy" and re.search(pattern, joined):
            return "policy"

    if competitor_hits:
        return "competitor"

    for category, pattern in _CATEGORY_RULES[1:]:
        if re.search(pattern, joined, re.I):
            return category

    return hint


# 各行业专属锚点词：命中任一即视为「确实属于该行业」。
# 目的：防止「可持续发展」「供应链」这类通用词把跨行业新闻（如汽车/体育）
# 误拉进纺织或五金客户的报告。
INDUSTRY_ANCHORS: dict[str, tuple[str, ...]] = {
    "五金": (
        "五金",
        "工具",
        "紧固件",
        "螺丝",
        "轴承",
        "金属制品",
        "机械",
        "钢材",
        "冷轧",
        "热轧",
        "铜",
        "铝",
        "铸造",
        "冲压",
        "模具",
    ),
    "纺织": (
        "纺织",
        "面料",
        "涤纶",
        "棉",
        "纱",
        "坯布",
        "印染",
        "染费",
        "服装",
        "家纺",
        "化纤",
        "长丝",
        "针织",
        "无纺",
    ),
    "外贸": (
        "出口",
        "进口",
        "外贸",
        "报关",
        "关税",
        "跨境",
        "海运",
        "运价",
        "集装箱",
        "汇率",
        "订单",
        "采购商",
        "海外仓",
    ),
}


# 不能单独作为「行业归属证据」的泛词。
# 这些都是跨行业通用的漂亮词，任何行业新闻都可能出现，用作锚点会放进噪音。
# 第二组是「通用商业词」：价格/涨价/出口/关税/汇率等。它们几乎出现在所有
# 财经与产业新闻标题里（如「钢材价格表」「成品油价格不作调整」），
# 一旦被当作锚点，就会让其他行业的新闻畅通无阻地进入本行业报告。
GENERIC_ANCHOR_BLACKLIST: frozenset[str] = frozenset(
    {
        # 跨行业漂亮词
        "可持续",
        "可持续发展",
        "绿色",
        "低碳",
        "创新",
        "数字化",
        "智能",
        "发展",
        "合作",
        "市场",
        "行业",
        "趋势",
        "机遇",
        "转型",
        "升级",
        "供应链",
        "产业链",
        "高质量发展",
        "新质生产力",
        "一带一路",
        # 通用商业词（不加黑会让钢材新闻混进化工报告）
        "价格",
        "涨价",
        "跌价",
        "调价",
        "提价",
        "降价",
        "毛利",
        "利润",
        "成本",
        "出口",
        "进口",
        "外贸",
        "关税",
        "报关",
        "汇率",
        "订单",
        "需求",
        "产能",
        "库存",
        "交期",
        "客户",
        "营收",
        "融资",
        "增长",
        "下滑",
        "价格战",
        "人民币",
        "美元",
        "补贴",
        "配额",
        "开工率",
        "装机",
        "并网",
        "合规",
        "认证",
        "备案",
        "数据安全",
        "国产替代",
        "出海",
        "渠道",
        "平台",
        "客单价",
        "转化率",
        "广告费",
        "退货率",
        "选品",
        "爆品",
        "佣金",
        "竞价",
        "订阅收入",
        "限产",
        "环保",
        "安全生产",
        "危化品",
        "装置检修",
        "原油",
        "煤炭",
        "燃油附加费",
        "附加费",
        "涨价函",
        "运价",
        "运力",
        "旺季",
        "淡季",
        "假期",
        "黄金周",
        "消费券",
        "促消费",
    }
)


def _industry_anchors(client: ClientConfig) -> tuple[str, ...]:
    """根据客户行业与关键词推断锚点词集合（已剔除泛词）。

    优先级从高到低：
      1) 客户显式声明的 industry_anchors —— 最可靠，直接采用
      2) 内置行业词典（按 industry 字段包含匹配） + 客户关键词
      3) 竞品名

    为什么显式声明时不混入关键词：关键词里有大量通用商业词（价格、出口、
    关税），它们会被黑名单剔除，但剩下的仍然过宽。客户既然明确写了
    industry_anchors，就说明他知道什么词代表自己的行业，按他写的来最准。
    """
    anchors: list[str] = []

    if client.industry_anchors:
        # 显式声明：只信这个 + 竞品名（竞品名是客观的行业标识）
        anchors.extend(client.industry_anchors)
        anchors.extend(client.competitor_names)
    else:
        industry = client.industry or ""
        for key, words in INDUSTRY_ANCHORS.items():
            if key in industry:
                anchors.extend(words)
        anchors.extend(client.keywords)
        anchors.extend(client.competitor_names)

    seen: set[str] = set()
    out: list[str] = []
    for a in anchors:
        low = a.lower().strip()
        if not low or low in seen or low in GENERIC_ANCHOR_BLACKLIST:
            continue
        seen.add(low)
        out.append(a)
    return tuple(out)


def rule_summary(item: NewsItem) -> tuple[str, str]:
    """从原文片段抽两句作为摘要，并给出有依据的影响判断。"""
    source_text = item.snippet or item.title
    sentences = [s.strip() for s in _SENT_SPLIT.split(source_text) if s.strip()]
    picked = sentences[:2] if sentences else [item.title]
    summary = _truncate_at_sentence("".join(_ensure_period(s) for s in picked), 220)
    return summary, _rule_impact(item)


# 三段式影响分析（事实 / 推测 / 建议）。
# 设计意图：读者要能分清哪一句是原文事实、哪一句是本系统的推断、哪一句是行动建议。
# 规则模式下「事实」直接引用原文片段，「推测」只做条件句不做断言，「建议」给可执行动作。
_ACTION_BY_CATEGORY: dict[str, str] = {
    "policy": "核对生效时间与适用范围；若涉及自家产品税则，同步给关务与报价负责人。",
    "raw_material": "复核当前报价里的成本假设与锁价周期，必要时提前锁定采购量。",
    "competitor": "对照自家产品线与本条动作，判断是否需要跟进（价格/交期/新品）。",
    "overseas_demand": "同步给业务与计划部门，评估在手订单的排产与交付节奏。",
    "market": "作为背景信息记录，暂不单独调整经营动作。",
}

_INFERENCE_BY_CATEGORY: dict[str, str] = {
    "policy": "若政策正式落地且覆盖本行业，可能改变准入条件或成本结构。",
    "raw_material": "若价格趋势延续，下一报价周期的原料成本可能同步变化。",
    "competitor": "若竞品形成规模动作，同价位段的竞争强度可能上升。",
    "overseas_demand": "若外需或运价持续变化，订单节奏与交付成本可能受影响。",
    "market": "属于行业面上的变化，对单家企业的直接影响需结合自身订单判断。",
}


def rule_impact_triplet(item: NewsItem) -> tuple[str, str, str]:
    """返回 (事实引用, 推测, 建议)。事实引用来自原文，不是生成的。"""
    observed = item.evidence or (item.snippet[:80] if item.snippet else "")
    if not observed:
        observed = "（原文未提供可引用的具体数字或结论，仅有标题）"
    inference = _INFERENCE_BY_CATEGORY.get(item.category, _INFERENCE_BY_CATEGORY["market"])
    action = _ACTION_BY_CATEGORY.get(item.category, _ACTION_BY_CATEGORY["market"])
    return observed, inference, action


def _rule_impact(item: NewsItem) -> str:
    """保留原接口：单句影响描述，供旧调用方与测试使用。"""
    base = _IMPACT_BY_CATEGORY.get(item.category, _IMPACT_BY_CATEGORY["market"])
    if not item.snippet:
        return f"仅有标题可判断，需打开原文确认细节。{base}"
    return base


# 影响判断只陈述「这条属于什么变化」，不做因果推断，避免编造。
_IMPACT_BY_CATEGORY = {
    "policy": "政策类变化可能改变准入条件或成本结构，建议核对生效时间与适用范围后再调整报价条款。",
    "raw_material": "原材料价格变动直接影响采购成本，建议复核当前报价的成本假设与锁价周期。",
    "competitor": "竞品动作可能影响同价位段的竞争格局，建议对照自家产品线评估是否需要跟进。",
    "overseas_demand": "外需或物流变化会影响订单节奏与交付成本，建议同步给业务与计划部门。",
    "market": "属于行业面上的变化，建议作为背景信息，暂不单独调整经营动作。",
}


def _rule_impact(item: NewsItem) -> str:
    base = _IMPACT_BY_CATEGORY.get(item.category, _IMPACT_BY_CATEGORY["market"])
    if not item.snippet:
        return f"仅有标题可判断，需打开原文确认细节。{base}"
    return base


def _ensure_period(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    if text[-1] in "。！？!?.":
        return text
    # 以分号/逗号结尾时替换为句号，避免出现「；。」
    if text[-1] in "；;，,":
        return text[:-1] + "。"
    return text + "。"


def _truncate_at_sentence(text: str, limit: int) -> str:
    """按句末标点截断，绝不在句子中间切断。

    直接 slice(0, 220) 会把「同比增长78.5%」切成「同比增长78.」，
    既读起来断句，又会让 QA 拿「78」去比对原文而误判为「原文没有的数字」。
    """
    text = text.strip()
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = max(head.rfind("。"), head.rfind("！"), head.rfind("？"), head.rfind("."))
    if cut >= limit // 3:
        return head[: cut + 1]
    return head.rstrip("，,、；; ") + "……"


# --------------------------------------------------------------------------- 事实校验


def numbers_in(text: str) -> set[str]:
    return set(_NUM_RE.findall(text or ""))


def verify_against_source(summary: str, impact: str, source_text: str) -> tuple[bool, list[str]]:
    """摘要中的数字必须能在原文中找到；找不到则要求人工复核。"""
    flags: list[str] = []
    source_numbers = numbers_in(source_text)
    for sentence in (summary, impact):
        for num in numbers_in(sentence):
            if num not in source_numbers:
                flags.append(f"数字「{num}」未在原文中出现")
    if not source_text.strip():
        flags.append("缺少原文正文，无法校验事实")
    return (len(flags) == 0), flags


# --------------------------------------------------------------------------- LLM 模式


SYSTEM_PROMPT = """你是一名 B2B 行业情报分析师。你只根据用户给出的原文片段工作，严禁引入片段之外的事实、数字或推断。
若原文信息不足以支撑判断，就把 confidence 设为 "low"。

只输出一个 JSON 对象，不要任何解释文字、不要 Markdown 代码块。格式：
{
  "items": [
    {
      "index": 0,
      "score": 1-5 的整数（5=与客户业务强相关，1=无关）,
      "category": "policy|market|competitor|raw_material|overseas_demand 之一",
      "summary": "严格 2 句中文摘要，只复述原文事实，不超过 120 字",
      "impact": "1 句，说明对客户的具体影响，不超过 60 字",
      "confidence": "high|medium|low",
      "unsupported": ["列出你在摘要中无法由原文支撑的说法，没有则空数组"]
    }
  ],
  "trends": [
    {"text": "整体趋势判断，一句不超过 50 字", "basis": "该判断依据的原文 index 列表，如 [0,3]"}
  ]
}
trends 必须正好 3 条，且每条都要有 basis。"""


def build_user_prompt(client: ClientConfig, items: list[NewsItem], week_label: str) -> str:
    comp = "、".join(client.competitor_names) or "（未指定）"
    regions = "、".join(client.regions) or "（未指定）"
    lines = [
        "# 客户画像",
        f"客户：{client.name}",
        f"行业：{client.industry}",
        f"业务简述：{client.summary}",
        f"关注关键词：{'、'.join(client.keywords)}",
        f"竞品：{comp}",
        f"关注地区：{regions}",
        f"报告周期：{week_label}",
        "",
        "# 待评估条目",
    ]
    for idx, item in enumerate(items):
        body = (item.snippet or "").strip() or "（无摘要，仅有标题）"
        lines.append(
            f"[{idx}] 标题：{item.title}\n"
            f"    来源：{item.source_name}（{item.published_str}）\n"
            f"    原文片段：{body[:600]}"
        )
    lines.append("")
    lines.append(f"请评估以上 {len(items)} 条，按 JSON 格式返回。")
    return "\n".join(lines)


class LLMClient:
    """OpenAI 兼容 /chat/completions 的最小封装，带用量统计与重试。"""

    def __init__(self, cfg: LLMConfig, stats: ScoreStats) -> None:
        self.cfg = cfg
        self.stats = stats
        self._lock = threading.Lock()
        self._client = httpx.Client(
            timeout=httpx.Timeout(cfg.timeout, connect=20.0),
            headers={
                "Authorization": f"Bearer {cfg.api_key}",
                "Content-Type": "application/json",
            },
        )

    def close(self) -> None:
        self._client.close()

    def chat(self, system: str, user: str, max_retries: int = 2) -> tuple[str, int, int]:
        url = f"{self.cfg.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.cfg.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self.cfg.temperature,
            "max_tokens": self.cfg.max_tokens,
            "response_format": {"type": "json_object"},
        }
        last_error: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                resp = self._client.post(url, json=payload)
                if resp.status_code == 400 and "response_format" in resp.text:
                    payload.pop("response_format", None)
                    resp = self._client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                content = data["choices"][0]["message"]["content"] or ""
                usage = data.get("usage") or {}
                with self._lock:
                    self.stats.llm_calls += 1
                    self.stats.prompt_tokens += int(usage.get("prompt_tokens") or 0)
                    self.stats.completion_tokens += int(usage.get("completion_tokens") or 0)
                return (
                    content,
                    int(usage.get("prompt_tokens") or 0),
                    int(usage.get("completion_tokens") or 0),
                )
            except Exception as exc:
                last_error = exc
                if attempt < max_retries:
                    import time

                    time.sleep(2 * (attempt + 1))
        with self._lock:
            self.stats.llm_failures += 1
            self.stats.errors.append(str(last_error)[:200])
        raise RuntimeError(f"LLM 调用失败：{last_error}")


def parse_llm_json(raw: str) -> dict[str, Any]:
    """从可能带代码块/前后缀的返回里提取 JSON 对象。"""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = _JSON_BLOCK_RE.search(text)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON 解析失败：{exc}") from exc
    raise ValueError("返回中找不到 JSON 对象")


def apply_llm_payload(
    payload: dict[str, Any], items: list[NewsItem], client: ClientConfig
) -> tuple[list[NewsItem], list[dict[str, str]], list[str]]:
    """把 LLM 输出写回条目，逐字段校验，扔掉越界与无出处的部分。"""
    problems: list[dict[str, str]] = []
    trends: list[str] = []
    by_index: dict[int, dict[str, Any]] = {}

    for entry in payload.get("items") or []:
        if not isinstance(entry, dict):
            continue
        try:
            idx = int(entry.get("index"))
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(items):
            by_index[idx] = entry

    for idx, item in enumerate(items):
        entry = by_index.get(idx)
        if entry is None:
            problems.append({"title": item.title[:60], "issue": "LLM 未返回该条结果"})
            item.score = 0
            item.needs_review = True
            item.review_flags.append("LLM 未返回结果")
            continue

        try:
            score = int(entry.get("score"))
        except (TypeError, ValueError):
            score = 0
        if not 1 <= score <= 5:
            problems.append(
                {"title": item.title[:60], "issue": f"score 越界：{entry.get('score')!r}"}
            )
            score = max(1, min(5, score))

        category = str(entry.get("category") or "").strip()
        if category not in CATEGORIES:
            problems.append({"title": item.title[:60], "issue": f"category 非法：{category!r}"})
            category = item.category_hint if item.category_hint in CATEGORIES else "market"

        summary = str(entry.get("summary") or "").strip()
        impact = str(entry.get("impact") or "").strip()
        confidence = str(entry.get("confidence") or "medium").strip().lower()
        if confidence not in {"high", "medium", "low"}:
            confidence = "medium"

        item.score = score
        item.category = category
        item.summary = summary
        item.impact = impact
        item.confidence = confidence
        item.reason = "LLM 评估"

        # 事实校验：数字出处 + LLM 自述无出处
        unsupported = [str(u) for u in (entry.get("unsupported") or []) if str(u).strip()]
        faithful, flags = verify_against_source(summary, impact, f"{item.title} {item.snippet}")
        flags.extend(unsupported)
        if confidence == "low":
            flags.append("LLM 自评置信度低")
        if flags and not faithful:
            flags.append("摘要与原文存在出入")
        if flags:
            item.needs_review = True
            item.review_flags.extend(flags)
            item.review_flags.extend(flags)

    for entry in payload.get("trends") or []:
        if isinstance(entry, dict):
            text = str(entry.get("text") or "").strip()
            basis = entry.get("basis") or []
            if not text:
                continue
            if not basis:
                problems.append({"title": "趋势判断", "issue": f"缺少依据：{text[:40]}"})
                continue
            trends.append(f"{text}（依据条目 {basis}）")
        elif isinstance(entry, str) and entry.strip():
            problems.append({"title": "趋势判断", "issue": f"缺少依据：{entry[:40]}"})

    return items, problems, trends


# --------------------------------------------------------------------------- 统一入口


def _chunks(seq: list[NewsItem], size: int) -> list[list[NewsItem]]:
    return [seq[i : i + size] for i in range(0, len(seq), size)]


def score_items(
    items: list[NewsItem],
    client: ClientConfig,
    llm_cfg: LLMConfig | None = None,
    week_label: str = "",
    batch_size: int = 12,
) -> tuple[list[NewsItem], list[str], ScoreStats]:
    """返回 (打分后的条目, 趋势判断, 统计)。低于阈值由调用方过滤。"""
    stats = ScoreStats()

    if llm_cfg is None or not llm_cfg.enabled:
        stats.mode = "rule"
        stats.notes.append("未配置 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL，使用规则模式")
        for item in items:
            score, category, reason, flags = rule_score(item, client)
            item.score = score
            item.category = category
            item.reason = reason
            summary, impact = rule_summary(item)
            item.summary = summary
            item.impact = impact
            # 三段式：事实/推测/建议 分开存，避免混成一句套话
            observed, inference, action = rule_impact_triplet(item)
            item.impact_observed = observed
            item.impact_inference = inference
            item.impact_action = action
            item.confidence = "medium" if score >= 3 else "low"
            faithful, vflags = verify_against_source(
                summary, impact, f"{item.title} {item.snippet}"
            )
            item.review_flags.extend([*flags, *vflags])
            if not faithful:
                item.review_flags.append("摘要与原文存在出入")
            item.needs_review = bool(item.review_flags) or score >= 4
        return items, [], stats

    stats.mode = "llm"
    llm = LLMClient(llm_cfg, stats)
    all_trends: list[str] = []
    problems: list[dict[str, str]] = []

    try:
        batches = _chunks(items, batch_size)
        # 并发上限由配置控制（默认 2），避免打爆小配置机器与 API 限流
        with ThreadPoolExecutor(max_workers=max(1, llm_cfg.concurrency)) as pool:
            futures = [
                pool.submit(llm.chat, SYSTEM_PROMPT, build_user_prompt(client, batch, week_label))
                for batch in batches
            ]
            for batch, future in zip(batches, futures, strict=False):
                try:
                    raw, _pin, _pout = future.result()
                    stats.input_chars += len(build_user_prompt(client, batch, week_label))
                    stats.output_chars += len(raw)
                    payload = parse_llm_json(raw)
                    _, probs, trends = apply_llm_payload(payload, batch, client)
                    problems.extend(probs)
                    if trends:
                        all_trends.extend(trends)
                except Exception as exc:
                    stats.llm_failures += 1
                    stats.errors.append(str(exc)[:200])
                    for item in batch:
                        score, category, reason, flags = rule_score(item, client)
                        item.score = score
                        item.category = category
                        item.reason = f"LLM 失败，规则兜底：{reason}"
                        summary, impact = rule_summary(item)
                        item.summary = summary
                        item.impact = impact
                        item.confidence = "low"
                        item.needs_review = True
                        item.review_flags.extend([*flags, "LLM 调用失败，已降级"])
    finally:
        llm.close()

    stats.notes.extend(p["issue"] for p in problems[:20])
    # 趋势最多保留 3 条；不足则由调用方兜底生成
    return items, all_trends[:3], stats


def filter_by_score(items: list[NewsItem], threshold: int) -> tuple[list[NewsItem], list[NewsItem]]:
    kept = [i for i in items if i.score >= threshold]
    dropped = [i for i in items if i.score < threshold]
    for item in dropped:
        item.review_flags.append(f"得分 {item.score} 低于阈值 {threshold}，已剔除")
    return kept, dropped


# --------------------------------------------------------------------------- 机会 / 风险 / 下周关注

# 涨价类词与降价类词：用来判断「这条对客户是有利还是不利」。
_PRICE_UP = ("涨价", "上涨", "上调", "走高", "攀升", "提价", "涨", "库存下降", "供应紧张")
_PRICE_DOWN = ("跌价", "下跌", "下调", "走低", "回落", "降价", "跌", "库存上升", "供应宽松")
_DEMAND_UP = ("订单增长", "需求回升", "出口增长", "抢单", "爆单", "需求旺盛", "回暖")
_DEMAND_DOWN = ("订单下降", "需求疲软", "出口下滑", "取消订单", "需求走弱", "萎缩")
_RISK_WORDS = (
    "反倾销",
    "反补贴",
    "关税",
    "制裁",
    "管制",
    "禁令",
    "调查",
    "召回",
    "涨价",
    "缺货",
    "紧张",
    "延期",
    "罢工",
    "限电",
    "停产",
    "壁垒",
    "汇率波动",
)
_OPP_WORDS = (
    "补贴",
    "降税",
    "免税",
    "自贸",
    "订单增长",
    "需求回升",
    "扩张",
    "利好",
    "放宽",
    "降准",
    "降息",
)


def _contains_any(text: str, words: tuple[str, ...]) -> list[str]:
    low = text.lower()
    return [w for w in words if w.lower() in low]


def derive_signals(items: list[NewsItem]) -> tuple[list[dict], list[dict], list[dict]]:
    """从已入选条目里归纳「商业机会 / 风险预警 / 下周关注」。

    重要：这里只做**可追溯的归纳**，每条都带 basis（依据哪条标题），
    不是凭空生成观点。规则模式下这些标注为「推测」，不冒充分析结论。
    返回三个 dict 列表，字段与 models.Signal 对齐。
    """
    from industry_weekly.models import ASSERTION_INFERENCE, ASSERTION_RECOMMENDATION

    opportunities: list[dict] = []
    risks: list[dict] = []
    watch: list[dict] = []

    for item in items:
        joined = f"{item.title} {item.snippet}"
        opp_hits = _contains_any(joined, _OPP_WORDS)
        risk_hits = _contains_any(joined, _RISK_WORDS)
        up = _contains_any(joined, _PRICE_UP)
        down = _contains_any(joined, _PRICE_DOWN)
        dem_up = _contains_any(joined, _DEMAND_UP)
        dem_down = _contains_any(joined, _DEMAND_DOWN)

        # 机会：政策利好 / 需求回升 / 原料降价（对采购方是机会）
        if opp_hits or dem_up:
            reason = "；".join(opp_hits + dem_up) or "利好信号"
            opportunities.append(
                {
                    "text": f"「{item.title[:44]}」出现{('、'.join((opp_hits + dem_up)[:2]))}信号，"
                    f"可作为拓展或议价的切入点。",
                    "basis": f"依据：{item.source_name}｜{item.title[:60]}",
                    "assertion": ASSERTION_INFERENCE,
                    "severity": "medium",
                }
            )
        if item.category == "raw_material" and down:
            opportunities.append(
                {
                    "text": f"原料端出现{('、'.join(down[:2]))}，采购成本压力短期缓解，可考虑补充库存或重谈报价。",
                    "basis": f"依据：{item.source_name}｜{item.title[:60]}",
                    "assertion": ASSERTION_INFERENCE,
                    "severity": "medium",
                }
            )

        # 风险：贸易壁垒 / 成本上行 / 需求走弱
        severity = (
            "high" if any(w in joined for w in ("反倾销", "制裁", "禁令", "关税")) else "medium"
        )
        if risk_hits or dem_down or (item.category == "raw_material" and up):
            reason = "；".join(risk_hits + dem_down + up) or "不利信号"
            risks.append(
                {
                    "text": f"「{item.title[:44]}」涉及{reason[:40]}，需评估对成本或交付的影响。",
                    "basis": f"依据：{item.source_name}｜{item.title[:60]}",
                    "assertion": ASSERTION_INFERENCE,
                    "severity": severity,
                }
            )

        # 下周关注：政策类与竞品类天然需要持续跟踪
        if item.category in {"policy", "competitor"} or item.needs_review:
            watch.append(
                {
                    "text": f"持续跟踪「{item.title[:44]}」的后续进展"
                    f"{'（该条待复核）' if item.needs_review else ''}。",
                    "basis": f"依据：{item.source_name}｜{item.published_str}",
                    "assertion": ASSERTION_RECOMMENDATION,
                    "severity": "medium",
                }
            )

    # 去重并限制条数，避免报告被同类信号刷满
    def _dedupe(seq: list[dict], limit: int) -> list[dict]:
        seen: set[str] = set()
        out: list[dict] = []
        for s in seq:
            key = s["basis"]
            if key in seen:
                continue
            seen.add(key)
            out.append(s)
            if len(out) >= limit:
                break
        return out

    # 高风险排前面
    risks.sort(key=lambda r: 0 if r.get("severity") == "high" else 1)
    return _dedupe(opportunities, 4), _dedupe(risks, 4), _dedupe(watch, 4)


def category_name(key: str) -> str:
    return category_label(key)
