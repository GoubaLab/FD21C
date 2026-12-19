#!/usr/bin/env python3
"""Run on TARGET's computer while bulk_loopback.py runs on CONTROL's computer.

Requires pyusb + OS libusb driver/backend. This is a real-hardware acceptance
test; it was not executed against a PCB in this software-only release.
"""

import argparse
import usb.core
import usb.util

MAX_PACKET = 64


def read_exactly(dev, size):
    """Collect `size` bytes without asking for exactly one max packet.

    macOS/libusb does not complete a bulk IN URB whose length equals the
    endpoint max packet size (64) when the device answers with a full packet;
    the same transfer completes immediately when the buffer is larger. Reading
    with a bigger buffer avoids that host-side stall without changing what the
    device is asked to send.
    """

    buffer_size = size + 1 if size % MAX_PACKET == 0 else size
    received = bytearray()
    while len(received) < size:
        chunk=dev.read(0x81, max(buffer_size, MAX_PACKET), timeout=5000)
        if not chunk: raise RuntimeError("Empty USB response")
        received.extend(chunk)
    return bytes(received)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--vid", type=lambda value: int(value, 0), default=0x1209)
    parser.add_argument("--pid", type=lambda value: int(value, 0), default=0x0001)
    args = parser.parse_args()
    devices = list(usb.core.find(idVendor=args.vid, idProduct=args.pid, find_all=True))
    if len(devices) != 1:
        parser.error(f"Expected exactly one loopback device, found {len(devices)}")
    dev = devices[0]
    try:
        # Verify the application identity before sending any data.
        identity = bytes(dev.ctrl_transfer(0xC0, 0x40, 0, 0, 128, timeout=2000))
        if identity != b"FD21C RevC4.6 / Facedancer / full-speed":
            raise RuntimeError("Selected TARGET is not the FD21C loopback application")
        dev.set_configuration()
        for size in (1, 63, 64, 65, 127, 128, 255):
            payload = bytes((n * 17 + size) & 255 for n in range(size))
            # USB OUT NAK backpressure is expected while CONTROL services events.
            dev.write(0x01, payload, timeout=5000)
            if read_exactly(dev, size) != payload: raise RuntimeError(f"Bulk mismatch at {size} bytes")
            dev.ctrl_transfer(0x40, 0x41, 0, 0, payload, timeout=5000)
            echoed = bytes(dev.ctrl_transfer(0xC0, 0x42, 0, 0, size + 64, timeout=5000))
            if echoed != payload: raise RuntimeError(f"Control mismatch at {size} bytes")
            print(f"PASS {size} bytes: bulk + control")
    finally:
        usb.util.dispose_resources(dev)


if __name__ == "__main__":
    main()
