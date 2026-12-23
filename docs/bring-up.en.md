# RevC4.6 first-prototype acceptance

> **语言 / Language:** [中文](bring-up.md) · English

This document is a set of bench steps to be performed, not a hardware acceptance report that has already passed.

## Known real-board pitfalls (measured on the first board 2026-11-19, fixed)

Read this section before touching any USB endpoint or control-transfer code. Testing on the first board hit two of them, both of which make the host repeatedly bus-reset and keep `setup` at 0 in the log:

1. **Do not use the SETUP endpoint number or `RX_LEN` as an acceptance condition.** In the SETUP interrupt, this SIE reports the `INT_ST` endpoint field as 2 (EP2 is never configured), and `RX_LEN` should not be used as a "must equal 8" criterion either. Gating on `ep == 0` or `length == 8` silently discards all control transfers. SETUP can appear only on the default control pipe, so judging by the token is enough.
2. **EP0 sends must be loaded directly.** The approach that relies on "set NAK in software → wait for the `USBFS_UIE_DEV_NAK` interrupt → then write the EP0 DMA" never receives that interrupt on the real board, and the status stage of `SET_ADDRESS` times out directly (`EP0 USB ACK timeout`). Instead, write `UEP0_DMA`/`UEP0_TX_LEN` directly and then set `T_RES_ACK`, consistent with WCH's official example.

Normal enumeration should show `SET_ADDRESS → GET_DESCRIPTOR(device/config) → SET_CONFIGURATION` in order. If you see only `usb.reset`/`usb.suspend` and the `setup` count does not increase, check the two points above first; the instrumentation and the measured raw data are in `logs/bringup-20261119/bringup-record.md`.

1. Against the RevC4.6 assembly drawing, confirm that U1 is CH32V305RBT6 and Y2 is an 8MHz 5032, measure the CONTROL input and the nominal 3.45V supply, and connect the computer only after confirming there is no short. Power tolerance, output ripple, and transients still follow the ELECTRICAL_REVIEW in the hardware release package.
2. Connect CONTROL to the computer for power; connect TARGET to the flashing computer. Hold BOOT → press/release RESET → release BOOT, then download `fd21c-revc4.6-v0.7.1-install.bin` via the web page's "first install / rescue" or a WCH USB ISP tool that supports CH32V305, into user Flash at zero offset. Keep the tool's success/verification log; release BOOT and press RESET to run. Use this vendor ROM flow even when user Flash is empty.
3. After waiting about 1.5 s, use `fd21c list` to locate the CONTROL serial port. Run `fd21c --port PORT info`: identity FD21, PCB RevC4.6, CPU144000000, USB48000000, Flash128, RAM32, firmware 0.7.1; then `selftest` should pass. This check only proves the serial handshake, PING, and the firmware-reported status.
4. `status` checks that CONTROL is configured and not asleep, and that target_present changes accordingly when TARGET is plugged and unplugged. Run `fd21c-run --port PORT examples/bulk_loopback.py`, then run `python examples/verify_loopback.py` on the TARGET host. Record the operating-system enumeration, descriptors, address, 64/65/128/256-byte control data, and cross-packet bulk integrity.
5. Test both Type-C orientations of TARGET, cable swaps, hotplug, USB bus reset, and at least 50 consecutive enumerations. After testing, check the serial error and event-overflow counts. Use a USB analyzer to confirm that SET_ADDRESS takes effect only after the status IN ACK, and that SETUP/DATA0, the DATA1 start of the data stage, ZLP/short packets, and HALT recovery are correct.
6. Run the upstream `minimal.py` and read its vendor descriptors/control requests and bulk IN from TARGET; this step measures whether a real IN-NAK interrupt drives the Facedancer callback as expected. You also need to verify that, after the first EP0 IN NAK loads the staged response into DMA, the host's retry gets an ACK, and how a new SETUP is handled during INT_BUSY; these behaviors are designed from the chip manual and have not yet been measured on the bus. During testing, a software-simulated success must not be counted as a hardware success.
7. Issue no USB command for more than 5 s and confirm that TARGET disconnects; rerun the script to re-enumerate. When the script exits/throws, the serial cable is disconnected, or TARGET VBUS changes before CONTROL, confirm that no stale data or wrong address keeps operating.
8. Suspend the USB port that CONTROL is on: TARGET should disconnect, both LEDs should go dark, and the CPU should enter STOP; after resume, 144MHz/the serial port should recover and TARGET should re-enumerate. Measure the unconfigured/configured and suspend currents separately. In particular, verify the whole-board unconfigured 100mA and suspend 2.5mA budgets; the firmware implementing STOP does not mean the whole-board current already meets the target.
9. Run continuous bidirectional transfer for 30 minutes, checking the data checksum, serial overflow, and receive flow control. Use a logic analyzer to confirm that TEN# high stops CH341 from sending to the MCU and that RDY# throttles the MCU's sending; the actual tolerance and driver behavior at baud 921600 must be measured.
10. If the normal serial port is unresponsive, use 115200 to diagnose an HSE fault. Do not mask an unlocked PLL by modifying the INFO return value. Prefer measuring frequency through debug registers/USB SOF and a suitable active probe, avoiding a plain high-capacitance probe that directly loads the crystal and causes a misreading.

An ordinary WCH-LinkE's 3V3/5V are outputs and must not connect to this board's nominal-3.45V TP4. For debugging, connect compatible DIO, CLK, GND, and optional NRST; TP4 is for measurement only or for a compatible probe that has an independent voltage-reference input. The two ports share ground and provide no electrical isolation.

The test record should preserve: PCB version/serial number, the firmware BIN's SHA256, the Facedancer commit, the host OS/driver, cables, the flashing log, INFO/STATE, USB captures, and power/clock measurements. For any failure, preserve the reproduction steps before fixing the firmware; do not swap components or modify frozen hardware files to hide the discrepancy.

## v0.7.1 CONTROL upgrade hardware acceptance

1. First record the SHA256 of the full first-install BIN, the ROM ISP log, and the power-on INFO, then disconnect TARGET, keeping only a single data cable from CONTROL to the computer. Do not flash a standalone app BIN from ROM at the zero address.
2. In desktop Chrome/Edge, open the local or HTTPS page and choose the CONTROL single-wire upgrade; record the CH341 driver, serial open/DTR polarity, the NRST pulse, and the HELLO result. If DTR fails, press RESET and confirm that BOOT is not needed. Check the actual flow control of PB13 RDY#/PB14 TEN# during erase/write and in the returned packets.
3. Flash the app BIN specified by the web page manifest, and verify the write offset, the device-side CRC, and the COMMIT and RUN results; after auto-start, rerun INFO/selftest and TARGET enumeration. If the RUN confirmation is lost but COMMIT has succeeded, the committed application should run after RESET.
4. Interrupt CONTROL power during erase, mid-write, and before commit respectively, then reconnect and recover through CONTROL. With no valid application, it should remain in download mode; it must not start partially written data, and it does not promise rollback to the old version. The power-loss simulation only proves the software sequence; hardware testing must cover voltage sag and the chip's Flash behavior.
5. Verify CONTROL suspend/resume, cable swaps, both insertion orientations, the driver refusing DTR, and reconnection after a busy serial port and after a timeout; perform acceptance of the first install and subsequent upgrades separately on the target operating system. When the downloader is corrupted, use the TARGET ROM ISP for a full rescue.

## v0.2.0 USBProxy hardware-acceptance additions

- First choose a HID device that definitely runs at 12Mbps, and record the source device's speed, VID/PID, serial number, and descriptors; low-speed keyboards/mice being rejected is a current scope limitation and must not be bypassed by forcibly changing the speed field.
- Use dry-run to verify the device and the normalized power/remote-wake declarations, then start the proxy; record the target's full enumeration, the HID report descriptor, GET/SET_REPORT, IDLE/PROTOCOL, and the input/output reports.
- Produce a report again after several seconds of no input, and confirm that the wait after a single NAK does not deadlock; record input latency and USB errors, with no promise of gaming-grade real-time performance.
- Check source-device removal, target hotplug, CONTROL loss, SIGINT exit, configuration 0, bus reset, source STALL, and CLEAR_HALT consistency on both sides; after exit, check the occupied interface and the recovery of the system driver.
- For a selected low-data-rate vendor/bulk device, test 0/1/63/64-byte and cross-packet transfers; on an upstream-device OUT timeout or short write, confirm that commands with side effects are not resent and that TARGET explicitly disconnects.
- Build an actual compatibility list for Linux/macOS/Windows separately; do not infer from cross-platform Python code that the driver can access all devices.

These items are all bench steps to be performed. The combined production C + Python simulation test uses a virtual source device and cannot serve as the hardware-acceptance record above.

## v0.4.0 unified-firmware hardware-acceptance additions

1. Flash only `fd21c-revc4.6.bin` and record the SHA256. It starts by default at 115200, CPU144MHz. Confirm that the new host tool's INFO features include bit7 and that the actual serial port is 921600 after the handshake; a normal exit returns to 115200.
2. Without resetting or reflashing, run the original 2.9 storage script → the modern bulk example → an early original keyboard script → USBProxy, repeating at least 10 rounds; record enumeration, read/write, exit, TARGET detachment, and reattachment each time.
3. Use a logic analyzer to verify that the speed switch happens only after the last stop bit of the LINK_OPEN ACK ends, the 50ms host wait window, and that CONFIRM completes within 1 s. Verify ACK backpressure, dropped confirmations, and driver speed-switch failure; after a failure, no USB change command may be executed.
4. After force-quitting the modern/old tools, keep CONTROL idle for at least 5 s, then start the original old script. Test the behavior where reopening immediately triggers the original 2 s timeout; you cannot claim that an abnormal exit switches over with no wait. Record the real DTR pulse, and do not equate a serial open/close with an MCU reset.
5. Verify the old tool's original storage 512-byte cross-packet read/write and the original keyboard reports, see legacy-compatibility.md; use a dedicated test image for the real disk. Preserve, item by item, both Type-C orientations, reset, configuration 0, STALL/CLEAR_HALT, USB/serial backpressure, and CONTROL suspend/resume.
6. After the board has been idle for 30 s, open the original script, then run the old script twice in a row, and check whether the CH341/driver caches multiple startup announcements and misaligns the responses; the digital model does not simulate all USB serial driver caching.
7. CONTROL suspend/resume rebuilds the default protocol session, and the application should reconnect and re-enumerate. On an HSE fault, it should stop at 115200 and refuse high speed and TARGET attachment. Digital testing cannot replace these electrical, driver, and scheduling measurements.

## v0.6 acceptance additions

- Run a script with `fd21c-run --port PORT --log test.jsonl SCRIPT` and check the enumeration SETUP and the IN submit/complete fields; send requests with no handler and deliberate STALL requests, and confirm the hints are not conflated.
- Separately simulate a handler exception, a CONTROL cable disconnect, and a process force-quit, and check that TARGET ultimately disconnects; after closing other tools, run `fd21c --port PORT recover` and verify that the new session can re-enumerate and that the previous round's write operations were not resent automatically.
- Enable the original `--log` and the new `--request-log` on USBProxy at the same time, and test a real full-speed HID, source-device removal, and interface release after stopping; record the OS, the serial rate, the log storage location, and latency. Logging uses synchronous bounded writes, so the actual storage speed affects processing latency.
- Repeatedly switch between the original GoodFET scripts and the modern USBProxy, verifying that only one BIN is flashed. The new request log does not cover the old tools' internal transactions, and the old tools can use their own log.

The above are real-board acceptance steps to be performed, not results already obtained this round.

## v0.5 acceptance additions

1. On the same board, computer, driver, and cable, run the CONTROL benchmark for 921600/1.5M/2M separately, at least three independent batches each, and record percentiles, the UART error count, and the BIN hash. At 2M, confirm RDY#/TEN# flow control, not just the configured value shown by INFO.
2. Separately measure the end-to-end throughput/latency of the TARGET bulk loopback and a real full-speed HID proxy, including multi-endpoint concurrency, USB reset, STALL, and long-term bidirectional send/receive. The CONTROL PING result cannot substitute for this.
3. Repeatedly switch between the original old script → the 2M modern tool → the old script, and check the last stop bit of the ACK and the 50ms speed-switch wait; a normal exit restores 115200 by default. On an error flow or unsupported driver, application commands must not be replayed automatically.
4. For the composite HID+bulk example, check both interfaces' enumeration, the HID report descriptor/GET_REPORT/SET_REPORT/IDLE, HID input/output, and the bulk 64-byte round trip; verify both insertion orientations, USB reset, and that old data does not leak after configuration 0. On Windows, the HID interface usually uses the system class driver, and whether the vendor bulk interface installs WinUSB/libusb depends on the host configuration; you cannot replace the entire composite device's driver all at once.
