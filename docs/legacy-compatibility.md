# 原版 Facedancer21 工具兼容模式

> **语言 / Language:** 中文 · [English](legacy-compatibility.en.md)

此模式面向用户指定的 [Great Scott Gadgets / Facedancer](https://github.com/greatscottgadgets/facedancer)，通过原有 GoodFET/MAXUSB 串口协议和虚拟 MAX3421E 设备寄存器对接，不要求修改原工具的 Python 源码。从v0.4.0起，它与FD21C现代接口运行在**同一个固件**中；不改RevC4.6 PCB，CPU仍为144MHz。

## 固件与自动识别

烧录本包唯一的 `fd21c-revc4.6.bin`，源码构建运行 `make -j4`。默认115200，旧工具收到原版启动公告并发送原握手后进入GoodFET接口；现代v0.4上位机通过INFO识别，再协商高速。切换原版脚本与USBProxy时只需结束当前工具并启动另一个，不需要重新烧录。

现代工具正常退出自动恢复等待状态。异常强退、串口断线或旧脚本连续重开时，先保持串口无流量至少5秒再重试；旧客户端只等待约2秒，立即启动可能先超时。可靠复位也可使用本板RESET。不要同时运行两个占用CONTROL的工具。详细契约见 [unified-protocol.md](unified-protocol.md)。旧v0.3的双固件方案仅为归档历史。

## 使用未修改的旧脚本

原库在3.0移除了旧设备 API，所以旧脚本应放入独立的 Facedancer 2.9 环境，不能仅把旧脚本放进3.x环境就宣称硬件不兼容。已固定的旧库来源是官方 `2.9.0` tag，commit `664c865464f76d67712d06ddda75ae91ee6a495a`。

```sh
python3 -m venv .venv-legacy
source .venv-legacy/bin/activate
python -m pip install 'facedancer @ git+https://github.com/greatscottgadgets/facedancer.git@664c865464f76d67712d06ddda75ae91ee6a495a'

# 原脚本仓库及源码不作修改。
git clone --branch 2.9.0 --depth 1 https://github.com/greatscottgadgets/facedancer.git facedancer-2.9.0
export BACKEND=goodfet
export GOODFET=/dev/cu.wchusbserialXXXX
python facedancer-2.9.0/legacy-applets/facedancer-umass.py /path/to/test-disk.img
```

`GOODFET` 换成实际 CONTROL 串口，Windows 为 `COM4` 等，环境变量按所用 shell 设置。选端口和原库的 `BACKEND=goodfet` 是正常运行配置，不是修改脚本。测试磁盘镜像应为自己准备的可读写普通文件；脚本将其作为模拟USB磁盘，写入由该上游脚本实现。CONTROL 供电，TARGET 接目标 USB 主机。

需要注意原工具的 DTR 自动复位假设：原 GoodFET 客户端快速切换 DTR，没有保证本板复位电路要求的脉冲保持时间。数字测试仅记录这些调用，没有虚构一次成功的物理复位。统一固件正常释放后会重新发送启动公告，不依赖这种DTR快速翻转；异常恢复可按上述5秒静默或RESET处理，实际DTR时序仍需实板核实。固件等待首个有效命令时周期发送原版启动公告，避免只能在上电瞬间接收到它。

## 已实现的协议范围

- GoodFET `app/verb/length` 帧、原版启动公告、连接确认、echo、应用列表，以及原工具初始化会读到的四个固定虚拟身份/时钟字节。
- MAXUSB `0x40` 应用的 setup 和 SPI 读写；MAX3421E 设备侧寄存器、SETUP/OUT/IN FIFO、byte count、ACKSTAT、IRQ、连接/复位、STALL/toggle 与实际 USB 事件同步。
- 保持原 MAXUSB 端点方向：EP0控制，EP1 OUT、EP2 IN、EP3 IN，FIFO每包最多64字节。接口数量、设备描述符及业务行为仍由原脚本提供。
- 配置在正确状态ACK后启用，SET_ADDRESS依赖实际状态ACK生效；OUT读取与IRQ清除分开，避免提前重用FIFO。
- 超长/未知命令明确拒绝；不提供任意 CH32 内存读取/写入，不把 MSP430 调试命令映射到真实 MCU 地址。虚拟时钟字节不是144MHz测量结果。

兼容模式保留原脚本的描述符和业务逻辑，**不会自动改写供电、bMaxPower或remote-wake声明**。原脚本作出的声明不代表本板具有相应物理功能，也不能当作板级功耗、USB电气合规或量产认证已通过；这些需按本板电路和实测分别核实。这与现代 `fd21c-proxy` 为本板规范化供电描述的行为不同。

当前PCB不提供 USB 主机所需的端口角色和 VBUS 输出。软件兼容层尚未实现 MAX 外部GPIO、SPI电气时序、remote wake、POWERDOWN和端点disable控制，也不提供任意损坏的线级USB包；这些软件未实现项不等于断言 CH32 硬件永久不可能支持。相关写请求会明确拒绝。EP2 IN保持双缓冲语义，EP3 IN保持单缓冲语义；不能声称整个 MAX3421E 已逐周期复制。具体时序边界之一：控制IN末包完成后，生产USB core自动接收status OUT，未完整复制原MAX在ACKSTAT未置位时继续对status OUT返回NAK的寄存器级门控。已验证的原MAXUSBApp在byte-count写入时都会置ACKSTAT，不受该差异影响；任意直接操控ACKSTAT时序的脚本不能据此认为等价。

## 精确的验证对象

测试把生产 `legacy_transport.c`、`legacy_maxusb.c`、`usb_core.c` 编译成宿主动态库，使用未修改的上游 Python 源；只替换 serial 硬件对象并模拟 TARGET USB token。旧库在独立子进程中运行，不污染现有3.x环境。

- 官方2.9.0的 `Facedancer`、`GoodFETMonitorApp`、`GoodfetMaxUSBApp`：原启动握手、监控命令与MAXUSB初始化。
- 当前项目固定3.x源码保留的 `goodfet` 后端：原握手及寄存器客户端兼容，不因此宣称3.x中的旧MAXUSB后端能支持所有新API。
- 官方2.9.0的 `USBMassStorageDevice` 与 `facedancer-umass.py`：脚本文件通过 `runpy` 原样执行；验证枚举、地址、配置、MAX_LUN、SCSI INQUIRY/READ_CAPACITY、READ(10)读取512字节并跨8个64字节包返回、WRITE(10)以8个OUT包写入512字节，再通过READ(10)逐字节读回；同时校验临时磁盘镜像仅目标扇区改变，最后正常退出。测试镜像仅为测试生成的临时文件。
- 早期 GoodFET 官方仓库 commit `2c00d305488a959116d73ab7f742bc80e6b3e326` 的 Python3 `facedancer-keyboard.py`：原脚本及原 `Facedancer.py` / `MAXUSBApp.py` / USB类通过 `runpy` 执行，验证设备/配置/43字节report描述符、地址/配置、IRQ驱动的16个原始HID报告及退出。没有使用Python2转译，也没有改写上游handler。
- 端点FIFO分包、OUT占用与释放、ZLP、控制OUT/重复ACKSTAT、新SETUP和复位/VBUS取消配置、HALT/clear toggle、IN双缓冲BUSY原请求重试，以及分帧/溢出/超时恢复和明确拒绝的命令。

上游原件位于 `tests/legacy_vendor/`：GSG Facedancer2.9.0保留55份原件、原BSD LICENSE；早期GoodFET键盘最小依赖保留12份原件。两组都有逐文件SHA256清单。GoodFET checkout未含根LICENSE文件，其官方FAQ明确client/firmware采用3-clause BSD，因此附 `LICENSE-NOTICE.md` 记录声明来源而不伪造上游文件。实际通过数量与结果以发布包 `Validation/` 为准。运行：

```sh
python -m pytest -q tests/test_legacy_c_integration.py tests/test_unified_c_integration.py
```

这不是所有历史脚本的白名单，也不是所有历史脚本均已通过的证明。2.9.0中的部分历史示例已经改为不适合原MAXUSB的配置，例如 `USBKeyboard.py`、`USBFtdi.py` 的512字节端点最大包；另一些示例依赖GreatFET专属端点或额外依赖。与此不同，早期GoodFET键盘的MPS字段虽然填16384，但原序列化器按高字节在前写出，运行后描述符实际为 `07 05 83 03 40 00 0a`，即64字节；测试验证的是该实际结果，不能只看Python整数判断。测试不静默改它们的描述符来制造“原样通过”。源码若在原Facedancer21上本身不合法或依赖另一个硬件，不能由串口协议兼容自动修复。

尚未执行真实 RevC4.6 烧录、DTR复位、电气枚举、吞吐、延迟或操作系统驱动验收。数字模型通过只证明所列源码和协议路径协同工作；实板兼容清单需要按具体脚本版本、OS、串口驱动和目标主机留存测试记录。

统一运行时的追加回归直接链接生产 `unified_runtime.c`，原存储脚本→现代bulk后端→原键盘脚本→USBProxy连续两轮。串口open/close不复位MCU模型，整条测试只初始化一次，并验证115200/921600切速、释放和USB会话清理。实物验证限制仍然适用。
