# USB 设备仿真与脚本开发指南
> **语言 / Language:** 中文 · [English](device_emulation.en.md)

FD21C 的设备脚本全部位于 `examples/` 目录，基于 Python **Facedancer** 声明式类模型编写，通过 `fd21c.runner` 直接在板卡硬件上运行。

## 1. 内置设备脚本清单

| 脚本文件 | 类别 | 功能说明 |
|---|---|---|
| `examples/hid_hello_world.py` | HID | 标准键盘，按设定间隔循环输入自定义 ASCII 文本 |
| `examples/hid_keyboard.py` | HID | 固定身份台架问候键盘 |
| `examples/hid_mouse.py` | HID | 可配分辨率的绝对/相对坐标鼠标 |
| `examples/hid_automation.py` | HID 编排 | 复合键盘 + 5 键带滚轮鼠标自动化引擎（支持点击/长按/拖拽/滚轮/键盘/计时/循环） |
| `examples/badusb_demo.py` | HID | 键盘+鼠标复合演示（支持自定义 JSON payload） |
| `examples/cdc_acm.py` | 串口 | 标准免驱 CDC-ACM 虚拟串口回环（115200 8N1，完整 ACM 类请求） |
| `examples/gps_nmea.py` | 串口 / GPS | CDC-ACM NMEA 0183 (`$GPRMC/$GPGGA`) 串口流，支持轨迹移动与 NMEA 解析器 fuzz |
| `examples/mass_storage.py` | 存储 | BOT/SCSI 大容量存储 U 盘，支持挂载 `.img/.bin/.iso` 镜像 |
| `examples/bulk_loopback.py` | Bulk | EP1 OUT → EP1 IN 回环，配合 `verify_loopback.py` 验证数据完整性 |
| `examples/composite_hid_bulk.py` | 复合 | Vendor HID 报告回环 + Bulk 回环，不产生键鼠干扰 |
| `examples/ftdi_echo.py` | 串口 | FTDI Vendor 控制请求 + Bulk 回环 |
| `examples/hackrf_info.py` | Vendor | HackRF Vendor 控制请求枚举验证 |

---

## 2. 从零编写自定义 USB 设备脚本

一个完整的 FD21C 脚本只需三步：**声明描述符树 → 编写请求/数据回调 → 启动 `main()`**。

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
    product_string = "My Custom Bulk Device"
    serial_number_string = "FD21C-CUSTOM-01"
    device_speed = DeviceSpeed.FULL  # RevC4.6 固定全速 12 Mbps

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True          # 整板由 CONTROL 供电，不从 TARGET 取电
        supports_remote_wakeup = False
        max_power = 2

        class Interface(USBInterface):
            number = 0
            class_number = 0xFF      # 0xFF=Vendor, 0x03=HID, 0x02=CDC, 0x08=MSC

            class InEP(USBEndpoint):
                number = 1
                direction = USBDirection.IN
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

            class OutEP(USBEndpoint):
                number = 1
                direction = USBDirection.OUT
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

                def handle_data_received(self, data):
                    # 收到主机 OUT 数据后原样回显到 EP1 IN
                    self.get_device().send(1, bytes(data))

    # 响应 EP0 自定义 Vendor 控制请求
    @vendor_request_handler(number=0x40, direction=USBDirection.IN)
    def handle_custom_query(self, request):
        reply = os.environ.get("FD21C_REPLY", "FD21C-OK").encode("ascii")
        request.reply(reply[:request.length])

async def active_loop(device):
    # 标准等待主机完成枚举的写法（勿调用不存在的 wait_for_host）
    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    print("主机枚举完成，开始主动任务", flush=True)
    while True:
        await asyncio.sleep(1.0)

if __name__ == "__main__":
    dev = MyCustomDevice()
    main(dev, active_loop(dev))  # 仅被动响应时直接 main(dev) 即可
```

---

## 3. 运行、抓包调试与接入 Web 控制台

### 命令行运行与 JSONL 抓包

```bash
python3 -m fd21c.runner --port /dev/cu.wchusbserial10 --log debug.jsonl examples/my_device.py
```

`debug.jsonl` 会完整记录每一笔 `usb.setup`、`usb.in_submit`、`usb.out`、`usb.stall` 和 `usb.reset`，方便定位枚举或协议交互问题。

### 接入 Web 控制台（`03 设备仿真`）

1. 将写好的脚本放入 `examples/` 目录；
2. 打开 `web-control/server.py`，在 `DEVICES` 字典中新增一条配置（通过 `fields` 映射到 `FD21C_*` 环境变量）：

```python
"my_device": {
    "script": "my_device.py",
    "title": "我的自定义 USB 设备",
    "detail": "Bulk 回环 + Vendor 0x40 查询",
    "fields": [
        {"name": "reply", "label": "应答文本", "kind": "text", "default": "FD21C-OK", "env": "FD21C_REPLY"},
    ],
},
```

3. 重启 `web-control/server.py`，控制台会自动渲染出带参数表单的卡片。

---

## 4. 开发避坑清单

1. **端点与包长限制**：RevC4.6 为 Full-Speed（12 Mbps），Bulk / Interrupt 端点 `max_packet_size` 上限为 `64` 字节，最多 7 个端点。
2. **HID 设备必须处理 `SET_IDLE`**：在初始化设备后调用 `from hid_common import attach_hid_idle_handlers; attach_hid_idle_handlers(device)`，否则主机发 `SET_IDLE` 会被 `STALL`。
3. **CDC 串口必须实现类请求**：`ControlInterface` 需用 `@class_request_handler` 响应 `0x20`（`SET_LINE_CODING`）、`0x21`（`GET_LINE_CODING`）和 `0x22`（`SET_CONTROL_LINE_STATE`），参考 `examples/cdc_acm.py`。
4. **HID 报告描述符全局项隔离**：在带滚轮的绝对坐标鼠标描述符里，配置完 `Physical Min/Max` 后需用 `35 00 45 00` 重置再声明滚轮（`09 38`），避免严格宿主系统滚轮缩放异常。
