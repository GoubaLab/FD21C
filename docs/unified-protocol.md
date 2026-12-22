# v0.6：一个固件自动识别新旧协议

烧录一次 `fd21c-revc4.6.bin`。原版GoodFET/MAXUSB客户端与现代FD21C/USBProxy共用这个映像，运行时互斥使用CONTROL串口和TARGET的USB设备状态。CPU仍144MHz，PCB、Gerber、外壳及USB能力范围没有改变。

## 实际使用

1. 安装本包v0.6.0上位机，首次烧录统一BIN。旧脚本继续放在独立的原Facedancer2.9环境。
2. 旧脚本使用原来的 `BACKEND=goodfet`、`GOODFET=PORT`；现代入口仍是 `fd21c-run`、`fd21c-proxy`、`fd21c-gui`。
3. 停止当前工具后再开另一工具。现代工具正常退出会释放会话，旧脚本立即按115200握手；旧脚本退出后，现代工具可在完整旧帧边界以INFO接管。

旧脚本源码不改。Python2/2.9/3.x API差异仍要使用相应软件环境，串口协议兼容不消除这些差异。同一串口不支持两个工具同时占用。

## 识别与协商

|阶段|固件行为|上位机行为|
|---|---|---|
|AUTO，115200|等待完整握手，周期发送GoodFET原启动公告|旧工具读取公告；新工具发送CRC正确的空载荷INFO|
|GoodFET|只处理旧帧和MAXUSB寄存器/FIFO；完整帧边界允许INFO接管|原版客户端不增加任何新命令|
|native已识别|返回INFO，bit7=UNIFIED_LINK；此时只允许诊断与链路握手|验证FD21/协议1/RevC4.6/容量后发送LINK_OPEN|
|OPEN|请求为非零随机nonce:u32、baud:u32；返回原样8字节。清USB与旧寄存器；等旧波特率ACK完全发完后切速|等ACK，等待50ms，再设置本机波特率|
|CONFIRM|切速起1000ms内匹配nonce才允许业务命令，INFO不会延长截止时间|发送LINK_CONFIRM(nonce)，核对回显|
|正常退出|LINK_RELEASE匹配nonce后清USB状态，ACK发完再返回AUTO115200|发送一次RELEASE，等回显及50ms，再关串口|

OPEN/CONFIRM/RELEASE命令号为0x31/0x32/0x33，小端整数，沿用native CRC帧。v0.4支持115200或921600；v0.5增加INFO bit8=FAST_UART，允许显式协商1500000或2000000；HSE/PLL故障明确拒绝高速，新上位机依据INFO自动保持115200诊断。正常现代会话默认用921600；高速档需显式选择并实板测速。没有把USBProxy的数据传输降到旧速率。

新上位机只探测用户指定的CONTROL端口：先115200 INFO，无响应再921600 INFO，以兼容旧native固件或尚在高速的会话。显式请求1.5M/2M时，会在115200后检查该请求速率、最后921600；不自动试探其他串口。没有bit7的旧固件不发送链路扩展命令。普通协商上位机至少v0.4，高速档须v0.5，旧GoodFET脚本保持原样。

OPEN的ACK丢失时，只在目标速率重查INFO身份并尝试一次同nonce CONFIRM，不重发OPEN。CONFIRM或业务命令交付不确定就停止会话；不自动重放USB写操作。随机nonce用于排除旧残留握手，不是身份认证或加密。

## 帧边界与状态清理

- 完整legacy帧的payload、SPI数据、native EP_WRITE/PING数据内，即使包含另一协议完整握手，也不会切模式。
- 超长帧消耗其声明长度后拒绝；CRC错误不扫描该帧内部。半帧间隔超过1秒进入隔离，静默5秒恢复。原独立native解析器的100ms重新同步策略不用于统一运行时。
- 5秒没有有效命令会断开TARGET；若仍持续收到大帧数据，继续消耗/隔离，不能把余下载荷当新命令。只有RX静默5秒才清解析状态、回默认速率。
- 只有当前模式读取USB事件，避免旧寄存器模拟器抢走现代GET_EVENT。每次接管/OPEN/RELEASE清地址、配置、端点、事件及旧FIFO/寄存器。
- ACK保留在发送队列中，背压不重复执行命令。换波特率前禁止跨屏障流水发送，固件丢弃此类提前输入；发送队列和硬件移位器都空后才切速。

## 异常恢复和现实限制

v0.6修复OPEN/RELEASE的ACK因TX队列背压无法入队时跳过2秒期限的问题。期限检查先于发送重试；过期ACK不会恢复旧握手。切速仍等待UART队列及移位器排空。

新入口`fd21c --port PORT recover`（GUI“恢复链路”）在串口关闭时等待5.25秒，再建立新nonce会话并核验断开状态；不会重放上个会话的USB业务。先停止其它CONTROL客户端，详见[通用平台调试](platform-debugging.md)。

强退、串口掉线、睡眠恢复或握手失败可能没有RELEASE。停止流量，至少等5秒再启动工具；原旧客户端只读约2秒，立即启动可能先超时，此时再次尝试或按RESET。若持续有错误流量或UART硬件一直不能发完，不能保证在固定5秒内恢复正常握手；TARGET会先脱离。普通正常退出可自动切换，不需要重新烧录。

CH341的configured信号不是进程打开串口的通知；旧工具快速DTR翻转也不能假定满足本板复位电路保持时间。本实现不依赖每次打开串口自动重启MCU。CONTROL USB挂起后需重新打开会话和枚举；不会恢复旧nonce或未完成USB事务。

## 验证

`tests/test_unified_c_integration.py`链接生产统一运行时、两套解析与派发、MAXUSB模拟器、USB core。一次初始化同一个MCU模型，连续两轮运行：原版存储脚本→现代bulk后端→原版键盘脚本→USBProxy。串口反复open/close不重置模型；上游脚本和USB业务handler未修改，仅串口与USB物理层是测试替身。

另有独立ASan/UBSan C回归、host握手/失败回归以及此前所有测试。覆盖嵌套协议载荷、65535字节持续超长帧、ACK排空/背压、nonce、丢ACK、确认截止、空闲回收、HSE故障。具体结果见发布包Validation。

当前没有RevC4.6实物烧录、CH341驱动切速测量、DTR时序或USB性能验收。50ms切速等待和实际旧客户端行为仍需按bring-up.md上板验证；软件测试通过不能表述为实物已验证。
