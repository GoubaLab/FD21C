# USBFS HAL 寄存器测试

在工程任何目录执行：

```sh
python3 firmware/revc4.6/tests/hal/run.py
```

在固件根目录则执行 `python3 tests/hal/run.py`。默认打开 AddressSanitizer 和 UndefinedBehaviorSanitizer；macOS 默认使用 `/usr/bin/clang`，避免 PATH 中不同 LLVM 运行时的差异。可用 `--cc` 或 `CC` 覆盖编译器；`--sanitize undefined` 仅使用 UBSan，`--sanitize none` 关闭检查。

运行器每次从当前 `src/usb_hw_ch32.c` 生成测试单元，只移除本机无法编译的 WCH 中断属性；处理函数主体、寄存器逻辑、DMA 副本和模式选择保持不变。USBFSD 寄存器结构直接取自固定版本官方 SDK，实际固件仍用 WCH GCC 编译并检查 `WCH-Interrupt-fast` 属性。

EP0 的 main-loop 发送仅写独立 staging；第一次真实 IN NAK 中断持有 `UIF_TRANSFER`/`INT_BUSY` 时才装入共享 DMA，下一次 IN ACK 才产生完成事件。测试也覆盖新 SETUP 已到 DMA、旧 main 发送随后发生时不会覆盖 SETUP，以及 SETUP/reset/detach/stall 取消旧 staging。

覆盖 EP1..7 双向模式、TX-only/both 的 DMA 偏移、后加 OUT 不丢已有 IN、独立 DMA、NAK 背压、重复 OUT、DATA toggle、SETUP 取消旧 EP0 发送、保留 EP0 的端点重配置、halt 清除、已排队 IN 的清 halt、总线复位优先级、挂起/恢复、detach，以及 STOP 后重新开启 USB 时钟。

真实 IN NAK 通知基于 WCH 官方《CH32FV2x_V3xRM》V2.5 的 23.2.1.2（p351，设备 NAK 中断使能位）及 23.2.1.5/6（p353–354，NAK 状态与 token/endpoint）。测试覆盖：仅非零 IN、每端点一次通知、数据发送/ACK 后重新允许通知、丢弃陈旧 NAK、所有待通知端点已报告时关闭全局中断。芯片仅有全局 NAK mask；多端点时，尚未被主机轮询的端点可能使该 mask 保持打开，已经报告的端点仍可能产生重复硬件 IRQ，但不会重复塞入 UART 事件。

第二个测试单元把实际 `usb_core.c` 和 HAL 放在一起运行，验证控制读/OUT status、SET_ADDRESS 仅在 status ACK 后生效、SETUP 取代旧事务、端点配置保留 EP0 staging、真实 IN NAK 回调与 OUT 背压。

测试通过证明软件寄存器处理符合测试模型。mock 不模拟完整 USB PHY、总线时序、W1C 竞争或主机重试，不能证明芯片在 EP0 NAK 时实际接收 SETUP；实际枚举、USB NAK 中断行为、DMA 时序及 144 MHz 稳定性仍需实板测试。
