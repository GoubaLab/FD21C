# 用 Python 为 FD21C RevC4.6 写 USB 设备脚本（新手丝滑教程）

> English version: [writing-fd21c-python.en.md](writing-fd21c-python.en.md)

本教程带你从接线开始，一步步跑通一个 USB 设备、改参数、写出自己的设备，并复用未经修改的旧版 Facedancer 2.9 脚本。每一步都建立在上一步之上，照着做即可。

> 只在你自己的、或已获明确授权的测试主机上做实验。模拟键盘、串口、存储等设备会真的作用于 TARGET 所接的主机。

目录：
0. [准备](#0-准备)
1. [跑通第一个设备](#1-跑通第一个设备)
2. [改参数不改码](#2-改参数不改码)
3. [写你自己的最小设备](#3-写你自己的最小设备)
4. [标准类请求](#4-标准类请求cdc-acm)
5. [调试](#5-调试)
6. [复用旧 Facedancer 脚本](#6-复用旧-facedancer-脚本)
7. [避坑清单](#7-避坑清单)
8. [下一步](#8-下一步)

---

## 0. 准备

**接线（两个口分工明确）**

- **CONTROL 口（J1，左口，靠 BOOT 键一侧）**：接你的工作电脑。它是整板**唯一的供电入口**，同时也是 CH341 串口桥——你所有命令都通过它下发。
- **TARGET 口（J2，右口，靠 RESET 键一侧）**：接**被模拟设备要插上的那台主机**（可以是另一台电脑、手机、测试机等）。它是 USB 全速设备口，只检测 VBUS，不向外供电。
- 两个按键：左键 **SW1 = BOOT**，右键 **SW2 = RESET**。

**软件**

- 开箱自检只需 **Python 3.11** 和随包的 pySerial，不必安装 Facedancer。
- **跑设备仿真需要单独安装 Facedancer**（现代后端）。建议在包根目录建一个虚拟环境：

  macOS / Linux：
  ```sh
  python3 -m venv .venv
  .venv/bin/python -m pip install -e './host[facedancer,test]'
  ```
  Windows（PowerShell）：
  ```powershell
  py -m venv .venv
  .\.venv\Scripts\python.exe -m pip install -e '.\host[facedancer,test]'
  ```
  首次安装需要联网与 Git（锁文件固定了 Facedancer 源码提交）。安装后，用**这个虚拟环境的 Python** 运行后面的命令（或先激活该环境）。

**规则**

- CONTROL 口一次只允许一个客户端。**不要同时运行两个占用 CONTROL 的工具**（CLI、runner、网页控制台互斥）。
- 端口名要你亲自确认：Windows 形如 `COM4`，macOS 形如 `/dev/cu.wchusbserialXXXX`。下文用 `<CONTROL>` 代指。

---

## 1. 跑通第一个设备

先别写代码，先跑一个**现成**的例子，确认链路通。这里用 HID 键盘示例 `examples/hid_hello_world.py`：它枚举成一个标准键盘，每隔几秒循环输入一段文本。

把 TARGET 口接到你的测试主机，然后在 CONTROL 电脑上运行：

macOS / Linux：
```sh
python3 -m fd21c.runner --port /dev/cu.wchusbserialXXXX examples/hid_hello_world.py
```
Windows：
```powershell
python -m fd21c.runner --port COM4 examples\hid_hello_world.py
```

> `python3 -m fd21c.runner` 与命令行工具 `fd21c-run` 等价。记得用装了 Facedancer 的那个虚拟环境的 Python。

你应当看到：TARGET 主机识别出一个键盘，并开始自动输入 `hello world `。按 **Ctrl+C** 停止；runner 会请求断开 TARGET 并关闭串口。

跑通了，就说明接线、供电、串口、固件、后端这条链路都正常——后面就都是在这条链路上做文章。

---

## 2. 改参数不改码

好的脚本把可调项都放到 **`FD21C_*` 环境变量**里，这样不用改一行代码就能换行为（网页控制台也正是靠这套约定来驱动同一个脚本）。

`hid_hello_world.py` 读两个变量：`FD21C_TEXT`（要输入的文本）和 `FD21C_INTERVAL`（每轮间隔秒数）。换成输入 `ok `、间隔 2 秒：

macOS / Linux：
```sh
FD21C_TEXT='ok ' FD21C_INTERVAL=2 python3 -m fd21c.runner --port /dev/cu.wchusbserialXXXX examples/hid_hello_world.py
```
Windows（PowerShell）：
```powershell
$env:FD21C_TEXT='ok '; $env:FD21C_INTERVAL='2'; python -m fd21c.runner --port COM4 examples\hid_hello_world.py
```

记住这个模式：代码里一律用 `os.environ.get("FD21C_XXX", 默认值)` 读参数，第 3 步起我们自己写的脚本也这么做。

---

## 3. 写你自己的最小设备

现在写一个属于你自己的最小设备。先读教学示例 [`examples/tutorial/01_bulk_echo.py`](../../examples/tutorial/01_bulk_echo.py)——它逐段加了中英文注释，是边读边学的最佳起点。运行它：

```sh
python3 -m fd21c.runner --port <CONTROL> examples/tutorial/01_bulk_echo.py
```

一个 FD21C 脚本的骨架只有三件事：**声明描述符树 → 写请求/数据回调 → 启动 `main()`**。最小骨架长这样：

```python
import asyncio, os
from facedancer import (
    USBDevice, USBConfiguration, USBInterface, USBEndpoint,
    USBDirection, USBTransferType, DeviceSpeed,
    vendor_request_handler, use_inner_classes_automatically, main,
)

@use_inner_classes_automatically          # 自动把下面的内部类组装成描述符树
class MyCustomDevice(USBDevice):
    vendor_id = 0x1209                     # 0x1209 是 pid.codes 测试区段
    product_id = 0x0010
    manufacturer_string = "FD21C Lab"
    product_string = "My Custom USB Device"
    serial_number_string = "FD21C-CUSTOM-01"
    device_speed = DeviceSpeed.FULL        # RevC4.6 只支持全速 12 Mbps

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True                # 整板由 CONTROL 供电
        supports_remote_wakeup = False     # 本板无远程唤醒硬件
        max_power = 2

        class Interface(USBInterface):
            number = 0
            class_number = 0xFF            # 0xFF=Vendor, 0x03=HID, 0x02=CDC, 0x08=MSC

            class EpIn(USBEndpoint):       # 设备 -> 主机
                number = 1
                direction = USBDirection.IN
                transfer_type = USBTransferType.BULK
                max_packet_size = 64       # 全速 Bulk 每包最多 64 字节

            class EpOut(USBEndpoint):      # 主机 -> 设备
                number = 1
                direction = USBDirection.OUT
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

                def handle_data_received(self, data):
                    # 收到 OUT 数据，原样回显到 EP1 IN
                    self.get_device().send(1, bytes(data))

    @vendor_request_handler(number=0x40, direction=USBDirection.IN)
    def handle_query(self, request):
        text = os.environ.get("FD21C_REPLY", "FD21C-OK").encode("ascii")
        request.reply(text[:request.length])   # 回复不超过主机请求的 wLength

if __name__ == "__main__":
    dev = MyCustomDevice()
    main(dev, active_task(dev))   # 只需被动响应时，直接 main(dev) 即可
```

逐块理解：

- **设备描述符**（`vendor_id`…`device_speed`）：主机枚举时读到的身份。RevC4.6 固定全速。
- **Configuration**：一个配置。`self_powered=True`、`max_power=2`、`supports_remote_wakeup=False` 如实反映本板——外部供电、TARGET 只测 VBUS、无远程唤醒硬件。
- **Interface**：`class_number=0xFF` 是厂商自定义类。要做标准类设备就换成 `0x03`(HID)/`0x02`(CDC)/`0x08`(MSC)。
- **Endpoint**：方向 + 传输类型 + 每包字节数。全速 Bulk/Interrupt 的 `max_packet_size` 最大 `64`。
- **OUT→IN 回显**：`handle_data_received` 是收到主机 OUT 数据时的回调，这里把它 `send()` 回 EP1 IN。
- **厂商控制请求**：`@vendor_request_handler` 注册一个自定义请求号；`request.reply()` 时切记不超过 `request.length`。

若设备除了被动响应还要**主动**做事（比如定时发数据），用一个协程并把它交给 `main(dev, active_task(dev))`。等枚举完成的标准写法是轮询 `device.configuration` 直到它不为 `None`：

```python
async def active_task(device):
    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    print("主机枚举完成，开始主动任务", flush=True)
    while True:
        await asyncio.sleep(1.0)
```

---

## 4. 标准类请求（CDC-ACM）

HID、CDC、MSC 这类标准设备，主机枚举后会下发**特定类请求**，你得用 `@class_request_handler` + `@to_this_interface` 把它们接住。以 CDC-ACM 虚拟串口的 `SET_LINE_CODING` / `GET_LINE_CODING` 为例：

```python
@class_request_handler(number=0x20, direction=USBDirection.OUT)
@to_this_interface
def handle_set_line_coding(self, request):
    if len(request.data) == 7:
        self.line_coding = bytes(request.data)
    request.acknowledge()

@class_request_handler(number=0x21, direction=USBDirection.IN)
@to_this_interface
def handle_get_line_coding(self, request):
    request.reply(self.line_coding[:request.length])
```

要点：

- `@to_this_interface` 表示这个请求是发给**该接口**的（厂商请求里用的 `@to_device` 则是发给设备本身）。
- OUT 请求用 `request.acknowledge()` 应答；IN 请求用 `request.reply(data)` 回数据，同样不超过 `request.length`。

完整可运行示例见 [`examples/cdc_acm.py`](../../examples/cdc_acm.py)：它实现了 `SET/GET_LINE_CODING`、`SET_CONTROL_LINE_STATE`、`SEND_BREAK` 全套 ACM 类请求，并把主机写入的字节回显到 Bulk IN。

---

## 5. 调试

当设备枚举不出来、或主机不理某个请求时，**开日志**是最快的定位手段。加 `--log`：

```sh
python3 -m fd21c.runner --port <CONTROL> --log debug.jsonl examples/tutorial/01_bulk_echo.py
```

然后在 `debug.jsonl` 里重点找两类事件：

- **`usb.stall`**：某个请求被 STALL 了（设备没接住）。
- **`request.unhandled`**：主机发来的请求没有对应处理器——事件里带着请求号，照它补一个 handler 即可。

**HID 的 SET_IDLE 大坑**：HID 设备**必须**应答 `SET_IDLE`，否则主机（尤其 Windows 的 hidclass 在启动时就发 SET_IDLE）会收到 STALL 而可能直接拒绝设备。修法是挂上已验证的处理器：

```python
from hid_common import attach_hid_idle_handlers
attach_hid_idle_handlers(device)
```

教学示例 [`examples/tutorial/02_hid_typer.py`](../../examples/tutorial/02_hid_typer.py) 完整演示了这一步（以及第 2 步的环境变量参数模式）。运行：

```sh
python3 -m fd21c.runner --port <CONTROL> examples/tutorial/02_hid_typer.py
```

---

## 6. 复用旧 Facedancer 脚本

Facedancer 在 3.0 移除了旧设备 API，所以**旧脚本要放进一个独立的 Facedancer 2.9 环境**，不能塞进 3.x 环境再说硬件不兼容。固件无需更换——现代接口和旧版 GoodFET/MAXUSB 协议跑在**同一个** `fd21c-revc4.6.bin` 里。

**第一步：建独立的 2.9 环境**（已固定在官方 `2.9.0` tag 的 commit）：

```sh
python3 -m venv .venv-legacy
source .venv-legacy/bin/activate
python -m pip install 'facedancer @ git+https://github.com/greatscottgadgets/facedancer.git@664c865464f76d67712d06ddda75ae91ee6a495a'
```

**第二步：取来原脚本并运行**（脚本源码**保持不改**）：

```sh
# 原库及脚本不作任何修改
git clone --branch 2.9.0 --depth 1 https://github.com/greatscottgadgets/facedancer.git facedancer-2.9.0
export BACKEND=goodfet
export GOODFET=/dev/cu.wchusbserialXXXX
python facedancer-2.9.0/legacy-applets/facedancer-umass.py /path/to/test-disk.img
```

要点：

- 把 `GOODFET` 换成你实际的 **CONTROL** 串口。**Windows** 用 `COM4` 之类，环境变量按你的 shell 语法设置（PowerShell 用 `$env:GOODFET='COM4'`、`$env:BACKEND='goodfet'`）。
- 选端口 + `BACKEND=goodfet` 是**正常运行配置，不算改脚本**。
- 测试磁盘镜像要用你自己准备的可读写普通文件；脚本把它当作模拟的 USB 磁盘。
- 还是老规矩：**CONTROL 供电、TARGET 接目标 USB 主机**；**一次只占用一个 CONTROL 工具**。

**恢复**：现代工具正常退出会自动恢复等待状态。异常强退、串口断线、或旧脚本连续重开时，**先让串口保持无流量至少 5 秒再重试**（旧客户端只等约 2 秒，立刻重连可能先超时）；也可以直接按板上 **RESET** 可靠复位。

> 注意：旧 GoodFET 客户端会快速翻转 DTR 来假设复位，但这不保证满足本板复位电路的脉冲保持时间；实际 DTR 时序仍需实板核实。详见 [`docs/legacy-compatibility.md`](../legacy-compatibility.md)。

---

## 7. 避坑清单

1. **全速包长与端点数**：Bulk / Interrupt 端点的 `max_packet_size` 最大为 `64`；整板最多 **7** 个端点。
2. **HID 必须挂 SET_IDLE**：`from hid_common import attach_hid_idle_handlers; attach_hid_idle_handlers(device)`，否则主机发 `SET_IDLE` 会被 STALL。
3. **抓包定位问题**：命令行加 `--log debug.jsonl`，重点看 `usb.stall` 与 `request.unhandled`，能秒定缺失的请求号。
4. **参数化传参**：统一用 `os.environ.get("FD21C_XXX", 默认值)` 读参数，方便日后零改动接入网页控制台。
5. **一次一个 CONTROL 客户端**：别让 CLI / runner / 网页控制台 / 旧脚本同时占用同一个口。

---

## 8. 下一步

- **网页控制台**：图形化地选脚本、跑仿真、看实时 USB 事件流、做固件升级——见 [`docs-site/guides/web_console.md`](../../docs-site/guides/web_console.md)。
- **更多设备示例**：HID 鼠标、复合设备、FTDI、GPS/NMEA、大容量存储等，见 [`docs-site/guides/device_emulation.md`](../../docs-site/guides/device_emulation.md)。
- **HID 键鼠自动化**：积木式编排见 [`docs-site/developer/hid_and_automation.md`](../../docs-site/developer/hid_and_automation.md)。
- **USB 协议 Fuzzing**：设备侧模糊测试的四步工作流与上手指南，见 [`docs-site/guides/usb_fuzzing.md`](../../docs-site/guides/usb_fuzzing.md) 和 [`docs/FUZZ_GUIDE.md`](../FUZZ_GUIDE.md)。
- **安全研究脚本**：`usb2shell`、`tesla_isw` 等属于**仅限授权测试**的专项实验，请阅读各自的专门文档，并只在自有或明确授权的目标上使用。本教程只覆盖良性的脚本编写路径，不涉及任何攻击手法。
