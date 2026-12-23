# RevC4.6 首次样机验收

> **语言 / Language:** 中文 · [English](bring-up.en.md)

此文档是待执行的台架步骤，不是已通过的硬件验收报告。

## 已知实板陷阱（2026-11-19 首板实测，已修复）

动 USB 端点或控制传输代码之前先读这段。首板实测踩到两处，都会让主机反复总线复位、日志里 `setup` 恒为 0：

1. **不要把 SETUP 的端点号或 `RX_LEN` 当作接受条件。** 该 SIE 在 SETUP 中断里把 `INT_ST` 端点字段报成 2（EP2 从未配置），`RX_LEN` 也不应作为"必须等于 8"的判据。用 `ep == 0` 或 `length == 8` 门控会静默丢弃全部控制传输。SETUP 只可能出现在默认控制管道，按 token 判定即可。
2. **EP0 发送要直接装填。** 依赖"软件置 NAK → 等 `USBFS_UIE_DEV_NAK` 中断 → 再写 EP0 DMA"的写法在实板上等不到该中断，`SET_ADDRESS` 的状态阶段直接超时（`EP0 USB ACK timeout`）。应直接写 `UEP0_DMA`/`UEP0_TX_LEN` 再置 `T_RES_ACK`，与 WCH 官方例程一致。

正常枚举应依次看到 `SET_ADDRESS → GET_DESCRIPTOR(device/config) → SET_CONFIGURATION`。若只看到 `usb.reset`/`usb.suspend`、`setup` 计数不涨，先查上面两点；插桩与实测原始数据见 `logs/bringup-20261119/bringup-record.md`。

1. 对照RevC4.6装配图确认U1为CH32V305RBT6、Y2为8MHz 5032，测CONTROL输入和标称3.45V电源，无短路后再连接电脑。电源容差、输出纹波和瞬态仍以硬件发布包的ELECTRICAL_REVIEW为准。
2. CONTROL接电脑供电；TARGET接烧录电脑。按住BOOT→按下/松开RESET→松开BOOT，网页“首次安装 / 救援”或支持CH32V305的WCH USB ISP工具下载 `fd21c-revc4.6-v0.7.1-install.bin`，用户Flash零偏移。保留工具成功/校验日志；BOOT松开按RESET运行。用户Flash为空也使用该厂家ROM流程。
3. 等待约1.5秒后，用 `fd21c list`定位CONTROL串口。运行 `fd21c --port PORT info`：身份FD21、PCB RevC4.6、CPU144000000、USB48000000、Flash128、RAM32、固件0.7.1；随后 `selftest`应通过。这个检查只证明串口握手、PING和固件报告状态。
4. `status`检查CONTROL configured且未sleep，TARGET插拔时target_present相应变化。运行 `fd21c-run --port PORT examples/bulk_loopback.py`，然后在TARGET主机运行 `python examples/verify_loopback.py`。记录操作系统枚举、描述符、地址、64/65/128/256字节控制数据和跨包bulk完整性。
5. TARGET两种Type-C朝向、换线、拔插、USB总线复位、连续枚举至少50次。测试后核对串口错误/事件溢出计数。用USB分析仪确认SET_ADDRESS只在status IN ACK后生效，SETUP/DATA0、数据阶段DATA1起始、ZLP/短包和HALT恢复正确。
6. 运行上游 `minimal.py`，从TARGET读取其vendor描述/控制请求和bulk IN；这一步实测真实IN-NAK中断是否按预期驱动Facedancer回调。还需核实EP0首个IN NAK将暂存响应装入DMA后、主机重试得到ACK，以及INT_BUSY期间新SETUP的处理；这些行为以芯片手册为设计依据，尚未做总线实测。测试中不得将软件模拟的成功计为硬件成功。
7. 不调用USB命令超过5秒，确认TARGET断开；重新运行脚本重新枚举。脚本退出/异常、串口线断开、TARGET VBUS先于CONTROL变化时，确认没有陈旧数据或错误地址继续运行。
8. 让CONTROL所在USB端口挂起：TARGET应断开，两个LED熄灭，CPU进入STOP；恢复后144MHz/串口恢复、TARGET重新枚举。分别测未配置/已配置和挂起电流。尤其须核实整板未配置100mA和挂起2.5mA预算，固件实现STOP不等于整板电流已达标。
9. 持续双向传输30分钟，检查数据校验和、串口溢出及接收流控。用逻辑分析仪确认TEN#高电平停止CH341向MCU发送、RDY#限制MCU发送；波特率921600的实际容差和驱动行为必须实测。
10. 如正常串口无响应，用115200诊断HSE故障。不得以修改INFO返回值掩盖PLL未锁定。频率测量优先通过调试寄存器/USB SOF和合适的有源探头，避免普通高电容探头直接加载晶体造成误判。

普通WCH-LinkE的3V3/5V是输出，不接本板标称3.45V的TP4。需要调试时接兼容的DIO、CLK、GND及可选NRST；TP4仅测量或供有独立电压参考输入的兼容探头使用。两口共地，不提供电气隔离。

测试记录应保存：PCB版本/序号、固件BIN的SHA256、Facedancer提交、主机OS/驱动、线材、烧录日志、INFO/STATE、USB抓包、功耗/时钟测量。任何失败保留复现步骤再修复固件，不替换器件或修改冻结硬件文件来掩盖差异。

## v0.7.1 CONTROL升级实物验收

1. 先记录首次安装完整BIN的SHA256、ROM ISP日志和上电INFO，再断开TARGET，仅保留CONTROL到电脑的一根数据线。不得把单独app BIN从ROM零地址刷入。
2. 在桌面Chrome/Edge中打开本地或HTTPS页面，选择CONTROL单线升级；记录CH341驱动、串口打开/DTR极性、NRST脉冲和HELLO结果。DTR失败时按RESET，确认无须BOOT。检测PB13 RDY#/PB14 TEN#在擦写和回包中的实际流控。
3. 烧录网页清单指定app BIN，核对写入偏移、设备端CRC、COMMIT与RUN结果；自动启动后重新运行INFO/selftest及TARGET枚举。RUN确认丢失但COMMIT已成功时，RESET后应运行已提交应用。
4. 在擦除、写入中段、提交前分别中断CONTROL供电，再接回并通过CONTROL恢复。没有有效应用时应留在下载模式；不得启动部分写入的数据，也不承诺旧版回滚。断电模拟只证明软件顺序，实测需覆盖电压跌落和芯片Flash行为。
5. 验证CONTROL挂起恢复、换线、正反插、驱动拒绝DTR、串口占用与超时后的重连；首次安装与后续升级分别在目标操作系统验收。下载器损坏时使用TARGET ROM ISP完整救援。

## v0.2.0 USBProxy实物验收追加项

- 先选明确运行于12Mbps的HID设备，分别记录源设备速度、VID/PID、序列号和描述符；低速键鼠被拒绝是当前范围限制，不能强制改速度字段绕过。
- 使用dry-run核对设备与规范化后的供电/remote-wake声明，再启动代理；记录目标端完整枚举、HID report descriptor、GET/SET_REPORT、IDLE/PROTOCOL和输入/输出报告。
- 无输入数秒后再产生报告，确认一次NAK后的等待不会卡死；记录输入延迟和USB错误，不承诺游戏级实时性。
- 检查源设备拔出、目标拔插、CONTROL丢失、SIGINT退出、配置0、总线复位、source STALL及CLEAR_HALT两侧一致性；退出后检查被占用接口及系统驱动恢复。
- 对选定低数据量vendor/bulk设备测试0/1/63/64字节与跨包传输；上游设备OUT timeout或短写时确认不重复发有副作用命令，TARGET明确断开。
- Linux/macOS/Windows分别建立实际兼容清单，不以跨平台Python代码推断驱动可访问所有设备。

这些项目目前均是待执行台架步骤。生产C+Python联合模拟测试使用虚拟源设备，不能作为上述实物验收记录。

## v0.4.0统一固件实物验收追加项

1. 只烧录 `fd21c-revc4.6.bin`，记录SHA256。启动默认115200，CPU144MHz。确认新上位机INFO特性含bit7，握手后实际串口921600；正常退出回115200。
2. 不复位、不重烧，执行原版2.9存储脚本→现代bulk示例→早期原版键盘脚本→USBProxy，重复至少10轮；分别记录枚举、读写、退出、TARGET脱离及再次接入。
3. 用逻辑分析仪核对LINK_OPEN ACK最后停止位结束后再切速、50ms主机等待窗口、CONFIRM在1秒内完成。验证ACK背压、丢确认、驱动切速失败；失败后不得执行USB变更命令。
4. 强退现代/旧工具后保持CONTROL无数据至少5秒，再启动原旧脚本。测试立刻重开导致原2秒超时的表现，不能宣称异常退出无等待切换。记录真实DTR脉冲，不把串口open/close等同MCU复位。
5. 验证旧工具原存储512字节跨包读写与原键盘报告，见legacy-compatibility.md；真实磁盘使用专门测试镜像。两种Type-C朝向、复位、配置0、STALL/CLEAR_HALT、USB/串口背压、CONTROL挂起恢复逐项留存。
6. 板空闲30秒后打开原脚本，再连续运行旧脚本两次，检查CH341/驱动是否缓存多条启动公告并使响应错位；数字模型不模拟所有USB串口驱动缓存。
7. CONTROL挂起恢复会重建默认协议会话，应用应重新连接和枚举。HSE异常应停115200并拒绝高速及TARGET挂接。数字测试不能替代这些电气、驱动与调度测量。

## v0.6追加验收

- 用`fd21c-run --port PORT --log test.jsonl SCRIPT`运行脚本，检查枚举SETUP、IN提交/完成字段；发送无handler的请求与主动STALL请求，确认提示不混淆。
- 分别模拟处理器异常、CONTROL线断开和进程强退，检查TARGET最终断开；关闭其它工具后执行`fd21c --port PORT recover`，验证新会话可重新枚举，上一轮写操作没有被自动重发。
- USBProxy同时启用原`--log`与新`--request-log`，测试真实全速HID、源设备拔出、停止后接口释放；记录OS、串口速率、日志存储位置及延迟。日志使用同步有界写入，实际存储速度会影响处理延迟。
- 连续切换原版GoodFET脚本与现代USBProxy，验证只烧录一个BIN。新请求日志不覆盖旧工具内部事务，旧工具可使用自身日志。

以上是待执行的实板验收，不是本轮已有结果。

## v0.5追加验收

1. 同板、同电脑、同驱动和线材，对921600/1.5M/2M分别运行CONTROL benchmark至少三个独立批次，记录分位数、UART错误计数及BIN哈希。2M时确认RDY#/TEN#流控，不只检查INFO显示的配置值。
2. 另测TARGET bulk loopback和真实全速HID代理的端到端吞吐/延迟，含多端点并发、USB reset、STALL、长期双向收发。CONTROL PING结果不能替代此项。
3. 原版旧脚本→2M现代工具→旧脚本反复切换，检验ACK最后停止位和50ms切速等待；正常退出默认恢复115200。错误流/驱动不支持时不得自动重放业务命令。
4. 复合HID+bulk示例检查两个接口枚举、HID report descriptor/GET_REPORT/SET_REPORT/IDLE、HID输入输出及bulk64字节往返；验证正反插、USB reset、配置0后旧数据不泄露。Windows上HID接口通常使用系统类驱动，vendor bulk接口是否安装WinUSB/libusb取决于主机配置，不能把整个复合设备驱动一并替换。
