#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV_PY="$ROOT/.venv/bin/python"
if [ ! -x "$VENV_PY" ]; then
  echo "未找到 .venv，请先运行 ./setup.sh" >&2
  exit 1
fi

PORT="${1:-8713}"
echo "FD21C 控制界面：http://127.0.0.1:${PORT}/"
echo "按 Ctrl+C 停止服务器。"
exec "$VENV_PY" "$ROOT/web-control/server.py" --port "$PORT"
