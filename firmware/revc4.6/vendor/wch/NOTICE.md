# WCH SDK 来源与保留声明

此目录中的官方文件提取自：

- 仓库：<https://github.com/openwch/ch32v307>
- 固定 commit：`8b3699d9e4eafc3102e382b74266a1165a2bb584`
- 获取日期：2026-11-14
- 每个文件原路径及 SHA256：`SOURCE_MANIFEST.json`

清单内 98 个源文件、头文件、启动/链接文件和 README 均保持上游字节不变。清单本身与本 NOTICE 是工程新增说明，不属于上游原件。

已保留每个文件内的 WCH 版权和使用声明，包括：

> Copyright (c) 2021 Nanjing Qinheng Microelectronics Co., Ltd.
> Attention: This software (modified or not) and binary are used for
> microcontroller manufactured by Nanjing Qinheng Microelectronics.

这是面向沁恒微控制器的 SDK；未将其重新标记为 MIT/BSD 等通用开源许可。最终应用中若派生 WCH 源代码，也应保留原文件声明并注明本项目修改。

`reference/` 保留官方 CH372Device、CH372Device_Double_Buffering、SimulateCDC 的 User 目录供 USBFS 寄存器、DMA、端点与中断流程参考。它们不是本项目完整固件，不应递归全部加入编译；其中自带 `main`、中断处理函数、示例 VID/PID、描述符和默认时钟配置。

`System/` 的原样默认 System 为 96 MHz；`Ld/Link.ld` 活跃默认 Flash 是 288K。RevC4.6 的 CH32V305RBT6 应使用应用自己的 144 MHz System 与 128K Flash / 32K RAM 链接脚本。不能通过保留整个参考目录推定这些示例的所有配置适合当前 PCB。
