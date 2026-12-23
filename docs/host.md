# RevC4.6 上位机与现有 Facedancer

> **语言 / Language:** 中文 · [English](host.en.md)

这版使用独立 Python 包 `fd21c` 注册 Facedancer backend，不修改系统里的 Facedancer。接口与上游提交 `98790aa1b70785b235bfb2a39344c128a7c24ba9` 对齐；该提交安装后报告版本 `3.0.0`。上游来源：[Great Scott Gadgets / Facedancer](https://github.com/greatscottgadgets/facedancer/tree/98790aa1b70785b235bfb2a39344c128a7c24ba9)。

当前交付完成了生产 C 协议/USB 状态机与 Python backend 的联合模拟测试，**没有连接 RevC4.6 实物做枚举、时序或吞吐验收**。这两种验证不能混为一谈。

## 安装

在 `firmware/revc4.6` 目录运行，建议 Python 3.10 或更新版本：

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r host/requirements-lock.txt
python -m pip install -e host
```

Windows 使用 `py -m venv .venv`，然后运行 `.venv\Scripts\Activate.ps1`；后面的 `python -m pip` 命令相同。依赖只装到此虚拟环境。锁定文件固定 Facedancer 源码提交以及已验证的运行库版本；首次安装需要网络与 Git。GUI 额外需要 Python 自带的 Tkinter（部分 Linux 发行版须安装 `python3-tk`）。

## 接线与识别

- **CONTROL** 接运行 Facedancer 的电脑，给本板供电，并通过 CH341 的串口传递命令。
- **TARGET** 接被模拟设备所连接的 USB 主机；也可以是同一台电脑。TARGET 插座用于 USB 全速设备通信及 VBUS 检测，不给外部设备输出 5 V。
- 首次烧录须先完成固件说明中的 ROM ISP 操作；仅看到 CH341 串口，不等于 MCU 已经运行 FD21C 固件。

```sh
fd21c list
fd21c --port /dev/cu.wchusbserialXXXX info
fd21c --port /dev/cu.wchusbserialXXXX status
fd21c --port /dev/cu.wchusbserialXXXX selftest
fd21c --port /dev/cu.wchusbserialXXXX ping hello
fd21c --port /dev/cu.wchusbserialXXXX leds 3
```

Windows 把端口替换为 `COM4` 等实际名称。`list` 只读取系统串口清单，不打开或试探设备。其他命令必须指定端口，并验证 `FD21`/协议版本/`RevC4.6` INFO 握手；不会仅凭 CH341 的 VID/PID 认板。

正常 INFO 应报告 SYSCLK `144000000`、USBCLK `48000000`、Flash `128 KiB`、RAM `32 KiB`，端点最大编号 `7`、最大包 `64`。STATE 的 `target_present` 表示 TARGET 检测到主机 VBUS，`usb_attached` 表示固件允许 USB 挂接，`configuration` 表示主机选择的配置；这些都是固件报告值。

`selftest` 检查握手、0/13/256 字节 PING 与报告的时钟/故障状态；它**不测试 TARGET 枚举，也不测量实际时钟频率**。PWR/ACT LED mask 是 bit0/bit1，CONTROL 挂起会强制熄灯。

v0.4先在115200识别同一个CONTROL端口，并自动协商到 `921600 8N1`；`--baud`指定会话偏好。INFO不含统一协议特性位的旧native固件仍走原接口。HSE起振失败时自动保持115200，也可以显式诊断：

```sh
fd21c --port PORT --baud 115200 info
```

此时 SYSCLK 为 8 MHz、USBCLK 为 0，backend 会拒绝连接 TARGET，不会拿错误时钟继续枚举。所有工具都支持显式 `--baud`，只在你选定的串口识别两种速率，不探测其他串口。正常close发送带nonce的RELEASE，恢复115200供旧工具接手；异常退出先静默至少5秒再重试。见 `unified-protocol.md`。

串口打开前设置 `DTR=False`、`RTS=False`，普通连接不主动复位。操作系统 `rtscts=False`；板内 CH341 的 RDY#/TEN# 握手由 MCU 管理，不能据此打开 OS RTS/CTS。个别 USB 串口驱动在打开时是否产生电平毛刺仍需实物确认。

## 运行现有 Facedancer 脚本

v0.6可用`fd21c-run --port PORT --log session.jsonl SCRIPT`保存通用请求日志。GUI提供日志路径和显式“恢复链路”；请求未匹配处理器时会给出字段提示。原版GoodFET路径保持原样，这一新日志只作用于现代后端。详细字段、容量边界和异常恢复见[通用平台调试](platform-debugging.md)。

```sh
fd21c-run --port PORT /path/to/facedancer/examples/minimal.py
fd21c-run --port PORT examples/bulk_loopback.py
```

Runner 先导入 `fd21c.backend` 注册 `FD21CBackend(FacedancerApp, FacedancerBackend)`，再为该进程设置 `BACKEND=fd21c`、`FD21C_PORT` 并运行原脚本。脚本后的参数原样传给上游，例如 `--print-only`、`-v 4`。Ctrl+C 结束时请求断开 TARGET 并关闭串口；串口已丢失时，固件的链路静默 watchdog 负责随后脱离。

自己写 Python 程序时也可以显式接入，无须环境自动发现：

```python
from fd21c.backend import FD21CBackend

backend = FD21CBackend(port="/dev/cu.wchusbserialXXXX")
device = MyUSBDevice()  # 现有 facedancer.USBDevice 子类
device.backend = backend
try:
    device.emulate()
finally:
    backend.close()
```

支持全速 EP0 控制 IN/OUT、SETUP、标准枚举、状态阶段、STALL；支持端点 1–7 的 bulk/interrupt，两方向每包最多 64 字节。bulk 的 MPS 只能为 8/16/32/64，interrupt 为 1–64。控制 IN 自动按 MPS 分包，在实际返回长度小于 wLength 且恰好为整包时追加 ZLP；控制 OUT 收齐 wLength 或遇短包才交给 Facedancer。新 SETUP/复位会取消旧控制事务，SET_ADDRESS 由 MCU 在正确的状态 IN ACK 后提交，Python 随后作幂等确认。

Facedancer 连接要求 INFO feature bit6 `CONFIGURATION_GUARD`。SET_CONFIGURATION 先等待**该请求**的状态 IN 真正被 ACK，再把其 control_id 随 CONFIGURE 发送。固件以完成票据验证请求和值：总线复位/断线后的晚到配置被拒绝，普通后续 GET_STATUS 等 SETUP 不会误删票据或被重置。缺少 bit6 的旧固件只允许 INFO 等诊断，须更新后才能接入 backend。`Client.configure(..., control_id=None)` 的旧格式仅保留作显式底层诊断；真实 SET_CONFIGURATION handler 始终携带请求代号。

当前固件 INFO feature bit5 表示**真实 IN-NAK 事件**。USBFS 中断观察到主机请求空 IN 端点后，经事件9调用上游 `handle_nak`/`handle_data_requested`；上游 `minimal.py` 的 bulk IN 因此可原样使用。固件按端点锁存 NAK，避免主机连续轮询淹没串口。后台还按 Facedancer 语义，在配置/发送完成后通知空缓冲。

`--prefill-in` 仅供有 bit6 配置保护、但没有 bit5 的兼容固件使用：它在缓冲空时主动调用旧 IN handler，**不等同于观测到主机 IN-NAK**。当前固件不需要该选项；有 bit5 时即使给出也不会产生额外预填回调。

不支持 high-speed、isochronous、USB host、远程唤醒、任意损坏的 USB 线级包。Facedancer 脚本仍可自由定义描述符；backend 不会暗中改用户描述符。本次自带 loopback 明确 `self_powered=True`、`supports_remote_wakeup=False`、`max_power=2 mA`，因为 CONTROL 外供电、TARGET 只检测 VBUS；该 2 mA 预算仍待实测。上游示例的默认供电/remote-wakeup 声明不代表本板具备相应物理能力。

UART 是吞吐瓶颈，不能把 USB 标称 12 Mbit/s 当作 Python 数据率。命令响应和阻塞发送都有超时；命令丢响应时停止复用该连接，不能盲目重发写操作，因为器件可能已经执行。重新打开并重新枚举后恢复。非阻塞发送队列也有上限，持续流应按 buffer-empty 回调提交数据。

## 环回实物验收

CONTROL 电脑运行 `bulk_loopback.py`。在 TARGET 所连接的电脑装好 PyUSB/系统 libusb 后运行：

```sh
python examples/verify_loopback.py
```

它先确认本例的 vendor identify，再测试 1、63、64、65、127、128、255 字节 bulk 和 control 往返。设备标识采用上游 minimal 的实验用 `1209:0001`，不是本项目申请的量产 VID/PID；只在实验环境使用。测试程序要求该标识恰有一台设备，避免误选。

Linux 可能需要相应 USB/串口权限，Windows 的 TARGET vendor 接口需 WinUSB/libusb 可访问，macOS 需要可用 libusb。CONTROL 与 TARGET 的驱动是两件事。不要对 CONTROL 的 CH341 接口替换成 WinUSB。

## GUI

```sh
fd21c-gui
```

提供手动选串口、INFO/状态/链路自检、选择现有 Python 脚本、启动/停止与日志窗口。启动脚本期间不再用另一个窗口打开同一串口。图形界面采用 Tk，不影响命令行或现有 Facedancer 脚本。

## 软件验证复现

测试使用真实固定版本的 Facedancer 对象，没有用同名空函数代替其枚举处理器。完整已测依赖清单见 `host/requirements-tested.txt`，不含本机 editable 绝对路径。测试依赖 `pytest`，C 联合测试额外需要系统 C 编译器（本次在 macOS clang 验证）。如上游源码不在工作区 `build/firmware-c46/facedancer-upstream`，用 `FD21C_FACEDANCER_SOURCE` 指向对应固定提交的 checkout。

```sh
python -m pip install pytest==9.2.0
python -m pytest tests/test_host_protocol.py tests/test_host_backend.py tests/test_host_c_integration.py -q
```

测试涵盖 CRC 已知向量、分帧/噪声/坏帧恢复、序号/命令错配、响应丢失不重写、真实上游枚举与 minimal、控制 IN/OUT/短包/ZLP、bulk/interrupt、ACK 超时、重置/新 SETUP 取消、CLEAR_HALT。`native_bridge.c` 将生产 `protocol.c`、`app.c`、`usb_core.c` 编译为宿主动态库，通过 ctypes 把实际 C 帧解析、命令分派、USB 状态机与 Python 串起来；只有 USB 寄存器与主机 token 被模拟。该桥接不进入 MCU 固件。

最新执行数量与结果以发布包测试报告为准。上述测试不能替代 CH341 实际波特率、CH32 USBFS 中断/DMA/NAK、物理板电气及操作系统枚举的板上验收。

## v0.2.0 USBProxy

新增 `fd21c-proxy` 及GUI代理模式，见 [usbproxy.md](usbproxy.md)。这是独立的 `FD21CProxyDevice` 兼容子类，复用上游USBProxy filter接口，并修正配置顺序、全局设备句柄、HID端点类型、零长度包和NAK超时重试。不能把原始upstream proxy脚本未经适配当成已验证功能。

backend同时修复BUS_RESET事件回调重复发RESET_STATE导致新SETUP丢失的竞态，并向代理提供周期服务和由代理自行管理HALT的接口。与普通Facedancer脚本的兼容回归一起执行。

## v0.4+ 同一固件中的原版 GoodFET/MAXUSB 工具

统一 `fd21c-revc4.6.bin` 启动默认115200，原版工具直接使用GoodFET串口帧和MAXUSB寄存器/FIFO接口。旧脚本源码保持不变，仍使用 `BACKEND=goodfet`、`GOODFET=PORT` 与独立2.9环境；现代3.x环境使用本包v0.5上位机自动协商高速。

切换脚本和USBProxy时先结束当前工具，不再切换固件。正常现代退出自动RELEASE；异常退出或旧工具重开遵循5秒静默恢复。已测脚本、寄存器范围、实际DTR待验证项见 [legacy-compatibility.md](legacy-compatibility.md)，自动切换细节见 [unified-protocol.md](unified-protocol.md)。

## v0.5性能与复合设备

所有入口的`--baud`新增1500000/2000000，默认仍921600；缺少INFO bit8时明确拒绝高速请求。先用`fd21c-benchmark --port PORT --baud 2000000 --output result.json`评估CONTROL链路，不同时运行代理。详见performance.md。`fd21c-run --port PORT examples/composite_hid_bulk.py`运行HID+bulk复合数据示例，详见composite-device.md。
