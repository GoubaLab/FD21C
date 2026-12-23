# 通用请求日志、未处理请求提示与恢复

> **语言 / Language:** 中文 · [English](platform-debugging.en.md)

这组能力用于编写和调试任意支持范围内的USB设备协议，不内置特定仪器的命令、EEPROM或认证逻辑。仍限当前PCB的全速设备模式、bulk/interrupt端点；日志不增加物理总线分析能力。

## 开启请求日志

```sh
fd21c-run --port PORT --log session.jsonl examples/bulk_loopback.py
fd21c-proxy --port PORT --vid 0x1234 --pid 0x5678 --request-log requests.jsonl
# USBProxy可以同时保留原有的交易日志；其格式/追加行为没有改变。
fd21c-proxy --port PORT --vid 0x1234 --pid 0x5678 --log transfers.jsonl --request-log requests-new.jsonl
```

GUI填写“请求日志”路径后启动，脚本模式使用`--log`，代理模式使用`--request-log`。选一个尚不存在的新文件；不覆盖历史记录。默认16MiB，可通过`--log-max-bytes`或代理的`--request-log-max-bytes`调整，范围1024B～1GiB。不开日志时默认空实现。日志文件打开失败会在开始设备操作前报错；运行中达到限额或存储故障只停止日志并告警，USB会话继续。

每行是JSON对象，固定`schema=fd21c-request-log-v1`。`session`是随机会话标识；`seq`递增；`time_utc`与`time_monotonic`是主机观察时间，不是USB线上的精确时间戳。后端事件的`backend_id`区分同一脚本内不同后端实例，`generation`区分连接/复位/VBUS丢失后的代次，`control_id`关联控制传输。长期使用时不能仅凭16位`control_id`跨会话关联，须结合会话和事件顺序。

|事件|含义|
|---|---|
|`usb.setup`|固件取出的SETUP，含8字节原始数据以及bmRequestType/bRequest/wValue/wIndex/wLength|
|`request.unhandled`|固定上游明确报告未匹配到处理器；附关键字段|
|`usb.out`|已收到OUT数据包，不表示业务处理器已成功执行|
|`usb.in_submit`|数据成功交给固件排队，不表示USB主机已收到|
|`usb.in_complete`|固件报告该IN包完成|
|`usb.stall` / `usb.clear_halt`|脚本或后端下发STALL / 清除halt|
|`usb.in_nak`|固件锁存的IN-NAK需求事件，不是总线上每一个NAK|
|`usb.reset` / `usb.vbus` / `usb.suspend` / `usb.resume`|总线/供电/挂起状态变化|
|`usb.error` / `session.failure`|固件故障或主机处理异常|
|`session.failed_closed`|软件队列已清；target_detached只在断开命令成功时为true|
|`trace_truncated`|达到日志容量，后续会话没有被完整记录|

字节字段编码为`{hex,length,truncated}`，最多记录前256字节；普通SETUP和单个USBFS包均可完整容纳。嵌套、字符串和单条记录也有上限。`session_end`表示日志流正常收尾，不代表USB会话没有发生错误；发生故障时先查看`session.failure`/`script_error`。文件写入故障可能无法写出末尾标记，此时终端/GUI告警和`JsonlTrace.status`会说明不完整。

记录范围是现代FD21C后端观察到的事件及动作。不会捕获未运行的脚本、其它USB设备、底层所有token/握手/重试，也不会记录原版GoodFET工具内部的请求。原版旧脚本仍按独立2.9环境直接通信，不需要改源码或重刷另一固件。

## 未处理提示

固定Facedancer上游在没有匹配处理器时返回False，后端据此记录`request.unhandled`并提示字段；不能单凭STALL判断请求未实现。主动STALL、正常自定义handler返回None不会被误报。

同一连接内，终端对最近128种请求签名去重，避免反复枚举刷屏；JSONL仍逐次记录。签名包含五个SETUP字段。用这些字段决定是否补描述符、标准/class/vendor处理器；原脚本的`--suggest`仍可经`fd21c-run`传入并使用上游骨架建议。不得根据一次未处理提示自动返回“成功”，这会掩盖未实现的设备行为。

## 异常恢复

1. 脚本处理器异常、固件错误或不确定的串口交付会结束当前后端会话。队列清空，尽力发一次DISCONNECT；若串口已poisoned则不再发送业务命令。最终关闭串口，依赖固件看门狗完成断开。保留原始异常，不用清理失败覆盖它。
2. 停止所有占用CONTROL的工具；GUI先“停止”。普通复位/新SETUP取消旧控制传输属于正常状态变化，不触发业务重放。
3. 运行`fd21c --port PORT recover`或GUI“恢复链路”。恢复工具保持串口关闭5.25秒，让固件完成5秒静默恢复，再用新的nonce建立会话，读取INFO/STATE，检查未挂接、无旧配置/地址/待发待收状态；最后正常RELEASE。
4. 看到`recovered=true, ready=true`后重新启动脚本。它只证明CONTROL新会话及断开状态；不会自动恢复脚本变量、USB地址或代理设备上已经发生的副作用。`ready=false`表示时钟/故障状态未满足工作条件，即使诊断通信恢复也不能当作TARGET可用。

通信失败会直接报错，恢复工具不循环扫描其他端口，不重发上次OUT/control OUT/EP_WRITE。另一个进程仍发送数据时不保证静默恢复成立。需要时按RESET；USBProxy真实源设备的状态可能已改变，应由应用重新初始化，不能靠重试写操作猜测。

固件也修复了TX队列背压导致OPEN/RELEASE过渡期限被跳过的问题：超过2秒的过渡不能迟到后又当作成功；恢复默认速率仍必须满足UART排空屏障，不在半个帧中途切速。

## 验证边界

本轮用Python回归、生产C runtime跨语言模型及ASan/UBSan验证日志、重复请求、主动STALL、异常清理、静默恢复、旧脚本/USBProxy切换。没有打开实物USB或串口。实物还需验证操作系统驱动、供电/拔插/复位、真实HID代理和长时间日志下的吞吐与时延。
