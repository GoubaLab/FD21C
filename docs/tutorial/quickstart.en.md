# Quickstart (up and running in 5 minutes)

> 中文：[quickstart.zh.md](quickstart.zh.md) ｜ Full tutorial: [writing-fd21c-python.en.md](writing-fd21c-python.en.md)

Goal: in 5 minutes, make the FD21C RevC4.6 pretend to be a USB keyboard and type on a target host automatically.

> Only attach your own or an authorized test host. An emulated device really acts on whatever host is plugged into TARGET.

## 1. Wiring (30 seconds)

- **CONTROL (J1, left port, by the BOOT button) -> your work PC**: power + serial commands; the board's only power input.
- **TARGET (J2, right port, by the RESET button) -> the target host**: the full-speed USB device port.
- Confirm the CONTROL serial-port name: Windows like `COM4`, macOS like `/dev/cu.wchusbserialXXXX`.

## 2. Install Facedancer (one-time, 2 minutes)

The open-box self-test needs only Python 3.11; but **running emulation needs Facedancer installed separately**. In the package root:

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
The first install needs network access and Git. Afterwards, run commands with this virtual environment's Python.

## 3. Run your first device (1 minute)

```sh
# macOS / Linux
python3 -m fd21c.runner --port /dev/cu.wchusbserialXXXX examples/hid_hello_world.py
```
```powershell
# Windows
python -m fd21c.runner --port COM4 examples\hid_hello_world.py
```
The TARGET host should recognize a keyboard and type `hello world ` by itself. Press **Ctrl+C** to stop.

## 4. Tweak without editing code (30 seconds)

Parameters go through `FD21C_*` environment variables:
```sh
FD21C_TEXT='ok ' FD21C_INTERVAL=2 python3 -m fd21c.runner --port <CONTROL> examples/hid_hello_world.py
```

## 5. See the teaching examples

- Minimal bulk echo: `python3 -m fd21c.runner --port <CONTROL> examples/tutorial/01_bulk_echo.py`
- Minimal HID typer: `python3 -m fd21c.runner --port <CONTROL> examples/tutorial/02_hid_typer.py`

## Remember three rules

1. **Only one CONTROL tool at a time** (CLI / runner / Web Console are mutually exclusive).
2. When stuck: add `--log debug.jsonl` and check for `usb.stall` / `request.unhandled`.
3. To recover after an abnormal exit: keep the serial port silent for at least 5 seconds, or press the board's **RESET**.

Next, read the [full tutorial](writing-fd21c-python.en.md) to write your own device, handle standard class requests, and reuse legacy Facedancer scripts.
