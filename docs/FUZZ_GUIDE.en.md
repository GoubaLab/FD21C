# FD21C RevC4.6 USB fuzzing hands-on guide for beginners

> **语言 / Language:** [中文](FUZZ_GUIDE.md) · English

This guide is for beginners encountering USB fuzzing for the first time, and also includes Stage customization and troubleshooting notes for advanced users. Follow the steps and in 5 minutes you can finish your first round of professional USB protocol fuzzing and get a Kitty-style project report.

---

## 1. First, understand: what are we testing, and how do we wire it up?

FD21C's USB fuzzing is **device-side fuzzing**: the board pretends to be a USB peripheral (such as a keyboard, flash drive, serial port, or generic bulk device) and deliberately sends malformed, out-of-bounds, or unexpected descriptors/protocol packets during enumeration or communication, in order to test whether the **operating-system USB protocol stack and class drivers of the TARGET host** are robust (whether they reject, loop on retries, lose power, or hang).

### Wiring (the two-port split)

| Port | Where it connects | Role |
|---|---|---|
| **CONTROL port** (near the `BOOT` button) | Your **work computer** (running `web-control`) | Supplies power, issues test commands, and returns logs and live captures |
| **TARGET port** (near the `RESET` button) | **A disposable test machine** (such as a test machine, VM passthrough, dev board, in-car system/phone, etc.) | The device under test (DUT); never plug it into your main machine where you are writing important documents |

> **Safety reminder**: Malformed descriptors or malformed SCSI/MSC responses may hang the target host's USB controller, disconnect it, or even cause a kernel panic. Be sure that what TARGET connects to is a test subject you can restart or reconnect to recover at any time.

---

## 2. Zero-to-running in 5 minutes (web console)

1. **Start the console and select the serial port**:
   - In the top `CONTROL` dropdown, select the serial port that shows the `CH341 CONTROL port` hint;
   - Click **`04 Fuzz workbench`** in the left navigation.
2. **Step 1: Choose the test target**
   - Click one of the 5 target cards directly (it will auto-match or pop up a new-project form):
     - **HID keyboard**: Tests the host's HID driver and Report Descriptor parser (the safest; recommended as a beginner's first test);
     - **MSC flash drive**: Tests the host's mass storage (BOT) and SCSI parser (the most likely to trigger deep driver logic);
     - **CDC serial port**: Tests virtual serial port (CDC-ACM) enumeration and class requests;
     - **Vendor generic**: Tests the operating system's lowest-level USB Core enumeration state machine (no upper-layer class driver is loaded);
     - **UAS + CDL (experimental)**: UAS mass storage + SCSI CDL length mutation, specifically covering CVE-2026-98232; MSC (BOT) cannot reach this path.
### UAS + CDL special case (CVE-2026-98232)

- **Why this needs its own base device**: The MSC baseline uses BOT (protocol 0x50), `usb-storage` forces `skip_vpd_pages` / `no_report_opcodes`, and `scsi_cdl_check()` returns before any command is sent; this vulnerability requires UAS (protocol 0x62) + SPC-5 + VPD 0x89 + RSOC CDLP=1 + MODE SENSE 0x0a/0xf2.
- **Test cases**:
  - `cdl-wrap-6-55/0/255`, `cdl-wrap-10-51`: MODE SENSE length wraparound and block descriptor boundaries;
  - `cdl-length-ffff`: a length that is valid but larger than the 64-byte buffer, also out of bounds;
  - `mode-subpage-05`: a benign control with the wrong subpage;
  - `inq-version-3/5`, `vpd-89-off`, `rsoc-cdlp-0`, `rsoc-unsupported`: negative controls that remove one gate at a time, and must not produce a leak.
- **Hit criterion**: When the device receives the 64-byte stack returned by MODE SELECT, it prints `[UAS-FUZZ] LEAK case=... hex=...`, and the fuzz runner records it to `hits.json` (`signature=usb2shell-leak`). **You cannot rely on host liveness alone**: this vulnerability is an FPAC oops in the scanning worker, the target host stays alive, and the liveness probe will not flag a crash.
- For the full root chain (KASLR → redirection → forged structures → unplug callback), see [usb2shell-root-chain.md](usb2shell-root-chain.md).

3. **Step 2: Record a baseline (must be done once)**
   - Click **`Record baseline`** to have the board enumerate once on the target host as a normal device (about 8–20 seconds);
   - After the status changes to **`Baseline ready`**, the system automatically extracts the target host's real enumeration interaction stages (the Stage sequence).
4. **Step 3: Choose the test intensity and start**
   - Based on your available time, pick one of the 3 levels directly (you normally never need to expand "Advanced parameters"):
     - **Quick smoke · 30 cases** (about 2 minutes): cross-stage round-robin scheduling that quickly sweeps all key descriptor fields;
     - **Standard depth · 120 cases** (about 8 minutes): comprehensive coverage of descriptor boundary values, bit flips, and class protocols;
     - **Extreme stress · 400 cases**: deep-boundary, structural-malformation, and protocol-anomaly stress testing.
   - Click **`Run Fuzz`**; the configuration area collapses automatically and you enter the live monitoring view.

---

## 3. The three mutation modes compared (advanced parameters)

Normally, keeping the default **`stage`** mode is enough. If you want to understand the options under "Advanced parameters (expert mode)" in depth, see this table:

| Mode | How it works | When to use |
|---|---|---|
| **`stage` (recommended)** | Follows the umap2/Kitty approach: extracts from the baseline trace each stage the host actually requests and its occurrence count (such as the 1st `device_descriptor` or the 2nd `configuration_descriptor`), mutates only that specified occurrence while keeping the rest valid, and has built-in cross-stage round-robin scheduling | Most target-host testing; highest precision and fastest coverage |
| **`model`** | A field/structure/grammar/protocol model based on the descriptor object tree (including BOS, Device Qualifier, UTF-16LE, HID Grammar, and MSC CSW/SCSI mutations) | Does not depend on baseline recording; directly targets structural malformations and protocol boundaries |
| **`legacy`** | A classic fixed 15-case quick regression set | Verifies that the basic link between the board and the host is sound |

Meanings of the other advanced parameters:
- **Random seed (`seed`)**: A fixed seed reproduces the same batch of random mutation values 100% of the time;
- **Per-stage count cap (`count_cap`)**: Mutate at most the first N occurrences of the same stage (default `2`, matching `umap2 --count`);
- **Liveness probe interval (`probe_every`)**: Default `1` (after every case, automatically replay a normal device once to check whether the host is still alive; set to `0` to disable the probe for speed, but then you cannot attribute a host hang precisely as soon as it happens).

---

## 4. How to read the "live dynamic coverage map"

While running, the **live dynamic coverage map** at the bottom of the page refreshes in real time with each test case:

- **Four live KPIs at the top**: Show `cases executed`, `protocol nodes covered`, `fields covered`, and `current focus` in real time.
- **Dynamic protocol tree**:
  - The trunk is the USB descriptor topology (`device → config → iface0 → ep1`, `string0..3`, `hid_report`, etc.);
  - Each time a field is tested, the corresponding **field leaf node** grows on the tree automatically (such as `.bcdUSB`, `.bMaxPacketSize0`, `.wTotalLength`);
  - **Color meanings**: a blue breathing pulse = executing; green = the host completed `SET_CONFIGURATION` normally; yellow = the host rejected, or a retry/warning signature appeared; red = the host probe declared it dead, or VBUS lost power.
- **Interactive linkage**:
  - Click any node or field leaf on the tree → the results table above is filtered automatically;
  - Click a **per-case timeline block** at the bottom, or any row in the results table → expand that case's `SETUP → actual sent bytes` and `stderr` directly, with one-click copy or download of the raw `.jsonl` trace.

---

## 5. Advanced usage: viewing and customizing the Stage sequence

Click **`View / edit Stage`** in Step 2 to open the interactive Stage editor:

- **Table view**:
  - Check/uncheck **`Enable`** to decide which stages participate in mutation (such as testing only `configuration_descriptor` or only `scsi_inquiry`);
  - Change **`occurrence (occ)`** to precisely control which occurrence of the request is mutated;
  - In **`Field filter`**, enter comma-separated field names (for example `bcdUSB,bMaxPacketSize0`); leaving it empty means all fields of that stage;
  - Use `↑ / ↓ / ×` or **`+ Add Stage`** to freely adjust the test order.
- **JSON source mode**: Click **`Toggle JSON source`** to edit/paste the JSON configuration directly.
- Clicking **`Save Stage`** writes to `stages.json` in the project directory and takes effect the next time you run `stage` mode; you can click **`Reset from baseline`** at any time to restore the original baseline.

---

## 6. How to read the Kitty-style project report

Whether or not this round triggers a crash, a complete report (`report.json` + `report.md`) is generated automatically at the end of every round. Click **`View project report →`** or **`05 Reports and Crashes`** on the left to load it automatically:

1. **Conclusion banner**: see at a glance `PASS` (all passed, host alive) or `FAIL` (a host hang/crash was found);
2. **Four core KPIs**: total cases and normal enumeration rate, targets/fields covered, crash/anomaly signature count, and enumeration time (min / avg / max);
3. **Protocol target / Stage coverage matrix**: per target, lists how many cases each stage tested, how many fields were covered, and the pass/reject/crash distribution;
4. **Crash evidence and replay command**: if a hang is triggered, it lists the last bytes on the wire before silence, the signature type, and a one-click replay command;
5. **One-click export**: supports **Export Markdown** (for archiving/submitting reports) and **Export JSON** (for downstream automated analysis).

---

## 7. Common errors and troubleshooting FAQ

- **Error: `Pre-check failed: the TARGET host is not currently enumerating`**
  - Confirm the TARGET cable is a data cable (not charge-only) and that the target host is awake and unlocked;
  - If the previous round already knocked out the target machine's USB port, unplug and replug the TARGET cable once, or restart the target machine, then retry.
- **Error: `A task is already holding CONTROL`**
  - Click **`Stop task`** in the top-right corner of the page, wait 2–5 seconds for the serial port to be released, then continue; if needed, go to `02 Diagnostics and identity` and click **`Recover link`**.
- **What if I don't know which USB peripherals the target host supports?**
  - In **`04 Fuzz workbench` → Step 1**, click **`One-click probe of host-supported classes`** (matching `umap2scan`); the board automatically polls HID / MSC / CDC / Vendor, and when probing is done you can click a green chip to set it as the test target.
- **What if the host hangs midway through a large run (e.g. 400 cases), or I stopped it manually?**
  - After recovering the target host, select that run in the run-history dropdown and click **`Resume from checkpoint`**; it continues directly from the next unfinished case without losing existing progress;
  - To reproduce a single anomaly or crash case on its own, open that case's details or go to **`05 Reports and Crashes`** and click **`Replay this case`** / **`One-click replay this case`** for a precise single-case replay.
- **How do I tell whether a crash is a real problem or a false positive?**
  - This tool uses a "baseline liveness probe" criterion (similar to umap2's victim heartbeat): only when, after an anomalous case, **even a normal baseline device can no longer be enumerated by the host** (or TARGET VBUS loses power) is it registered as a crash; being merely rejected/reset by the host is normal defense and is not falsely reported as a crash.
  - Once you have a crash, use the report's **`One-click replay this case`** or the CLI replay command to run that case alone, and combine it with the target host's system logs (Linux `dmesg` / macOS Console / Windows Event Viewer) for final root-cause confirmation.
