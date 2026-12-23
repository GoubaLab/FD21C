# FD21C RevC4.6 官方文档
> **语言 / Language:** 中文 · [English](index.en.md)

**FD21C RevC4.6** 是一套基于 **CH32V305RBT6 (144 MHz RISC-V)** 与 **CH341** 的桌面级 **USB 设备仿真、协议模糊测试（Fuzzing）与 USBProxy 工程台架**，完全兼容现代 Python Facedancer 生态与经典 GoodFET/MAXUSB 工作流，并内置本地单页 Web 控制台与免驱固件升级器。

> **提示**：本文档采用标准 Sphinx + ReadTheDocs 结构（`.readthedocs.yaml` + `docs-site/`），可直接推送至 GitHub 并一键发布到 ReadTheDocs，同时支持直接打开 `docs-site/preview/index.html` 本地离线浏览。

## 核心能力一览

| 模块 | 核心功能 | 典型用途 |
|---|---|---|
| **设备侧 USB 仿真** | HID 键盘/鼠标、MSC U 盘、CDC-ACM 虚拟串口、Bulk 回环、复合设备、GPS NMEA、FTDI、HackRF | 驱动验证、自动化输入、协议原型开发 |
| **USB 协议 Fuzz 工作台** | Stage 按次精准变异、字段/结构/语法/协议模型、主机类探测、交互式 Stage 编辑器、动态覆盖图谱、Kitty 风格报告 | 操作系统 USB 协议栈与类驱动健壮性测试 |
| **USBProxy 与旧版兼容** | 传输层 USB 代理（libusb → TARGET）、原版 GoodFET / MAXUSB 客户端单固件共存 | USB 流量观察、过滤与历史脚本迁移 |
| **Web 控制台与固件维护** | 8 大一体化视图、UID 一键开箱验收、Web Serial 单线升级、WebUSB ISP 救援与免驱体检 | 产线交付、实验室日常操作与固件维护 |

```{toctree}
:maxdepth: 2
:caption: 新手入门 (Getting Started)

getting_started/hardware
getting_started/setup
getting_started/quickstart
```

```{toctree}
:maxdepth: 2
:caption: 使用指南 (User Guides)

guides/web_console
guides/device_emulation
guides/usb_fuzzing
guides/usbproxy
```

```{toctree}
:maxdepth: 2
:caption: 开发指南 (Developer Guide)

developer/writing_scripts
developer/hid_and_automation
developer/web_and_fuzz_extension
```

```{toctree}
:maxdepth: 2
:caption: 技术参考 (Reference)

reference/cli_and_api
reference/protocol_and_faq
```
