#!/usr/bin/env python3
"""Fixed-identity HID keyboard for FD21C RevC4.6 bring-up.

Run: fd21c-run --port PORT examples/hid_keyboard.py

Emulates a standard HID keyboard so any host (phone, PC, tablet) shows a
recognizable "keyboard connected" device instead of an anonymous vendor
device. From bring-up onward this is the single TARGET identity used for
phone/PC tests; do not swap it between attempts.

VID/PID are the upstream prototype laboratory identifiers (0x1209 is the
pid.codes test range), not a production USB identity allocation.
"""

import asyncio

from facedancer import main

from hid_common import ime_prefix, prepare_keyboard


async def type_greeting(device):
    """Type a short recognizable string once the host configures us."""

    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    await asyncio.sleep(1.0)
    await ime_prefix(device)
    while True:
        try:
            await device.type_string("fd21c ", duration=0.05)
        except Exception:
            # A detached/reconfigured TARGET must not end the emulation.
            pass
        await asyncio.sleep(2.0)


if __name__ == "__main__":
    emulated = prepare_keyboard()
    main(emulated, type_greeting(emulated))
