"""样例脱敏守卫：examples/ 是唯一会被推送进仓库的真实产物目录。

回归事故：上一轮只清理了 run.json 的 environment 字段，漏掉 files 字段，
导致 E:\\dev\\industry-weekly\\reports\\... 这类本机绝对路径随仓库公开。
这类泄露不会让测试变红，只能靠断言拦住。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

# Windows 盘符路径、UNC 路径、POSIX 本机路径、venv 位置
ABSOLUTE_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]"  # C:\ 或 E:/
    r"|\\\\[A-Za-z0-9._-]+[\\/]"  # UNC \\host\
    r"|/(?:home|Users|root|e/dev|c/dev)/"  # 常见 POSIX 家目录/项目根
    r"|\.venv"  # 虚拟环境位置
)


def _example_files() -> list[Path]:
    return sorted(p for p in EXAMPLES.rglob("*") if p.is_file())


def test_examples_exist():
    """样例目录不能是空的，否则下面的守卫等于没跑。"""
    assert EXAMPLES.is_dir(), "examples/ 目录不存在"
    assert len(_example_files()) >= 4, "样例文件过少，脱敏检查覆盖不足"


@pytest.mark.parametrize("path", _example_files(), ids=lambda p: p.name)
def test_no_absolute_path_in_examples(path: Path):
    """样例中不得出现本机绝对路径。"""
    text = path.read_text(encoding="utf-8", errors="ignore")
    hits = ABSOLUTE_PATH_RE.findall(text)
    assert not hits, f"{path.name} 含本机绝对路径片段：{hits[:3]}"


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*/run.json")), ids=lambda p: p.parent.name)
def test_run_json_env_is_sanitized(path: Path):
    """run.json 的 environment 必须是脱敏后的最小结构。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    env = data.get("environment") or {}
    assert set(env) <= {"python", "env_flags", "note"}, f"{path} environment 含多余字段：{set(env)}"
    assert env.get("note"), "脱敏后的 environment 必须说明已脱敏"


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*/run.json")), ids=lambda p: p.parent.name)
def test_run_json_files_are_basenames(path: Path):
    """run.json 的 files 只能是文件名，不能是路径。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    for key, value in (data.get("files") or {}).items():
        if not value:
            continue
        assert "\\" not in value and "/" not in value, f"{path.name} files.{key} 仍是路径：{value}"
