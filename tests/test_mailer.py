"""邮件草稿与发送保护测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from industry_weekly.config import Branding
from industry_weekly.mailer import (
    UNSUB_FALLBACK,
    MailDraft,
    build_subject,
    compose_eml,
    send,
    smtp_configured,
    write_draft,
)


@pytest.fixture
def branding() -> Branding:
    return Branding(
        company_name="示例情报工作室",
        contact_email="hello@example.com",
        smtp_from="news@example.com",
        unsubscribe_url="https://example.com/unsub",
    )


@pytest.fixture
def draft(tmp_path: Path) -> MailDraft:
    html = tmp_path / "r.html"
    html.write_text("<html><body><h1>周报</h1></body></html>", encoding="utf-8")
    text = tmp_path / "r.md"
    text.write_text("# 周报\n内容", encoding="utf-8")
    return MailDraft(to=["a@example.com"], subject="测试主题", html_path=html, text_path=text)


class TestSubject:
    def test_contains_client_and_week(self, branding):
        s = build_subject("华鑫五金", "2026年第49周", 18, branding)
        assert "华鑫五金" in s
        assert "2026年第49周" in s
        assert "18" in s


class TestCompose:
    def test_headers_set(self, draft, branding):
        msg = compose_eml(draft, branding)
        assert msg["Subject"] == "测试主题"
        assert "a@example.com" in msg["To"]
        assert msg["From"]
        assert msg["Message-ID"]

    def test_unsubscribe_header_present(self, draft, branding):
        msg = compose_eml(draft, branding)
        assert msg["List-Unsubscribe"] == "<https://example.com/unsub>"

    def test_missing_unsubscribe_warns(self, draft):
        b = Branding(company_name="x", unsubscribe_url="")
        compose_eml(draft, b)
        assert any("UNSUBSCRIBE_URL" in w for w in draft.warnings)

    def test_both_plain_and_html(self, draft, branding):
        msg = compose_eml(draft, branding)
        types = [p.get_content_type() for p in msg.walk()]
        assert "text/plain" in types
        assert "text/html" in types


class TestSendGuard:
    def test_refuses_without_confirmation(self, draft, branding):
        ok, msg = send(draft, branding, confirmed=False)
        assert not ok
        assert "未确认" in msg

    def test_refuses_without_smtp(self, draft, branding):
        ok, msg = send(draft, branding, confirmed=True)
        assert not ok
        assert "SMTP 未配置" in msg

    def test_refuses_empty_recipients(self, draft):
        draft.to = []
        b = Branding(smtp_host="smtp.x.com", smtp_user="u", smtp_password="p")
        ok, msg = send(draft, b, confirmed=True)
        assert not ok
        assert "收件人" in msg

    def test_smtp_configured_false_by_default(self):
        assert smtp_configured(Branding()) is False


class TestWriteDraft:
    def test_writes_eml_file(self, draft, branding, tmp_path):
        out = tmp_path / "out"
        path = write_draft(draft, branding, out)
        assert path.exists()
        assert path.suffix == ".eml"
        assert path.stat().st_size > 100

    def test_unsubscribe_fallback_constant(self):
        assert "退订" in UNSUB_FALLBACK
