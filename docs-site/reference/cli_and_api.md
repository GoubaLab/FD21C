# CLI 命令与本地 HTTP/SSE API

> **语言 / Language:** 中文 · [English](cli_and_api.en.md)

## 常用 CLI 命令

| 命令 | 说明 |
|---|---|
| `python3 -m fd21c.cli --port PORT info` | 读取固件版本、主频/USB 时钟与板卡型号 |
| `python3 -m fd21c.cli --port PORT uid` | 读取 96 位芯片 UID 与派生序列号 |
| `python3 -m fd21c.cli --port PORT status` | 查看 CONTROL 配置状态、TARGET VBUS 与错误计数 |
| `python3 -m fd21c.cli --port PORT selftest` | 运行板卡自检 |
| `python3 -m fd21c.cli --port PORT recover` | 静默恢复链路并重置会话 |
| `python3 -m fd21c.runner --port PORT --log out.jsonl examples/<script>.py` | 运行任意设备仿真脚本并落盘 JSONL 抓包 |
| `python3 scripts/fuzz_run.py --port PORT --stage-mode --stages baseline.jsonl --base hid --cases 30` | 命令行运行 Stage 模式 Fuzz |
| `python3 scripts/host_scan.py --port PORT` | 扫描目标主机支持的 USB 设备类 |
| `python3 scripts/fuzz_report.py --out fuzz-results/<run>` | 生成 Kitty 风格 `report.md` 与 `report.json` |
| `python3 scripts/verify_board.py --port PORT` | 执行一键开箱验收并生成 Markdown 验收单 |
| `python3 scripts/isp_flash.py build/fw/fd21c-revc4.6.bin` | 通过 WCH USB ISP 刷写整片固件 |

## Web 控制台 HTTP / SSE API（仅 127.0.0.1）

| 方法与路径 | 说明 |
|---|---|
| `GET /api/ports` | 列出本机串口并标记 CH341 CONTROL 口 |
| `GET /api/state` | 获取当前任务运行状态快照 |
| `GET /api/devices` | 获取 `03 设备仿真` 设备清单与字段定义 |
| `GET /api/events` | Server-Sent Events 实时事件流（`state` / `log` / `trace` / `case_start` / `case_end` / `crash` / `scan_*` / `report`） |
| `POST /api/diag` | 执行诊断命令（`info` / `status` / `uid` / `selftest` / `ping` / `leds` / `recover`） |
| `POST /api/verify_board` | 执行一键开箱验收并返回 Markdown 验收单 |
| `POST /api/run` | 启动指定设备仿真脚本 |
| `POST /api/stop` | 终止当前运行中的任务 |
| `GET/POST /api/fuzz/projects` | 查询或新建 Fuzz 项目 |
| `GET/POST /api/fuzz/projects/stages` | 读取、保存或重置项目自定义 `stages.json` |
| `POST /api/fuzz/scan` | 启动目标主机 USB 设备类探测 |
| `POST /api/fuzz` | 启动 Fuzz 任务 |
| `POST /api/fuzz/resume` | 从指定历史运行断点续跑 |
| `POST /api/fuzz/replay` | 单条重放指定历史用例 |
| `GET/POST /api/fuzz/report` | 读取或重新生成 Kitty 风格项目报告 |
| `GET /api/flasher/firmwares` | 动态扫描全部可用 `.bin` 固件与 SHA-256 / CRC32 |
