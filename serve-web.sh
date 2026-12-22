#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PORT="${1:-8712}"
echo "启动 FD21C 网页工具台（烧录 / 免驱体检）：http://localhost:${PORT}/"
echo "提示：请使用桌面版 Chrome 或 Edge 打开（Safari 不支持 Web Serial / WebUSB）。"
(sleep 1 && open "http://localhost:${PORT}/" >/dev/null 2>&1 || true) &
exec python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$ROOT/web-flasher"
