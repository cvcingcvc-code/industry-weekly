"""邮件草稿与可选 SMTP 发送。

安全默认：只用 draft 模式写 .eml 草稿，不发送。发送必须显式 --send 且二次确认。
每封邮件带退订链接（branding.UNSUBSCRIBE_URL），无则退化为「回复退订」。
"""

from __future__ import annotations

import smtplib
import ssl
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from industry_weekly.config import Branding

UNSUB_FALLBACK = "直接回复本邮件，主题写「退订」即可。"


@dataclass
class MailDraft:
    to: list[str]
    subject: str
    html_path: Path
    text_path: Path | None = None
    inline_logo: Path | None = None
    eml_path: Path | None = None
    warnings: list[str] = field(default_factory=list)


def build_subject(client_name: str, week_label: str, total: int, branding: Branding) -> str:
    return f"【{branding.company_name}】{client_name} 行业周报 · {week_label} · {total} 条精选"


def _read_text(path: Path | None) -> str:
    if path is None or not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def compose_eml(draft: MailDraft, branding: Branding) -> EmailMessage:
    msg = EmailMessage()
    sender = branding.smtp_from or branding.contact_email or "no-reply@example.com"
    msg["From"] = formataddr((branding.company_name, sender))
    msg["To"] = ", ".join(draft.to) if draft.to else "undisclosed-recipients:;"
    msg["Subject"] = draft.subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] or "example.com")

    plain = _read_text(draft.text_path) or "本邮件为 HTML 格式，请使用支持 HTML 的邮件客户端查看。"
    msg.set_content(plain)

    html = _read_text(draft.html_path)
    if draft.inline_logo and draft.inline_logo.exists() and html:
        html = html.replace(draft.inline_logo.name, "cid:brand-logo")
        msg.add_alternative(html, subtype="html")
        part = msg.get_payload()[-1]
        logo_bytes = draft.inline_logo.read_bytes()
        subtype = "svg+xml" if draft.inline_logo.suffix.lower() == ".svg" else "png"
        part.add_related(
            logo_bytes,
            maintype="image",
            subtype=subtype,
            cid="brand-logo",
            filename=draft.inline_logo.name,
        )
    else:
        msg.add_alternative(html or "<p>(HTML 内容缺失)</p>", subtype="html")

    if branding.unsubscribe_url:
        msg["List-Unsubscribe"] = f"<{branding.unsubscribe_url}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    else:
        draft.warnings.append("未配置 UNSUBSCRIBE_URL，退订只能靠人工回复，建议尽快配置")

    return msg


def write_draft(draft: MailDraft, branding: Branding, out_dir: Path) -> Path:
    """写 .eml 草稿，并清理同目录下更早的草稿，避免反复运行堆积。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("mail-draft-*.eml"):
        old.unlink(missing_ok=True)

    msg = compose_eml(draft, branding)
    target = out_dir / f"mail-draft-{datetime.now():%Y%m%d-%H%M%S}.eml"
    target.write_bytes(bytes(msg))
    draft.eml_path = target
    return target


def smtp_configured(branding: Branding) -> bool:
    return bool(branding.smtp_host and branding.smtp_user and branding.smtp_password)


def send(draft: MailDraft, branding: Branding, confirmed: bool = False) -> tuple[bool, str]:
    """真实发送。未显式确认一律拒绝，避免误群发。"""
    if not confirmed:
        return False, "未确认发送：默认只生成草稿。确认后再加 --send --yes。"
    if not smtp_configured(branding):
        return False, "SMTP 未配置（SMTP_HOST / SMTP_USER / SMTP_PASSWORD），无法发送。"
    if not draft.to:
        return False, "收件人列表为空。"

    msg = compose_eml(draft, branding)
    context = ssl.create_default_context()
    try:
        if branding.smtp_use_ssl:
            with smtplib.SMTP_SSL(
                branding.smtp_host, branding.smtp_port, context=context, timeout=30
            ) as server:
                server.login(branding.smtp_user, branding.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(branding.smtp_host, branding.smtp_port, timeout=30) as server:
                server.starttls(context=context)
                server.login(branding.smtp_user, branding.smtp_password)
                server.send_message(msg)
    except Exception as exc:
        return False, f"SMTP 发送失败：{exc}"
    return True, f"已发送给 {len(draft.to)} 位收件人"
