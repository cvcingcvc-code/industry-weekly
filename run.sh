#!/usr/bin/env bash
# 运行 industry-weekly 生成周报
# 用法：
#   ./run.sh --client demo-manufacturing --week latest
#   ./run.sh --client demo-textile --week 2026-W49 --no-qa
#   ./run.sh doctor | sources | cost
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEV_ROOT="$(cd "$REPO_ROOT/../.." && pwd)"
CACHE_ROOT="$DEV_ROOT/cache"

export PIP_CACHE_DIR="$CACHE_ROOT/pip"
export TMPDIR="$CACHE_ROOT/tmp"
export PLAYWRIGHT_BROWSERS_PATH="$CACHE_ROOT/playwright"

VPY="$DEV_ROOT/.venv-industry-weekly/bin/python"
if [ ! -x "$VPY" ]; then
  echo "未找到虚拟环境：$VPY" >&2
  echo "请先运行： ./install.sh" >&2
  exit 1
fi

cd "$REPO_ROOT"
if [ $# -eq 0 ]; then
  exec "$VPY" -m industry_weekly.cli --help
fi

case "$1" in
  run|qa|doctor|sources|clients|cost|--help|--version)
    exec "$VPY" -m industry_weekly.cli "$@" ;;
  *)
    exec "$VPY" -m industry_weekly.cli run "$@" ;;
esac
