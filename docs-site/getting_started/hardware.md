# 硬件概览与双口接线
> **语言 / Language:** 中文 · [English](hardware.en.md)

FD21C RevC4.6 采用双 USB Type-C 隔离架构，分别承担 **控制与供电（CONTROL）** 与 **目标设备仿真（TARGET）** 职责。

## 硬件规格

| 项目 | 参数说明 |
|---|---|
| 主控芯片 | WCH **CH32V305RBT6**（RISC-V，主频 144 MHz，USB OTG_FS 时钟 48 MHz） |
| 控制桥接 | **CH341** USB 转串口（默认通信速率 921600 bps，支持 DTR 复位进入 IAP） |
| USB 能力 | USB 2.0 Full-Speed（12 Mbps），支持最多 7 个硬件端点（Control / Bulk / Interrupt） |
| 唯一身份 | 出厂固化 96 位芯片 UID，派生唯一序列号 `FD21C-<24位Hex>` |
| 状态指示 | `PWR` 电源/在线灯、`ACT` 活动灯（支持诊断命令与 WebUSB 闪灯找板） |
| 物理按键 | `BOOT`（靠近 CONTROL 口）、`RESET`（靠近 TARGET 口） |

## 双口接线说明

| 接口 | 位置标识 | 连接对象 | 作用 |
|---|---|---|---|
| **CONTROL** | 靠近 `BOOT` 键 | **工作电脑**（macOS / Windows / Linux） | 整板 5V 供电、下发控制指令、实时回传日志与 USB 抓包、单线 IAP 升级 |
| **TARGET** | 靠近 `RESET` 键 | **被测目标主机（DUT）**（测试电脑、虚拟机、开发板、车机、手机 OTG） | 模拟 USB 外设与被测主机通信；首次安装/救援时亦用于 WCH ROM USB ISP |

> **注意（硬件边界）**：
> 1. TARGET 口为**纯 USB Device 端口**（不对外输出 5V VBUS），不能作为 USB Host 去枚举外部设备，也不能软切换为直通数据线模式。
> 2. 硬件支持全速（Full-Speed）Bulk / Interrupt / Control 传输；不包含 High-Speed / SuperSpeed 或 Isochronous 传输。
> 3. 进行畸形描述符 Fuzz 时，请务必将 TARGET 连接到可随时重启或重新插拔恢复的测试主机。
