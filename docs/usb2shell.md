# usb2shell（CVE-2026-98232）设备仿真

> **语言 / Language:** 中文 · [English](usb2shell.en.md)

FD21C 把 TARGET 口枚举成一个 **UAS（USB Attached SCSI）大容量存储设备**，用于验证目标
Linux 内核在**自动扫描**新插入设备时是否会执行 CVE-2026-98232 的越界读/写。

> 仅用于自有设备或获得明确授权的测试。设备会主动向目标内核索取栈内容，请勿对非授权
> 主机使用。

## 1. 背景

Linux 6.5+ 的 SCSI 核心在扫描“自称 ATA 且支持 CDL 的设备”时会调用
`scsi_cdl_enable()`。该函数用设备返回的 MODE SENSE 长度字段做无符号减法：

```c
len      = min(64, data.length - data.header_length -
                   data.block_descriptor_length);   // 下溢 -> 64
buf_data = buf + data.header_length +
                   data.block_descriptor_length;     // 指向 64 字节栈缓冲之外
```

设备把 `data.length` 报得比 `header_length + block_descriptor_length` 还小，内核就会把
`buf_data` 起的 64 字节（内核栈）通过 MODE SELECT 参数列表发回设备。

**为什么必须是 UAS**：`usb-storage`（BOT）驱动的 `scsiglue.c` 会强制
`sdev->skip_vpd_pages = !try_vpd_pages` 和 `sdev->no_report_opcodes = 1`，
`scsi_cdl_check()` 在发出任何 SCSI 命令前就返回，BOT 设备无法触发。UAS 只在设备带
`US_FL_NO_REPORT_OPCODES` quirk 时才禁用 RSOC，所以普通 UAS 设备（非 quirk 表内的
VID/PID）可以走到漏洞点。

## 2. 运行

### 2.1 Web 控制台

1. 启动 `web-control`，连接 CONTROL 串口；
2. 打开 **设备仿真** 页，找到 **usb2shell · CVE-2026-98232** 卡片，点 **启动**；
3. 把 TARGET 口插入待测 Linux 主机（内核 6.5+ 且未修复，且能自动加载 `uas`）；
4. 主机自动扫描后，设备页下方 **usb2shell · 内核栈泄露** 面板会显示 64 字节 hex、
   内核地址与 canary 候选；点 **复制 hex** 可复制原始字节。

目标机侧确认 `uas` 已加载：

```sh
lsmod | grep uas          # 没有则 modprobe uas
dmesg | tail              # 应看到 "scsi host0: uas" 与 "Direct-Access USB2SHL"
```

### 2.2 命令行

```sh
fd21c-run --port /dev/cu.wchusbserialXXXX examples/usb2shell.py
```

或经 Web 控制台同一入口启动。设备会一直运行，直到在页面上点击停止。

## 3. 参数

| 字段 | 环境变量 | 默认 | 说明 |
| --- | --- | --- | --- |
| MODE SENSE(6) bd | `FD21C_USB2SHELL_BD6` | 55 | 6 字节 MODE SENSE 的 block descriptor length（0..255） |
| MODE SENSE(10) bd | `FD21C_USB2SHELL_BD10` | 51 | 10 字节 MODE SENSE 的 block descriptor length（0..65535） |
| 写偏移 | `FD21C_USB2SHELL_OFFSET` | -1 | -1 表示安全偏移（写落在 `buf[63]` 内）；≥0 时把 1 字节写移到 `buf+OFFSET` |

默认值让 1 字节写落在 64 字节栈缓冲区的最后一个字节（`buf[63]`，不破坏栈），而
MODE SELECT 从 `buf[59]` 开始读，因此 64 字节里有 **59 字节来自缓冲区之外**。

## 4. 输出解读

```
[USB2SHELL] MODE SENSE(6) page 0x0a/0xf2 length=0 bd=55 (wrap -> len=64)
[USB2SHELL] MODE SELECT(6) 68 bytes, expect 64-byte stack payload
[USB2SHELL] MODE_SELECT leak #1: 64 bytes (header 4)
[USB2SHELL] LEAK64 000000000000f9e2f1cc80bb7fb03909...
[USB2SHELL] PTR 13 0xffff8000800939b0
[USB2SHELL] CANARY 5 0x7fbb80ccf1e2f900
[USB2SHELL] HEX 0000 00 00 00 00 00 00 f9 e2 ... |........|
[USB2SHELL] LEAK_DONE
```

- `LEAK64`：内核通过 MODE SELECT 回传的 64 字节；前 5 字节是缓冲区内的
  `buf[59..63]`，其余 59 字节来自栈。
- `PTR`：窗口内形如 `0xffff....` 的内核虚拟地址（`0xffff8000_80xxxxxx` 一类）。
- `CANARY`：低字节为 0 的 8 字节随机值，通常是栈 canary；泄露它即可绕过栈保护。
- `HEX`：带 ASCII 的十六进制转储。

## 5. 兼容性与限制

- 只保证在 **6.5 ≤ 内核 < 修复版本**（6.6.158 / 6.12.112 / 6.18.54 / 7.2.8 / 7.3）上
  触发。已修复内核会直接 `-EINVAL`，设备收不到 MODE SELECT。
- 较新 6.12.y 有“CDL 状态已一致就返回”的短路，脚本已让目标字节为 `0x01` 强制进入
  MODE SELECT；对 6.12.22 这类无短路的版本同样兼容。
- 目标主机必须能自动加载 `uas`；只装 `usb-storage` 的主机不会触发（见第 1 节）。
- 本设备不实现完整 root 利用链，只复现 CVE 的“越界读 + 1 字节写”原语；完整链条是
  概率性的，需要对具体内核布局定制。
- FD21C 只有全速（12 Mbps）设备口，UAS 在全速下工作正常；大块 READ 会较慢，但扫描
  阶段只涉及小传输。

## 6. 相关文件

- `examples/usb2shell.py`：UAS 设备与端点/描述符；
- `examples/usb2shell_uas.py`：UAS IU 与 SCSI 应答逻辑（纯 Python，可离线测试）；
- `tests/test_usb2shell.py`：协议/描述符/泄露解码单元测试；
- `tests/test_usb2shell_integration.py`：经真实 Facedancer backend + 统一固件模型的
  端到端测试（枚举、UAS 命令序列、MODE SELECT 泄露）。
