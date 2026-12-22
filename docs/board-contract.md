# FD21C RevC4.6 固件硬件契约

核对日期：2026-11-14。本文件约束本目录固件与上位机对最终 RevC4.6 的使用，不修改已经冻结的 PCB、BOM 或 Gerber。依据为最终 KiCad PCB 的实际焊盘网络、对应 XML 网表、沁恒数据手册和官方 SDK；硬件功能仍需样机验证。机器可读版本见 `board-contract.json`，包含 U1 全部 64 个焊盘。

## 冻结输入与核对方式

- PCB：`deliverables/FD21C-RevC4.6/KiCad/FD21C-RevC4.kicad_pcb`，SHA-256 `67b7a477dea88115087dde0e5a1e0b3d23e6d8579b8551e075d82268bbda7e75`。
- XML 网表：同目录 `FD21C-RevC4.net.xml`，SHA-256 `863a1544d6b8082d169142dee72e75153715d7f85eef42c3384741098ceecd17`。
- 使用 KiCad `pcbnew.LoadBoard()` 独立读取 PCB 的 U1/U2/U7、LED、按键、晶体等焊盘网络，并对照网表；不能只凭旧版引脚文档生成固件。
- MCU 为 U1 CH32V305RBT6，桥接芯片为 U2 CH341A；TARGET 开关为 U7 TS3USB221ARSER。Y2 为 8MHz、5032 两端晶体；Y1 为 CH341 的独立 12MHz 晶体，不能混淆两者。

## 芯片、存储器与 144MHz

使用 `CH32V30x_D8C` 设备定义及对应 RISC-V 启动文件。应用按 **128KiB 零等待 Flash、32KiB SRAM** 链接，Flash 链接起点 `0x00000000`，SRAM `0x20000000` 至 `0x20008000`（尾地址不包含）。普通 Flash 启动将物理 CodeFlash `0x08000000` 映射至 `0x00000000`。不能把 CH32V307 示例默认的 256/288KiB Flash 或 64KiB RAM 配置直接用于本板，也不能自动写入 CH32V307 的存储器分区选项字。[官方链接脚本中的 CH32V305RB 配置](https://github.com/openwch/ch32v307/blob/main/C%2B%2B/Use%20MRS%20Create%20C%2B%2B%20project-example/CH32V307VCT6/Ld/Link.ld)

数据手册 v3.9 另列 CodeFlash 容量和零等待运行区域：这里的 128KiB 是本工程选择的应用可用范围，不是宣称芯片总共只有 128KiB 物理 CodeFlash。本固件不依赖额外非零等待区域，也不改变选项字。具体器件资源见本地 `research/revC-datasheets/CH32V307DS0.txt` §2.1。

| 时钟节点 | 本板配置 |
|---|---|
| HSE / Y2 | 8MHz 晶体，非外部有源时钟旁路 |
| 主 PLL | HSE → PREDIV1 /1 → ×18 |
| SYSCLK / HCLK | 144MHz / 144MHz |
| APB2 / PCLK2 | 144MHz |
| APB1 / PCLK1 | 72MHz；USART3 波特率据此计算 |
| USBFS 专用时钟 | 主 PLL /3 = 48MHz |
| 复位、STOP 唤醒默认 | HSI 8MHz；不是自动恢复 144MHz |

D8C 的 ×18 采用 SDK `RCC_PLLMULL18_EXTEN` 定义。等待 HSE、PLL 和系统时钟切换成功后才能宣告 144MHz；失败时不允许带着 144MHz 时基假设继续 USB/UART 通信。STOP 恢复后，先恢复时钟与时基，再恢复 UART 和 TARGET USB。[官方时钟实现](https://github.com/openwch/ch32v307/blob/main/EVT/EXAM/USART/USART_Polling/User/system_ch32v30x.c)

## 实际 GPIO 与极性

| 功能 | U1 GPIO / 焊盘 | 实际网络 / 对端 | 约束 |
|---|---|---|---|
| PWR 绿灯 | PA0 / 14 | LED_PWR → R9 1k → D1 阳极 | 高亮，低灭；它是软件灯，不是电源良好指示器 |
| ACT 黄灯 | PA1 / 15 | LED_ACT → R10 1k → D2 阳极 | 高亮，低灭 |
| TARGET VBUS 存在 | PC0 / 8 | TARGET_PRESENT_N，与 U7 /OE、Q3 集电极相连 | **低有效，只能输入，不能推挽或开漏输出** |
| CONTROL 已配置 | PC5 / 25 | CTRL_CONFIGURED_N ← U2.1 ACT# | 低=CH341 已被 USB 主机配置；不是流量指示 |
| CONTROL 睡眠 | PC6 / 37 | CTRL_SLEEP_N ← U2.22 SLP# | 低=CH341 睡眠；可以上升沿 EXTI6 唤醒 STOP |
| MCU UART TX | PB10 / 29 | CTRL_UART_RX → U2.6 RXD | USART3 默认映射，MCU 发送 |
| MCU UART RX | PB11 / 30 | CTRL_UART_TX ← U2.5 TXD | USART3 默认映射，MCU 接收 |
| MCU CTS | PB13 / 34 | UART_BRIDGE_READY_N ← U2.25 RDY# | 低=允许 MCU 向 CH341 发送 |
| MCU接收许可 / RTS | PB14 / 35 | UART_MCU_READY_N → U2.27 TEN# | 低=允许 CH341 向 MCU 发送；高=暂停 |
| TARGET D− / D+ | PA11 / 44，PA12 / 45 | TARGET_USB_DM_MCU / TARGET_USB_DP_MCU | USBFS 全速设备，经 U7 通道 1 |
| 调试 DIO / CLK | PA13 / 46，PA14 / 49 | SWDIO / SWCLK → TP5 / TP7 | 保留 WCH RISC-V 两线调试功能 |
| BOOT1 | PB2 / 28 | BOOT1 → R13 10k 下拉 | 保持低 |
| HSE | PD0 / 5，PD1 / 6 | MCU_HSE_IN / MCU_HSE_OUT | 专供 Y2，不作普通 GPIO |

UART 网络的 RX/TX 名称来自 **CH341 一侧**。因此 `CTRL_UART_RX` 接 MCU 的 TX 是正确连接，不能因名称把软件方向反过来。PC5、PC6 在 CH341 复位阶段可能处于带上拉状态，固件保持输入，不得向桥接芯片输出电平。

## CONTROL 通信与流控

电脑的 CONTROL USB 先枚举 CH341 串口，再经 USART3 与 MCU 应用协议通信；它不是 MCU 的原生 USB。TARGET 则是独立的 MCU USBFS 设备。

CH341 的 RDY#/TEN# 与常见串口的 CTS#/RTS# 不是同一对信号。U2.15 CTS# 接地、U2.21 RTS# 不接；所以电脑上位机的 `rtscts=True` 并不等同于板内流控，默认关闭。物理 RDY# 为高时，MCU 不发新字符；TEN# 为高时，桥接芯片停止继续发送串口字符。RDY# 高还可能表示 USB 未配置、取消配置、芯片复位或接收缓冲区满。[CH341 厂家手册](https://www.wch.cn/downloads/CH341DS1_PDF.html)

本版正常使用 921600 baud、8N1；HSE/PLL 启动失败时保留 HSI 8MHz，改用 115200 baud 诊断并禁止 USB 连接。8MHz 下用 921600 的最近分频误差约 −3.55%，因此不能声称同一高速波特率可可靠报告晶振故障。上位机诊断时需显式选择 115200。

初始化时先让 PB14 输出高，接收缓冲区与中断等准备好再拉低。软件接收环形缓冲区必须按剩余空间实行背压，留出已经在途字符的余量；不能仅凭使能 USART 硬件 RTS 就宣称软件队列不会溢出。若 PB14 使用 GPIO 实施队列背压，不同时启用外设对该脚的 AF 输出驱动。实现采用 RX/TX 各 2048 字节环形存储（各最多存 2047 字节），RX 空间降至 512 字节时暂停，恢复至 768 字节时放行。UART 写接口仅供主循环单生产者调用，不从 ISR 重入。流控停止响应延迟与长时间吞吐必须实测。

U2.20 DTR# 还连接硬件复位耦合网络：物理低保持至少 60ms 后转高，会产生 NRST 复位脉冲。主机 API 的 DTR“置位”通常对应引脚物理低，要显式区分；串口打开/关闭也可能被驱动自动改变 DTR。上位机连接应容忍 MCU 复位和重新握手，不把一次打开串口的成功当作 MCU 已就绪。

## TARGET、供电和低功耗

PA9/PA10 的 VBUS/ID 功能没有连接，PB6/PB7 的 USBHS 也没有连接。本板只启用 **PA11/PA12 的 USBFS 全速设备模式**；不配置依赖未接 VBUS/ID 的 OTG 会话、主机模式或高速 USB。PC0 是 VBUS 存在检测，不是电压 ADC，也不是精密欠压比较器。

U7 的 S 接地选择通道 1，/OE 由 Q3 和上拉硬件产生：TARGET 有 VBUS 时为低，硬件直接导通，因此进入厂家 ROM 时不依赖应用先运行。PC0 必须一直保持输入；TARGET 拔出时，应用仍须关闭 USB 内部上拉并结束会话，不能只依赖 U7 隔离。

全板由 CONTROL VBUS 供电，TARGET 不供 MCU 电源。板上电源标称 3.45V；若实现 ADC 测量，换算必须采用实际校准 VDDA，不能写死 3.300V。默认 CONTROL 全板预算 100mA；已配置后的允许预算以实际 CH341 描述符为准，**ACT# 为低不自动授予 500mA**。

CH341 的厂家引脚名是 **SLP#**（工程网络名为 `CTRL_SLEEP_N`）。它低时表示 CONTROL USB 进入睡眠。固件需关闭两灯、停止 TARGET USB 内部上拉及传输、暂停 UART 发送并让 TEN# 禁止桥向 MCU 发数，关闭不需要的外设时钟，进入 STOP 或经过测量证明符合预算的低功耗状态。PC6 上升可作为恢复触发，随后重建主时钟与接口状态。`board_millis()` 在 STOP 期间暂停；STOP 中硬件 UART 已在途字节可能丢失并计入错误，软件队列保留，上位机需超时重试/重新握手。单纯让 144MHz CPU 执行 `WFI`/普通 Sleep 不能证明整板满足挂起 **≤2.5mA**。该预算还包括 LDO、反馈电阻、CH341、TARGET 检测网络和 MCU，最终必须量测。不得因 TARGET 流量或拔插而在 CONTROL 仍挂起时持续恢复全速运行。

## BOOT、RESET 与烧录入口

v0.4.0统一固件在同一USART3与流控线路上以115200启动，识别GoodFET或native握手；现代上位机确认后协商921600，正常释放回115200。旧monitor仍可选择9600/19200/38400/57600/115200，切速等待UART发送完毕；不改引脚或时钟方案。实际DTR与异常恢复限制见 [legacy-compatibility.md](legacy-compatibility.md)。

BOOT0 为专用 U1.60，R1 10k 下拉；SW1 按下接到电源。BOOT1/PB2 由 R13 10k 下拉。SW2 直接拉低 U1.7 NRST。两键用于硬件启动/复位，不应被写成普通应用 GPIO 按键。

| 复位采样 BOOT0 | BOOT1 | 启动 |
|---|---|---|
| 0 | 任意 | CodeFlash，映射至 0x00000000 |
| 1 | 0 | 厂家 System FLASH，物理基址 0x1FFF8000，映射至 0x00000000 |
| 1 | 1 | SRAM，起点 0x20000000 |

CONTROL 供电，TARGET 数据线连烧录电脑；按住 BOOT，按下并松开 RESET，再松开 BOOT，可请求进入厂家 USB ISP。CONTROL 接到 USART3，**不是厂家 USART1 下载口**。v0.7.1先经TARGET安装完整boot+app映像，之后由常驻软件引导程序提供CONTROL USART3升级。首板已实测 ROM ISP 烧录/校验、CONTROL 115200 与 921600 握手、TARGET 枚举（macOS 与安卓）；DTR 单线升级、断电恢复与浏览器流程仍待验收。详见 `control-update-protocol.md`。冻结硬件交付中的 `Documentation/USB_FLASHING.md` 描述原有ROM流程。启动地址依据厂家应用手册 §1.2.2、§1.3，本地 `research/revC-datasheets/CH32FV2x_V3xRM.txt`。

调试焊盘为 TP5 DIO、TP7 CLK、TP6 GND、TP8 NRST；TP4 为本板 3.45V 测点。普通 WCH-LinkE 的 3V3/5V 是输出，不能作为 VTref 接 TP4；使用本板 CONTROL 供电，调试探针电平需兼容实际电源。

## 证据边界与样机验收

本次完成的是最终 CAD 连线与厂家约束交叉核对。没有连接实物，也没有测得 144MHz、USB 枚举、供电电流或 UART 极限吞吐。以下事项应保留为样机验收项目，不用“编译通过”替代：

- 测量主时钟、HSE 起振及电源范围；核实真实器件/ROM 版本与用户选项字。
- TARGET 正反插、空白 Flash 的 ROM USB ISP、下载后默认启动；BOOT、RESET 和 DTR 复位。
- CONTROL 主机驱动、波特率、断开重连；RDY#/TEN# 停止延迟、长时间队列压力和丢包计数。
- TARGET 标准请求、挂起/恢复与拔插；CONTROL 挂起与 TARGET 并发事件。
- CONTROL 未配置/已配置/挂起的整板电流；STOP 唤醒后的时钟与通信恢复。

厂家资料：本地 CH32V307DS0 v3.9、CH32FV2x_V3xRM v2.5、CH341DS1；[沁恒 CH32 系列数据手册](https://file.wch.cn/download/file?id=416)、[官方 SDK](https://github.com/openwch/ch32v307)。

 v0.5可选协商1.5M/2M（INFO bit8），默认保持921600。CH341DS1列出这两个速率，USART3的72MHz PCLK1可分别整数分频48/36；真实驱动支持、IRQ压力、流控和误码需实物测量。此为软件设置扩展，不改变时钟树或PCB。
