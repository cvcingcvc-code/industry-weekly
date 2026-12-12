#!/usr/bin/env bash
# industry-weekly 安装脚本（Linux / macOS / Git Bash）
# 用法： ./install.sh [--dev-root /path/to/dev] [--skip-playwright]

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEV_ROOT=""
SKIP_PW=0

while [ $# -gt 0 ]; do
  case "$1" in
    --dev-root) DEV_ROOT="$2"; shift 2 ;;
    --skip-playwright) SKIP_PW=1; shift ;;
    -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
    *) echo "未知参数：$1"; exit 1 ;;
  esac
done

step() { printf '\n\033[36m==> %s\033[0m\n' "$1"; }
ok()   { printf '    \033[32m[OK]\033[0m %s\n' "$1"; }
warn() { printf '    \033[33m[!]\033[0m %s\n' "$1"; }
fail() { printf '    \033[31m[X]\033[0m %s\n' "$1"; }

step "1/5 检测环境"
if [ -z "$DEV_ROOT" ]; then
  if [ -n "${IW_DEV_ROOT:-}" ]; then
    DEV_ROOT="$IW_DEV_ROOT"
  else
    # 优先取仓库的上一级 dev 目录所在盘
    DEV_ROOT="$(cd "$REPO_ROOT/.." && pwd)"
  fi
fi
DEV_ROOT="${DEV_ROOT%/}"
CACHE_ROOT="$(cd "$DEV_ROOT/.." && pwd)/cache"
VENV_DIR="$(cd "$DEV_ROOT/.." && pwd)/.venv-industry-weekly"
echo "    DEV   : $DEV_ROOT"
echo "    CACHE : $CACHE_ROOT"
echo "    VENV  : $VENV_DIR"

step "2/5 建立缓存目录"
mkdir -p "$CACHE_ROOT"/{pip,tmp,playwright,npm}
ok "缓存目录：$CACHE_ROOT"

export PIP_CACHE_DIR="$CACHE_ROOT/pip"
export TMPDIR="$CACHE_ROOT/tmp"
export PLAYWRIGHT_BROWSERS_PATH="$CACHE_ROOT/playwright"

step "3/5 创建虚拟环境"
PY=""
for cand in python3.13 python3.12 python3.11 python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c 'import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)' 2>/dev/null; then
      PY="$cand"; break
    fi
  fi
done
if [ -z "$PY" ]; then fail "未找到 Python 3.10+"; exit 1; fi
ok "使用 $PY"

[ -d "$VENV_DIR" ] || "$PY" -m venv "$VENV_DIR"
VPY="$VENV_DIR/bin/python"
ok "虚拟环境：$VPY"

step "4/5 安装依赖"
"$VPY" -m pip install --upgrade pip --quiet
"$VPY" -m pip install -e "$REPO_ROOT[dev]" --quiet
ok "依赖安装完成"

step "5/5 Playwright 与 .env"
if [ "$SKIP_PW" -eq 1 ]; then
  warn "已跳过 Playwright（PDF 与 QA 抓正文不可用）"
else
  "$VPY" -m pip install playwright --quiet
  if "$VPY" -m playwright install chromium; then
    ok "Chromium 已安装到 $PLAYWRIGHT_BROWSERS_PATH"
  else
    warn "Chromium 下载失败；Markdown/HTML 不受影响"
  fi
fi

if [ ! -f "$REPO_ROOT/.env" ]; then
  cp "$REPO_ROOT/.env.example" "$REPO_ROOT/.env"
  sed -i.bak "s|^IW_DEV_ROOT=.*|IW_DEV_ROOT=$(cd "$DEV_ROOT/.." && pwd)|" "$REPO_ROOT/.env"
  sed -i.bak "s|^IW_CACHE_ROOT=.*|IW_CACHE_ROOT=$CACHE_ROOT|" "$REPO_ROOT/.env"
  rm -f "$REPO_ROOT/.env.bak"
  ok ".env 已生成"
else
  warn ".env 已存在，保留原内容"
fi

"$VPY" -m industry_weekly.cli doctor

printf '\n\033[32m%s\033[0m\n' "======================================================"
printf '\033[32m%s\033[0m\n' " 安装完成"
printf '\033[32m%s\033[0m\n' "======================================================"
echo "   1) 填 .env 的 LLM_* 三项（不填则用规则模式）"
echo "   2) ./run.sh --client demo-manufacturing --week latest"
