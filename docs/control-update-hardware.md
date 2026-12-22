# CONTROL 升级器硬件依据与核验边界

核验日期：2026-11-15。对象为 FD21C RevC4.6 的 CH32V305RBT6 CONTROL 常驻升级器。完成了原厂资料、冻结网表、源码和最终 ELF/BIN 的交叉核验，未连接实物。本功能先经 TARGET ROM ISP 安装完整引导镜像，之后使用 CONTROL 同一根数据线供电和升级。

本文件补充 `control-update-protocol.md`。原厂参考原件与来源清单在工作区 `research/control-updater/`；现有板级契约见 `board-contract.md`。文中网表与代码结论不等同于实板验证结果。

## 电源与实际接口

本次重新读取冻结交付的 `deliverables/FD21C-RevC4.6/KiCad/FD21C-RevC4.net.xml`，并复核它与 `board-contract.json` 的来源哈希一致。

| 功能 | 网表证据 | 升级器使用方式 |
|---|---|---|
| 整板供电 | J1 CONTROL VBUS → F1 → USB_5V → U4；U4输出 VCC_3V45 接 U1/U2 | CONTROL 接电脑即提供板电源；软件更新阶段不另接电源 |
| TARGET VBUS | `VBUS_TARGET` 只有 J2 VBUS 与 R18.1 | 该端口作检测与USB数据入口，不给整板供电 |
| MCU发送 | `CTRL_UART_RX`：U1.29 PB10 ↔ U2.6 RXD | USART3 TX |
| MCU接收 | `CTRL_UART_TX`：U1.30 PB11 ↔ U2.5 TXD | USART3 RX |
| 发送许可 | `UART_BRIDGE_READY_N`：U1.34 PB13 ↔ U2.25 RDY# | USART3硬件CTS；低有效 |
| 接收许可 | `UART_MCU_READY_N`：U1.35 PB14 ↔ U2.27 TEN# | GPIO；高暂停桥向MCU发送，低放行 |
| 已配置/睡眠 | U1.25 PC5 ↔ U2.1 ACT#；U1.37 PC6 ↔ U2.22 SLP# | 保持输入，发送前检查桥状态；挂起复用板级STOP流程 |
| 自动复位 | U2.20 DTR# → C17耦合 → Q2 → `CTRL_RST_N` → U1.7 | DTR物理低保持后转高；网页请求100ms保持，再释放 |
| 启动选择 | BOOT0仅接U1.60、R1、SW1；BOOT1接U1.28、R13 | DTR不能改变BOOT0。CONTROL升级进入CodeFlash软件引导，不请求厂家ROM |

DTR物理低至少60ms后转高的要求来自冻结硬件交付 `build/revC4.6-review/kicad-final/FIRMWARE_CONTRACT.md` 与 `ELECTRICAL_REVIEW.md` 的复位耦合电路分析。网页DTR布尔状态到真实引脚电平的映射、驱动开端口毛刺和脉冲宽度仍需在具体电脑与实板上测量。驱动不支持时使用RESET按钮，升级时不按BOOT。

原厂 CH341DS1：PDF/印刷第4页列出TXD/RXD/TEN#/RDY#/DTR#引脚；第7页 §5.4 解释RDY#/TEN#；第12页 §7.7说明TEN#高使CH341暂停下一字节。这里采用板内RDY#/TEN#，并未开启电脑端RTS/CTS。原厂下载页：`https://www.wch.cn/downloads/CH341DS1_PDF.html`。本地原件 `research/revC-datasheets/CH341DS1.PDF`，SHA-256：

```text
8f76a55cf6fbe6fe9ace90a2f249132acca4ad6d555f93ffc1e775e5fef083a9
```

## Flash边界与断电提交

升级器使用128KiB用户Flash、32KiB RAM的板级约束；不修改option bytes。Flash分区为前16KiB引导、108KiB应用和最后4KiB元数据。平台擦写接口仅接受完整位于应用区或元数据区的物理地址范围，不允许跨区或触及引导区。

原厂 `CH32FV2x_V3xRM.PDF` V2.5：PDF第539页、印刷第536页 §32.5.3规定标准编程每次2字节，§32.5.4规定标准扇区擦除4KiB。本实现调用固定SDK中的 `FLASH_ErasePage` 和 `FLASH_ProgramHalfWord`，不混用256B快速页操作。`vendor/wch/Peripheral/src/ch32v30x_flash.c` 的 `FLASH_ErasePage` 注释也明确4KB。原厂下载地址：`https://file.wch.cn/download/file?id=371`。本地原件 `research/revC-datasheets/CH32FV2x_V3xRM.PDF`，SHA-256：

```text
6bdc58b159a95c40e815eb9973df1f7e7309b08e8018bad1991a71c792cefb95
```

擦写前拉高TEN#并屏蔽中断，使用有界轮询的标准Flash函数，逐字/半字读回验证后锁回Flash并恢复先前中断状态。主机采用一问一答，擦写期间不发送下一帧。`src/board.c` 的 `SysTick_Handler` 每1ms调用 `update_rx_flow`，在恢复中断后按桥状态和接收缓冲区恢复TEN#；这段恢复路径已核源码和反汇编，实际电气延迟尚未测量。

独立审阅 `bootloader/core.c`、`main.c` 未发现提交或启动边界阻断：先擦元数据并全区读回为空，才允许擦应用；写入偏移必须连续，最后奇数字节补0xff到半字且不计入镜像CRC；全部接收且Flash CRC一致后，先写并核验元数据前28字节，再写4字节提交标记；RUN与每次开机都会重新校验。擦写失败保留 `started` 状态，避免自动启动；串口发送失败执行系统复位，清除可能残留的半帧。此审阅不将CRC视为固件签名，也不表示已进行实板掉电注入。

## 应用跳转和中断恢复

固定WCH D8C启动文件从机器模式执行 `mret` 进入应用主循环。引导程序采用原厂IAP示例的Software中断交接：停SysTick/USART/EXTI，清除PFIC八组使能及待决位，使能并触发Software IRQ；`SW_Handler` 屏蔽全局中断，再直接跳到应用 `_start` 地址 `0x08004000`。应用启动代码重新设置gp/sp、data/bss和mtvec，然后执行SystemInit并进入main。

原厂QingKeV4手册第35页 §8.3明确说明：CSR `0x800` 的gintenr是 `mstatus.MIE/MPIE` 的映射。因此SW_Handler清零0x800的中断位后，应用固定启动代码的 `csrw mstatus,0x6088` 会重新设置这些位；它不是另一个必须单独恢复的中断锁。原厂PDF：

```text
https://www.wch.cn/uploads/file/20220411/1649641123177990.pdf
SHA-256 5828bfdb58b608d5a31c94e53b95d8a6a27eda5a23d7ce299cbaecfca57a44e6
```

原件归档为 `research/control-updater/QingKeV4-20220411.pdf`。官方IAP参考来自 `openwch/ch32v307` 的 `EVT/EXAM/IAP/USB_UART/CHV30x_IAP/User/`；归档保持原字节和版权声明，Git blob SHA-1重新计算与API返回值一致：

| 原厂文件 / 归档名 | 固定Git blob / 可重取URL | SHA-256 |
|---|---|---|
| `main.c` / `wch-iap-main.c` | `https://api.github.com/repos/openwch/ch32v307/git/blobs/d599db711c7fbe4f1734feec71cbaa8dd1916830` | `08fbcde7d02e2620c7de7d4bb871eddf423957992b8f909a7799efa3f8a07103` |
| `ch32v30x_it.c` / `wch-iap-ch32v30x_it.c` | `https://api.github.com/repos/openwch/ch32v307/git/blobs/12a37662bb3fa94f016b2b9bcb9591b5a316e3d9` | `b5d7a5435a9867fc0e5b8d8ecd100e190300955d94ec3d92543ada00b667459f` |
| `iap.c` / `wch-iap.c` | `https://api.github.com/repos/openwch/ch32v307/git/blobs/7379177279e8fcdcc4a8c213481b621f7fca7f84` | `496e3d987d4bd0859a13d9a9c734c684f0077758553749252d8aa408d989d8a8` |

决定性代码为官方main.c的 `IAP_2_APP`（使能/触发Software_IRQn），以及ch32v30x_it.c的 `SW_Handler`（`__disable_irq`后直接跳APP）。归档里的0x5000是原厂示例地址，本工程使用0x08004000。原厂示例只是交接依据，不作为本板引脚、Flash容量或完整固件。

## 最终产物核验

本报告对应 `build/control-boot/fd21c-control-boot` 最终产物，不是加入发送失败复位前的7884字节版本：

| 项目 | 结果 |
|---|---|
| BIN长度 / Flash使用 | 7920字节，低于16KiB保留区 |
| text / data | 7904 / 16字节 |
| RAM链接使用 | 9332字节，含4096字节保留栈；低于32KiB |
| 未定义符号 | `nm -u`为空 |
| TX失败处理 | 最终ELF反汇编0x822调用 `boot_reset` |
| Software向量 | BIN中0x3c处为0x00000ad8，与最终SW_Handler符号一致 |
| 应用交接 | SW_Handler从0xad8开始，清0x800中断位、`fence.i`，跳0x08004000 |
| BIN SHA-256 | `57b0aca714e47d155990960a60ed75d05e06e1cba38b8f4ff1e3d37ee5fcf273` |
| ELF SHA-256 | `b2430707aba4d6fd66537c8b529ff39860397085e379368eeb5d9e2d4a7e7f57` |

曾发现构建目录反汇编仍对应上次产物，已从最终ELF重新生成 `.disasm.txt` 后完成以上核对，没有改动已冻结源码。来源/文件全哈希分别记录于 `research/control-updater/SOURCE_MANIFEST.json` 和 `FINAL_BOOT_AUDIT.json`；后者还记录PCB、网表、启动文件、core/main/platform与最终BIN/ELF/HEX/map哈希。

仍需执行实板验收：CONTROL独供电、实际DTR复位和1.5秒握手窗口；完整安装后冷启动及软件跳转后的SysTick/UART/TARGET；擦写耗时与RDY#/TEN#时序；BEGIN/WRITE/COMMIT各阶段掉电和重连恢复；CONTROL挂起恢复及整板电流。没有旧版A/B回滚，也不支持通过CONTROL更新引导程序本身。
