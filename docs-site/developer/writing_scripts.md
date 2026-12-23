# 编写自定义 USB 设备脚本

> **语言 / Language:** 中文 · [English](writing_scripts.en.md)

本节面向开发者，完整说明如何在 FD21C RevC4.6 上从零编写、调试并运行自定义 USB 设备脚本。

## 1. 脚本运行原理

FD21C 宿主驱动（`host/fd21c/`）为 Facedancer 提供了硬件后端。任何标准的 Facedancer 设备类，只需通过 `fd21c.runner` 启动，即可把 Python 定义的 USB 描述符与回调实时映射到板卡的 **TARGET** USB 端口：

```bash
python3 -m fd21c.runner --port /dev/cu.wchusbserial10 --log debug.jsonl examples/my_device.py
```

## 2. 最小完整骨架（Bulk + Vendor 控制请求 + 主动协程）

```python
#!/usr/bin/env python3
import asyncio
import os
from facedancer import (
    USBDevice, USBConfiguration, USBInterface, USBEndpoint,
    USBDirection, USBTransferType, DeviceSpeed,
    vendor_request_handler, use_inner_classes_automatically, main,
)

@use_inner_classes_automatically
class MyCustomDevice(USBDevice):
    vendor_id = 0x1209
    product_id = 0x0010
    manufacturer_string = "FD21C Lab"
    product_string = "My Custom USB Device"
    serial_number_string = "FD21C-CUSTOM-01"
    device_speed = DeviceSpeed.FULL  # RevC4.6 为全速 12 Mbps

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True          # 整板由 CONTROL 供电
        supports_remote_wakeup = False
        max_power = 2

        class Interface(USBInterface):
            number = 0
            class_number = 0xFF      # 0xFF=Vendor, 0x03=HID, 0x02=CDC, 0x08=MSC

            class EpIn(USBEndpoint):
                number = 1
                direction = USBDirection.IN
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

            class EpOut(USBEndpoint):
                number = 1
                direction = USBDirection.OUT
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

                def handle_data_received(self, data):
                    # 收到主机 OUT 数据后原样回显到 EP1 IN
                    self.get_device().send(1, bytes(data))

    @vendor_request_handler(number=0x40, direction=USBDirection.IN)
    def handle_query(self, request):
        text = os.environ.get("FD21C_REPLY", "FD21C-OK").encode("ascii")
        request.reply(text[:request.length])

async def active_task(device):
    # 标准等待枚举写法（等主机发完 SET_CONFIGURATION）
    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    print("主机枚举完成，开始主动任务", flush=True)
    while True:
        await asyncio.sleep(1.0)

if __name__ == "__main__":
    dev = MyCustomDevice()
    main(dev, active_task(dev))  # 仅被动响应时直接 main(dev) 即可
```

## 3. 处理标准类请求（以 CDC-ACM 串口为例）

对于 HID、CDC、MSC 等标准设备类，宿主机驱动在枚举后会下发特定类请求，需使用 `@class_request_handler` + `@to_this_interface` 响应（完整示例见 `examples/cdc_acm.py`）：

```python
@class_request_handler(number=0x20, direction=USBDirection.OUT)
@to_this_interface
def handle_set_line_coding(self, request):
    if len(request.data) == 7:
        self.line_coding = bytes(request.data)
    request.acknowledge()

@class_request_handler(number=0x21, direction=USBDirection.IN)
@to_this_interface
def handle_get_line_coding(self, request):
    request.reply(self.line_coding[:request.length])
```

## 4. 常见开发避坑清单

1. **全速包长与端点数**：Bulk / Interrupt 端点 `max_packet_size` 最大为 `64`，整板最多 7 个端点。
2. **HID 设备必须挂 `SET_IDLE` 处理**：调用 `from hid_common import attach_hid_idle_handlers; attach_hid_idle_handlers(device)`，否则主机发 `SET_IDLE` 会被 `STALL`。
3. **抓包定位问题**：命令行加 `--log debug.jsonl` 后，重点看有没有 `usb.stall` 或 `request.unhandled`，即可秒定缺失的请求号。
4. **参数化传参**：统一通过 `os.environ.get("FD21C_XXX", ...)` 读取参数，方便后续零改动接入 Web 控制台。
