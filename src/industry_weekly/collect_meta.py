"""环境快照：用于测试报告与 run.json（不含任何密钥）。"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def _cmd(args: list[str]) -> str:
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=15, check=False)
        return (
            (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else ""
        )
    except Exception:
        return ""


def python_version() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def disk_usage(paths: list[Path]) -> list[dict[str, Any]]:
    rows = []
    for p in paths:
        try:
            usage = shutil.disk_usage(str(p))
            rows.append(
                {
                    "path": str(p),
                    "total_gb": round(usage.total / 1024**3, 1),
                    "free_gb": round(usage.free / 1024**3, 1),
                }
            )
        except Exception as exc:
            rows.append({"path": str(p), "error": str(exc)[:100]})
    return rows


def environment_snapshot() -> dict[str, Any]:
    from industry_weekly import paths

    return {
        "os": f"{platform.system()} {platform.release()}",
        "python": python_version(),
        "python_exe": sys.executable,
        "git": _cmd(["git", "--version"]),
        "repo_root": str(paths.REPO_ROOT),
        "cache_root": str(paths.cache_root()),
        "env_flags": {
            "llm_configured": bool(
                os.getenv("LLM_API_KEY") and os.getenv("LLM_BASE_URL") and os.getenv("LLM_MODEL")
            ),
            "llm_model": os.getenv("LLM_MODEL", ""),
            "min_domain_delay": os.getenv("IW_MIN_DOMAIN_DELAY", "3"),
        },
        "disks": disk_usage([paths.REPO_ROOT, paths.cache_root()]),
    }
