# v0.6.0：通用请求日志与异常恢复

面向通用USB设备仿真和协议调试，提供请求可见性、未实现提示和确定的会话恢复入口。没有加入ECal专用逻辑，也没有改变RevC4.6硬件或144MHz配置。

- 现代后端可输出有界JSONL：SETUP原始字节/解码字段、IN提交/完成、OUT、STALL、复位及故障；记录session/backend_id/generation/control_id。默认16MiB，禁止覆盖已有文件，截断或存储异常明确告警。
- 使用固定上游明确的未处理返回值提示缺失handler，主动STALL不误报；终端有界去重，JSONL逐次记录。
- 处理器/串口异常使旧后端失效并清队列，尽力断开TARGET；停止旧会话后`recover`静默5.25秒，建立新nonce会话并核验断开状态。无业务写自动重试。
- 修复OPEN/RELEASE过渡ACK被TX背压阻塞时期限检查被跳过；串口、INFO、代理detach及日志清理的次生异常不再遮蔽原错误。
- 原版GoodFET/MAXUSB旧脚本回归保留；USBProxy原`--log`不改，新增`--request-log`。GUI可选日志路径并执行恢复。

默认921600；v0.5引入的显式1.5M/2M、性能基准与HID+bulk复合示例保留。无新wire命令，INFO仍为协议1、features0x1FF，固件版本更新0.6.0。只交付一套统一BIN/HEX。

393项Python测试通过（较v0.5新增86项），统一runtime ASan/UBSan2377项；旧核心/协议、USBProxy和HAL回归通过。Flash19372B，RAM14868B含4096B栈。精确记录及复制源码重编译验证见发布包Validation。

未打开实物串口/USB，未实板烧录或测速。日志是主机观察的请求/传输，不是被动总线抓包；原版GoodFET路径不会自动生成现代JSONL。异常恢复不还原真实源设备已经发生的业务副作用。使用步骤见`platform-debugging.md`，实板验收见`bring-up.md`。
