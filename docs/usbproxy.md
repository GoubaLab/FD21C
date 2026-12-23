# RevC4.6 USBProxy v0.2.0

> **语言 / Language:** 中文 · [English](usbproxy.en.md)

本版在现有双层PCB上增加传输层USB代理：真实设备由控制电脑上的libusb访问，FD21C在TARGET口向另一台主机呈现代理设备。优先面向**全速HID及低数据量control / interrupt / bulk设备**。生产C状态机、真实Facedancer对象和模拟源USB设备的联合测试已通过；尚未在RevC4.6实物上验证枚举、时序、吞吐和兼容性。

```text
真实USB设备 ──USB── 控制电脑 ──CONTROL/CH341串口── FD21C ──TARGET── 目标主机
                       │
                  fd21c-proxy / GUI
```

真实设备接控制电脑的独立USB口；当前PCB的TARGET是USB设备端口，不能接真实设备充当USB主机，也不输出VBUS给真实设备。CONTROL负责整板供电和串口。控制电脑和目标主机可以是同一台，但用两台电脑更容易区分源设备和代理设备；若同一台电脑上出现重复VID/PID，应使用源设备总线号/地址选择，不能自动连接第一个匹配项。

## 安装和运行

在本工程目录安装主机工具及锁定版本的Facedancer，安装方法与主README一致：

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e './host[facedancer,test]'

# 只读取指定源设备的描述符，不打开CONTROL串口、不claim接口、不分离驱动。
fd21c-proxy --vid 0x1234 --pid 0x5678 --dry-run

# 确认描述符可接受后启动；端口、VID、PID须替换为实际值。
fd21c-proxy --port /dev/cu.wchusbserialXXXX --vid 0x1234 --pid 0x5678

# 同型号多台时，选择精确序列号，或成对指定总线号和地址。
fd21c-proxy --port /dev/cu.wchusbserialXXXX --vid 0x1234 --pid 0x5678 --serial ABC123
fd21c-proxy --port /dev/cu.wchusbserialXXXX --vid 0x1234 --pid 0x5678 --bus 1 --address 5
```

Windows激活使用 `.venv\Scripts\activate`，端口例如 `COM4`。VID/PID按十六进制解析，允许有或没有`0x`前缀；序列号严格匹配。总线号/地址可能在拔插后改变。没有序列号或总线限定时，仅允许恰好一台设备匹配；未找到、多台匹配、非全速或不支持的描述符都会在连接TARGET前拒绝。若指定序列号，会只打开同VID/PID候选设备读取序列号。

GUI `fd21c-gui` 的USBProxy模式提供VID/PID、可选序列号和预检按钮，使用同一实现。命令行默认921600波特；`--baud 115200`仅适合诊断或更低速实验。Ctrl+C停止并清理；异常退出码为1，中断退出码为130。

Python依赖包含`libusb1`；操作系统还须提供可用的libusb后端及所选USB设备的访问权限。Linux可能需要该设备的udev规则；Windows源接口可能需要适合libusb的用户态驱动；macOS受系统驱动占用和访问限制影响。程序只尝试分离所选源设备的驱动，无法分离或claim失败会报错退出。**CONTROL的CH341串口驱动应保留**，不能把它误换成源设备所需的驱动。跨平台入口已经实现，各系统实物驱动兼容性仍须验证。

## 支持边界

| 项目 | 本版范围 |
|---|---|
| 源设备速度 | 全速12Mbit/s；低速、高速、SuperSpeed拒绝 |
| 端点 | 非零端点号1–7，每个方向独立；bulk、interrupt |
| 最大包长 | bulk 8/16/32/64字节；interrupt 1–64字节；EP0 8/16/32/64字节 |
| 描述符、控制传输 | 每项上限4096字节；描述符长度、接口/端点计数、地址、包长和类型预检 |
| 接口 | 可有多个接口；仅alternate 0，包含其他alternate的设备拒绝；SET_INTERFACE返回STALL |
| HID | report描述符及GET/SET_REPORT、GET/SET_IDLE、GET/SET_PROTOCOL转发；interrupt IN/OUT |
| 不支持 | hub、等时、remote wake、USB主机模式、原始总线抓包、原始握手时序复现 |

很多普通键鼠实际是**低速**设备，会被本版拒绝；应先运行预检。全速HID也不意味着所有型号自动兼容：大report、严格1ms时限、特殊复位流程、系统驱动限制、设备认证及业务协议都可能影响结果。低数据量bulk只代表传输类型可用，不等于已经实现或验证全部存储、网卡等设备协议。

144MHz CPU和12Mbit/s USBFS并不能消除CONTROL串口瓶颈。921600 8N1在扣除协议、确认和调度前，串口理论单向字节率约92KB/s；实际有效数据率更低。本版不承诺达到这个上限或保留源设备的轮询周期。

## 枚举与电源描述

缓存设备/配置描述符后，设备描述符、接口、HID及端点描述符按原字节回复；配置头的供电字段明确改为 **self-powered、无remote wake、bMaxPower=1（2mA）**。原因是本板由CONTROL供电，真实源设备也由控制电脑供电。2mA是TARGET侧VBUS检测的描述预算，仍须实物核实；不能把此设置当成功耗测量结论。预检JSON列出这三项修改，因此本版不是逐字节透明复制。字符串和HID report等其他描述符继续向源设备读取。

- SET_ADDRESS仅设置TARGET地址，不发送给源设备。
- SET_CONFIGURATION先由libusb真正设置源配置、claim接口并初始化，随后完成TARGET状态阶段，再通过固件配置票据启用目标端点。即使重复选择同一配置也会重新设置源设备；任一步失败或被新的SETUP/复位取消时断开TARGET，避免两侧配置不同。
- 源配置初始化清除端点halt；boot HID恢复report protocol，HID设置idle=0（不支持SET_IDLE的源接口允许STALL）。TARGET总线复位或VBUS丢失会清空需求、地址、配置并取消源配置，下一次枚举重新初始化。
- GET_CONFIGURATION、GET_INTERFACE和GET_STATUS由代理状态生成；设备GET_STATUS报告self-powered，remote-wake位为0。SET_FEATURE(remote wake)不支持并返回STALL。
- 端点SET/CLEAR_FEATURE(HALT)先操作源设备，成功后同步TARGET；源端PIPE不会被自动清除隐藏。GET_STATUS(endpoint)反映TARGET实际halt状态。

这些规则是专门为本板后端和电路约束实现的，不能保证设备内部所有应用状态都能由标准USB复位或重配置恢复。

## 数据调度、失败和退出

IN只在目标主机产生需求后读取源端点；无数据超时保留需求，默认每5ms轮询一项，单次读取超时2ms。固件每个端点的首次NAK只报告一次，因此保留需求是后续恢复传输所必需的。每个端点至多一项需求，后端存在待发送包时不再读；各端点轮转，不建立无限数据队列。`b''`作为真实ZLP发送，`None`仅用于过滤器丢弃数据。TARGET挂起时停止数据轮询。

control和OUT传输默认最多等待100ms，不自动重发有副作用的请求。OUT超时、短写、配置初始化失败或拔出时断开TARGET并报错；“delivery uncertain”表示无法确认真实设备是否已经执行，不能安全地盲目重试。**TARGET硬件已ACK的OUT包无法撤回：** 程序拿到事件后才向真实设备写入，后续源设备STALL影响后续TARGET事务，不能改变已经发送的ACK。因此这是传输层代理，不提供跨两条总线的事务原子性。

libusb配置、claim和操作系统驱动切换接口没有统一的用户态超时参数，不能承诺这些调用也在100ms内结束；固件失联保护和异常清理作为后备。数据队列有界并不保证所有主机和设备的时限都能满足。

源设备空闲时每约250ms发送一次只读GET_STATUS检测存在性：NoDevice立即断开TARGET，10ms心跳超时连续三次才退出，单次延迟允许恢复。真实检测时间还受操作系统调度和其他传输影响。退出释放已claim接口、尽力恢复原配置并重新附接本程序实际分离的驱动，最终关闭句柄。拔出或系统拒绝重附接会记录错误；无法保证恢复先前应用程序内部状态。

## Facedancer过滤器与日志

`FD21CProxyDevice`继承固定上游版本的`USBProxyDevice`，实现每实例独立的libusb句柄及状态，支持`USBProxyFilter`的IN token、IN/OUT数据和class/vendor控制过滤钩子。受管理的标准枚举、地址、配置、状态和halt请求由本板适配层处理，**不会经过通用过滤器**；旧`USBProxySetupFilters`被明确拒绝，不能把上游所有代理脚本或过滤器视为无需修改即可使用。

```python
from facedancer.filters import USBProxyFilter
from fd21c.proxy_device import FD21CProxyDevice

class Observe(USBProxyFilter):
    def filter_in(self, endpoint, data):
        print(endpoint, bytes(data).hex())
        return endpoint, data

# source为已选择并拥有生命周期的RealUSBDevice；backend为FD21CBackend。
proxy = FD21CProxyDevice(source, filters=[Observe()])
proxy.backend = backend
# connect/service_irqs/close遵循proxy.py中的try/finally生命周期。
```

过滤器返回`None`表示自行吸收/处理请求，适配层不会额外ACK；需要ACK的控制过滤器应显式调用`request.acknowledge()`。丢弃或重定向IN数据不会清除尚未满足的原端点需求；重定向不得超过目标端点包长或占用已经忙的端点。业务过滤器必须快速返回，适配层不能中断任意阻塞Python代码。

`--log transfers.jsonl`记录SETUP、配置、数据和STALL等传输级事件，包含payload十六进制及主机单调时钟。它**不是原始USB包捕获**，没有完整token、PID、NAK重试、SOF或物理总线精确时间戳；不得当作硬件USB分析仪输出。

v0.6新增独立`--request-log requests.jsonl`，记录后端SETUP字段、IN提交/完成、OUT、STALL与异常，默认限16MiB。它保留原有`--log`格式和追加语义，两者可同时开但不能指向同一个文件。GUI的“请求日志”使用新参数。日志限额、主动STALL与未处理请求的区别、`fd21c --port PORT recover`步骤见[通用平台调试](platform-debugging.md)。真实设备写入状态不确定时停止代理，不自动重试写。

## 验证和实物验收

无实体设备的自动检查：

```sh
python -m pytest -q tests/test_proxy_host.py tests/test_proxy_c_integration.py tests/test_proxy_usb_lifecycle.py
```

覆盖实际C状态机和Python后端的枚举、SET_ADDRESS本地处理、配置状态ACK/取消、HID控制、ZLP、首次IN超时后恢复、OUT、HALT清除、拔出、VBUS丢失、过滤器及libusb驱动/句柄清理。测试注入USB源、串口和主机token，不打开真实USB或串口。

实物验证需先按`bring-up.md`完成供电、144MHz/USB时钟、ROM烧录和独立loopback检查，再对一台可控全速HID执行预检与代理。目标主机检查设备/配置/report描述符、HID双向报告、协议/idle请求、反复枚举/复位、空闲与持续传输时拔插、挂起恢复、两侧halt清除和停止后源驱动恢复。低数据量bulk另测有效吞吐与超时，结果应按设备型号、系统、固件版本记录，不能由模拟测试推断全部设备兼容。
