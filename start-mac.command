#!/bin/bash
cd "$(dirname "$0")" || exit 1
python3 -B start.py || { echo '请确认安装了 Python 3.10 及以上版本，并已完整解压。按回车键退出。'; read -r answer; }
