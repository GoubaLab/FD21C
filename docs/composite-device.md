# 复合设备示例：同一TARGET同时提供Bulk与HID

> **语言 / Language:** 中文 · [English](composite-device.en.md)

`examples/composite_hid_bulk.py` 是可直接交给本板现代Facedancer后端运行的完整设备示例。它在同一个USB地址、同一个配置中提供两个独立接口，不需要改PCB或更换固件：

|接口|端点|行为|
|---|---|---|
|0：vendor-specific|0x01 OUT、0x81 IN，bulk，64字节最大包|按收到的USB数据包回显，支持短包和零长度包|
|1：vendor-defined HID|0x02 OUT、0x82 IN，interrupt，64字节报告|输入/输出报告各64字节，无Report ID、无Feature报告；回显最新报告状态|

HID使用厂商自定义Usage Page `0xFF00`，不是键盘或鼠标，不产生系统按键、光标动作。设备声明自供电、无remote wake、TARGET预算2mA，与项目其他示例一致；声明仍不能替代实际板级功耗测量。VID/PID为项目的实验标识，不表示已取得量产分配。

## 运行

按软件README安装本包现代上位机，CONTROL接运行Facedancer的电脑，TARGET接测试主机。在 `firmware/revc4.6` 目录执行：

```sh
fd21c-run --port PORT examples/composite_hid_bulk.py
```

把PORT换成CONTROL的实际串口。Windows可为COM4，macOS可为 `/dev/cu.wchusbserialXXXX`。TARGET可接同一台电脑，但测试程序应明确选中TARGET设备；CONTROL仍使用CH341串口驱动。

在TARGET主机侧，bulk接口0可用libusb/PyUSB收发；HID接口1可用HIDAPI或系统HID接口。驱动/权限按系统配置，不能把为了bulk接口安装的驱动覆盖到整个复合设备或CONTROL。HIDAPI写接口通常需要先传一个0作为“无Report ID”的API占位，之后才是64字节报告；USB线上报告本身仍为64字节。

最小验收：向0x01写入一包测试数据，再从0x81读回；向HID发送64字节，读取64字节输入报告。两个接口的内容不得混流。bulk按包回显，不提供跨包应用协议。

## 已实现的HID行为

- 接口级GET_DESCRIPTOR：HID descriptor `wValue=0x2100`、Report descriptor `0x2200`，`wIndex=1`。
- GET_REPORT：Input `0x0100` 和 Output `0x0200`；按wLength截断回复。
- SET_REPORT：Output `0x0200`，固定64字节；同时更新最新Input报告并安排回显。
- GET_IDLE / SET_IDLE：报告ID为0，idle单位4ms。0只在数据更新时发送，非0到期重发最后输入报告。USB suspend或IN halt期间不排入新的周期报告。
- 非boot HID，不实现GET_PROTOCOL/SET_PROTOCOL。未知report ID、Feature报告、错误接口/长度等请求明确STALL。
- 标准端点GET_STATUS、SET/CLEAR_FEATURE(ENDPOINT_HALT)有实际后端行为和参数校验。

HID是有限状态示例：IN忙、暂停或halt期间，只保留**最新**待发报告，不无限积累每次写入。需要保留每条消息或可靠字节流时使用bulk接口并在应用层加入序号/确认。HID的1ms端点interval表示主机调度请求，不是本板或Python程序1ms端到端时延的保证；idle调度也受电脑和串口往返影响。

HID OUT收到了非64字节包会halt该OUT端点，CLEAR_FEATURE后可恢复，bulk接口继续工作。bulk IN已halt时收到的新OUT包无法回显，示例会halt bulk OUT并丢弃该包，HID仍可运行；测试主机清除两方向halt后应开启新的应用事务，不盲重发此前交付不确定的数据。

总线复位、重新SET_CONFIGURATION（包括重复配置1）、配置0或TARGET VBUS丢失都会清Input/Output报告、idle和待发标志，重新连接不会回放旧会话残留。USB挂起保留报告状态但停止定时发送，恢复后按当前状态继续。

## 数字验证与实物范围

`tests/test_composite_device.py`直接运行该示例的实际handler，经真实Facedancer后端、统一协议和生产C runtime/core联调；替身只有UART/USB物理层及可控时钟。覆盖枚举、64字节配置描述符及两个接口、HID descriptor、地址/配置、双接口并发回显、控制报告、idle周期、STALL及恢复、halt隔离、挂起、复位/配置/VBUS清理。

```sh
python -m pytest -q tests/test_composite_device.py
```

尚未进行RevC4.6实物枚举或Windows/macOS/Linux驱动测试，也没有测得真实延迟或吞吐。下一步台架验证应记录两个接口绑定、HIDAPI实际报告格式、两个Type-C朝向、数据校验、clear-halt、配置/VBUS重连和长时间同时传输结果。
