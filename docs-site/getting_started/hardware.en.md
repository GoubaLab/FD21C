# Hardware overview and dual-port wiring
> **语言 / Language:** [中文](hardware.md) · English

FD21C RevC4.6 uses a dual USB Type-C isolated architecture, with the two ports handling **control and power (CONTROL)** and **target device emulation (TARGET)** respectively.

## Hardware specifications

| Item | Specification |
|---|---|
| Main controller | WCH **CH32V305RBT6** (RISC-V, 144 MHz core clock, USB OTG_FS clock 48 MHz) |
| Control bridge | **CH341** USB-to-serial (default communication rate 921600 bps, supports DTR reset to enter IAP) |
| USB capability | USB 2.0 Full-Speed (12 Mbps), supports up to 7 hardware endpoints (Control / Bulk / Interrupt) |
| Unique identity | Factory-programmed 96-bit chip UID, deriving a unique serial number `FD21C-<24-hex-digits>` |
| Status indicators | `PWR` power/online LED, `ACT` activity LED (supports diagnostic commands and WebUSB blink-to-locate) |
| Physical buttons | `BOOT` (near the CONTROL port), `RESET` (near the TARGET port) |

## Dual-port wiring

| Port | Location marker | Connects to | Role |
|---|---|---|---|
| **CONTROL** | Near the `BOOT` button | **Work computer** (macOS / Windows / Linux) | Powers the whole board at 5V, sends control commands, streams back logs and USB captures in real time, single-wire IAP update |
| **TARGET** | Near the `RESET` button | **Target host under test (DUT)** (test computer, virtual machine, dev board, car head unit, phone OTG) | Emulates a USB peripheral to communicate with the host under test; also used for WCH ROM USB ISP during first-time installation/rescue |

> **Note (hardware boundaries)**:
> 1. The TARGET port is a **pure USB Device port** (it does not output 5V VBUS), so it cannot act as a USB Host to enumerate external devices, nor can it be switched in software into a pass-through data-cable mode.
> 2. The hardware supports Full-Speed Bulk / Interrupt / Control transfers; it does not include High-Speed / SuperSpeed or Isochronous transfers.
> 3. When fuzzing with malformed descriptors, always connect TARGET to a test host that you can reboot or re-plug to recover at any time.
