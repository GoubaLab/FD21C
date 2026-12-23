# CONTROL 链路性能测量

> **语言 / Language:** 中文 · [English](performance.en.md)

`fd21c.benchmark` 测量控制电脑经CH341串口到MCU的native PING往返延迟。它验证0、64、256字节回显，统计p50/p95/p99和有效负载速率。**这不是TARGET USB吞吐测试，也不能证明某个USB设备或USBProxy达到相同速率。**

先安装本工程的host包，停止其他占用CONTROL串口的工具，再显式指定本板端口：

```sh
python -m fd21c.benchmark --port /dev/cu.wchusbserialXXXX --count 100 --output control-benchmark.json
# Windows使用实际COM口；比较低速会话时可指定：
python -m fd21c.benchmark --port COM4 --baud 115200 --count 100 --output control-115200.json
# 支持FAST_UART的新固件可另测2M会话，并与921600的结果比较：
python -m fd21c.benchmark --port COM4 --baud 2000000 --count 100 --output control-2m.json
```

可请求的会话速率为115200、921600、1500000、2000000，默认921600。1.5M/2M需要固件FAST_UART特性和实际驱动支持，是否稳定及收益要看实测，不能由配置值推断。HSE故障时客户端会保持115200诊断，报告`session_baud`记录实际选用的标称会话速率而不是命令行偏好；这不是仪器测得的物理波特率。

不能与正在运行的USBProxy或仿真脚本并行测速，本工具不是在线测速。工具经`Client.open`识别板卡并协商波特率；统一固件握手会清理此前的USB会话，关闭时释放回旧协议待机。它不会自动枚举或尝试其他串口，不调用TARGET CONNECT，不读取磁盘或其他USB设备。只有实际运行上述命令才连接指定板卡；随包软件回归使用fake client和fake clock，没有上板测量结果。

默认每种大小先预热3次，再测100次；预热不计入统计。`--count`允许1..1000，`--warmup`允许0..100，`--sizes`允许1..16个互不重复的0..256字节大小。默认总测量预算30秒，`--max-duration`最多300秒；`--timeout`是每笔串口事务的0.01..5秒超时。总预算从INFO开始计时，含预热；开始建立串口/协议会话和最终关闭不计入该预算。预算在每次请求前后检查，正在等待的请求最多还会占用一个事务超时。

失败、超时或回显错误立即停止，不重试、不生成部分成功报告。已存在的`--output`文件不会覆盖；使用新文件名保留不同批次结果。报告同时打印到终端。正常退出后可直接切回旧工具；异常退出按统一协议说明静默等待至少5秒再重连。

报告字段：

- `session_baud`、`device`、`host`：协商后的标称速率、固件报告参数和电脑环境。
- `latency_ms`：单次PING的最小、平均、p50/p95/p99及最大延迟，分位数按nearest rank（排序后取`ceil(p*n)-1`）计算。样本少时p99可能就是最大值。
- `payload_bytes_per_second_each_direction`：每个方向的回显负载字节数÷整段测量循环时间；`both_directions`把请求和回显相加，不能当作单向吞吐。
- `native_frame_bytes_sent_and_received`：理论native帧字节数，包含每帧12字节开销，不包含UART起止位、CH341 USB传输开销或额外流控等待。
- `samples_seconds`：原始请求耗时，可复算分位数。计时包含主机调度、Python、串口驱动、线上传输和MCU处理；它不是单独的MCU执行周期。

比较版本时，使用同一板卡、电脑、驱动、线材、供电和端口，关闭其他串口用户，记录固件BIN哈希及报告。重复多个独立批次，比较延迟分布和错误，不只挑最快的一次。TARGET实际枚举/批量传输和USBProxy的端到端表现，应另做有数据校验的实物测量。

纯电脑端CRC微基准（不连接板卡）可运行`python scripts/benchmark_codec.py`，比较旧逐位算法与标准库C实现。结果仅是CPU函数开销，不能用加速倍数推算USB吞吐。标准库CRC参数参见[Python binascii.crc_hqx文档](https://docs.python.org/3/library/binascii.html#binascii.crc_hqx)。
