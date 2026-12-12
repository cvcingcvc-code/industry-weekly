"""路径与运行期目录解析。

所有可写目录（缓存、报告、虚拟环境、浏览器）默认落在 <DEV> 盘，
严禁写入 C 盘系统目录。
"""

from __future__ import annotations

import os
from pathlib import Path

# 仓库根目录：src/industry_weekly/paths.py -> 上溯三级
REPO_ROOT = Path(__file__).resolve().parents[2]


def _first_env(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return None


def dev_root() -> Path:
    """返回 <DEV> 根，优先级：IW_DEV_ROOT > DEV_ROOT > 仓库同级推断。"""
    explicit = _first_env("IW_DEV_ROOT", "DEV_ROOT")
    if explicit:
        return Path(explicit).expanduser().resolve()
    # 仓库形如 <DEV>/dev/industry-weekly，则 <DEV> = parents[2]
    candidate = REPO_ROOT.parent.parent
    if (candidate / "dev").exists() or candidate.drive:
        return candidate
    return Path.home()


def cache_root() -> Path:
    explicit = _first_env("IW_CACHE_ROOT", "CACHE_ROOT")
    return Path(explicit).expanduser().resolve() if explicit else dev_root() / "cache"


def reports_root() -> Path:
    explicit = _first_env("IW_REPORTS_DIR")
    return Path(explicit).expanduser().resolve() if explicit else REPO_ROOT / "reports"


def examples_root() -> Path:
    return REPO_ROOT / "examples"


def config_root() -> Path:
    return REPO_ROOT / "config"


def templates_root() -> Path:
    return REPO_ROOT / "templates"


def branding_root() -> Path:
    return REPO_ROOT / "branding"


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def assert_not_system_drive(path: Path) -> None:
    """防护：拒绝把缓存/报告写到 C 盘系统路径。"""
    resolved = path.resolve()
    drive = (resolved.drive or "").rstrip(":\\").lower()
    protected = {"c"}
    if os.getenv("IW_ALLOW_C_DRIVE") == "1":
        return
    if drive in protected and not str(resolved).lower().startswith(str(Path.home()).lower()):
        raise RuntimeError(f"拒绝写入系统盘路径：{resolved}")
