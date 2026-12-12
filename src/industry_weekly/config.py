"""配置加载：.env、sources.yaml、clients/*.yaml、branding/config.env。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from industry_weekly import paths


class ConfigError(RuntimeError):
    """配置缺失或格式非法。"""


@dataclass(frozen=True)
class LLMConfig:
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    temperature: float = 0.2
    max_tokens: int = 1200
    timeout: int = 90
    concurrency: int = 2
    price_input_cny_per_1m: float = 2.0
    price_output_cny_per_1m: float = 8.0
    usd_to_cny: float = 7.2

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)


@dataclass(frozen=True)
class Branding:
    company_name: str = "示例公司"
    company_name_en: str = "Demo Co."
    tagline: str = "行业情报 · 每周一封"
    logo_path: str = ""
    website: str = ""
    contact_email: str = ""
    contact_phone: str = ""
    address: str = ""
    primary_color: str = "#0B5FFF"
    accent_color: str = "#FF6B35"
    footer_note: str = "本邮件内容来自公开渠道，仅供订阅方内部参考。"
    unsubscribe_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_ssl: bool = True


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    kind: str  # rss | html
    url: str
    category_hint: str = "market"
    region: str = "CN"
    lang: str = "zh"
    enabled: bool = True
    frequency_days: int = 1
    selector: str = ""
    title_selector: str = ""
    max_items: int = 12
    note: str = ""
    # 列表页不含日期时：按「近期内容」处理，日期留空并在报告中标注
    assume_recent: bool = False
    # 只保留 href 含该子串的链接（如 "article"），用于排除导航/广告链接
    url_pattern: str = ""


@dataclass(frozen=True)
class ClientConfig:
    client_id: str
    name: str
    industry: str = ""
    summary: str = ""
    keywords: list[str] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    competitors: list[dict[str, Any]] = field(default_factory=list)
    regions: list[str] = field(default_factory=list)
    language: str = "zh"
    score_threshold: int = 3
    source_overrides: dict[str, bool] = field(default_factory=dict)
    source_whitelist: list[str] = field(default_factory=list)
    # 客户级品牌覆盖：客户有权决定自己那份报告叫什么、什么色、谁来署名
    report_title: str = ""  # 报告主标题（留空则用 "<name> · 行业舆情与竞品周报"）
    branding: dict[str, str] = field(default_factory=dict)  # 覆盖 Branding 字段
    # 行业锚点：显式声明比从 industry 推断更可靠，允许客户自己定义
    industry_anchors: list[str] = field(default_factory=list)
    # 是否接受「宏观外贸数据」类内容（海关出口、CPI/PPI、汇率等）。
    # 背景：出口占比高的客户（五金 70%、纺织 85%）确实需要海关出口数据，
    # 但「出口」不能当行业锚点——否则任何行业的出口新闻都会混进来。
    # 因此用一个显式开关：打开时，命中行业通用词 >= 2 且能确认是宏观数据的条目
    # 可以过线；关闭时，必须命中本行业锚点。
    accept_generic_macro: bool = False

    @property
    def competitor_names(self) -> list[str]:
        out: list[str] = []
        for item in self.competitors:
            if isinstance(item, dict):
                name = str(item.get("name") or "").strip()
            else:
                name = str(item).strip()
            if name:
                out.append(name)
        return out

    @property
    def display_title(self) -> str:
        return self.report_title or f"{self.name} · 行业舆情与竞品周报"


def load_env(env_file: Path | None = None) -> None:
    """加载 .env（不覆盖已存在的环境变量）。"""
    target = env_file or paths.REPO_ROOT / ".env"
    if target.exists():
        load_dotenv(target, override=False)


def _to_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


def load_llm_config() -> LLMConfig:
    def num(name: str, default: float) -> float:
        raw = os.getenv(name)
        try:
            return float(raw) if raw not in (None, "") else default
        except ValueError as exc:
            raise ConfigError(f"{name} 必须是数字，当前为 {raw!r}") from exc

    return LLMConfig(
        base_url=(os.getenv("LLM_BASE_URL") or "").rstrip("/"),
        api_key=os.getenv("LLM_API_KEY") or "",
        model=os.getenv("LLM_MODEL") or "",
        temperature=num("LLM_TEMPERATURE", 0.2),
        max_tokens=int(num("LLM_MAX_TOKENS", 1200)),
        timeout=int(num("LLM_TIMEOUT", 90)),
        concurrency=max(1, int(num("LLM_CONCURRENCY", 2))),
        price_input_cny_per_1m=num("LLM_PRICE_INPUT_CNY_PER_1M", 2.0),
        price_output_cny_per_1m=num("LLM_PRICE_OUTPUT_CNY_PER_1M", 8.0),
        usd_to_cny=num("USD_TO_CNY", 7.2),
    )


def load_branding(path: Path | None = None) -> Branding:
    """读取 branding/config.env（KEY=VALUE 形式）。"""
    target = path or paths.branding_root() / "config.env"
    data: dict[str, str] = {}
    if target.exists():
        for raw in target.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            data[key.strip()] = value.strip().strip('"').strip("'")

    defaults = Branding()
    logo = data.get("LOGO_PATH", defaults.logo_path)
    if logo and not Path(logo).is_absolute():
        logo = str((paths.branding_root() / logo).resolve())

    return Branding(
        company_name=data.get("COMPANY_NAME", defaults.company_name),
        company_name_en=data.get("COMPANY_NAME_EN", defaults.company_name_en),
        tagline=data.get("TAGLINE", defaults.tagline),
        logo_path=logo,
        website=data.get("WEBSITE", ""),
        contact_email=data.get("CONTACT_EMAIL", ""),
        contact_phone=data.get("CONTACT_PHONE", ""),
        address=data.get("ADDRESS", ""),
        primary_color=data.get("PRIMARY_COLOR", defaults.primary_color),
        accent_color=data.get("ACCENT_COLOR", defaults.accent_color),
        footer_note=data.get("FOOTER_NOTE", defaults.footer_note),
        unsubscribe_url=data.get("UNSUBSCRIBE_URL", ""),
        smtp_host=data.get("SMTP_HOST", ""),
        smtp_port=int(data.get("SMTP_PORT", "465") or 465),
        smtp_user=data.get("SMTP_USER", ""),
        smtp_password=data.get("SMTP_PASSWORD", ""),
        smtp_from=data.get("SMTP_FROM", data.get("SMTP_USER", "")),
        smtp_use_ssl=_to_bool(data.get("SMTP_USE_SSL"), True),
    )


def load_sources(path: Path | None = None) -> list[Source]:
    target = path or paths.config_root() / "sources.yaml"
    if not target.exists():
        raise ConfigError(f"找不到数据源配置：{target}")
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    entries = raw.get("sources") or []
    if not isinstance(entries, list):
        raise ConfigError("sources.yaml 中 sources 必须是列表")

    sources: list[Source] = []
    seen: set[str] = set()
    for idx, item in enumerate(entries):
        if not isinstance(item, dict):
            raise ConfigError(f"sources[{idx}] 必须是映射")
        sid = str(item.get("id") or "").strip()
        if not sid:
            raise ConfigError(f"sources[{idx}] 缺少 id")
        if sid in seen:
            raise ConfigError(f"数据源 id 重复：{sid}")
        seen.add(sid)
        kind = str(item.get("kind") or "rss").strip().lower()
        if kind not in {"rss", "html"}:
            raise ConfigError(f"源 {sid} 的 kind 只能是 rss 或 html，当前为 {kind}")
        sources.append(
            Source(
                id=sid,
                name=str(item.get("name") or sid),
                kind=kind,
                url=str(item.get("url") or "").strip(),
                category_hint=str(item.get("category_hint") or "market"),
                region=str(item.get("region") or "CN"),
                lang=str(item.get("lang") or "zh"),
                enabled=_to_bool(item.get("enabled"), True),
                frequency_days=max(1, int(item.get("frequency_days") or 1)),
                selector=str(item.get("selector") or ""),
                title_selector=str(item.get("title_selector") or ""),
                max_items=int(item.get("max_items") or 12),
                note=str(item.get("note") or ""),
                assume_recent=_to_bool(item.get("assume_recent"), False),
                url_pattern=str(item.get("url_pattern") or ""),
            )
        )
    return sources


def list_clients(config_dir: Path | None = None) -> list[str]:
    directory = config_dir or paths.config_root() / "clients"
    if not directory.exists():
        return []
    return sorted(p.stem for p in directory.glob("*.yaml"))


def load_client(client_id: str, config_dir: Path | None = None) -> ClientConfig:
    directory = config_dir or paths.config_root() / "clients"
    target = directory / f"{client_id}.yaml"
    if not target.exists():
        available = ", ".join(list_clients(directory)) or "(空)"
        raise ConfigError(f"找不到客户配置 {target}。可用客户：{available}")

    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{target} 内容必须是映射")

    keywords = [str(k).strip() for k in (raw.get("keywords") or []) if str(k).strip()]
    if not keywords:
        raise ConfigError(f"客户 {client_id} 未配置 keywords，无法评估相关度")

    return ClientConfig(
        client_id=client_id,
        name=str(raw.get("name") or client_id),
        industry=str(raw.get("industry") or ""),
        summary=str(raw.get("summary") or ""),
        keywords=keywords,
        exclude_keywords=[
            str(k).strip() for k in (raw.get("exclude_keywords") or []) if str(k).strip()
        ],
        competitors=list(raw.get("competitors") or []),
        regions=[str(r).strip() for r in (raw.get("regions") or []) if str(r).strip()],
        language=str(raw.get("language") or "zh"),
        score_threshold=int(raw.get("score_threshold") or 3),
        source_overrides={
            str(k): _to_bool(v, True) for k, v in (raw.get("source_overrides") or {}).items()
        },
        source_whitelist=[
            str(x).strip() for x in (raw.get("source_whitelist") or []) if str(x).strip()
        ],
        report_title=str(raw.get("report_title") or ""),
        branding={str(k): str(v) for k, v in (raw.get("branding") or {}).items() if str(v).strip()},
        industry_anchors=[
            str(x).strip() for x in (raw.get("industry_anchors") or []) if str(x).strip()
        ],
        accept_generic_macro=_to_bool(raw.get("accept_generic_macro"), False),
    )
