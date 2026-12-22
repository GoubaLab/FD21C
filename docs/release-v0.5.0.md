# v0.5.0：性能优化与复合设备示例

沿用单一固件自动识别原版GoodFET/现代接口；PCB、Gerber、外壳及144MHz不变。现代上位机需更新本包。

## 已完成

- 完整请求同次主循环立即回包，去掉原先可能等待下一次1ms SysTick的空窗；TX背压仍不重派命令，ACK排空后才切速。
- host CRC改用标准库C实现，逐字节兼容；附可重复电脑微基准，不混同USB吞吐。
- INFO bit8与可选1.5M/2M协商；默认921600，旧GoodFET保持115200。旧固件无bit8时拒绝新档位，HSE故障诊断回退有提示。
- fd21c-benchmark：指定CONTROL端口，PING延迟分位数、有效负载速率、原始样本及JSON报告。不是运行中USBProxy的在线测速。
- examples/composite_hid_bulk.py：HID与vendor bulk两个接口，GET/SET_REPORT、GET/SET_IDLE、端点halt、reset/config/VBUS状态清理；HID为数据接口，无键鼠动作。

## 验证

307项Python回归通过；统一runtime ASan/UBSan2265项，原核心/旧协议与HAL全部通过。原旧脚本和现代USBProxy的同模型多轮切换仍通过。Flash19372字节，RAM14868字节含栈，最终BIN与复制源码重编译一致性由Validation记录。

当前没有实板性能数字。2M线速是921600的约2.17倍，不能由此宣称USB吞吐也同比增加。后续端点队列、板端应答、UART DMA/USB双缓冲、受限回放等研发方向和硬件边界见capability-roadmap.md。480Mbps在现PCB未接线，不属于纯软件优化范围。
