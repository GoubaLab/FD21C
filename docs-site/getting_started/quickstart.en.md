# 5-minute quick start
> **语言 / Language:** [中文](quickstart.md) · English

After connecting both the CONTROL and TARGET data cables and starting `web-control/server.py`, complete your first verification in the three steps below.

## Step 1: Select the serial port and run out-of-box acceptance

1. In the `CONTROL` drop-down at the top of the page, select the serial port labeled **`CH341 CONTROL port`**;
2. Go to **`02 Diagnostics & Identity`** on the left and click **`One-click out-of-box acceptance (generate UID acceptance report)`**;
3. The system runs `info`, `uid`, `status`, and `selftest` in sequence, showing the firmware version, the 144/48 MHz clocks, the 96-bit chip UID and the derived serial number, and generates a downloadable Markdown acceptance report.

You can also run this directly in a terminal:

```bash
python3 scripts/verify_board.py --port /dev/cu.wchusbserial10
```

## Step 2: Run your first USB device emulation

1. Go to **`03 Device emulation`** on the left;
2. Find **`CDC-ACM virtual serial loopback`** or **`HID keyboard · custom text`**, and click **`Start`**;
3. Switch to **`06 Logs & Requests`** → **`USB request events`**, and you can watch in real time the full sequence of `SET_ADDRESS`, `GET_DESCRIPTOR`, and `SET_CONFIGURATION` that the host under test issues;
4. Click the red **`Stop task`** at the top to end the emulation.

## Step 3: Complete your first round of USB fuzzing

1. Go to **`04 Fuzz workbench`** on the left;
2. In step 1, select **`HID keyboard`** (or first click **`One-click probe host-supported classes`** to scan which USB classes the target host supports);
3. In step 2, click **`Record baseline`** and wait for the status to change to **`Baseline ready`**;
4. In step 3, choose **`Quick smoke · 30 cases`** and click **`Run Fuzz`**;
5. While it runs, watch the **real-time dynamic coverage map** below grow case by case; when it finishes, click **`View project report →`** to export the Markdown / JSON project report.
