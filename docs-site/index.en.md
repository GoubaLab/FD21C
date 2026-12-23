# FD21C RevC4.6 Official Documentation
> **语言 / Language:** [中文](index.md) · English

**FD21C RevC4.6** is a desktop-class **USB device emulation, protocol fuzzing, and USBProxy engineering bench** built on **CH32V305RBT6 (144 MHz RISC-V)** and **CH341**. It is fully compatible with the modern Python Facedancer ecosystem and the classic GoodFET/MAXUSB workflow, and it ships with a built-in local single-page Web console and a driver-free firmware updater.

> **Tip**: This documentation uses the standard Sphinx + ReadTheDocs structure (`.readthedocs.yaml` + `docs-site/`). You can push it straight to GitHub and publish to ReadTheDocs in one click, and you can also open `docs-site/preview/index.html` directly for local offline browsing.

## Capabilities at a glance

| Module | Key features | Typical use |
|---|---|---|
| **Device-side USB emulation** | HID keyboard/mouse, MSC flash drive, CDC-ACM virtual serial port, Bulk loopback, composite device, GPS NMEA, FTDI, HackRF | Driver validation, input automation, protocol prototyping |
| **USB protocol fuzz workbench** | Precise per-occurrence Stage mutation, field/structure/grammar/protocol models, host-class probing, interactive Stage editor, dynamic coverage map, Kitty-style report | Robustness testing of the OS USB stack and class drivers |
| **USBProxy and legacy compatibility** | Transport-layer USB proxy (libusb → TARGET), original GoodFET / MAXUSB clients coexisting in a single firmware | USB traffic observation, filtering, and legacy script migration |
| **Web console and firmware maintenance** | Eight all-in-one views, one-click UID out-of-box acceptance, single-wire Web Serial update, WebUSB ISP rescue and driver-free health check | Production-line delivery, day-to-day lab operation, and firmware maintenance |

```{toctree}
:maxdepth: 2
:caption: Getting Started

getting_started/hardware
getting_started/setup
getting_started/quickstart
```

```{toctree}
:maxdepth: 2
:caption: User Guides

guides/web_console
guides/device_emulation
guides/usb_fuzzing
guides/usbproxy
```

```{toctree}
:maxdepth: 2
:caption: Developer Guide

developer/writing_scripts
developer/hid_and_automation
developer/web_and_fuzz_extension
```

```{toctree}
:maxdepth: 2
:caption: Reference

reference/cli_and_api
reference/protocol_and_faq
```
