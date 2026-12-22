# FD21C RevC4.6 全栈架构与工程维护手册（AI & 开发者指南）

本文档系统梳理 FD21C RevC4.6 从底层硬件寄存器、Bootloader、双模式固件、串口协议，到 Python 上位机、Facedancer 后端、Web Control 控制台与 Web Flasher 的完整设计与关键不变量，避免后续修改引入回归或硬件级缺陷。

---

## 1. 系统总览与目录结构

```text
Hardware/
├── AGENTS.md                           # AI 编程红线与必跑验证命令（精简入口）
├── tools/riscv-c46/riscv-wch-gcc/      # 本地固定版本 WCH RISC-V GCC 工具链
├── deliverables/FD21C-RevC4.6-macOS/   # macOS 交付包（含 SHA256.txt）
└── firmware/revc4.6/                   # 核心代码仓库
    ├── Makefile                        # 支持 MODE=unified|native|goodfet, LAYOUT=direct|iap
    ├── linker.ld / linker-iap.ld       # 0x08000000 (128KB) / 0x08004000 (108KB) 链接脚本
    ├── include/                        # 固件公共头文件
    ├── src/                            # 固件主源码（12 个 C 文件）
    ├── bootloader/                     # 16KB 串口 IAP Bootloader（0x08000000）
    ├── tests/hal/                      # 本机 C HAL 寄存器级单元测试（run.py）
    ├── host/fd21c/                     # Python 协议栈、Client、Facedancer Backend、CLI
    ├── examples/                       # 设备仿真脚本（HID/MSC/CDC/Vendor/Fuzz/usb2shell）
    │   └── umass/                      # USB Mass Storage BOT/SCSI 实现与磁盘后端
    ├── scripts/                        # 磁盘镜像生成、Fuzz 编排、开箱验收脚本
    ├── web-control/                    # 本机 HTTP+SSE 控制台与实时覆盖率图谱
    └── web-flasher/                    # 浏览器 WebUSB/WebSerial 固件刷写器
```

---

## 2. 硬件平台与 Flash 分区

### 2.1 芯片与时钟树
- **MCU**：WCH CH32V305RBT6（`CH32V30x_D8C`），QingKe V4F 内核（`rv32imac`），128 KB Flash，32 KB SRAM。
- **时钟配置**（[src/system_clock.c](src/system_clock.c)）：外部 8 MHz 晶振（HSE）经 PLL × 18 = **144 MHz SYSCLK**；USBFS 时钟取 `PLLCLK / 3` = **48 MHz**（`RCC_USBFSCLKSource_PLLCLK_Div3`）。若外部晶振异常，`board_clock_ok()` 返回 `false`，串口自动降级至 `115200 bps` 且拒绝挂载 TARGET USB。
- **USB 桥接（CONTROL 口）**：CH341A，连接 USART3（`PB10` TX / `PB11` RX / `PB13` CTS←`RDY#` / `PB14` GPIO→`TEN#`），支持动态波特率切换（默认启动 `115200`，Native 会话协商切换至 `921600` / `1500000` / `2000000`）。

### 2.2 Flash 地址空间（IAP 布局）
| 区域 | 起始地址 | 大小 | 说明 |
| :--- | :--- | :--- | :--- |
| Bootloader | `0x08000000` | 16 KB | [bootloader/platform_ch32.c](bootloader/platform_ch32.c)，永不擦写自身，支持 4 KB 页擦除与 2 B 半字烧录 |
| Application (IAP) | `0x08004000` | 108 KB | `make LAYOUT=iap all` 产出 `build/iap-app/fd21c-revc4.6.bin` |
| Metadata | `0x0801F000` | 4 KB | IAP 元数据与校验区（`BOOT_META_ADDRESS` ~ `0x08020000`） |

---

## 3. 固件架构与关键硬件不变量

### 3.1 分层设计
1. **板级与流控层**（[src/board.c](src/board.c)）：
   - 2048 B 环形收发缓冲（`rx_ring`/`tx_ring`），带滞回流控（剩余 `<= 512 B` 拉高 `PB14` `TEN#` 暂停 CH341 发送，`>= 768 B` 恢复）。
   - `USART3_IRQHandler`：先读 `STATR` 再读 `DATAR` 清除标志；遇到 `ORE` 仅计数，**只要无 `NE|FE|PE` 仍保留当前有效字节**。
   - `board_enter_stop()`：CH341 进入休眠（`PC6` 低）时关闭外设与 LED，**先置位 `NVIC->SCTLR |= (1u << 3)`（WFITOWFE）再执行 `_SEV(); _WFE();`**，通过 EXTI6 上升沿唤醒后恢复时钟树、UART、SysTick 与原 LED 状态。
2. **USBFS 寄存器适配层**（[src/usb_hw_ch32.c](src/usb_hw_ch32.c)）：
   - **DMA 缓冲布局**（符合 WCH RM Table 23-4）：
     - `ep0_dma[64]`：EP0 收发共享。
     - `ep_dma[0..6][128]`：EP1~EP7 各自独立，仅 TX 端点使用 `[0, 64)`，双向端点 OUT 用 `[0, 64)`、IN 用 `[64, 128)`。
   - **原子 Toggle 更新（核心防 Bug 设计）**：
     - 维护软件镜像 `ep_tx_tog[8]` 与 `ep_rx_tog[8]`。
     - 所有对 `UEPn_T_CTRL` / `UEPn_R_CTRL` 的写入均配合 `dma_barrier()`（`fence iorw, iorw`）**单次原子写入** `(ep_tog[ep] | RES)`，严禁拆成两步读改写。
   - **EP0 暂存机制（`ep0_stage`）**：
     - `usb_hw_send(0, ...)` 不直接写 `ep0_dma`，而是先写入 `ep0_stage` 并开启 `USBFS_UIE_DEV_NAK`；仅当 `USBFS_IRQHandler` 捕获到 EP0 `TOKEN_IN + IS_NAK` 时才搬运到 `ep0_dma` 并置 `ACK`，防止新到达的 `SETUP` 被覆盖。
   - **IN NAK 按需通知**：
     - `in_nak_notified[ep]` 锁存每次空闲端点的首次主机 IN NAK，发完一次 `USB_EV_IN_NAK` 后关闭 `USBFS_UIE_DEV_NAK` 避免中断风暴；端点完成发送或收到 `usb_hw_rearm_in_nak(ep)` 后重新使能。
3. **USB 状态机层**（[src/usb_core.c](src/usb_core.c)）：
   - 维护控制传输 7 状态机（`CTRL_IDLE`、`CTRL_IN_DATA`、`CTRL_IN_STATUS`、`CTRL_OUT_DATA`、`CTRL_OUT_DONE`、`CTRL_OUT_STATUS`、`CTRL_HALTED`）与 16 槽事件队列。
   - `SET_ADDRESS` 和 `SET_CONFIGURATION` 均在状态阶段 ACK 完成后才生效（符合 USB 2.0 规范）。
   - `CTRL_IDLE` 下 EP0 RX 保持 `NAK`（CH32V305 SIE 硬件在 NAK 下仍无条件接收 SETUP）。
4. **双模式运行时**（[src/unified_runtime.c](src/unified_runtime.c)）：
   - 同时支持 **Native 二进制帧协议**（[src/protocol.c](src/protocol.c)，帧头 `0x46 0x44` `"FD"` + CRC16-CCITT）与 **Legacy GoodFET/MAXUSB 兼容协议**（[src/legacy_transport.c](src/legacy_transport.c) + [src/legacy_maxusb.c](src/legacy_maxusb.c)）。
   - `5000 ms` 无上位机活动看门狗自动断开 TARGET USB，防止上位机崩溃后总线挂死。

---

## 4. 上位机、示例与 Web 控制台架构

### 4.1 Python 协议栈（`host/fd21c/`）
- `protocol.py`：Native v1 帧编解码与 `FrameParser`（带 100 ms 半包超时与 CRC16 校验）。
- `transport.py` / `client.py`：串口管理、Nonce 会话握手（`LINK_OPEN` → 切换高速波特率 → `LINK_CONFIRM` → `LINK_RELEASE`）。
- `backend.py`：Facedancer `FD21CApp` 后端实现，将 Facedancer 设备事件映射到固件原生 USB 命令，支持 JSONL 全链路事件录制（`telemetry.py`）。
- `recovery.py`：静默等待 `5.25 s` 触发固件看门狗复位后重新建立干净会话。

### 4.2 USB 大容量存储（`examples/umass/` & `scripts/make_disk_image.py`）
- [examples/umass/umass.py](examples/umass/umass.py)：
  - `STATUS_OKAY = 0x00`，`STATUS_FAILURE = 0x01`（BOT Table 5.3 Command Failed，切勿改为 `0x02` Phase Error）。
  - `handle_data_received()` 严格校验 CBW 长度（31 B）与签名（`b'USBC'`）。
  - `handle_inquiry()` 设 `RMB = 0x80`（可移动 U 盘介质），`handle_get_format_capacity()` 动态读取镜像真实扇区数并设描述符类型 `0x02`。
- [examples/umass/disk_image.py](examples/umass/disk_image.py)：
  - `RawDiskImage` 支持 LBA 越界保护（越界读返回 512 字节零填充，越界写告警忽略），`close()` 同时关闭 `mmap` 与底层文件句柄。
- [scripts/make_disk_image.py](scripts/make_disk_image.py)：
  - 支持 `--size-mib N`、`--fs auto|fat12|fat16`、`--mbr|--no-mbr`、`--label LABEL`。
  - 默认 `--size-mib 1` 为 FAT12 superfloppy；`--size-mib 16` 自动生成带 LBA 0 MBR 分区表（分区 1 起始 LBA 2048，类型 `0x06`）的标准 FAT16 镜像，并执行完整回读自检。

### 4.3 usb2shell（CVE-2026-98232，`examples/usb2shell.py`）
- [examples/usb2shell.py](examples/usb2shell.py)：UAS 大容量存储设备（interface `0x08/0x06/0x62`，4 个 bulk 端点 + pipe usage 描述符）。
  - **必须用 UAS**：BOT 的 `usb-storage` 在 `scsiglue.c` 强制 `skip_vpd_pages`/`no_report_opcodes`，`scsi_cdl_check()` 提前返回，无法触发。
  - 对 `MODE SENSE(6/10)` 的 page `0x0a`/subpage `0xf2` 返回 total length=0 且 block descriptor length 非零，使内核 `scsi_cdl_enable()` 长度下溢并从 `buf[64]` 之外读 64 字节，经 MODE SELECT 回传给设备。
  - 6.12.y 的“状态已一致就返回”短路要求 `buf_data[4]` 低两位非零，脚本置 `0x01` 强制进入 MODE SELECT。
- [examples/usb2shell_uas.py](examples/usb2shell_uas.py)：纯 Python 的 UAS IU / SCSI 应答 / 泄露解码，便于离线单测。
- 校验：[tests/test_usb2shell.py](tests/test_usb2shell.py)（描述符、协议、泄露）与 [tests/test_usb2shell_integration.py](tests/test_usb2shell_integration.py)（真实 backend + 统一固件模型端到端）。
- 文档：[docs/usb2shell.md](docs/usb2shell.md)；Web「设备仿真」页新增卡片与泄露面板。仅限授权测试。
- [examples/tesla_isw.py](examples/tesla_isw.py) + [scripts/make_isw_image.py](scripts/make_isw_image.py)：BOT U 盘镜像在整盘 LBA N-2 携带 Intel ISW 签名与 `E:REMOVE_CMD=`，复现受影响 build 的 udev `REMOVE_CMD` 路径；`blkid` 偏移为 `(size/sector_size - 2)`，分区结束必须早于 N-2。仅为设备侧，执行取决于目标 build（2026.38.5.13 已修复）。
- [examples/fuzz_uas.py](examples/fuzz_uas.py)：UAS+CDL fuzz 基线，覆盖 BOT 无法到达的 `scsi_cdl_enable()` 路径；`fuzz_run.py --base uas` 的用例含 CDL 长度变异与逐门负对照，设备侧 `[UAS-FUZZ] LEAK` 作为命中 oracle（`hits.json`）。
- [examples/usb2shell_chain.py](examples/usb2shell_chain.py)：完整 root 链规划器/参考实现（栈泄露 → KASLR → `sdev` 重定向 → 伪造结构 → 拔盘回调 → 命令）。阶段 3-5 需要按目标内核校准 `calib.json`（BTF 偏移、堆喷射、gadget），方案与校准流程见 [docs/usb2shell-root-chain.md](docs/usb2shell-root-chain.md)。Web 新增「usb2shell · 完整链（实验）」卡片与阶段面板。

### 4.4 Web Control 与 Web Flasher
- [web-control/server.py](web-control/server.py) + `app.js`：纯标准库本机回环 HTTP + SSE 服务（仅绑定 `127.0.0.1`），集成开箱验收、设备仿真、Fuzz 编排、动态实时覆盖率图谱与内嵌 `/flasher/` 路由。
- [web-flasher/](web-flasher/)：纯前端 ES Module，支持 WebUSB（CH341A）与 WebSerial 刷写，含真实 `Promise.race` 超时保护与资源释放。

---

## 5. 开发与发布检查清单

1. **改 C 固件后**：
   - 运行 `python3 firmware/revc4.6/tests/hal/run.py`（必须 `test_usb_hw` + `test_usb_stack` 全通过）。
   - 运行 `make -C firmware/revc4.6 all` 与 `make -C firmware/revc4.6 LAYOUT=iap all`，确认 `-Werror` 零警告且 Flash/RAM 在预算内。
   - 若涉及 USBFS 寄存器改动，建议同时在 `tests/hal/test_usb_hw.c` 补充对应断言。
2. **改 Python / Web 代码后**：
   - 跑 `node --test web-flasher/tests/*.test.mjs`、`node web-control/test_app.js`、`python3 web-control/test_agent.py`。
   - 若改了 `make_disk_image.py`，用 `--size-mib 1` 和 `--size-mib 16` 各跑一次 `SELF-CHECK OK`。
3. **同步交付包**：
   - 将变更同步到 `Downloads/FD21C-RevC4.6-Windows-x64` 与 `deliverables/FD21C-RevC4.6-macOS`，重算并用 `shasum -a 256 -c SHA256.txt` 验证无损。
