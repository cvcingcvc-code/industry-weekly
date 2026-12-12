"""渲染：Markdown / HTML 邮件 / 社交版 / PDF。"""

from __future__ import annotations

import base64
import mimetypes
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from industry_weekly import paths
from industry_weekly.config import Branding, ClientConfig
from industry_weekly.models import (
    CATEGORY_ORDER,
    NewsItem,
    ReportBundle,
    assertion_label,
    category_label,
)


def _make_env(trim_blocks: bool = True) -> Environment:
    """Markdown 模板必须关闭 trim_blocks。

    Jinja 的 trim_blocks 会吃掉 `%}` 之后的第一个换行，导致行内 {% if %}
    把下一行「粘」到当前行（例如 `相关度 3/5- **摘要**`）。
    Markdown 对多余空行不敏感，所以纯文本模板一律 trim_blocks=False。
    """
    env = Environment(
        loader=FileSystemLoader(str(paths.templates_root())),
        autoescape=select_autoescape(["html", "xml"]),
        undefined=StrictUndefined,
        trim_blocks=trim_blocks,
        lstrip_blocks=True,
    )
    env.filters["cat_label"] = category_label
    env.filters["assert_label"] = assertion_label
    env.filters["mdlink"] = _md_escape
    return env


def _md_escape(text: str) -> str:
    return re.sub(r"([\[\]()`*_])", r"\\\1", text or "")


def logo_data_uri(logo_path: str) -> str:
    """把 logo 内联成 data URI，保证邮件客户端能显示。"""
    if not logo_path:
        return ""
    path = Path(logo_path)
    if not path.exists():
        return ""
    mime = mimetypes.guess_type(path.name)[0] or "image/svg+xml"
    payload = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{payload}"


def _apply_client_branding(branding: Branding, client: ClientConfig) -> Branding:
    """把客户配置里的 branding 覆盖应用到全局品牌上。

    客户级覆盖让同一套系统可以为不同客户输出不同署名的报告：
    客户 A 希望报告挂自己的公司名与品牌色，客户 B 希望挂服务商的名字。
    只覆盖客户显式给出的字段，其余沿用全局 branding。
    """
    if not client.branding:
        return branding
    from dataclasses import replace

    mapping = {
        "company_name": "COMPANY_NAME",
        "company_name_en": "COMPANY_NAME_EN",
        "tagline": "TAGLINE",
        "website": "WEBSITE",
        "contact_email": "CONTACT_EMAIL",
        "contact_phone": "CONTACT_PHONE",
        "address": "ADDRESS",
        "primary_color": "PRIMARY_COLOR",
        "accent_color": "ACCENT_COLOR",
        "footer_note": "FOOTER_NOTE",
        "unsubscribe_url": "UNSUBSCRIBE_URL",
    }
    # 客户可用小写键或大写键，两种都接受
    normalized = {k.upper(): v for k, v in client.branding.items()}
    changes: dict[str, Any] = {}
    for field_name, env_key in mapping.items():
        value = normalized.get(env_key)
        if value:
            changes[field_name] = value
    return replace(branding, **changes) if changes else branding


def _report_context(
    bundle: ReportBundle, client: ClientConfig, branding: Branding
) -> dict[str, Any]:
    branding = _apply_client_branding(branding, client)
    grouped = bundle.by_category()
    sections = []
    for cat in CATEGORY_ORDER:
        items = grouped.get(cat, [])
        if items:
            sections.append({"key": cat, "label": category_label(cat), "items": items})

    review_items = [i for i in bundle.items if i.needs_review]
    total = len(bundle.items)

    return {
        "bundle": bundle,
        "client": client,
        "branding": branding,
        "branding_logo": logo_data_uri(branding.logo_path),
        "sections": sections,
        "review_items": review_items,
        "total": total,
        # 八段结构取数
        "core_items": bundle.core_items(),
        "raw_material_items": bundle.raw_material_items(),
        "policy_market_items": bundle.policy_market_items(),
        "untrusted_date_items": bundle.untrusted_date_items(),
        "mode_is_rule": bundle.mode == "rule",
        "generated_at_str": bundle.generated_at.strftime("%Y-%m-%d %H:%M"),
        "mode_label": (
            "规则模式（未调用大模型：关键词匹配 + 原文句提取）"
            if bundle.mode == "rule"
            else "LLM 分析（已调用大模型）"
        ),
        "category_labels": {c: category_label(c) for c in CATEGORY_ORDER},
        "disclaimer": (
            "本报告内容均来自公开渠道，仅提供摘要与原文链接，不转载原文全文；"
            "事实、推测、建议三类已分别标注，涉及判断的部分请以原文为准。"
        ),
    }


def render_markdown(bundle: ReportBundle, client: ClientConfig, branding: Branding) -> str:
    env = _make_env(trim_blocks=False)
    return env.get_template("weekly.md.j2").render(**_report_context(bundle, client, branding))


def render_html(bundle: ReportBundle, client: ClientConfig, branding: Branding) -> str:
    env = _make_env()
    return env.get_template("weekly.html.j2").render(**_report_context(bundle, client, branding))


def render_social(bundle: ReportBundle, client: ClientConfig, branding: Branding) -> str:
    env = _make_env(trim_blocks=False)
    return env.get_template("social.md.j2").render(**_report_context(bundle, client, branding))


def render_pdf(html_path: Path, pdf_path: Path) -> tuple[bool, str]:
    """输出 PDF。优先 Playwright Chromium（Windows 上免 GTK），回退 WeasyPrint。"""
    chrome_error = ""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(html_path.resolve().as_uri(), wait_until="load")
                page.pdf(
                    path=str(pdf_path),
                    format="A4",
                    print_background=True,
                    margin={
                        "top": "14mm",
                        "bottom": "14mm",
                        "left": "12mm",
                        "right": "12mm",
                    },
                )
            finally:
                browser.close()
        return True, ""
    except Exception as exc:  # 缺浏览器或未安装时降级到 WeasyPrint
        chrome_error = f"Chromium：{str(exc)[:140]}"

    try:
        from weasyprint import HTML

        HTML(filename=str(html_path)).write_pdf(str(pdf_path))
        return True, ""
    except Exception as exc:  # 两种渲染后端都失败，返回原因由调用方记录
        return False, f"PDF 不可用。{chrome_error}；WeasyPrint：{str(exc)[:140]}"


def render_all(
    bundle: ReportBundle,
    client: ClientConfig,
    branding: Branding,
    out_dir: Path,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"weekly-{client.client_id}-{bundle.period_end:%Y%m%d}"

    md_path = out_dir / f"{stem}.md"
    html_path = out_dir / f"{stem}.html"
    pdf_path = out_dir / f"{stem}.pdf"
    social_path = out_dir / f"{stem}-social.md"

    md_path.write_text(render_markdown(bundle, client, branding), encoding="utf-8")
    html_path.write_text(render_html(bundle, client, branding), encoding="utf-8")
    social_path.write_text(render_social(bundle, client, branding), encoding="utf-8")

    pdf_ok, pdf_err = render_pdf(html_path, pdf_path)

    return {
        "markdown": str(md_path),
        "html": str(html_path),
        "pdf": str(pdf_path) if pdf_ok else None,
        "pdf_error": pdf_err,
        "social": str(social_path),
        "files": [str(md_path), str(html_path), str(social_path)]
        + ([str(pdf_path)] if pdf_ok else []),
    }


def formats_summary(info: dict[str, Any]) -> str:
    parts = ["Markdown", "HTML"]
    if info.get("pdf"):
        parts.append("PDF")
    parts.append("社交版")
    return " / ".join(parts)


def now_stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _unused(items: list[NewsItem]) -> None:  # pragma: no cover - 保留类型引用
    _ = items
