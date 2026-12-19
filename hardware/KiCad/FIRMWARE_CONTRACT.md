> 以下为硬件设计阶段的接口约束。客户软件及固件使用情况见根目录手册。

# C4.6 固件接口要求

- 电源标称3.45V；ADC参考、内置电压换算不得继续写死3.300V。准确测量需要校准实际VDDA。
- 外部时钟保持8MHz，不能因稳压器改动而改变PLL输入频率；按USBFS要求配置有效48MHz模块时钟。USB外设固定为设备，不启用未接VBUS/ID的OTG会话或主机模式。
- PA11/PA12为TARGET USB D−/D+；PA9/PA10不接。PC0为TARGET_PRESENT_N输入，低有效；该节点同时控制USB开关，不得用推挽或开漏输出主动驱动。
- TARGET无VBUS时关闭USB内部上拉和传输；恢复后按设备重新连接流程处理。硬件/OE隔离保留，不能用它省略应用的连接状态处理；Q3只作VBUS存在检测，不是4.4V精密比较器。
- USART3使用PB10/PB11及PB13/PB14对应TX/RX/CTS/RTS。CH341 TEN#低有效；初始化流控后再传输。
- PC5 CTRL_CONFIGURED_N、PC6 CTRL_SLEEP_N保持输入。未配置、配置和挂起阶段分别按真实USB描述符和USB电流要求调度MCU，不能把ACT#当作500mA授权。
- 整板默认CONTROL VBUS预算100mA；挂起≤2.5mA，含稳压器、分压、TARGET检测和CH341。关闭两LED，验证MCU低功耗模式，不能只进入高频Sleep。
- 电脑串口应用打开/关闭时可能自动改变DTR。需要复位时先物理低≥60ms再转高；ROM烧录时暂停串口应用。
- GPIO状态灯串联1k，启动/挂起时关闭。不得假设板上已有Facedancer兼容协议；MCU固件、PC协议实现和长期吞吐测试是后续软件工作。
