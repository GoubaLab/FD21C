# FD21C RevC4.6 web workbench technical documentation and hands-on guide

> **语言 / Language:** [中文](FD21C-RevC4.6-WebConsole-Guide.md) · English

Applicable hardware: **FD21C RevC4.6** (main controller `CH32V305RBT6` + bridge `CH341A`, dual USB-C ports)  
Applicable firmware: **v0.8.0** (IAP bootloader + unified application)  
Applicable web client: `firmware/revc4.6/web-flasher/` (desktop Chrome / Edge)

---

## 1. System architecture and technical principles

The FD21C RevC4.6 web workbench runs entirely locally in the browser and does not upload any firmware or device data. Through two USB-C ports and three browser communication paths, it performs **first-time installation, everyday single-cable upgrades, driver-free hardware checkups, and identity verification**.

### 1. Dual USB-C port roles

| Port | Electrical role | Physical path | Web-client use |
|---|---|---|---|
| **CONTROL** | 5 V powered (5.1 kΩ Rd) + data | CH341A (`1A86:5523`) ↔ MCU `USART3` (`PB10/PB11`, `TEN#/RDY#` hardware flow control) | ① Everyday single-cable upgrade (Web Serial)<br>② Driver-free identity read, self-test, and ACT blink (WebUSB passthrough to CH341) |
| **TARGET** | VBUS detection only (does not output VBUS) | MCU `OTG_FS` (`PA11/PA12`) to the receptacle via an isolation switch | Enters the factory ROM ISP for first-time installation / rescue (`4348:55E0`, WebUSB) |

> **Safety boundary**: The two VBUS rails are not connected to each other, but the two hosts share a common ground (this is not an electrical isolator). TARGET cannot power the whole board on its own; every operation must keep CONTROL connected to power.

### 2. Flash partition layout and the atomic upgrade mechanism

The CH32V305RBT6's on-chip 128 KiB Flash is divided into three regions under the IAP architecture:

| Region | Start address | Size | Description |
|---|---|---|---|
| **Bootloader** | `0x08000000` | 16 KiB | Waits up to 1.5 seconds after power-on/reset for the CONTROL upgrade handshake, then boots the application after verifying the metadata |
| **Application** | `0x08004000` | 108 KiB | Unified firmware (automatically recognizes the modern FD21C protocol v1 and the legacy GoodFET protocol) |
| **Commit Meta** | `0x0801F000` | 4 KiB | Records the application length, CRC32, and the valid-commit marker |

**Why an interruption won't brick the board**
The CONTROL single-cable upgrade uses a `HELLO → BEGIN → WRITE (248 B/block) → COMMIT → RUN` state machine:
1. The `BEGIN` stage first erases the application valid marker, ensuring that an incompletely written image cannot be started by mistake;
2. In the `COMMIT` stage the chip recomputes the Flash CRC32 byte by byte and compares it against the length/checksum declared by the host tool, writing the commit marker only on an exact match;
3. If the transfer is interrupted or power is lost, after re-powering the device stays in bootloader mode; recovery only requires reconnecting CONTROL and upgrading again (there is no legacy automatic rollback).

### 3. The driver-free WebUSB channel and the protocol v1 frame structure

The "Device checkup and identity" panel does not require installing the CH341 system serial driver; it initializes the CH341A directly through browser WebUSB following the Linux `ch341.c` register sequence (read version → `SERIAL_INIT` → write the divisor/prescaler words → configure the 8N1 LCR → deassert DTR/RTS), then communicates using the **FD21C native protocol v1**:

```text
| Sync "FD" (2B) | Ver=1 (1B) | Kind (1B) | Seq (2B) | Cmd (1B) | Status (1B) | Len (2B) | Payload (0..256B) | CRC16 (2B) |
```

- **Checksum algorithm**: CRC16-CCITT-FALSE (initial value `0xFFFF`, polynomial `0x1021`, covering all bytes from `Ver..Payload`).
- **Baud negotiation**: The session starts at `115200 8N1`; after completing `INFO(0x01) → LINK_OPEN(0x31, non-zero nonce, 921600) → speed switch → LINK_CONFIRM(0x32)` it enters the `921600` high-speed session; on exit it sends `LINK_RELEASE(0x33)` to switch back to `115200` (if the release packet is lost, the firmware automatically falls back after 5 seconds of idle).
- **Read-only hardware identity**: `UID(0x18)` reads the chip's factory 96-bit read-only ESIG region (`0x1FFFF7E8/EC/F0`) directly and derives the unique serial number `FD21C-<24-hex-digit UID>`, which does not change when firmware is reflashed.
- **Hardware checkup**: A single session chains `INFO` (verifies the 144 MHz system clock and the 48 MHz USB clock), `PING(0x02)` (measures round-trip latency and byte echo), `STATE(0x03)` (reads the 24-byte status flags, `target_present`, `rx_errors`, `event_overflows`, `fault`), and `UID`; "Blink to find the board" calls `LEDS(0x30)` to blink the on-board ACT indicator 3 times.

---

## 2. Before you begin

1. **Browser requirement**: Desktop **Chrome** or **Edge** (Firefox / Safari do not support Web Serial or WebUSB).
2. **How to launch**: Must be opened over an **HTTPS site** or local **localhost**; **do not double-click `index.html` directly** (the browser will block `fetch` from loading the firmware manifest and will disable Web Crypto/WebUSB).
   ```bash
   cd firmware/revc4.6/web-flasher
   python3 -m http.server 8000
   # Open http://localhost:8000 in Chrome / Edge
   ```
3. **Driver notes**:
   - **CONTROL single-cable upgrade (Web Serial)**: The system must recognize the CH341 serial port (on macOS install the WCH `CH34xVCPDriver`; on Windows install `CH341SER`; the Linux kernel includes the `ch341` driver built in, and the current user must be added to the `dialout` group).
   - **First-time installation / rescue (TARGET ROM ISP)**: Driver-free on macOS/Linux (Linux needs udev permissions); on Windows, use Zadig to bind `WinUSB` to `4348:55E0` (the TARGET ISP device only — never touch CONTROL's CH341).
   - **Driver-free device checkup (WebUSB)**: No serial driver is needed, but before running it you must close any other terminal or CLI tool currently holding that serial port.
4. **Environment self-check**: After opening the page, first switch to the **"Diagnostics and guide"** tab and confirm that the three items "secure context / Web Serial / WebUSB" are all green and ready.

---

## 3. Step-by-step procedures

### Scenario A: First-time installation or brick rescue (writing the full 128 KiB image)

When to use: a brand-new blank board, a corrupted bootloader, or upgrading from legacy firmware without IAP (v0.6.0 and earlier).

1. **Connect both cables**: Using two data-capable USB-C cables, connect the board's **CONTROL** (power) and **TARGET** (flashing data) to the same computer at the same time.
2. **Enter the factory ROM ISP mode**:
   - Press and hold the **`BOOT`** button on the board;
   - Press and release the **`RESET`** button;
   - Release the **`BOOT`** button.
3. **Switch the web mode**: In the **"Firmware upgrade"** tab, click **"First-time installation / rescue (TARGET)"** and confirm that the firmware card shows `Full first-time install · SHA-256 matched`.
4. **Connect and verify the chip**: Click **"Connect device ↗"** and in the browser dialog select **`WCH USB ISP` (`4348:55E0`)**. After a successful connection, verify that the chip model is `CH32V305RBT6` and that the bootloader version and UID are read.
5. **Confirm and flash**: Check the board confirmation checkbox and click **"Flash and verify →"**. Wait for the progress bar to complete `erase → write → verify` in order (do not unplug the cable or close the tab during this time).
6. **Reset to boot**: After you see "Flash and verify complete", confirm that `BOOT` is released and **press `RESET` once** to boot the new firmware. From then on, everyday upgrades need only a single CONTROL cable.

---

### Scenario B: Everyday CONTROL single-cable upgrade (recommended)

When to use: the board already has the v0.7.0+ IAP bootloader and you need to upgrade the application firmware or flash a local debug `.bin`.

1. **Single-cable connection**: Connect only the **CONTROL** port to the computer with one USB-C cable (TARGET does not need to be connected); make sure no other serial tool is holding the port.
2. **Select the mode**: In the **"Firmware upgrade"** tab, keep the default **"CONTROL single-cable upgrade"**.
   - *To flash custom firmware*: Expand **"View firmware details / import local BIN"** and click **"Select a local .bin file"** (the web page automatically checks that the size is within `8 B ~ 108 KiB` and computes the SHA-256; you can click "Restore the official bundled firmware" at any time to switch back).
3. **Connect to the bootloader**: Click **"Connect device ↗"** and select the CH341 serial port.
   - The web page automatically sends a DTR pulse to reset the board into the bootloader (any running script disconnects immediately).
   - If it still prompts that it is waiting for the handshake after more than 2 seconds, **press the board's `RESET` once (do not press `BOOT`)**.
4. **Verify and write**: After a successful connection, check the confirmation box and click **"Flash and verify →"**. Once the device completes the Flash CRC32 verification and commits, it automatically sends the boot command.
5. **Closed-loop verification**: After a successful flash, click **"Go to device checkup to verify the new firmware →"** in the prompt box to jump to the checkup page and verify the new version number.

---

### Scenario C: Driver-free device checkup, copying the UID, and blink-to-find

When to use: out-of-box board verification, confirming the firmware version, registering the device's unique serial number, or physically locating one board among several plugged in on your desk.

1. Switch to the **"Device checkup and identity"** tab (if you just connected the serial port in the flashing area, disconnect it first).
2. Click **"Read identity and run one-click self-test"** and select **`CH341` (`1A86:5523`)** in the WebUSB dialog.
3. After about 1 second, the "device passport" on the right shows:
   - **Firmware version & hardware board** (for example `v0.8.0` / `RevC4.6`);
   - **96-bit chip UID** and the **derived device serial number** (click the **"Copy"** button on the right to copy it straight to the clipboard);
   - **Four self-test metrics**: `Clock (144 / 48 MHz ✓)`, `PING latency (ms)`, `TARGET VBUS (host attached / not attached)`, `Link error count (rx=0 · ovf=0)`.
4. **Physically locating one of multiple boards**: Click **"Blink to find the board (ACT)"** and select the corresponding CH341; the on-board ACT indicator blinks 3 times in a row.

---

## 4. Common troubleshooting

| Symptom | Common cause | What to do |
|---|---|---|
| After clicking connect, it shows "CONTROL bootloader not found" for a long time | ① The driver did not deliver the DTR reset pulse; ② the board does not yet have the IAP bootloader | ① Within 1.5 seconds of clicking connect, manually press `RESET` once (do not press `BOOT`); ② if it still fails, switch to **"First-time installation / rescue (TARGET)"** and flash the full image |
| During checkup it reports "device busy (NetworkError)" | A serial terminal, `fd21c-run`, or this page's flashing area is holding the CH341 | Close all terminals/GUIs holding the serial port, or click "Disconnect device" in this page's flashing area and retry |
| The WCH ISP device cannot be found in the first-time-installation dialog | ① ISP not entered correctly; ② the TARGET cable is charge-only; ③ WinUSB not bound on Windows | Confirm CONTROL is powered, swap in a data cable, and redo `BOOT → RESET → release BOOT`; on Windows use Zadig to bind WinUSB to `4348:55E0` |
| Checkup succeeds but shows "read (with warnings)" | The clock is not locked to 144/48 MHz, or `rx_errors` / `event_overflows` / `FAULT` are present | Expand the **"Operation log"** at the bottom, click **"Export log"**, and use `fd21c --port PORT status` to check the serial rate and wiring |
| Right after exiting checkup or an abnormal disconnect, the serial port cannot connect | `LINK_RELEASE` did not arrive and the firmware is still at 921600 baud | Wait **5 seconds** in silence for the firmware to fall back to 115200 automatically, or press `RESET` once |

> **Validation boundary note**: All 106 automated protocol and controller tests on the web client have passed; on macOS, the CH341 register handshake, UID read, and TARGET enumeration have been tested on real hardware. The DTR reset timing on real Windows hardware and the full in-browser upgrade flow on a real board are still recommended to be confirmed with one hardware regression before official external distribution.
