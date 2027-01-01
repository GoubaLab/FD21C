# FD21C RevC4.6　开源发行版
> **语言 / Language:** 中文 · [English](README.en.md)

> **测试状态声明**：当前版本已在 **macOS arm64（Apple Silicon）** 和 **Windows x64** 上测试成功；**Linux 仍有已知 bug**，尚未完成验证。

先看 [00-开箱与恢复手册.pdf](00-开箱与恢复手册.pdf)。顶面朝上，双键摆到右上角。左口 CONTROL 接电脑，右口 TARGET 先留空。靠散热槽的是 BOOT，靠右边缘的是 RESET。已预装固件，首次开箱无需刷机。

**只误进 ISP，尚未擦写**　松开 BOOT，轻按一次 RESET，等约 3 秒后自检。若正在擦除、写入或校验，请保持连接和供电，等到工具明确结束。

![接口与按键位置](web/assets/map.svg)

## 开始使用

完整解压。准备 Python 3.10 或更高版本（建议 3.11）、桌面 Chrome 或 Edge，以及能识别 CH341 的系统串口驱动。基础自检不需要安装 Python 依赖。

- Windows 10 / 11 x64 双击 start-windows.cmd。命令行备用方式为 python start.py。
- macOS 在本文件夹的终端执行 bash start-mac.command。备用方式为 python3 start.py。
- 保持窗口打开，用浏览器进入 http://127.0.0.1:8712/ 。选插入后新增的 CH341 串口，点“开箱自检”。只在自检通过后再接 TARGET 做演示。请勿同时打开多个工具。
- 需要重装时查阅 [恢复速查](guide/恢复速查.md) 和手册第 4 至 6 页。售后问题请填写 [售后记录](guide/售后记录.txt)，走原购买或交付渠道。

**Windows 串口驱动（CH341）**：CONTROL（左口）是 CH341 USB 转串口桥，Windows 需装 WCH 驱动它才会在“设备管理器 → 端口(COM 和 LPT)”里出现为 COMx；没有 COMx，自检页和 `fd21c` 命令行都看不到板子。多数联网的 Win10 / 11 会经 Windows Update 自动装好；若没有，运行随包的 [`drivers/CH341SER.EXE`](drivers/CH341SER.EXE)（WCH 官方签名安装器）→ 点“安装”→ 拔插左口。官方下载：<https://file.wch.cn/download/file?id=65> 。SHA-256：`458c37bdafbe4ce3cd0baf728c232b4b765b36d7463956e9b94cdf099212cad1`。macOS / Linux 一般自带 CH34x 驱动，无需此步。详见 [drivers/README.md](drivers/README.md)。

## 文件入口

| 内容 | 入口 |
|---|---|
| 双面打印卡、手机图片 | [双面卡](guide/FD21C-双面开箱卡.pdf)、[接口图](guide/01-接口按键与误入ISP.png)、[救援速查图](guide/02-开箱与救援速查.png) |
| 开箱、脱敏报告、闪灯、基础枚举 | start.py、host/、web/ |
| 出货恢复镜像 | web/flash/firmware/ 下的 factory-install 和 factory-app。批次标识为完整镜像 SHA-256 前八位 8f2aa03c |
| 二次开发 | [开发指南](dev/开发指南.md)、[项目规则](AGENTS.md)、[AI 任务](dev/PROMPTS.md) |
| 教程 / Tutorial（新手脚本） | [docs/tutorial/](docs/tutorial/README.md)——中英双语，从跑通第一个设备到复用旧 Facedancer 脚本 |
| 完整 Web Control（8713） | [web-control/](web-control/)、[examples/](examples/)、[scripts/](scripts/)、[docs/](docs/) |
| MCU 工程 | [固件构建与测试](firmware/revc4.6/README.md) |
| 设计原件与无字上盖 | [硬件目录](hardware/README.md) |
| 第三方说明和范围 | [许可与来源](licenses/README.md) |

## Web Control（8713，完整控制台）

Web Control 是 FD21C 的本机网页控制台。`web-control/server.py` 是一个只监听 `127.0.0.1` 的 Python 标准库 HTTP + SSE 服务：浏览器里的操作由它转成 `fd21c` CLI/runner 的 CONTROL 串口命令，浏览器自己不直接打开串口，也不上传数据。完整套件还包括 `examples/`、`scripts/`、`docs/`、`web-flasher/`、`automation-scripts/`、`base-images/`、`Binaries/`。设备仿真里的 usb2shell（CVE-2026-98232）、Tesla ISW REMOVE_CMD、usb2shell 完整链等专项安全实验，只在自有或明确授权的测试目标上使用。

### 8712 与 8713 的区别

**日常工作端口是 8713**（完整控制台）。8712 是轻量的开箱 / 烧录页，只在首次开箱和救援时用。两者端口不同、互不影响，可同时开。

| 端口 | 启动方式 | 服务内容 | 用途 | 依赖 |
|---|---|---|---|---|
| **8712** | `start-windows.cmd` / `python start.py`；或 `serve-web.ps1` / `serve-web.sh` | 开箱自检页（`web/`）/ 网页烧录页（`web-flasher/`） | 开箱自检、免驱体检、Web Serial / WebUSB 固件烧录与闪灯 | 仅 Python 标准库，**无需 `.venv`** |
| **8713** | `serve-control.ps1` / `serve-control.sh`（先跑 `setup`） | 完整 Web Control（`web-control/`，并转发 8712 的烧录页） | 诊断与身份、14 种设备仿真、键鼠编排、Fuzz 工作台、报告与 Crash、日志与请求、AI Agent、固件升级 | 需 `.venv`（pyserial；设备仿真另需 facedancer） |

简单说：只开箱、烧录用 **8712**；要做诊断、仿真、Fuzz、AI Agent 等完整功能用 **8713**。

![Web Control 台架概览](docs/images/web-control-overview.png)

| 视图 | 能做什么 |
|---|---|
| 01 台架概览 | CONTROL 状态、当前任务、最近 Fuzz 运行和快捷入口 |
| 02 诊断与身份 | INFO / STATE / UID / SELFTEST / PING / LED / 恢复链路，一键开箱验收单 |
| 03 设备仿真 | 14 个设备仿真：HID 键盘/鼠标、复合设备、Bulk 回环、大容量存储、CDC-ACM、FTDI、HackRF、GPS、BadUSB，以及 usb2shell、Tesla ISW REMOVE_CMD、usb2shell 完整链 |
| 03+ 键鼠编排 | 积木式硬件键鼠自动化：相对/绝对鼠标、拖拽、滚轮、文本、快捷键、手势画板与方案库 |
| 04 Fuzz 工作台 | 设备侧 Fuzz 四步流程：目标与探测 → 基线与 Stage → 档位与专家参数 → 图谱；覆盖描述符/结构变异、UAS+CDL |
| 05 报告与 Crash | Crash 结论、覆盖矩阵、逐例证据、重放和 Markdown/JSON 导出 |
| 06 日志与请求 | 脚本输出和 USB SETUP / IN / OUT / STALL / RESET 实时事件流，可过滤、可导出 |
| 07 AI Agent | 可接 Ollama 或任意 OpenAI 兼容接口：查文档/trace、跑诊断/仿真/Fuzz、在允许目录内改代码 |
| 08 固件升级 | Web Serial CONTROL 单线升级、WebUSB TARGET ISP 首次安装/救援、免驱体检与闪灯 |

![Web Control 设备仿真](docs/images/web-control-devices.png)

![Web Control 键鼠编排](docs/images/web-control-automation.png)

![Web Control Fuzz 工作台](docs/images/web-control-fuzz.png)

同一时刻只允许一个仿真、Fuzz 或诊断任务占用 CONTROL；服务端校验 `Host`/`Origin` 必须来自本机回环地址。完整视图说明见 [Web 控制台指南](docs-site/guides/web_console.md)。

首次使用（macOS / Linux）：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e './host[facedancer,test]'
.venv/bin/python web-control/server.py --port 8713
```

或者先 `./setup.sh` 再 `./serve-control.sh`。浏览器打开 http://127.0.0.1:8713/ 。需要 Python 3.10+；不在 AI Agent 里配置模型和 API Key 时，其余功能照常使用。

如果 `setup.sh` 被 Windows 解压工具改成了 CRLF 行尾并报 `\r` / `bash\r` 错误，先执行 `perl -pi -e 's/\r$//' *.sh` 再重试；仓库用 `.gitattributes` 强制 `*.sh` / `*.command` 使用 LF。

首次使用（Windows 10 / 11 x64），在包根目录用 PowerShell 执行：

```powershell
.\setup.ps1            # 建 .venv、从 dev\packages 离线装 pyserial、让 fd21c 可导入、列 COM 口
.\serve-control.ps1    # 启动 8713 控制台；可加 -Port 8713 覆盖端口
```

或直接双击 `setup.cmd` 再双击 `serve-control.cmd`（它们以 `-ExecutionPolicy Bypass` 调用 PowerShell，无需改系统执行策略）。浏览器用 Chrome / Edge 打开 http://127.0.0.1:8713/ 。核心控制台、诊断与 Fuzz 报告可完全离线安装；`setup.ps1` 还会尝试安装 `facedancer`（仅设备仿真需要），它的传递依赖需联网——离线时自动跳过，其余功能照常。配套封装脚本与 shell 版一一对应：`serve-web.ps1`（8712 烧录页）、`run-cli.ps1`、`run-keyboard.ps1`、`run-fuzz.ps1`、`verify-board.ps1`。

本版本提供开箱工具、固件恢复、开发源码、标准实验示例和完整 Web Control（含自动化、AI Agent 与专项安全实验）。无需在线 AI 账户。外壳识别图为工程视图。开发测试及实机限制见手册末页。

## 核对包

在包根目录运行 python verify.py，macOS 用 python3 verify.py。原始发行文件均列入 SHA256SUMS.txt，校验程序只读。修改源码后请保留原件对照。SHA-256 只能核对内容一致性，来源可信度需通过交付渠道确认。

## 许可

自有软件（`web/flash/`、`web-flasher/` 除外）按 Apache-2.0 授权；`web/flash/`、`web-flasher/` 按 GPL-2.0-only 授权；硬件设计按 CERN-OHL-P-2.0 授权；文档按 CC-BY-4.0 授权。第三方 WCH SDK、KiCad 官方库与随包 wheel 保留各自原许可。完整范围、许可文本与来源见 [licenses/README.md](licenses/README.md)。

本开源发行版基于 2026-12-14 客户交付包整理，并补入 2026-12-17 的完整 Web Control：将测试中的实板 UID 替换为合成测试值，补充许可与来源说明，修正失效文档路径，并重算 SHA256SUMS.txt。随包的 app / install 出货 BIN 未改动。
