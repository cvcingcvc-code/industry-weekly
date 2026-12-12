"""配置与周次解析测试。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from industry_weekly.config import (
    ConfigError,
    _to_bool,
    list_clients,
    load_branding,
    load_client,
    load_sources,
)
from industry_weekly.weeks import week_range


class TestWeekRange:
    def test_latest_returns_previous_week(self):
        # 2026-12-11 是周五，上一自然周为 12-07 ~ 12-13 之前的 11-30~12-06
        wr = week_range(ref=datetime(2026, 12, 11), week="latest")
        assert wr.start.weekday() == 0
        assert (wr.end - wr.start).days == 6
        assert wr.start < datetime(2026, 12, 7)

    def test_explicit_week(self):
        wr = week_range(week="2026-W49")
        assert wr.year == 2026
        assert wr.week == 49
        assert wr.label == "2026年第49周"

    def test_alternative_format(self):
        assert week_range(week="2026-49").week == 49

    def test_invalid_week_raises(self):
        with pytest.raises(ValueError):
            week_range(week="2026-W99")
        with pytest.raises(ValueError):
            week_range(week="abc")

    def test_label_and_folder(self):
        wr = week_range(week="2026-W49")
        assert wr.range_text.count("至") == 1
        assert wr.folder.count("-") == 2


class TestBool:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [("true", True), ("False", False), ("1", True), ("0", False), (True, True), (None, True)],
    )
    def test_to_bool(self, value, expected):
        assert _to_bool(value, True) is expected


class TestSources:
    def test_loads_real_config(self):
        sources = load_sources()
        assert len(sources) >= 10
        ids = [s.id for s in sources]
        assert len(ids) == len(set(ids)), "数据源 id 必须唯一"

    def test_all_have_valid_url(self):
        for src in load_sources():
            assert src.url.startswith(("http://", "https://")), src.id

    def test_customs_disabled_by_default(self):
        """海关总署反爬 412，必须默认关闭，避免每期都失败。"""
        by_id = {s.id: s for s in load_sources()}
        assert by_id["customs-stats"].enabled is False
        assert "合规" in by_id["customs-stats"].note

    def test_missing_file_raises(self, tmp_path: Path):
        with pytest.raises(ConfigError):
            load_sources(tmp_path / "nope.yaml")

    def test_duplicate_id_raises(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text(
            "sources:\n"
            "  - {id: a, kind: rss, url: 'https://a.com/rss'}\n"
            "  - {id: a, kind: rss, url: 'https://b.com/rss'}\n",
            encoding="utf-8",
        )
        with pytest.raises(ConfigError, match="重复"):
            load_sources(p)

    def test_bad_kind_raises(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text("sources:\n  - {id: a, kind: ftp, url: 'https://a.com'}\n", encoding="utf-8")
        with pytest.raises(ConfigError, match="kind"):
            load_sources(p)


class TestClients:
    def test_two_demo_clients_exist(self):
        ids = list_clients()
        assert "demo-manufacturing" in ids
        assert "demo-textile" in ids

    def test_all_clients_parse(self):
        """所有客户配置必须能被 YAML 解析并加载，避免缩进错误上线。"""
        for cid in list_clients():
            c = load_client(cid)
            assert c.keywords, f"{cid} 必须有关键词"
            assert c.score_threshold >= 1

    def test_whitelist_refers_to_real_sources(self):
        """客户白名单里的源 id 必须真实存在，否则会静默少抓。"""
        valid = {s.id for s in load_sources()}
        for cid in list_clients():
            c = load_client(cid)
            for sid in c.source_whitelist:
                assert sid in valid, f"{cid} 的白名单包含不存在的源 {sid}"

    def test_clients_have_distinct_sources(self):
        """两个演示客户的可用源不能完全一致，否则周报内容会重复。"""
        clients = [load_client(cid) for cid in ("demo-manufacturing", "demo-textile")]
        if all(c.source_whitelist for c in clients):
            assert set(clients[0].source_whitelist) != set(clients[1].source_whitelist)

    def test_load_manufacturing(self):
        c = load_client("demo-manufacturing")
        assert c.keywords
        assert c.competitor_names
        assert c.score_threshold == 3
        assert isinstance(c.source_overrides, dict)

    def test_missing_client_raises(self):
        with pytest.raises(ConfigError, match="可用客户"):
            load_client("no-such-client")

    def test_client_without_keywords_raises(self, tmp_path: Path):
        p = tmp_path / "bad.yaml"
        p.write_text("name: x\n", encoding="utf-8")
        with pytest.raises(ConfigError, match="keywords"):
            load_client("bad", tmp_path)


class TestBranding:
    def test_reads_repo_config(self):
        b = load_branding()
        assert b.company_name
        assert b.primary_color.startswith("#")

    def test_logo_path_resolved_absolute(self):
        b = load_branding()
        if b.logo_path:
            assert Path(b.logo_path).is_absolute()
            assert Path(b.logo_path).exists()

    def test_missing_file_uses_defaults(self, tmp_path: Path):
        b = load_branding(tmp_path / "none.env")
        assert b.company_name == "示例公司"

    def test_smtp_defaults_empty(self):
        b = load_branding()
        assert b.smtp_host == "", "默认不应配置 SMTP，避免误发"


class TestLLMConfig:
    def test_disabled_without_credentials(self, monkeypatch):
        for key in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
            monkeypatch.delenv(key, raising=False)
        from industry_weekly.config import load_llm_config

        assert not load_llm_config().enabled

    def test_enabled_with_all_fields(self, monkeypatch):
        monkeypatch.setenv("LLM_BASE_URL", "https://api.deepseek.com/v1/")
        monkeypatch.setenv("LLM_API_KEY", "sk-test")
        monkeypatch.setenv("LLM_MODEL", "deepseek-chat")
        from industry_weekly.config import load_llm_config

        cfg = load_llm_config()
        assert cfg.enabled
        assert cfg.base_url == "https://api.deepseek.com/v1", "末尾斜杠应被去除"
        assert cfg.concurrency >= 1
