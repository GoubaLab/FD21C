# Writing USB device scripts for the FD21C RevC4.6 in Python (a smooth beginner tutorial)

> 中文版本：[writing-fd21c-python.zh.md](writing-fd21c-python.zh.md)

This tutorial walks you from wiring the board, step by step, to running a USB device, tweaking its parameters, writing your own device, and reusing unmodified legacy Facedancer 2.9 scripts. Each step builds on the one before it; just follow along.

> Only experiment on your own, or explicitly authorized, test hosts. Emulating a keyboard, serial port, storage, etc. really acts on whatever host is plugged into TARGET.

Contents:
0. [Prerequisites](#0-prerequisites)
1. [Run your first device](#1-run-your-first-device)
2. [Tweak without editing code](#2-tweak-without-editing-code)
3. [Write your own minimal device](#3-write-your-own-minimal-device)
4. [Standard class requests](#4-standard-class-requests-cdc-acm)
5. [Debugging](#5-debugging)
6. [Reuse legacy Facedancer scripts](#6-reuse-legacy-facedancer-scripts)
7. [Pitfalls](#7-pitfalls)
8. [Next steps](#8-next-steps)

---

## 0. Prerequisites

**Wiring (the two ports have distinct jobs)**

- **CONTROL port (J1, left port, on the BOOT-button side)**: connects to your work PC. It is the board's **only power input** and is also the CH341 serial bridge — every command you send goes through it.
- **TARGET port (J2, right port, on the RESET-button side)**: connects to **the host the emulated device should appear on** (another PC, a phone, a test machine, etc.). It is the full-speed USB device port; it only senses VBUS and does not output power.
- The two buttons: left button **SW1 = BOOT**, right button **SW2 = RESET**.

**Software**

- The open-box self-test needs only **Python 3.11** and the bundled pySerial; Facedancer is not required.
- **Running device emulation needs Facedancer installed separately** (the modern backend). Create a virtual environment in the package root:

  macOS / Linux:
  ```sh
  python3 -m venv .venv
  .venv/bin/python -m pip install -e './host[facedancer,test]'
  ```
  Windows (PowerShell):
  ```powershell
  py -m venv .venv
  .\.venv\Scripts\python.exe -m pip install -e '.\host[facedancer,test]'
  ```
  The first install needs network access and Git (the lock file pins the Facedancer source commit). Afterwards, run the commands below with **that virtual environment's Python** (or activate the environment first).

**Rules**

- Only one client at a time may hold the CONTROL port. **Never run two CONTROL tools at once** (the CLI, the runner, and the Web Console are mutually exclusive).
- Confirm the port name yourself: on Windows it looks like `COM4`, on macOS like `/dev/cu.wchusbserialXXXX`. Below we write `<CONTROL>` for it.

---

## 1. Run your first device

Before writing any code, run an **existing** example to confirm the link works end to end. We'll use the HID keyboard example `examples/hid_hello_world.py`: it enumerates as a standard keyboard and types a line of text on a loop every few seconds.

Plug the TARGET port into your test host, then on the CONTROL PC run:

macOS / Linux:
```sh
python3 -m fd21c.runner --port /dev/cu.wchusbserialXXXX examples/hid_hello_world.py
```
Windows:
```powershell
python -m fd21c.runner --port COM4 examples\hid_hello_world.py
```

> `python3 -m fd21c.runner` is equivalent to the `fd21c-run` command-line tool. Remember to use the Python from the virtual environment where Facedancer is installed.

You should see the TARGET host recognize a keyboard and start typing `hello world ` by itself. Press **Ctrl+C** to stop; the runner asks TARGET to detach and closes the serial port.

If that worked, your wiring, power, serial link, firmware, and backend are all healthy — everything that follows just builds on this same link.

---

## 2. Tweak without editing code

A good script exposes its knobs as **`FD21C_*` environment variables**, so you can change behavior without touching a line of code (this is exactly the convention the Web Console uses to drive the same script).

`hid_hello_world.py` reads two variables: `FD21C_TEXT` (the text to type) and `FD21C_INTERVAL` (seconds between rounds). To type `ok ` every 2 seconds:

macOS / Linux:
```sh
FD21C_TEXT='ok ' FD21C_INTERVAL=2 python3 -m fd21c.runner --port /dev/cu.wchusbserialXXXX examples/hid_hello_world.py
```
Windows (PowerShell):
```powershell
$env:FD21C_TEXT='ok '; $env:FD21C_INTERVAL='2'; python -m fd21c.runner --port COM4 examples\hid_hello_world.py
```

Remember this pattern: in code, always read parameters with `os.environ.get("FD21C_XXX", default)`. From step 3 on, the scripts we write ourselves do the same.

---

## 3. Write your own minimal device

Now write a device of your own. Start by reading the teaching example [`examples/tutorial/01_bulk_echo.py`](../../examples/tutorial/01_bulk_echo.py) — it is commented section by section in both languages and is the best learn-by-reading starting point. Run it:

```sh
python3 -m fd21c.runner --port <CONTROL> examples/tutorial/01_bulk_echo.py
```

An FD21C script skeleton does just three things: **declare the descriptor tree -> write request/data callbacks -> start `main()`**. The minimal skeleton looks like this:

```python
import asyncio, os
from facedancer import (
    USBDevice, USBConfiguration, USBInterface, USBEndpoint,
    USBDirection, USBTransferType, DeviceSpeed,
    vendor_request_handler, use_inner_classes_automatically, main,
)

@use_inner_classes_automatically          # auto-assembles the nested classes into a descriptor tree
class MyCustomDevice(USBDevice):
    vendor_id = 0x1209                     # 0x1209 is the pid.codes test range
    product_id = 0x0010
    manufacturer_string = "FD21C Lab"
    product_string = "My Custom USB Device"
    serial_number_string = "FD21C-CUSTOM-01"
    device_speed = DeviceSpeed.FULL        # RevC4.6 is full-speed 12 Mbps only

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True                # the whole board is powered via CONTROL
        supports_remote_wakeup = False     # no remote-wakeup hardware on this board
        max_power = 2

        class Interface(USBInterface):
            number = 0
            class_number = 0xFF            # 0xFF=Vendor, 0x03=HID, 0x02=CDC, 0x08=MSC

            class EpIn(USBEndpoint):       # device -> host
                number = 1
                direction = USBDirection.IN
                transfer_type = USBTransferType.BULK
                max_packet_size = 64       # full-speed bulk: max 64 bytes per packet

            class EpOut(USBEndpoint):      # host -> device
                number = 1
                direction = USBDirection.OUT
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

                def handle_data_received(self, data):
                    # on OUT data from the host, echo it straight back on EP1 IN
                    self.get_device().send(1, bytes(data))

    @vendor_request_handler(number=0x40, direction=USBDirection.IN)
    def handle_query(self, request):
        text = os.environ.get("FD21C_REPLY", "FD21C-OK").encode("ascii")
        request.reply(text[:request.length])   # never reply with more than the host's wLength

if __name__ == "__main__":
    dev = MyCustomDevice()
    main(dev, active_task(dev))   # if you only need reactive behavior, just call main(dev)
```

Block by block:

- **Device descriptor** (`vendor_id`…`device_speed`): the identity the host reads during enumeration. RevC4.6 is fixed at full speed.
- **Configuration**: a single configuration. `self_powered=True`, `max_power=2`, `supports_remote_wakeup=False` reflect this board honestly — externally powered, TARGET only senses VBUS, no remote-wakeup hardware.
- **Interface**: `class_number=0xFF` is a vendor-specific class. For a standard-class device, use `0x03` (HID) / `0x02` (CDC) / `0x08` (MSC) instead.
- **Endpoint**: direction + transfer type + bytes per packet. For full-speed bulk/interrupt, `max_packet_size` tops out at `64`.
- **OUT→IN echo**: `handle_data_received` is the callback for OUT data from the host; here we `send()` it back on EP1 IN.
- **Vendor control request**: `@vendor_request_handler` registers a custom request number; when calling `request.reply()`, never exceed `request.length`.

If the device must do something **actively** in addition to responding (e.g. send data on a timer), use a coroutine and hand it to `main(dev, active_task(dev))`. The standard way to wait for enumeration is to poll `device.configuration` until it is no longer `None`:

```python
async def active_task(device):
    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    print("host enumeration complete, starting active task", flush=True)
    while True:
        await asyncio.sleep(1.0)
```

---

## 4. Standard class requests (CDC-ACM)

For standard device classes like HID, CDC, and MSC, the host issues **specific class requests** after enumeration, and you must handle them with `@class_request_handler` + `@to_this_interface`. Here is a CDC-ACM virtual serial port's `SET_LINE_CODING` / `GET_LINE_CODING`:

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

Key points:

- `@to_this_interface` means the request is addressed to **this interface** (vendor requests use `@to_device` instead, addressing the device itself).
- Answer an OUT request with `request.acknowledge()`; answer an IN request with `request.reply(data)` — again, never more than `request.length`.

See the full runnable example [`examples/cdc_acm.py`](../../examples/cdc_acm.py): it implements the complete ACM request set (`SET/GET_LINE_CODING`, `SET_CONTROL_LINE_STATE`, `SEND_BREAK`) and echoes bytes written by the host back on Bulk IN.

---

## 5. Debugging

When a device won't enumerate, or the host ignores a request, **turning on logging** is the fastest way to locate the problem. Add `--log`:

```sh
python3 -m fd21c.runner --port <CONTROL> --log debug.jsonl examples/tutorial/01_bulk_echo.py
```

Then look in `debug.jsonl` for two kinds of event:

- **`usb.stall`**: a request was STALLed (the device didn't handle it).
- **`request.unhandled`**: a request from the host has no matching handler — the event carries the request number, so just add a handler for it.

**The HID SET_IDLE trap**: a HID device **must** answer `SET_IDLE`, or the host (especially Windows' hidclass, which sends SET_IDLE at startup) gets a STALL and may reject the device outright. The fix is to attach the verified handlers:

```python
from hid_common import attach_hid_idle_handlers
attach_hid_idle_handlers(device)
```

The teaching example [`examples/tutorial/02_hid_typer.py`](../../examples/tutorial/02_hid_typer.py) demonstrates this step in full (along with the env-var parameter pattern from step 2). Run it:

```sh
python3 -m fd21c.runner --port <CONTROL> examples/tutorial/02_hid_typer.py
```

---

## 6. Reuse legacy Facedancer scripts

Facedancer removed the old device API in 3.0, so **legacy scripts belong in a separate Facedancer 2.9 environment** — don't drop them into a 3.x environment and then claim the hardware is incompatible. No firmware swap is needed: the modern interface and the legacy GoodFET/MAXUSB protocol run in the **same** `fd21c-revc4.6.bin`.

**Step 1: create the separate 2.9 environment** (pinned to the commit of the official `2.9.0` tag):

```sh
python3 -m venv .venv-legacy
source .venv-legacy/bin/activate
python -m pip install 'facedancer @ git+https://github.com/greatscottgadgets/facedancer.git@664c865464f76d67712d06ddda75ae91ee6a495a'
```

**Step 2: fetch the original script and run it** (the script source stays **unmodified**):

```sh
# the upstream repo and scripts are left unchanged
git clone --branch 2.9.0 --depth 1 https://github.com/greatscottgadgets/facedancer.git facedancer-2.9.0
export BACKEND=goodfet
export GOODFET=/dev/cu.wchusbserialXXXX
python facedancer-2.9.0/legacy-applets/facedancer-umass.py /path/to/test-disk.img
```

Key points:

- Replace `GOODFET` with your actual **CONTROL** serial port. On **Windows** use something like `COM4`, and set the environment variables with your shell's syntax (PowerShell: `$env:GOODFET='COM4'`, `$env:BACKEND='goodfet'`).
- Picking the port and setting `BACKEND=goodfet` is **normal run configuration, not modifying the script**.
- Use your own read/write plain file as the test disk image; the script treats it as the emulated USB disk.
- Same rules as always: **CONTROL powers the board, TARGET connects to the target USB host**; **only one CONTROL tool at a time**.

**Recovery**: a modern tool exiting normally returns to the waiting state automatically. After a hard kill, a dropped serial link, or a legacy script being reopened repeatedly, **keep the serial port silent for at least 5 seconds before retrying** (the legacy client only waits about 2 seconds, so reconnecting immediately may time out first); you can also press the board's **RESET** for a reliable reset.

> Note: the legacy GoodFET client toggles DTR quickly to assume a reset, but that does not guarantee the pulse-hold time this board's reset circuit requires; actual DTR timing still needs verification on real hardware. See [`docs/legacy-compatibility.md`](../legacy-compatibility.md) for details.

---

## 7. Pitfalls

1. **Full-speed packet size and endpoint count**: a bulk / interrupt endpoint's `max_packet_size` tops out at `64`; the whole board supports at most **7** endpoints.
2. **HID must handle SET_IDLE**: `from hid_common import attach_hid_idle_handlers; attach_hid_idle_handlers(device)`, or the host's `SET_IDLE` gets STALLed.
3. **Use the log to locate problems**: add `--log debug.jsonl` and focus on `usb.stall` and `request.unhandled` — they instantly pinpoint a missing request number.
4. **Parameterize via env vars**: always read parameters with `os.environ.get("FD21C_XXX", default)` so the Web Console can later drive the script with zero code changes.
5. **One CONTROL client at a time**: never let the CLI / runner / Web Console / a legacy script hold the same port simultaneously.

---

## 8. Next steps

- **Web Console**: pick scripts, run emulations, watch the live USB event stream, and do firmware upgrades graphically — see [`docs-site/guides/web_console.md`](../../docs-site/guides/web_console.md).
- **More device examples**: HID mouse, composite devices, FTDI, GPS/NMEA, mass storage, and more — see [`docs-site/guides/device_emulation.md`](../../docs-site/guides/device_emulation.md).
- **HID keyboard/mouse automation**: block-based orchestration in [`docs-site/developer/hid_and_automation.md`](../../docs-site/developer/hid_and_automation.md).
- **USB protocol fuzzing**: the four-step device-side fuzzing workflow and a getting-started guide — see [`docs-site/guides/usb_fuzzing.md`](../../docs-site/guides/usb_fuzzing.md) and [`docs/FUZZ_GUIDE.md`](../FUZZ_GUIDE.md).
- **Security-research scripts**: `usb2shell`, `tesla_isw`, and the like are **authorized-testing-only** specialized experiments; read their own dedicated docs and use them only against your own or explicitly authorized targets. This tutorial covers only the benign scripting path and contains no attack how-to.
