# Hardware boundaries, control protocol, and FAQ

> **语言 / Language:** [中文](protocol_and_faq.md) · English

## Control protocol and firmware partitions

- **Dual-bank IAP layout**:
  - `0x08000000`: the resident CONTROL IAP bootloader (responsible for DTR reset detection, the 1.5-second handshake window, firmware verification, and the jump to the application);
  - `0x08004000`: the main application firmware region (`fd21c-revc4.6.bin`).
- **Serial link**: CONTROL defaults to 921600 bps, with frame checking and a 5-second watchdog timeout for protection; the session is rebuilt automatically after resuming from suspend.

## Troubleshooting (FAQ)

### 1. Pre-check failed: the TARGET host is not currently enumerating
- Make sure the TARGET uses a **data cable** (not a charge-only cable), and that the phone/computer under test is **awake and unlocked**;
- If the previous test round left the target USB port suspended, unplug and replug the TARGET cable once, or restart the target host, and try again.

### 2. A `host-suspended` pause is triggered partway through while testing a phone
- After the screen turns off and locks, or after repeated high-frequency hot-plugging, an Android phone automatically shuts down / suspends the OTG port;
- It is recommended to enable **Stay awake** in the phone's *Developer options*, and to use **wireless ADB** (`adb connect <IP>:<port>`) to watch `adb logcat | grep -iE "usb|xhci|dwc3|UsbHostManager"` in real time;
- After waking the screen and replugging the TARGET cable, just click **`Resume run`** in the workbench to continue the run.

### 3. Why doesn't the USB GPS simulation take effect in the phone's map app?
- `gps_nmea.py` is a standard CDC-ACM serial NMEA data source; a PC, Linux machine, or car head unit can read `$GPRMC/$GPGGA` directly by opening the serial port (9600 8N1);
- **Android** requires a third-party USB GPS mock-location bridge app, authorized in Developer options;
- **iOS (iPhone)** does not support changing the system location through a generic USB serial port (external hardware requires an Apple MFi-certified chip and the iAP2 protocol; for development and debugging, use Xcode or `pymobiledevice3` instead).

### 4. How do I publish this documentation to ReadTheDocs?
1. Push the repository to GitHub / GitLab;
2. Log in to [readthedocs.org](https://readthedocs.org/), click **Import a Project**, and select the repository;
3. ReadTheDocs automatically detects the `.readthedocs.yaml` in the root directory and builds `docs-site/`, giving you an online documentation site of the same kind as Facedancer's within a few minutes.
