# USBProxy 与旧版兼容
> **语言 / Language:** 中文 · [English](usbproxy.en.md)

FD21C RevC4.6 采用**统一固件架构**：同一份 `fd21c-revc4.6.bin` 同时支持现代 FD21C 协议、USBProxy 传输层代理以及原版 GoodFET / MAXUSB 客户端，运行时互斥切换，无需反复刷机。

## 1. USBProxy 传输层代理

拓扑结构：

```text
真实 USB 设备 ──USB── 控制电脑 (libusb) ──CONTROL/CH341── FD21C ──TARGET── 目标主机
```

- 真实源设备插在**控制电脑**的独立 USB 口（TARGET 为纯设备口，不能直插源设备）；
- 优先面向**全速 HID 及低数据量 Control / Interrupt / Bulk 设备**；
- 自动把配置描述符供电属性调整为 `self-powered`、`bMaxPower=1 (2mA)`，并在源设备热拔出或心跳超时后自动断开 TARGET。

## 2. 原版 GoodFET / MAXUSB 兼容

支持直接运行历史 Facedancer 2.x / GoodFET 脚本，无需修改上游脚本源码：

```bash
export GOODFET=/dev/cu.wchusbserial10
export BACKEND=goodfet
# 运行历史 Facedancer 脚本
```

> **切换提示**：当旧客户端异常强退未发送 `RELEASE` 时，停止串口流量并静默等待 **5 秒**（或执行 `fd21c --port PORT recover` / 按一次 `RESET`）即可自动恢复默认协议握手。
