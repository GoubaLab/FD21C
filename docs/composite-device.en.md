# Composite device example: Bulk and HID on the same TARGET at once

> **语言 / Language:** [中文](composite-device.md) · English

`examples/composite_hid_bulk.py` is a complete device example you can hand directly to this board's modern Facedancer backend. It provides two independent interfaces under the same USB address and the same configuration, with no PCB change or firmware swap required:

|Interface|Endpoint|Behavior|
|---|---|---|
|0: vendor-specific|0x01 OUT, 0x81 IN, bulk, 64-byte max packet|echoes each USB packet received; supports short packets and zero-length packets|
|1: vendor-defined HID|0x02 OUT, 0x82 IN, interrupt, 64-byte report|input/output reports of 64 bytes each, no Report ID, no Feature report; echoes the latest report state|

The HID uses the vendor-defined Usage Page `0xFF00`; it is not a keyboard or mouse and produces no system keystrokes or cursor movement. The device declares self-powered, no remote wake, and a 2mA TARGET budget, consistent with the project's other examples; a declaration still cannot replace an actual board-level power measurement. The VID/PID is the project's experimental identifier and does not indicate an assigned production allocation.

## Running

Install this package's modern host tool as described in the software README, connect CONTROL to the computer running Facedancer, and connect TARGET to the test host. In the `firmware/revc4.6` directory, run:

```sh
fd21c-run --port PORT examples/composite_hid_bulk.py
```

Replace PORT with CONTROL's actual serial port. On Windows it may be COM4; on macOS it may be `/dev/cu.wchusbserialXXXX`. TARGET can connect to the same computer, but the test program should explicitly select the TARGET device; CONTROL still uses the CH341 serial driver.

On the TARGET host, bulk interface 0 can send and receive via libusb/PyUSB; HID interface 1 can use HIDAPI or the system HID interface. Drivers and permissions follow the system configuration; do not let the driver installed for the bulk interface override the entire composite device or CONTROL. The HIDAPI write interface usually requires sending a leading 0 as the "no Report ID" API placeholder, followed by the 64-byte report; the report on the USB wire itself is still 64 bytes.

Minimum acceptance: write one packet of test data to 0x01, then read it back from 0x81; send 64 bytes to the HID and read a 64-byte input report. The contents of the two interfaces must not intermix. Bulk echoes per packet and provides no cross-packet application protocol.

## Implemented HID behavior

- Interface-level GET_DESCRIPTOR: HID descriptor `wValue=0x2100`, Report descriptor `0x2200`, `wIndex=1`.
- GET_REPORT: Input `0x0100` and Output `0x0200`; the reply is truncated to wLength.
- SET_REPORT: Output `0x0200`, fixed at 64 bytes; it also updates the latest Input report and schedules an echo.
- GET_IDLE / SET_IDLE: report ID is 0, idle unit is 4ms. A value of 0 sends only when the data updates; a nonzero value resends the last input report on expiry. No new periodic report is queued during USB suspend or IN halt.
- Non-boot HID; GET_PROTOCOL/SET_PROTOCOL are not implemented. Requests with an unknown report ID, a Feature report, or a wrong interface/length are explicitly STALLed.
- Standard endpoint GET_STATUS and SET/CLEAR_FEATURE(ENDPOINT_HALT) have real backend behavior and parameter validation.

The HID is a finite-state example: while IN is busy, suspended, or halted, only the **latest** pending report is kept; writes are not accumulated without bound. When you need to preserve every message or a reliable byte stream, use the bulk interface and add sequence numbers/acknowledgments at the application layer. The HID's 1ms endpoint interval indicates a host scheduling request; it is not a guarantee of 1ms end-to-end latency for this board or the Python program, and idle scheduling is also affected by the computer and the serial round-trip.

If the HID OUT receives a non-64-byte packet, it halts that OUT endpoint; it can recover after CLEAR_FEATURE, and the bulk interface keeps working. A new OUT packet received while the bulk IN is already halted cannot be echoed, so the example halts the bulk OUT and discards the packet while the HID keeps running; after the test host clears the halt in both directions, it should begin a new application transaction and not blindly resend data whose earlier delivery is uncertain.

A bus reset, a repeated SET_CONFIGURATION (including re-selecting configuration 1), configuration 0, or loss of TARGET VBUS all clear the Input/Output reports, the idle setting, and the pending flags; reconnecting does not replay leftovers from the old session. USB suspend preserves the report state but stops timed sending, and resumes from the current state after recovery.

## Digital verification and hardware scope

`tests/test_composite_device.py` runs the example's actual handlers directly, integrated through the real Facedancer backend, the unified protocol, and the production C runtime/core; the only stand-ins are the UART/USB physical layer and a controllable clock. It covers enumeration, the 64-byte configuration descriptor and both interfaces, the HID descriptor, address/configuration, concurrent echo on both interfaces, control reports, the idle period, STALL and recovery, halt isolation, suspend, and reset/configuration/VBUS cleanup.

```sh
python -m pytest -q tests/test_composite_device.py
```

RevC4.6 hardware enumeration and Windows/macOS/Linux driver testing have not yet been done, and no real latency or throughput has been measured. The next bench verification should record the binding of the two interfaces, the actual HIDAPI report format, both Type-C orientations, data validation, clear-halt, configuration/VBUS reconnection, and the results of prolonged simultaneous transfer.
