# Environment startup and firmware update
> **语言 / Language:** [中文](setup.md) · English

FD21C RevC4.6 ships as offline delivery packages for macOS and Windows x64, and supports two firmware update methods: routine single-wire updates and first-time recovery.

## 1. Start the local console

- **macOS**: In the `FD21C-RevC4.6-macOS` directory, run `web-control/server.py` from within the virtual environment, then open the local console address in your browser.
- **Windows**: In the `FD21C-RevC4.6-Windows-x64` directory, run `web-control/server.py` using the bundled Python, then open the local console address in your browser.
- By default the service binds only to the loopback address, to prevent unauthorized external access.

## 2. Routine single-wire update over CONTROL (recommended)

1. Keep the **CONTROL** port connected to the computer, and confirm that the task status in the top-right corner of the console reads **Idle**;
2. Open **`08 Firmware update`** on the left and choose the **`CONTROL single-wire update`** mode;
3. Select a firmware image from the list (it automatically scans the local build directory and `Binaries/`), or click **`Import local .bin`**;
4. Click **`Connect device`** → **`Flash and verify`**; verification and reboot complete automatically.

## 3. TARGET first-time installation and recovery

1. Connect CONTROL to power and TARGET to the computer, then hold `BOOT` and press `RESET` once to enter the chip's factory USB ISP mode;
2. Complete the write in the browser under **`08 Firmware update → TARGET first-time install / rescue`**, or use the bundled `scripts/isp_flash.py` tool;
3. When done, release `BOOT` and press `RESET` once more to boot the normal firmware.
