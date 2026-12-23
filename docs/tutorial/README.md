# 教程 / Tutorial — FD21C RevC4.6 Python 脚本

面向新手的 FD21C RevC4.6 USB 脚本教程，中英双语，循序渐进：从接线到写出自己的设备，再到复用未修改的旧版 Facedancer 2.9 脚本。

A bilingual, beginner-friendly tutorial for scripting USB devices on the FD21C RevC4.6 — from wiring the board to writing your own device, to reusing unmodified legacy Facedancer 2.9 scripts.

> 只在你自己的或已获授权的测试主机上实验。/ Only experiment on your own or authorized test hosts.

| | 中文 | English |
|---|---|---|
| 快速上手（5 分钟）/ Quickstart (5 min) | [quickstart.zh.md](quickstart.zh.md) | [quickstart.en.md](quickstart.en.md) |
| 完整教程 / Full tutorial | [writing-fd21c-python.zh.md](writing-fd21c-python.zh.md) | [writing-fd21c-python.en.md](writing-fd21c-python.en.md) |

**教学示例代码 / Teaching example code**（逐段中英注释 / commented in both languages）：

- [`examples/tutorial/01_bulk_echo.py`](../../examples/tutorial/01_bulk_echo.py) — 最小 Bulk OUT→IN 回显设备 / a minimal bulk OUT→IN echo device
- [`examples/tutorial/02_hid_typer.py`](../../examples/tutorial/02_hid_typer.py) — 最小 HID 键盘，演示 SET_IDLE 处理与环境变量参数 / a minimal HID keyboard showing the SET_IDLE handler and the env-var parameter pattern

运行方式 / Run with:

```sh
python3 -m fd21c.runner --port <CONTROL> examples/tutorial/01_bulk_echo.py
```
