# RevC4.6 host tool and the existing Facedancer

> **语言 / Language:** [中文](host.md) · English

This version uses a standalone Python package `fd21c` to register a Facedancer backend, without modifying the Facedancer installed on your system. The interface is aligned with upstream commit `98790aa1b70785b235bfb2a39344c128a7c24ba9`; once installed, that commit reports version `3.0.0`. Upstream source: [Great Scott Gadgets / Facedancer](https://github.com/greatscottgadgets/facedancer/tree/98790aa1b70785b235bfb2a39344c128a7c24ba9).

The current deliverable has completed joint simulation testing of the production C protocol / USB state machine together with the Python backend, but **has not been validated against physical RevC4.6 hardware for enumeration, timing, or throughput**. These two kinds of validation must not be conflated.

## Installation

Run from the `firmware/revc4.6` directory; Python 3.10 or newer is recommended:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r host/requirements-lock.txt
python -m pip install -e host
```

On Windows, use `py -m venv .venv`, then run `.venv\Scripts\Activate.ps1`; the subsequent `python -m pip` commands are the same. Dependencies are installed only into this virtual environment. The lock file pins the Facedancer source commit and the verified runtime library versions; the first install requires network access and Git. The GUI additionally requires Python's built-in Tkinter (some Linux distributions require installing `python3-tk`).

## Wiring and identification

- **CONTROL** connects to the computer running Facedancer, powers the board, and passes commands through the CH341 serial port.
- **TARGET** connects to the USB host that the emulated device attaches to; this may also be the same computer. The TARGET receptacle is used for USB full-speed device communication and VBUS detection, and does not output 5 V to external devices.
- The first flash requires completing the ROM ISP procedure described in the firmware documentation; merely seeing the CH341 serial port does not mean the MCU is already running the FD21C firmware.

```sh
fd21c list
fd21c --port /dev/cu.wchusbserialXXXX info
fd21c --port /dev/cu.wchusbserialXXXX status
fd21c --port /dev/cu.wchusbserialXXXX selftest
fd21c --port /dev/cu.wchusbserialXXXX ping hello
fd21c --port /dev/cu.wchusbserialXXXX leds 3
```

On Windows, replace the port with the actual name such as `COM4`. `list` only reads the system's serial port list; it does not open or probe devices. All other commands must specify a port and verify the `FD21` / protocol version / `RevC4.6` INFO handshake; the board is never identified from the CH341 VID/PID alone.

A normal INFO should report SYSCLK `144000000`, USBCLK `48000000`, Flash `128 KiB`, RAM `32 KiB`, a maximum endpoint number of `7`, and a maximum packet size of `64`. In STATE, `target_present` means the TARGET has detected host VBUS, `usb_attached` means the firmware permits USB attachment, and `configuration` is the configuration the host selected; these are all firmware-reported values.

`selftest` checks the handshake, the 0/13/256-byte PING, and the reported clock/fault status; it **does not test TARGET enumeration, nor does it measure the actual clock frequency**. The PWR/ACT LED mask is bit0/bit1, and a CONTROL suspend forces the LEDs off.

v0.4 first identifies the same CONTROL port at 115200 and automatically negotiates up to `921600 8N1`; `--baud` specifies the session preference. Legacy native firmware whose INFO lacks the unified-protocol feature bits still uses the original interface. If HSE fails to start up, it automatically stays at 115200; you can also diagnose this explicitly:

```sh
fd21c --port PORT --baud 115200 info
```

In this case SYSCLK is 8 MHz and USBCLK is 0, and the backend refuses to connect to the TARGET rather than continue enumeration on the wrong clock. All tools support an explicit `--baud`; they identify the two speeds only on the serial port you select and do not probe other serial ports. A normal close sends a RELEASE with a nonce to restore 115200 for legacy tools to take over; an abnormal exit stays silent for at least 5 seconds before retrying. See `unified-protocol.md`.

Before the serial port is opened, `DTR=False` and `RTS=False` are set, and a normal connection does not actively reset. The operating system uses `rtscts=False`; the on-board CH341's RDY#/TEN# handshake is managed by the MCU, which is not a reason to enable OS RTS/CTS. Whether individual USB serial drivers produce a level glitch on open still needs confirmation on physical hardware.

## Running existing Facedancer scripts

In v0.6 you can use `fd21c-run --port PORT --log session.jsonl SCRIPT` to save a general request log. The GUI provides the log path and an explicit "recover link"; when a request does not match a handler, it gives a field hint. The legacy GoodFET path is left unchanged; this new log applies only to the modern backend. For detailed fields, capacity limits, and error recovery, see [general platform debugging](platform-debugging.md).

```sh
fd21c-run --port PORT /path/to/facedancer/examples/minimal.py
fd21c-run --port PORT examples/bulk_loopback.py
```

The runner first imports `fd21c.backend` to register `FD21CBackend(FacedancerApp, FacedancerBackend)`, then sets `BACKEND=fd21c` and `FD21C_PORT` for the process and runs the original script. Arguments after the script are passed through to upstream unchanged, for example `--print-only` and `-v 4`. On Ctrl+C it requests a TARGET disconnect and closes the serial port; if the serial port is already lost, the firmware's link-idle watchdog handles the subsequent detach.

When writing your own Python program, you can also wire it in explicitly, without relying on environment auto-discovery:

```python
from fd21c.backend import FD21CBackend

backend = FD21CBackend(port="/dev/cu.wchusbserialXXXX")
device = MyUSBDevice()  # an existing facedancer.USBDevice subclass
device.backend = backend
try:
    device.emulate()
finally:
    backend.close()
```

Supports full-speed EP0 control IN/OUT, SETUP, standard enumeration, the status stage, and STALL; supports bulk/interrupt on endpoints 1–7, up to 64 bytes per packet in both directions. The bulk MPS can only be 8/16/32/64, and interrupt 1–64. Control IN is automatically split by MPS, and appends a ZLP when the actual returned length is less than wLength and is exactly a whole packet; control OUT is handed to Facedancer only once wLength is fully received or a short packet is encountered. A new SETUP/reset cancels the previous control transaction, SET_ADDRESS is committed by the MCU after the correct status-IN ACK, and Python then performs an idempotent confirmation.

A Facedancer connection requires INFO feature bit6 `CONFIGURATION_GUARD`. SET_CONFIGURATION first waits for the status IN of **that request** to actually be ACKed, then sends its control_id along with CONFIGURE. The firmware validates the request and value against a completion ticket: a late-arriving configuration after a bus reset / disconnect is rejected, while ordinary subsequent SETUPs such as GET_STATUS do not mistakenly delete the ticket or get reset. Legacy firmware that lacks bit6 permits only diagnostics such as INFO and must be updated before it can connect to the backend. The legacy form `Client.configure(..., control_id=None)` is retained only for explicit low-level diagnostics; the real SET_CONFIGURATION handler always carries the request identifier.

In the current firmware, INFO feature bit5 indicates **real IN-NAK events**. After the USBFS interrupt observes the host requesting an empty IN endpoint, it calls upstream `handle_nak` / `handle_data_requested` via event 9; the bulk IN in upstream `minimal.py` can therefore be used as-is. The firmware latches NAK per endpoint to prevent continuous host polling from flooding the serial port. In the background it also notifies of an empty buffer after configuration/send completion, per Facedancer semantics.

`--prefill-in` is only for compatibility firmware that has bit6 configuration protection but not bit5: it actively calls the legacy IN handler when the buffer is empty, which **is not equivalent to observing a host IN-NAK**. The current firmware does not need this option; when bit5 is present, supplying it produces no extra prefill callbacks.

High-speed, isochronous, USB host, remote wakeup, and arbitrary malformed USB wire-level packets are not supported. Facedancer scripts can still define descriptors freely; the backend does not silently alter user descriptors. The bundled loopback explicitly declares `self_powered=True`, `supports_remote_wakeup=False`, and `max_power=2 mA`, because CONTROL supplies external power and TARGET only detects VBUS; this 2 mA budget still awaits physical measurement. The default power / remote-wakeup declarations in the upstream examples do not imply that this board has the corresponding physical capabilities.

The UART is the throughput bottleneck; do not treat USB's nominal 12 Mbit/s as the Python data rate. Both command responses and blocking sends have timeouts; when a command loses its response, stop reusing that connection and do not blindly resend a write operation, because the device may have already executed it. Recovery is by reopening and re-enumerating. The non-blocking send queue also has an upper limit, and a continuous stream should submit data on the buffer-empty callback.

## Loopback hardware acceptance

Run `bulk_loopback.py` on the CONTROL computer. On the computer connected to TARGET, after installing PyUSB / the system libusb, run:

```sh
python examples/verify_loopback.py
```

It first confirms this example's vendor identity, then tests 1-, 63-, 64-, 65-, 127-, 128-, and 255-byte bulk and control round trips. The device identity uses upstream minimal's experimental `1209:0001`, not the production VID/PID this project has applied for; it is used only in an experimental environment. The test program requires exactly one device with that identity, to avoid mis-selection.

Linux may require the corresponding USB/serial permissions, Windows requires the TARGET vendor interface to be accessible via WinUSB/libusb, and macOS requires a usable libusb. The CONTROL and TARGET drivers are two separate matters. Do not replace CONTROL's CH341 interface with WinUSB.

## GUI

```sh
fd21c-gui
```

It provides manual serial-port selection, INFO/status/link self-test, selection of an existing Python script, start/stop, and a log window. While a script is running, do not open the same serial port in another window. The graphical interface uses Tk and does not affect the command line or existing Facedancer scripts.

## Reproducing the software validation

The tests use a real, pinned-version Facedancer object and do not replace its enumeration handlers with empty same-named stubs. For the full list of tested dependencies, see `host/requirements-tested.txt`, which does not include the local editable absolute path. The tests require `pytest`, and the C joint tests additionally require a system C compiler (verified here with clang on macOS). If the upstream source is not in the workspace at `build/firmware-c46/facedancer-upstream`, use `FD21C_FACEDANCER_SOURCE` to point to a checkout of the corresponding pinned commit.

```sh
python -m pip install pytest==9.2.0
python -m pytest tests/test_host_protocol.py tests/test_host_backend.py tests/test_host_c_integration.py -q
```

The tests cover CRC known vectors, framing/noise/bad-frame recovery, sequence-number/command mismatch, no rewriting on a lost response, real upstream enumeration and minimal, control IN/OUT/short-packet/ZLP, bulk/interrupt, ACK timeout, reset / new-SETUP cancellation, and CLEAR_HALT. `native_bridge.c` compiles the production `protocol.c`, `app.c`, and `usb_core.c` into a host shared library and, via ctypes, strings together the actual C frame parsing, command dispatch, and USB state machine with Python; only the USB registers and host tokens are simulated. This bridge does not enter the MCU firmware.

The latest run counts and results are as given in the release package's test report. The tests above cannot substitute for on-board acceptance of the actual CH341 baud rate, the CH32 USBFS interrupts/DMA/NAK, physical-board electricals, and operating-system enumeration.

## v0.2.0 USBProxy

Adds `fd21c-proxy` and a GUI proxy mode; see [usbproxy.md](usbproxy.md). This is a standalone `FD21CProxyDevice` compatibility subclass that reuses the upstream USBProxy filter interface and corrects the configuration order, global device handle, HID endpoint type, zero-length packets, and NAK timeout retries. An unadapted raw upstream proxy script must not be treated as validated functionality.

The backend also fixes a race in which the BUS_RESET event callback repeatedly sent RESET_STATE and caused new SETUPs to be lost, and it provides the proxy with periodic service and an interface for the proxy to manage HALT itself. It is run together with the compatibility regression for ordinary Facedancer scripts.

## v0.4+ stock GoodFET/MAXUSB tools in the same firmware

The unified `fd21c-revc4.6.bin` starts at 115200 by default, and the stock tools use the GoodFET serial frames and the MAXUSB register/FIFO interface directly. The legacy script source is unchanged and still uses `BACKEND=goodfet`, `GOODFET=PORT`, and a separate 2.9 environment; a modern 3.x environment uses this package's v0.5 host tool to automatically negotiate the high speed.

When switching between stock scripts and USBProxy, end the current tool first; no firmware switch is needed. A normal modern exit auto-RELEASEs; an abnormal exit or a legacy-tool reopen follows the 5-second idle recovery. For tested scripts, register ranges, and the actual-DTR items pending verification, see [legacy-compatibility.md](legacy-compatibility.md); for auto-switching details, see [unified-protocol.md](unified-protocol.md).

## v0.5 performance and composite device

The `--baud` of all entry points adds 1500000/2000000, with the default still 921600; when INFO bit8 is missing, high-speed requests are explicitly rejected. First evaluate the CONTROL link with `fd21c-benchmark --port PORT --baud 2000000 --output result.json`, without running the proxy at the same time. See performance.md for details. `fd21c-run --port PORT examples/composite_hid_bulk.py` runs the HID+bulk composite data example; see composite-device.md for details.
