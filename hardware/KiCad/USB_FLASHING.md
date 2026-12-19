# C4.6 Type-C 烧录与调试

CH32V305RBT6 的 System FLASH 中带有厂家固化的 USB/USART1 引导程序，因此用户 Flash 为空时也可使用 USB ISP 首刷。C4.6 为此提供 BOOT 和 RESET 按键；它不依赖尚未开发的 Facedancer 固件。

## 接线与操作

1. CONTROL Type-C 接正常 5 V USB 电源或电脑，为板上 标称3.45 V 电源供电。
2. TARGET Type-C 通过支持数据的 USB 线连接烧录电脑。TARGET 本身只检测 VBUS，不能独立给板子供电。
3. 暂停会控制 CH341 DTR 的串口应用，防止烧录过程中被另一程序触发复位。
4. 按住 **BOOT（SW1）**，按下并松开 **RESET（SW2）**，然后松开 BOOT。复位采样时 BOOT0 为高，BOOT1 由 R13 保持低，进入厂家 System FLASH。
5. 使用支持 CH32V305 的沁恒 USB ISP 工具（如 WCHISPTool），选择 CH32Vx / CH32V305 与 USB 下载，确认设备枚举后选择适配本芯片的 BIN/HEX 固件并下载。
6. 下载完成后保持 BOOT 松开，按 RESET 运行用户程序。若用户程序尚未实现 USB 功能，正常启动后不枚举应用 USB 设备不代表 ISP 失效；可重复第 4 步进入厂家下载器。

CONTROL 的数据线路经过 CH341A 接到 MCU 的 USART3，不是厂家 USB 下载口，也不是 USART1 下载引脚。本文件记录硬件设计阶段的厂家 ISP 通路。本次量产包已另配 CONTROL 引导程序，操作请以根目录图解手册为准。

## 调试焊盘

五个焊盘均直径 1.5 mm，无焊膏、不装元件；对应位置以本版装配图和 PCB 丝印为准。

| 焊盘 | 信号 | 调试器连接 |
|---|---|---|
| TP4 | VCC_3V45 / VTREF_3V45 | 板上标称3.45 V 测量点；普通 WCH-LinkE 不接此点。仅可接另款明确提供独立 VTref 输入的兼容探头 |
| TP5 | SWDIO / PA13 | WCH RISC-V 两线 DIO |
| TP6 | GND | 调试器 GND |
| TP7 | SWCLK / PA14 | WCH RISC-V 两线 CLK |
| TP8 | CTRL_RST_N / NRST | 支持时接调试器复位信号 |

板子正常由 CONTROL 供电。**普通 WCH-LinkE 的 3V3 和 5V 引脚都是电源输出，不是 VTref 输入；两者均悬空，不接 TP4 或本板电源。** TP4 的工程值名VTREF_3V45只是测量点标识，实际网络是VCC_3V45，不表示WCH-LinkE自带电压参考输入。所用探针的DIO/CLK电平必须与本板标称3.45V兼容，不能仅凭“3.3V调试器”的名称推定。

调试器使用 WCH RISC-V 模式，不把 DIO/CLK 的网络命名理解为通用 ARM SWD 兼容承诺。USB ISP 是烧写入口；断点、单步和寄存器查看仍使用调试接口。

## 电气变化与首次样机检查

TARGET 检测 Q3 集电极接到 PC0（U1.8），有 TARGET VBUS 时为低。PA9（U1.42，厂家 USART1_TX）和 PA10（U1.43，USART1_RX）完全留空，避免外部检测电路影响出厂下载串口复用。应用应将 PC0 配置为输入读取，不能继续使用旧版 PA9 检测定义；USB device 的配置要求保留。

首次样机需分别实测：BOOT 松开默认运行、BOOT 按下复位进入 ISP、TARGET 正反插枚举、空白用户 Flash 首刷、RESET 按键与 DTR 复位、调试焊盘通信，以及下载结束后应用启动。ERC/DRC 的通过不等同于这些实物功能已经验证。

## 资料依据

- [沁恒 CH32V30x 评估板说明，USB/USART1 ISP 与 BOOT 接法](https://github.com/openwch/ch32v307/blob/main/EVT/PUB/CH32V30x%20Evaluation%20Board%20Reference-EN.pdf)，USB 引脚 PA11/PA12 或 PB6/PB7；串口下载引脚 PA9/PA10。
- [沁恒 CH32V307 系列数据手册](https://file.wch.cn/download/file?id=416)，§2.5.2：厂家固化 System FLASH 引导程序。
- [沁恒评估板参考原理图](https://github.com/openwch/ch32v307/blob/main/EVT/PUB/CH32V30xSCH.pdf)，8 MHz HSE 与 BOOT/RESET 参考。
- [沁恒 WCH-Link 官方说明](https://www.wch.cn/products/wch-link)及[用户手册](https://www.wch.cn/uploads/file/20250122/1737510981191225.pdf)：WCH-LinkE 的 3V3/5V 为目标板供电输出，不能当作 VTref 输入。

资料核对和 CAD 检查完成后仍以实际 C4.6 样机的下载测试结果为准。

## C4.6 电源与开关变化

Y2继续使用8MHz、CL20pF、ESR≤80Ω的5032两端晶体，C14/C15各33pF。电源改为标称3.45V；TARGET数据经过具备断电隔离的U7。TARGET有VBUS时，Q3硬件拉低U7使能，进入厂家ROM无需依赖用户固件开启开关。PC0应保持输入，不主动驱动TARGET_PRESENT_N。CONTROL仍必须给整板供电。

此处描述的是原厂引导条件与本版接线，尚未做实物首刷；上电过渡、USB信号质量与实际枚举以本版样机验证为准。
