# RevC4.6 工具链与 SDK 来源

> 本批次提示　下文为原工程的工具链验证记录，提到的构建目录和验证产物不在客户包内。文中 0 地址、128 KiB 适用于 direct 布局。出货应用使用 MODE=unified LAYOUT=iap，地址和容量见上一级 README.md。

本目录记录可重复构建所用依赖，不是硬件实测记录。2026-11-14 已在 Apple Silicon macOS 上编译、链接并检查 WCH fast interrupt 反汇编；没有刷写任何硬件。

## 本机编译器

工作区内路径：`tools/riscv-c46/riscv-wch-gcc/bin/riscv32-wch-elf-gcc`。


版本实际输出：`riscv32-wch-elf-gcc (g5115c7e44-dirty) 15.2.0`。这是原生 `arm64` Mach-O，不需要 Rosetta，未改动全局 PATH。

该编译器由 [WCH 官方 Boards Manager 索引](https://raw.githubusercontent.com/openwch/board_manager_files/main/package_ch32v_index.json) 的 `riscv-wch-gcc` / `15.2.0` / `arm64-apple-darwin` 条目指定。二进制资产托管于 `medtty/board_manager_files`，此处以官方索引 URL 与 SHA256 校验建立来源关系，不声称资产由 openwch 直接托管。索引快照和编译器锁定信息见 `toolchain-lock.json`。

下载资产：
`https://github.com/medtty/board_manager_files/releases/download/riscv-wch-gcc-15.2.0/riscv-wch-gcc-15.2.0-macos-arm64.tar.gz`

- 字节数：`301246715`
- SHA256：`67483328687f4cafa38edf7b54622101b3a4b31ed23fc1b48f9359c081d99444`
- 解压后目录：`tools/riscv-c46/riscv-wch-gcc/`

重建下载步骤（在工程根目录执行，校验通过后再解压）：

```sh
mkdir -p tools/riscv-c46
curl -fL --retry 3 -o tools/riscv-c46/riscv-wch-gcc-15.2.0-macos-arm64.tar.gz 'https://github.com/medtty/board_manager_files/releases/download/riscv-wch-gcc-15.2.0/riscv-wch-gcc-15.2.0-macos-arm64.tar.gz'
shasum -a 256 tools/riscv-c46/riscv-wch-gcc-15.2.0-macos-arm64.tar.gz
tar -xzf tools/riscv-c46/riscv-wch-gcc-15.2.0-macos-arm64.tar.gz -C tools/riscv-c46
```

工具链体积较大，固件交付可只附下载说明和锁定文件，不需要将整个工具链重复装入每一份工程 ZIP。

## CH32V305RBT6 构建约束

建议本项目采用整数 ABI：`-march=rv32imac -mabi=ilp32`，所有参与链接的对象和库须使用相同 ABI。`-march=rv32imafc -mabi=ilp32f` 也通过本机编译/链接验证，但本项目无需浮点，不能混用两种 ABI。没有添加 `xw`、位操作等可选指令扩展。

必要预处理宏：`-DCH32V30x_D8C -DHSE_VALUE=8000000`。CH32V305 属于 D8C，不能误用 D8 启动文件。

最小依赖目录：

- `vendor/wch/Core`：内核头和源。
- `vendor/wch/Peripheral/inc`、按需选择 `Peripheral/src`。
- `vendor/wch/Startup/startup_ch32v30x_D8C.S`：本芯片对应启动文件。
- `vendor/wch/System/system_ch32v30x.h`：系统接口；同目录 `.c` 是未修改官方参考，**默认 96 MHz**，最终应用必须使用自己的 144 MHz 实现。
- 应用自己的 include 目录应排在参考配置之前；官方 `ch32v30x_conf.h` 会包含 `ch32v30x_it.h`，USBFS 示例的后者又依赖 `debug.h`。最终应用应显式选择自己的配置头，避免意外引入示例。

官方 `SetSysClockTo144_HSE()` 参考采用 8 MHz HSE × 18，D8C 对应 `RCC_PLLMULL18_EXTEN`，AHB 和 APB2 分频 1、APB1 分频 2。应用还需设置独立的 USB 48 MHz 时钟，不能只改 `SystemCoreClock` 变量。

**内存：CH32V305RB 是 128 KiB Flash、32 KiB RAM。** 上游 `vendor/wch/Ld/Link.ld` 注释列出了该容量，但其活跃默认 Flash 长度是 **288K**，不得直接用于 RB 量产文件。应用应有自己的链接脚本，使用 `FLASH ORIGIN = 0x00000000, LENGTH = 128K`、`RAM ORIGIN = 0x20000000, LENGTH = 32K`，并保留启动所需的段/符号。链接脚本的 0 地址是上游启动映射用法；烧录文件地址需与实际下载工具的约定一致，不可只凭地址值猜测后手动改写。

## WCH 中断 ABI 与启动配置

上游 D8C 启动代码写入：

| 寄存器 | 初始值 | 原代码用途 |
| --- | --- | --- |
| CSR `0xbc0` | `0x1f` | 流水线及指令预测 |
| CSR `0x804` | `0x0b` | 中断嵌套及硬件压栈 |
| `mstatus` | `0x6088` | 浮点状态、全局中断与特权配置 |
| `mtvec` | `_vector_base \| 3` | WCH 向量表识别与入口地址模式 |

保留上述硬件压栈配置时，中断处理函数使用：

```c
void USBFS_IRQHandler(void)
    __attribute__((interrupt("WCH-Interrupt-fast")));
```

本次用 `-Werror=attributes` 编译该属性成功，反汇编确认 ISR 最终是 `mret`，使用的 `a5` 没有软件入栈，确实依赖硬件保存上下文。不能静默换成不支持此属性的普通 GCC，再继续沿用同一启动文件。若未来更换标准 RISC-V 工具链，必须作为独立迁移重新核对硬件压栈 CSR、中断 ABI、向量模式和中断嵌套。

## 已执行验证

构建记录在 `build/firmware-c46/toolchain-smoke/`：两套 ABI 分别存放在 `ilp32/`、`ilp32f/`，内有实际 `commands.json`、`compiler.log`、ELF、map 和反汇编。

验证输入为原样 D8C 启动、Core、RCC、从官方源派生仅选择 144 MHz 的临时 System、最小 main 与 fast IRQ。临时链接脚本只把 288K 改为 RB 的 128K；临时文件均位于 build，不改变 SDK 原件。两套均无编译警告、链接成功，text 1132 bytes、data 8 bytes、bss 2052 bytes（含上游 2 KiB 栈预留）。这只证明工具链/启动的构建兼容性，不代表晶振起振、144 MHz 稳定性、USB 枚举或整板功能已实测。
