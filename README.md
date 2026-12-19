# FD21C RevC4.6　开源发行版

先看 [00-开箱与恢复手册.pdf](00-开箱与恢复手册.pdf)。顶面朝上，双键摆到右上角。左口 CONTROL 接电脑，右口 TARGET 先留空。靠散热槽的是 BOOT，靠右边缘的是 RESET。已预装固件，首次开箱无需刷机。

**只误进 ISP，尚未擦写**　松开 BOOT，轻按一次 RESET，等约 3 秒后自检。若正在擦除、写入或校验，请保持连接和供电，等到工具明确结束。

![接口与按键位置](web/assets/map.svg)

## 开始使用

完整解压。准备 Python 3.10 或更高版本（建议 3.11）、桌面 Chrome 或 Edge，以及能识别 CH341 的系统串口驱动。基础自检不需要安装 Python 依赖。

- Windows 10 / 11 x64 双击 start-windows.cmd。命令行备用方式为 python start.py。
- macOS 在本文件夹的终端执行 bash start-mac.command。备用方式为 python3 start.py。
- 保持窗口打开，用浏览器进入 http://127.0.0.1:8712/ 。选插入后新增的 CH341 串口，点“开箱自检”。只在自检通过后再接 TARGET 做演示。请勿同时打开多个工具。
- 需要重装时查阅 [恢复速查](guide/恢复速查.md) 和手册第 4 至 6 页。售后问题请填写 [售后记录](guide/售后记录.txt)，走原购买或交付渠道。

## 文件入口

| 内容 | 入口 |
|---|---|
| 双面打印卡、手机图片 | [双面卡](guide/FD21C-双面开箱卡.pdf)、[接口图](guide/01-接口按键与误入ISP.png)、[救援速查图](guide/02-开箱与救援速查.png) |
| 开箱、脱敏报告、闪灯、基础枚举 | start.py、host/、web/ |
| 出货恢复镜像 | web/flash/firmware/ 下的 factory-install 和 factory-app。批次标识为完整镜像 SHA-256 前八位 8f2aa03c |
| 二次开发 | [开发指南](dev/开发指南.md)、[项目规则](AGENTS.md)、[AI 任务](dev/PROMPTS.md) |
| MCU 工程 | [固件构建与测试](firmware/revc4.6/README.md) |
| 设计原件与无字上盖 | [硬件目录](hardware/README.md) |
| 第三方说明和范围 | [许可与来源](licenses/README.md) |

本版本提供开箱工具、固件恢复、开发源码及标准实验示例。旧版综合控制台中的自动化、代理和专项安全实验不在本版中。无需在线 AI 账户。外壳识别图为工程视图。开发测试及实机限制见手册末页。

## 核对包

在包根目录运行 python verify.py，macOS 用 python3 verify.py。原始发行文件均列入 SHA256SUMS.txt，校验程序只读。修改源码后请保留原件对照。SHA-256 只能核对内容一致性，来源可信度需通过交付渠道确认。

## 许可

自有软件（`web/flash/` 除外）按 Apache-2.0 授权；`web/flash/` 按 GPL-2.0-only 授权；硬件设计按 CERN-OHL-P-2.0 授权；文档按 CC-BY-4.0 授权。第三方 WCH SDK、KiCad 官方库与随包 wheel 保留各自原许可。完整范围、许可文本与来源见 [licenses/README.md](licenses/README.md)。

本开源发行版基于 2026-12-14 客户交付包整理：将测试中的实板 UID 替换为合成测试值，补充许可与来源说明，修正失效文档路径，并重算 SHA256SUMS.txt。随包的 app / install 出货 BIN 未改动。
