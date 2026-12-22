# v0.3.0：原版 Facedancer21 工具兼容固件

新增单独的 `fd21c-revc4.6-goodfet.bin`。旧 Facedancer 工具通过原来的 GoodFET/MAXUSB 协议连接 CONTROL；旧脚本源码无需改写。默认115200，与native模式分开构建、选择烧录，不做易混淆的波特率自动猜测。PCB、Gerber、外壳和144MHz时钟方案保持原版。

## 实现

- GoodFET帧解析、原启动公告、monitor连接/echo/应用列表/虚拟身份/波特率，以及MAXUSB应用命令。
- 虚拟MAX3421E设备寄存器与FIFO；EP1 OUT、EP2双缓冲IN、EP3单缓冲IN，控制SETUP、ACKSTAT、地址、配置票据、HALT和NAK事件。
- USB core新增保留OUT所有权和显式释放接口；清除NAK通知锁存后，下一次真实主机NAK才再次通知，不生成虚构token。native旧行为保持。
- 生产运行循环保留完整响应，TX背压不重复执行命令；BUSY有界等待、失联脱离、畸形帧隔离、波特率切换失败不将残留负载解释成新命令。

## 兼容证据和边界

两组上游原件保留来源、许可说明和SHA256；测试中原样执行官方2.9的`facedancer-umass.py`和早期官方`facedancer-keyboard.py`。存储脚本覆盖枚举、SCSI查询、512字节跨包读写与读回、临时镜像校验；键盘脚本覆盖描述符、原16个HID报告及退出。串口和USB token为测试模型，未修改原脚本或USB处理函数。

当前未实现USB host、VBUS供电、物理GPIO、remote wake、MAX振荡器POWERDOWN、端点禁用以及全部raw寄存器精确时序；不映射MSP430任意内存读写。不能据此声称任意历史脚本或整个MAX芯片逐周期等价。原脚本描述符不会自动改写。

Facedancer3.x不支持旧设备API，因此旧脚本使用独立固定2.9环境；现代脚本与USBProxy继续使用native固件和本板backend。说明见 [legacy-compatibility.md](legacy-compatibility.md)。

完整数字测试结果在发布包 `Validation/report.md`。本次没有烧录或打开实物USB/串口，DTR复位脉冲、电气枚举、真实时序和性能仍需台架验收。
