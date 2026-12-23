# USBProxy and legacy compatibility
> **语言 / Language:** [中文](usbproxy.md) · English

FD21C RevC4.6 uses a **unified firmware architecture**: a single `fd21c-revc4.6.bin` supports the modern FD21C protocol, the USBProxy transport-layer proxy, and the original GoodFET / MAXUSB clients at the same time, switching between them mutually exclusively at run time, with no need to reflash repeatedly.

## 1. USBProxy transport-layer proxy

Topology:

```text
Real USB device ──USB── Control computer (libusb) ──CONTROL/CH341── FD21C ──TARGET── Target host
```

- The real source device plugs into a separate USB port on the **control computer** (TARGET is a pure device port and cannot take the source device directly);
- It primarily targets **Full-Speed HID and low-data-rate Control / Interrupt / Bulk devices**;
- It automatically sets the configuration descriptor's power attributes to `self-powered`, `bMaxPower=1 (2mA)`, and automatically disconnects TARGET after the source device is hot-unplugged or the heartbeat times out.

## 2. Original GoodFET / MAXUSB compatibility

You can run legacy Facedancer 2.x / GoodFET scripts directly, with no changes to the upstream script source:

```bash
export GOODFET=/dev/cu.wchusbserial10
export BACKEND=goodfet
# run a legacy Facedancer script
```

> **Switching tip**: if an old client exits abnormally without sending `RELEASE`, stop the serial traffic and wait silently for **5 seconds** (or run `fd21c --port PORT recover` / press `RESET` once) to automatically restore the default protocol handshake.
