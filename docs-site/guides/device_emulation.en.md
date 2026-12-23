# USB device emulation and scripting guide
> **语言 / Language:** [中文](device_emulation.md) · English

All FD21C device scripts live in the `examples/` directory. They are written against Python **Facedancer**'s declarative class model and run directly on the board hardware through `fd21c.runner`.

## 1. Built-in device script catalog

| Script file | Category | Description |
|---|---|---|
| `examples/hid_hello_world.py` | HID | Standard keyboard that loops and types custom ASCII text at a configurable interval |
| `examples/hid_keyboard.py` | HID | Fixed-identity bench greeting keyboard |
| `examples/hid_mouse.py` | HID | Mouse with configurable resolution and absolute/relative coordinates |
| `examples/hid_automation.py` | HID automation | Automation engine for a composite keyboard + 5-button scroll-wheel mouse (supports click/long-press/drag/scroll/keyboard/timing/loop) |
| `examples/badusb_demo.py` | HID | Keyboard + mouse composite demo (supports a custom JSON payload) |
| `examples/cdc_acm.py` | Serial | Standard driver-free CDC-ACM virtual serial loopback (115200 8N1, full ACM class requests) |
| `examples/gps_nmea.py` | Serial / GPS | CDC-ACM NMEA 0183 (`$GPRMC/$GPGGA`) serial stream, supports track movement and NMEA-parser fuzzing |
| `examples/mass_storage.py` | Storage | BOT/SCSI mass-storage flash drive, supports mounting `.img/.bin/.iso` images |
| `examples/bulk_loopback.py` | Bulk | EP1 OUT → EP1 IN loopback, paired with `verify_loopback.py` to verify data integrity |
| `examples/composite_hid_bulk.py` | Composite | Vendor HID report loopback + Bulk loopback, with no keyboard/mouse interference |
| `examples/ftdi_echo.py` | Serial | FTDI Vendor control requests + Bulk loopback |
| `examples/hackrf_info.py` | Vendor | HackRF Vendor control-request enumeration check |

---

## 2. Writing a custom USB device script from scratch

A complete FD21C script takes just three steps: **declare the descriptor tree → write the request/data callbacks → launch `main()`**.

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
    device_speed = DeviceSpeed.FULL  # RevC4.6 is fixed at Full-Speed 12 Mbps

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True          # the whole board is powered by CONTROL, drawing no power from TARGET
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
                    # after receiving OUT data from the host, echo it back verbatim to EP1 IN
                    self.get_device().send(1, bytes(data))

    # respond to a custom Vendor control request on EP0
    @vendor_request_handler(number=0x40, direction=USBDirection.IN)
    def handle_custom_query(self, request):
        reply = os.environ.get("FD21C_REPLY", "FD21C-OK").encode("ascii")
        request.reply(reply[:request.length])

async def active_loop(device):
    # standard way to wait for the host to finish enumeration (do not call the nonexistent wait_for_host)
    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    print("Host enumeration complete; starting active tasks", flush=True)
    while True:
        await asyncio.sleep(1.0)

if __name__ == "__main__":
    dev = MyCustomDevice()
    main(dev, active_loop(dev))  # for purely passive response, just call main(dev)
```

---

## 3. Running, capture-based debugging, and connecting to the Web console

### Command-line runs and JSONL capture

```bash
python3 -m fd21c.runner --port /dev/cu.wchusbserial10 --log debug.jsonl examples/my_device.py
```

`debug.jsonl` records every single `usb.setup`, `usb.in_submit`, `usb.out`, `usb.stall`, and `usb.reset`, making it easy to pinpoint enumeration or protocol-interaction issues.

### Connecting to the Web console (`03 Device emulation`)

1. Put your finished script into the `examples/` directory;
2. Open `web-control/server.py` and add a new entry to the `DEVICES` dictionary (mapping to `FD21C_*` environment variables via `fields`):

```python
"my_device": {
    "script": "my_device.py",
    "title": "My custom USB device",
    "detail": "Bulk loopback + Vendor 0x40 query",
    "fields": [
        {"name": "reply", "label": "Reply text", "kind": "text", "default": "FD21C-OK", "env": "FD21C_REPLY"},
    ],
},
```

3. Restart `web-control/server.py`, and the console will automatically render a card with the parameter form.

---

## 4. Development pitfalls checklist

1. **Endpoint and packet-size limits**: RevC4.6 is Full-Speed (12 Mbps); the `max_packet_size` of Bulk / Interrupt endpoints is capped at `64` bytes, with at most 7 endpoints.
2. **HID devices must handle `SET_IDLE`**: after initializing the device, call `from hid_common import attach_hid_idle_handlers; attach_hid_idle_handlers(device)`, otherwise a `SET_IDLE` sent by the host will be `STALL`ed.
3. **CDC serial ports must implement class requests**: `ControlInterface` needs to use `@class_request_handler` to respond to `0x20` (`SET_LINE_CODING`), `0x21` (`GET_LINE_CODING`), and `0x22` (`SET_CONTROL_LINE_STATE`); see `examples/cdc_acm.py`.
4. **Isolating global items in HID report descriptors**: in an absolute-coordinate mouse descriptor that has a scroll wheel, after configuring `Physical Min/Max` you must reset with `35 00 45 00` before declaring the scroll wheel (`09 38`), to avoid scroll-scaling anomalies on strict host systems.
