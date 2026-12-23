# Writing custom USB device scripts

> **语言 / Language:** [中文](writing_scripts.md) · English

This section is aimed at developers and gives a complete walkthrough of how to write, debug, and run a custom USB device script on the FD21C RevC4.6 from scratch.

## 1. How script execution works

The FD21C host driver (`host/fd21c/`) provides a hardware backend for Facedancer. Any standard Facedancer device class can be launched through `fd21c.runner`, which maps the USB descriptors and callbacks defined in Python to the board's **TARGET** USB port in real time:

```bash
python3 -m fd21c.runner --port /dev/cu.wchusbserial10 --log debug.jsonl examples/my_device.py
```

## 2. Minimal complete skeleton (Bulk + Vendor control request + active coroutine)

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
    device_speed = DeviceSpeed.FULL  # RevC4.6 is full-speed, 12 Mbps

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True          # the whole board is powered via CONTROL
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
                    # echo host OUT data back to EP1 IN unchanged
                    self.get_device().send(1, bytes(data))

    @vendor_request_handler(number=0x40, direction=USBDirection.IN)
    def handle_query(self, request):
        text = os.environ.get("FD21C_REPLY", "FD21C-OK").encode("ascii")
        request.reply(text[:request.length])

async def active_task(device):
    # standard wait-for-enumeration pattern (wait until the host finishes SET_CONFIGURATION)
    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    print("Host enumeration complete; starting active task", flush=True)
    while True:
        await asyncio.sleep(1.0)

if __name__ == "__main__":
    dev = MyCustomDevice()
    main(dev, active_task(dev))  # for a purely passive device, just main(dev) is enough
```

## 3. Handling standard class requests (using a CDC-ACM serial port as an example)

For standard device classes such as HID, CDC, and MSC, the host driver sends specific class requests after enumeration, which you must respond to using `@class_request_handler` + `@to_this_interface` (see `examples/cdc_acm.py` for a complete example):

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

## 4. Common development pitfalls checklist

1. **Full-speed packet size and endpoint count**: the `max_packet_size` of a Bulk / Interrupt endpoint is at most `64`, and the board supports up to 7 endpoints in total.
2. **HID devices must install a `SET_IDLE` handler**: call `from hid_common import attach_hid_idle_handlers; attach_hid_idle_handlers(device)`, otherwise a `SET_IDLE` from the host will be `STALL`ed.
3. **Capture traffic to locate problems**: add `--log debug.jsonl` on the command line, then focus on whether `usb.stall` or `request.unhandled` appears; that pins down a missing request number instantly.
4. **Parameterize your inputs**: read all parameters uniformly via `os.environ.get("FD21C_XXX", ...)`, so that later you can hook the script into Web Control with zero changes.
