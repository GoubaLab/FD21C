# 快速上手（5 分钟跑起来）

> English: [quickstart.en.md](quickstart.en.md) ｜ 完整教程：[writing-fd21c-python.zh.md](writing-fd21c-python.zh.md)

目标：5 分钟内让 FD21C RevC4.6 冒充一个 USB 键盘，在目标主机上自动打字。

> 只接你自己或已获授权的测试主机。模拟设备会真的作用于 TARGET 所接的主机。

## 1. 接线（30 秒）

- **CONTROL（J1，左口，靠 BOOT 键）→ 你的工作电脑**：供电 + 串口命令，整板唯一供电口。
- **TARGET（J2，右口，靠 RESET 键）→ 目标主机**：USB 全速设备口。
- 确认 CONTROL 的串口名：Windows 形如 `COM4`，macOS 形如 `/dev/cu.wchusbserialXXXX`。

## 2. 装 Facedancer（一次性，2 分钟）

开箱自检只要 Python 3.11；但**跑仿真要单独装 Facedancer**。在包根目录：

macOS / Linux：
```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e './host[facedancer,test]'
```
Windows（PowerShell）：
```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.\host[facedancer,test]'
```
首次安装需联网与 Git。之后用这个虚拟环境的 Python 运行命令。

## 3. 跑第一个设备（1 分钟）

```sh
# macOS / Linux
python3 -m fd21c.runner --port /dev/cu.wchusbserialXXXX examples/hid_hello_world.py
```
```powershell
# Windows
python -m fd21c.runner --port COM4 examples\hid_hello_world.py
```
TARGET 主机应识别出键盘并自动输入 `hello world `。按 **Ctrl+C** 停止。

## 4. 改参数不改码（30 秒）

参数都走 `FD21C_*` 环境变量：
```sh
FD21C_TEXT='ok ' FD21C_INTERVAL=2 python3 -m fd21c.runner --port <CONTROL> examples/hid_hello_world.py
```

## 5. 看自己的教学示例

- 最小 Bulk 回显：`python3 -m fd21c.runner --port <CONTROL> examples/tutorial/01_bulk_echo.py`
- 最小 HID 打字机：`python3 -m fd21c.runner --port <CONTROL> examples/tutorial/02_hid_typer.py`

## 记住三条规则

1. **一次只占用一个 CONTROL 工具**（CLI / runner / 网页控制台互斥）。
2. 卡住时：加 `--log debug.jsonl`，查 `usb.stall` / `request.unhandled`。
3. 异常退出要恢复：让串口静默至少 5 秒，或按板上 **RESET**。

接下来读[完整教程](writing-fd21c-python.zh.md)，学写自己的设备、处理标准类请求、复用旧 Facedancer 脚本。
