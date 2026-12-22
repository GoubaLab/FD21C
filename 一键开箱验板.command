#!/usr/bin/env bash
cd "$(dirname "$0")"
./verify-board.sh
echo ""
read -r -p "按回车键关闭窗口..."
