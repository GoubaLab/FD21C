#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "== 检查 Python 3.10+ =="
PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "未找到 python3，请先安装 Python 3.10+（推荐 brew install python@3.11）。" >&2
  exit 1
fi
"$PY" -c "import sys; print(sys.version); assert sys.version_info >= (3, 10), '需要 Python 3.10 或更高版本'"

echo "== 创建虚拟环境 .venv =="
if [ ! -d ".venv" ]; then
  "$PY" -m venv .venv
fi
VENV_PY="$ROOT/.venv/bin/python"

echo "== 安装 fd21c 与依赖 =="
"$VENV_PY" -m pip install --upgrade pip >/dev/null 2>&1 || true
"$VENV_PY" -m pip install -e "./host[facedancer,test]"

echo "== 自检：列出串口 =="
DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib:/usr/local/lib:${DYLD_FALLBACK_LIBRARY_PATH:-}" \
  "$VENV_PY" -m fd21c.cli list || true

echo ""
echo "初始化完成。下一步："
echo "  1) 如需使用串口 CLI，请确认已安装 WCH CH34xVCPDriver（插入 CONTROL 后出现 /dev/cu.wchusbserial*）"
echo "  2) 一键开箱验板：./verify-board.sh"
echo "  3) 启动本地控制台：./serve-control.sh"
echo "  4) 启动网页烧录与免驱体检：./serve-web.sh"
