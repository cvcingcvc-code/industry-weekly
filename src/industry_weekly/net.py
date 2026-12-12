"""合规网络层：域名级限速、robots.txt 校验、统一 UA。

规则（硬性）：
- 每个域名请求间隔 >= 3 秒（默认，可通过 env 调大不可调小）
- 抓取前检查 robots.txt，对 Disallow 的路径直接跳过
- 只取公开页面，不携带登录态、不绕过付费墙
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

DEFAULT_DELAY = 3.0
USER_AGENT = (
    "IndustryWeeklyBot/0.1 (+https://github.com/cvcingcvc-code/industry-weekly; "
    "public-news-aggregator; contact via repo issues)"
)


def min_delay() -> float:
    """域名级最小间隔（秒）。只允许调大，防止误配置突破合规下限。"""
    raw = os.getenv("IW_MIN_DOMAIN_DELAY", "")
    try:
        value = float(raw) if raw else DEFAULT_DELAY
    except ValueError:
        value = DEFAULT_DELAY
    return max(DEFAULT_DELAY, value)


def user_agent() -> str:
    return os.getenv("IW_USER_AGENT", USER_AGENT)


@dataclass
class DomainThrottle:
    """按 host 串行 + 最小间隔等待。"""

    delay: float = field(default_factory=min_delay)
    _last: dict[str, float] = field(default_factory=dict)
    _locks: dict[str, threading.Lock] = field(default_factory=dict)
    _guard: threading.Lock = field(default_factory=threading.Lock)

    def _lock_for(self, host: str) -> threading.Lock:
        with self._guard:
            if host not in self._locks:
                self._locks[host] = threading.Lock()
            return self._locks[host]

    def wait(self, url: str) -> float:
        host = urlparse(url).netloc.lower()
        lock = self._lock_for(host)
        with lock:
            last = self._last.get(host)
            slept = 0.0
            if last is not None:
                remaining = self.delay - (time.monotonic() - last)
                if remaining > 0:
                    slept = remaining
                    time.sleep(remaining)
            self._last[host] = time.monotonic()
            return slept


class RobotsCache:
    """robots.txt 缓存与判定。取不到 robots 时按「允许」处理，但记录状态。"""

    def __init__(self, client: httpx.Client, throttle: DomainThrottle | None = None) -> None:
        self._client = client
        self._throttle = throttle or DomainThrottle()
        self._cache: dict[str, RobotFileParser | None] = {}
        self._lock = threading.Lock()
        self.skipped: list[dict[str, str]] = []

    def _parser_for(self, url: str) -> RobotFileParser | None:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        with self._lock:
            if origin in self._cache:
                return self._cache[origin]

        rp = RobotFileParser()
        robots_url = f"{origin}/robots.txt"
        parser: RobotFileParser | None
        try:
            self._throttle.wait(robots_url)
            resp = self._client.get(robots_url, timeout=20)
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
                parser = rp
            else:
                # 4xx/5xx：无有效 robots，视为不限制
                parser = None
        except Exception:
            parser = None

        with self._lock:
            self._cache[origin] = parser
        return parser

    def allowed(self, url: str) -> bool:
        parser = self._parser_for(url)
        if parser is None:
            return True
        try:
            ok = parser.can_fetch(user_agent(), url)
        except Exception:
            return True
        if not ok:
            self.skipped.append({"url": url, "reason": "robots.txt Disallow"})
        return ok


def build_client(cache_dir: str | None = None) -> httpx.Client:
    """构造统一 httpx client，禁用系统代理直连以贴合 3 秒限速语义。"""
    headers = {
        "User-Agent": user_agent(),
        "Accept": "text/html,application/xhtml+xml,application/rss+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    return httpx.Client(
        headers=headers,
        follow_redirects=True,
        timeout=httpx.Timeout(25.0, connect=15.0),
        max_redirects=5,
    )
