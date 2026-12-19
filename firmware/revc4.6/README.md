# FD21C RevC4.6　MCU 固件开发

本目录包括 CH32V305RBT6 应用、常驻引导、WCH SDK、两种链接布局、主机模拟测试与离线组装脚本。源码来自 2026-12-12 同版本软件包。本包对桌面 UID 测试、测试路径和开发打包目录做了适配。不要以源码版本字样替代产物哈希。

**公开版重建复核**：用锁定的 riscv-wch-gcc 15.2.0 重建 `MODE=unified LAYOUT=iap` 的 app BIN，结果与出货 factory-app BIN 字节一致。用当前 `bootloader/` 重建的 boot 为 7,960 字节，与出货 install 内 7,920 字节 boot 的哈希不同（当前源码包含后续 USART ORE、STOP 唤醒与 LED 恢复修正）。本仓随附的出货 BIN 未替换；重建 boot 未做实板验证，不要写入量产板。

## 从哪里改

| 目的 | 代码位置 |
|---|---|
| 上电与调度、时钟、GPIO、UART | src/main.c、src/system_clock.c、src/board.c、include/board.h |
| v1 命令和芯片身份 | src/protocol.c、include/protocol.h、src/app.c |
| 识别、切速、会话释放 | src/unified_runtime.c |
| USB 事件和硬件 | src/usb_core.c、src/usb_hw_ch32.c |
| 常驻引导、提交校验、平台操作 | bootloader/core.c、bootloader/main.c、bootloader/platform_ch32.c |
| 应用区布局与镜像组装 | linker-iap.ld、scripts/package_control_update.py |

## 先在电脑上测试

进入本目录。macOS 使用开发工具中的 cc / make，Linux 使用支持 ASan 与 UBSan 的编译器。Windows 可在 WSL 的 Linux 环境进行这些离线测试。Node 测试建议使用 Node.js 22 或 24。本次测试使用 Node 24。下列命令不需要板卡。

~~~sh
sh tests/run_native.sh
sh tests/run_unified_native.sh
sh tests/run_legacy_native.sh
python3 tests/hal/run.py
sh bootloader/tests/run.sh
sh bootloader/tests/run_integration.sh
python3 -B ../../dev/tests/check_model.py
~~~

桌面测试用 FD21C_TEST_UID 选择模拟值，仅非 RISC-V 测试生效。RISC-V 仍读芯片 ESIG。原生运行时部分测试模拟默认布局，check_model.py 显式选择 IAP 标志检查 0.8.0 和 v1。引导集成测试使用随包固定的量产 BIN，不覆盖客户镜像。它既不烧板，也不验证新编译产物在硬件上启动。

## 构建与布局

使用 WCH RISC-V GCC，编译器和下载校验信息见 toolchain/README.md 与 toolchain-lock.json。随包锁定的主机是 Apple Silicon macOS，其他平台请使用相匹配的 WCH 工具链。不要把 arm64 Mac 的哈希套在 Windows 或 Linux 下载包上。工具链程序本身未内置。SDK 来自 vendor/wch，保留其 NOTICE.md。

在此目录的 POSIX shell 中运行，前缀改为本机编译器所在的实际路径，末尾的短横线要保留。示例假定工具链 bin 已在 PATH 中。

~~~sh
export CROSS_COMPILE=riscv32-wch-elf-
riscv32-wch-elf-gcc --version
make MODE=unified LAYOUT=iap all
make -C bootloader all
python3 scripts/package_control_update.py
~~~

| 部分 | 容量 | 约束 |
|---|---|---|
| 引导 | 16 KiB | 镜像偏移 0，对应用户 Flash 起点 0x08000000 |
| 应用 | 108 KiB | 物理起点 0x08004000，镜像偏移 0x4000 |
| 元数据 | 4 KiB | 偏移 0x1F000，前 32 字节含长度、应用 CRC、板型、地址、头 CRC、提交标记 |

单独执行 make 默认是 direct 布局，不能作为 CONTROL 应用升级文件。组装脚本检查 ELF 与 BIN 后只向 build/development 写 development-app.bin 和 development-install.bin。自行编译不保证与出货固件相同。不要改名替换 web/flash/firmware/ 下的恢复文件。开发版本验证请使用备用板与独立验证流程。

## 变更检查

1. 协议修改同步 include/protocol.h、src/app.c、../../host/fd21c/、../../dev/protocol.md 与测试。字段变动要考虑旧客户端。
2. 先检查编译警告、映射、预算、未定义符号、入口与目标地址。仅 make -n 只展开构建命令。
3. 记录代码版本、工具链、构建命令、BIN 和 ELF 哈希。与 ../../dev/factory-layout.json 分开存档。
4. 实板另查 CONTROL 自检、TARGET 枚举、复位、重新连接、版本识别和恢复能力。不要把模拟的供电中断测试写成真实断电通过。
