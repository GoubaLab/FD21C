#!/usr/bin/env python3
"""HID keyboard that types "hello world" on FD21C RevC4.6.

Run: fd21c-run --port PORT examples/hid_hello_world.py

Uses the fixed TARGET identity and the board-verified HID fixes from
hid_common. Text and repeat interval come from FD21C_TEXT / FD21C_INTERVAL.
"""

import asyncio
import os

from facedancer import main

from hid_common import ime_prefix, prepare_keyboard


DEFAULT_TEXT = "hello world "
DEFAULT_INTERVAL_S = 5.0


async def type_hello_world(device):
    text = os.environ.get("FD21C_TEXT", DEFAULT_TEXT)
    interval = float(os.environ.get("FD21C_INTERVAL", DEFAULT_INTERVAL_S))

    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    await asyncio.sleep(1.0)
    await ime_prefix(device)

    while True:
        try:
            await device.type_string(text, duration=0.05)
        except Exception:
            # A detached/reconfigured TARGET must not end the emulation.
            pass
        await asyncio.sleep(interval)


if __name__ == "__main__":
    emulated = prepare_keyboard()
    main(emulated, type_hello_world(emulated))
