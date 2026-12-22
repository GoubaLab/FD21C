#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV_PY="$ROOT/.venv/bin/python"
if [ ! -x "$VENV_PY" ]; then
  echo "未找到 .venv，请先运行 ./setup.sh 完成初始化。" >&2
  exit 1
fi

export DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib:/usr/local/lib:${DYLD_FALLBACK_LIBRARY_PATH:-}"
exec "$VENV_PY" "$ROOT/scripts/verify_board.py" --python "$VENV_PY" "$@"
