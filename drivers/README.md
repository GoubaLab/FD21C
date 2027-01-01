# CH341 串口驱动（Windows） / CH341 serial driver (Windows)

FD21C 的 **CONTROL（左口）** 是 WCH **CH341** USB 转串口桥。Windows 必须安装 CH341 串口驱动，
该端口才会出现为一个 COMx；否则开箱自检页和 `fd21c` 命令行都枚举不到板子。macOS / Linux 一般
自带 CH34x 驱动，无需本目录文件。

The FD21C **CONTROL (left) port** is a WCH **CH341** USB-to-serial bridge. Windows must have the
CH341 serial driver installed before that port shows up as a COMx; otherwise neither the self-test
page nor the `fd21c` CLI can enumerate the board. macOS / Linux usually ship a CH34x driver and do
not need anything in this folder.

## 安装 / Install

1. 多数联网的 Win10 / 11 插上 CONTROL 后会经 Windows Update 自动装好。先刷新“设备管理器 →
   端口(COM 和 LPT)”，确认是否已出现 `USB-SERIAL CH340/CH341 (COMx)`。
   Most online Win10 / 11 machines auto-install it via Windows Update. Refresh *Device Manager →
   Ports (COM & LPT)* first and check for `USB-SERIAL CH340/CH341 (COMx)`.
2. 没有则运行本目录的 `CH341SER.EXE` → 点“安装” → 拔插左口（需要管理员权限）。
   Otherwise run `CH341SER.EXE` in this folder → click Install → replug the left port (admin required).

## 文件 / File

- `CH341SER.EXE` — WCH 官方 CH340/CH341 Windows 串口驱动安装器 / WCH's official CH340/CH341 Windows serial driver installer.
  - 大小 / size: `799096` bytes
  - SHA-256: `458c37bdafbe4ce3cd0baf728c232b4b765b36d7463956e9b94cdf099212cad1`
  - Authenticode 签名 / signed by: **Nanjing Qinheng Microelectronics Co., Ltd. (WCH / 南京沁恒微电子)** — 签名状态 / status: Valid
  - 官方下载 / official download: <https://file.wch.cn/download/file?id=65>

## 说明 / Notes

- 本文件是**厂商（WCH）发布的驱动**，随包仅为离线安装方便；版权与使用条款归 WCH 所有，再分发
  请遵循 WCH 许可。安装前请用上面的 SHA-256 与官方下载核对一致。
  This is a **vendor (WCH) driver**, bundled only for offline convenience; its copyright and terms
  belong to WCH and any redistribution must follow WCH's license. Verify the SHA-256 against the
  official download before installing.
- 仅 Windows 需要；主机工具本身不依赖它运行，但没有 COMx 就连不上 CONTROL。
  Windows-only; the host tools do not depend on it, but without a COMx you cannot reach CONTROL.
