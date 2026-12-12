"""质量自检（QA）：抽样打开原文链接，核对摘要是否忠于原文。

两种抓正文方式：
1. playwright（若已安装浏览器）—— 能处理 JS 渲染页面
2. httpx + BeautifulSoup —— 兜底

判定逻辑（可解释）：
- 数字一致性：摘要中出现的每个数字都必须能在原文正文中找到
- 字符重合度：摘要与正文的最长公共子串覆盖率
- 来源可达性：原文链接 HTTP 状态

任一项不通过则该条记为「未通过核实」，写入 qa.md 供人工复核。
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from bs4 import BeautifulSoup

from industry_weekly import net
from industry_weekly.models import CATEGORY_LABELS, NewsItem

_NUM_RE = re.compile(r"\d+(?:\.\d+)?%?")
_WS = re.compile(r"\s+")


@dataclass
class ArticleText:
    url: str
    status: int | None = None
    title: str = ""
    text: str = ""
    method: str = "none"
    error: str = ""


@dataclass
class QaVerdict:
    item: NewsItem
    article: ArticleText
    numbers_ok: bool = False
    overlap: float = 0.0
    passed: bool = False
    notes: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    return _WS.sub(" ", text or "").strip()


def fetch_with_httpx(url: str, client: Any) -> ArticleText:
    result = ArticleText(url=url)
    try:
        throttle = net.DomainThrottle()
        throttle.wait(url)
        resp = client.get(url)
        result.status = resp.status_code
        if resp.status_code != 200:
            result.error = f"HTTP {resp.status_code}"
            return result
        soup = BeautifulSoup(resp.text, "lxml")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form"]):
            tag.decompose()
        container = (
            soup.find("article")
            or soup.find("div", class_=re.compile(r"(content|article|main|detail|text)", re.I))
            or soup.body
            or soup
        )
        result.title = _clean(container.find("h1").get_text()) if container.find("h1") else ""
        result.text = _clean(container.get_text(" ", strip=True))[:8000]
        result.method = "httpx+bs4"
    except Exception as exc:
        result.error = f"抓取失败：{exc}"
    return result


def fetch_with_playwright(url: str, timeout_ms: int = 25000) -> ArticleText | None:
    """可选路径；未安装浏览器则返回 None，交给调用方降级。"""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return None

    result = ArticleText(url=url, method="playwright")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(user_agent=net.user_agent(), locale="zh-CN")
            resp = page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
            result.status = resp.status if resp else None
            page.wait_for_timeout(1200)
            text = page.evaluate(
                """() => {
                    const el = document.querySelector('article') ||
                               document.querySelector('.article-content, .content, #content, .detail') ||
                               document.body;
                    return el ? el.innerText : '';
                }"""
            )
            result.title = page.title()
            result.text = _clean(text)[:8000]
            browser.close()
    except Exception as exc:
        result.error = f"playwright 失败：{str(exc)[:200]}"
    return result


def _norm_for_compare(text: str) -> str:
    """比对前统一归一化：去掉所有空白、全角标点、括号，只留实义字符。

    不这样做会把「(赵丹媚 韩冰)」和「(赵丹媚韩冰)」判成不同文本，
    产生大量假阴性。
    """
    return re.sub(
        r"[\s\u3000（）()【】\[\]「」『』，。；：、,.；:!?！？\-—…·\"'“”‘’％%]", "", text or ""
    )


def sentence_coverage(summary: str, body: str) -> float:
    """分句覆盖率：摘要中每一句有多少能在原文里找到出处。

    对每句采用「滑窗最大匹配」：在原文中找该句连续片段的最大长度，
    再除以句长。这样「出口增长5.2%」对「出口同比增长5.2%」仍算高度吻合
    （只差插入的两个字），而编造的句子得分为 0。
    """
    norm_body = _norm_for_compare(body)
    if not norm_body:
        return 0.0
    sentences = [s for s in re.split(r"[。！？!?；;]|\.\s+", summary or "") if s.strip()]
    if not sentences:
        return 0.0

    scores: list[float] = []
    for sent in sentences:
        norm_sent = _norm_for_compare(sent)
        if len(norm_sent) < 6:
            scores.append(1.0)  # 过短句子不参与评分，视为不扣分
            continue
        longest = longest_common_substring_len(norm_sent, norm_body)
        scores.append(longest / len(norm_sent))

    return sum(scores) / len(scores)


def longest_common_substring_len(a: str, b: str) -> int:
    """最长公共子串长度（保留作为辅助指标，单点核查用）。"""
    if not a or not b:
        return 0
    if len(a) > len(b):
        a, b = b, a
    best = 0
    lo, hi = 1, len(a)
    while lo <= hi:
        mid = (lo + hi) // 2
        found = any(a[i : i + mid] in b for i in range(len(a) - mid + 1))
        if found:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return best


# 页面常见的模板/版权/免责声明文本：出现在正文里说明抓到的是壳，不是内容
_BOILERPLATE_PATTERNS = (
    r"仅代表作者本人观点",
    r"不代表雨果跨境立场",
    r"如有侵权",
    r"版权",
    r"扫码",
    r"二维码",
    r"关注我们",
    r"点击查看",
    r"以上内容仅",
    r"登录后",
    r"请下载",
)


def is_boilerplate(text: str, min_chars: int = 120, dominant_ratio: float = 0.5) -> bool:
    """判断正文是否「主要是模板文本」。

    注意：几乎所有商业网站页脚都有版权声明，所以不能按「是否出现」判断，
    必须按「模板句子在全文中的占比」判断。正文 <120 字且含模板词才算壳页面；
    长正文里夹几行版权声明属于正常情况。
    """
    if not text:
        return True
    if len(text) < min_chars:
        return True

    sentences = [s for s in re.split(r"[。！？!?；;\n]", text) if s.strip()]
    if not sentences:
        return True
    boiler = 0
    for sent in sentences:
        if any(re.search(p, sent) for p in _BOILERPLATE_PATTERNS):
            boiler += 1
    return (boiler / len(sentences)) >= dominant_ratio


def verify(item: NewsItem, article: ArticleText, min_overlap: float = 0.35) -> QaVerdict:
    verdict = QaVerdict(item=item, article=article)
    if article.status != 200 or not article.text:
        verdict.notes.append(article.error or "正文为空")
        return verdict

    body = article.text + " " + article.title

    # 0) 正文有效性：抓到壳页面时，后面所有指标都不可信
    if is_boilerplate(article.text):
        verdict.notes.append(
            f"正文疑似模板页（{len(article.text)} 字，以版权/扫码等模板文本为主），"
            "无法核实，需人工打开原文"
        )
        return verdict

    source_numbers = set(_NUM_RE.findall(body))
    summary_numbers = set(_NUM_RE.findall(item.summary + " " + item.impact))
    missing = {n for n in summary_numbers if n not in source_numbers}
    verdict.numbers_ok = not missing
    if missing:
        verdict.notes.append(f"数字未在原文出现：{'、'.join(sorted(missing))}")

    verdict.overlap = round(sentence_coverage(item.summary, body), 3)
    if verdict.overlap < min_overlap:
        verdict.notes.append(
            f"摘要中仅 {verdict.overlap:.0%} 的句子能在原文找到（阈值 {min_overlap:.0%}）"
        )

    # 标题关键词核对：标题里的实义词至少出现一个
    title_terms = [t for t in re.split(r"[\s，。、“”（）:：·\-]", item.title) if len(t) >= 2]
    norm_body = _norm_for_compare(body)
    title_ok = any(_norm_for_compare(t) in norm_body for t in title_terms[:3])
    if not title_ok:
        verdict.notes.append("原文未见与标题一致的关键词")

    verdict.passed = verdict.numbers_ok and verdict.overlap >= min_overlap and title_ok
    return verdict


def sample_items(items: list[NewsItem], count: int = 5, seed: int | None = None) -> list[NewsItem]:
    if not items:
        return []
    rng = random.Random(seed)
    if len(items) <= count:
        return list(items)
    return rng.sample(items, count)


def run_qa(
    items: list[NewsItem],
    count: int = 5,
    use_playwright: bool = True,
    seed: int | None = None,
) -> list[QaVerdict]:
    client = net.build_client()
    picked = sample_items(items, count, seed)
    verdicts: list[QaVerdict] = []
    try:
        for item in picked:
            article = ArticleText(url=item.url)
            if use_playwright:
                pw_result = fetch_with_playwright(item.url)
                if pw_result is not None and pw_result.status == 200 and pw_result.text:
                    article = pw_result
                else:
                    article = fetch_with_httpx(item.url, client)
            else:
                article = fetch_with_httpx(item.url, client)
            verdicts.append(verify(item, article))
    finally:
        client.close()
    return verdicts


def render_qa_markdown(
    verdicts: list[QaVerdict],
    bundle_info: dict[str, Any],
    generated_at: datetime | None = None,
) -> str:
    stamp = (generated_at or datetime.now()).strftime("%Y-%m-%d %H:%M")
    total = len(verdicts)
    passed = sum(1 for v in verdicts if v.passed)
    rate = (passed / total * 100) if total else 0.0

    lines = [
        f"# 质量自检报告（QA）— {bundle_info.get('client_name', '')}",
        "",
        f"- 生成时间：{stamp}",
        f"- 报告周期：{bundle_info.get('week_label', '')}",
        f"- 抽样方式：随机抽取 {total} 条（seed={bundle_info.get('seed')}）",
        "- 核实方式：打开原文链接并抓取正文，与摘要做数字/文本对照",
        f"- **核实通过：{passed}/{total}（{rate:.0f}%）**",
        "",
        "---",
        "",
        "## 一、抽样核实明细",
        "",
    ]

    for idx, v in enumerate(verdicts, 1):
        item = v.item
        flag = "✅ 通过" if v.passed else "⚠️ 需人工复核"
        lines += [
            f"### {idx}. {item.title}",
            "",
            f"- **判定**：{flag}",
            f"- **原文链接**：<{item.url}>",
            f"- **来源**：{item.source_name} · {item.published_str}",
            f"- **分类**：{CATEGORY_LABELS.get(item.category, item.category)}　**相关度**：{item.score}/5",
            f"- **抓取方式**：{v.article.method}　**HTTP**：{v.article.status}　**正文长度**：{len(v.article.text)} 字",
            f"- **数字一致性**：{'通过' if v.numbers_ok else '未通过'}",
            f"- **摘要-原文重合度**：{v.overlap:.0%}",
            "",
            "**报告中的摘要**：",
            "",
            f"> {item.summary}",
            "",
            "**对客户的影响**：",
            "",
            f"> {item.impact}",
            "",
        ]
        if v.article.text:
            excerpt = v.article.text[:260].replace("\n", " ")
            lines += ["**原文正文节选（用于人工对照）**：", "", f"> {excerpt}…", ""]
        if v.notes:
            lines += ["**问题**：", ""] + [f"- {n}" for n in v.notes] + [""]
        lines.append("")

    low_conf = [v for v in verdicts if not v.passed]
    lines += [
        "---",
        "",
        "## 二、需要人工审核的低置信内容",
        "",
    ]
    if low_conf:
        lines += ["| 标题 | 原文链接 | 问题 |", "| --- | --- | --- |"]
        for v in low_conf:
            title = v.item.title.replace("|", "／")[:50]
            lines.append(f"| {title} | <{v.item.url}> | {'；'.join(v.notes) or '未通过自动核实'} |")
    else:
        lines.append("本期抽样全部通过自动核实，无待审核项。")
    lines += [
        "",
        "---",
        "",
        "## 三、处理建议",
        "",
        "1. 上表中任一「数字未在原文出现」的条目，对外发送前须删除该数字或改为定性表述。",
        "2. 重合度偏低说明摘要可能引入原文之外的表述，需人工重写。",
        "3. 自动核实通过 ≠ 事实正确，仅表示「摘要未脱离原文」。对外发布前仍需通读关键条目。",
        "",
    ]
    return "\n".join(lines)
