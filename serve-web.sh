#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PORT="${1:-8712}"
echo "启动 FD21C 网页工具台（烧录 / 免驱体检）：http://localhost:${PORT}/"
echo "提示：请使用桌面版 Chrome 或 Edge 打开（Safari 不支持 Web Serial / WebUSB）。"

# Prefer the project venv interpreter; fall back to the system python3.
PYTHON="python3"
if [ -x "$ROOT/.venv/bin/python" ]; then
    PYTHON="$ROOT/.venv/bin/python"
fi

# Open the default browser: macOS has `open`, Linux `xdg-open`. Best effort.
OPENER=""
if command -v open >/dev/null 2>&1; then
    OPENER="open"
elif command -v xdg-open >/dev/null 2>&1; then
    OPENER="xdg-open"
fi
if [ -n "$OPENER" ]; then
    (sleep 1 && "$OPENER" "http://localhost:${PORT}/" >/dev/null 2>&1 || true) &
fi

exec "$PYTHON" -m http.server "$PORT" --bind 127.0.0.1 --directory "$ROOT/web-flasher"
