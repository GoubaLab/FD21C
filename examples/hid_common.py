#!/usr/bin/env python3
"""Board-verified fixes shared by the FD21C HID keyboard examples.

Two upstream problems stop a keyboard from typing on RevC4.6:

1. USBKeyboardDevice only primes its interrupt IN endpoint from
   handle_data_requested(), which needs a real IN-NAK event. The firmware
   latches one NAK per idle endpoint and that path is not board-verified
   (docs/bring-up.md item 6), so a host polling before a report exists is
   never answered: enumeration succeeds and no keystroke ever arrives.
2. The keyboard registers its "silently stall GET_INTERFACE" stub as a
   *class* request numbered 10 (facedancer/devices/keyboard.py). GET_INTERFACE
   is a standard request, and 0x0A is also HID SET_IDLE, so that stub stalls
   every SET_IDLE. Windows' hidclass issues SET_IDLE while starting the
   collection and may refuse the device when it fails.

Verified on hardware 2026-11-20 against an Android TARGET host: with these
fixes the host ACKs every report and the typed text appears; SET_IDLE is
acknowledged instead of stalled.
"""

import asyncio
import os
import time

from facedancer import class_request_handler, standard_request_handler, to_this_interface
from facedancer.classes.hid.keyboard import KeyboardKeys, KeyboardModifiers
from facedancer.devices.keyboard import USBKeyboardDevice
from facedancer.types import USBDirection


KEYBOARD_EP_IN = 3  # USBKeyboardDevice.KeyEventEndpoint.number

# Host-side Chinese/English toggles. A HID device always sends US-layout
# scancodes and cannot set the host IME, so which combo (if any) switches the
# host to English is a property of the bench, not of the device. Toggles flip
# both ways, so a blind default could turn an English host into Chinese.
IME_SWITCHES = {
    "none": None,
    "shift": (KeyboardKeys.LEFTSHIFT, None),
    "ctrl+space": (KeyboardKeys.SPACE, KeyboardModifiers.MOD_LEFT_CTRL),
    "alt+shift": (KeyboardKeys.LEFTSHIFT, KeyboardModifiers.MOD_LEFT_ALT),
    "win+space": (KeyboardKeys.SPACE, KeyboardModifiers.MOD_LEFT_META),
}


async def ime_prefix(device):
    name = os.environ.get("FD21C_IME", "none")
    if name not in IME_SWITCHES:
        raise ValueError(f"FD21C_IME 需为 {sorted(IME_SWITCHES)} 之一，收到 {name!r}")
    combo = IME_SWITCHES[name]
    if combo is None:
        return
    code, modifiers = combo
    await device.type_scancode(code, duration=0.05, modifiers=modifiers)
    await asyncio.sleep(0.3)


def build_keyboard():
    """The single fixed TARGET identity used for phone/PC bring-up tests.

    VID/PID are the upstream prototype laboratory identifiers (0x1209 is the
    pid.codes test range), not a production USB identity allocation.
    """

    device = USBKeyboardDevice()
    device.vendor_id = 0x1209
    device.product_id = 0x0002
    device.manufacturer_string = "FD21C laboratory"
    device.product_string = "FD21C RevC4.6 keyboard"
    device.serial_number_string = "FD21C-C46-KBD"
    # Upstream defaults advertise remote wakeup and 500 mA. This board has no
    # remote-wakeup hardware and TARGET only senses VBUS, so a host that asks
    # for SET_FEATURE(DEVICE_REMOTE_WAKEUP) gets a STALL and abandons enumeration.
    configuration = device.configurations[1]
    configuration.self_powered = True
    configuration.supports_remote_wakeup = False
    configuration.max_power = 2
    return device


def attach_hid_idle_handlers(device):
    """Answer HID SET_IDLE/GET_IDLE, and restore GET_INTERFACE to standard."""

    interface = device.configurations[1].interfaces[(0, 0)]
    device.idle_rate = 0  # Units of 4 ms; zero means report only on change.

    for handler in list(interface._request_handler_methods):
        name = getattr(getattr(handler, "_handler", None), "__qualname__", "")
        if name.endswith("handle_get_interface_request"):
            interface._request_handler_methods.remove(handler)

    @standard_request_handler(number=10, direction=USBDirection.IN)
    @to_this_interface
    def handle_get_interface(self, request):
        # Upstream intent kept: silently stall GET_INTERFACE.
        request.stall()

    @class_request_handler(number=10, direction=USBDirection.OUT)
    @to_this_interface
    def handle_set_idle(self, request):
        # Low byte is a report ID; this keyboard has none, so only 0 is valid.
        if request.value & 0xFF or request.length:
            request.stall()
        else:
            device.idle_rate = request.value >> 8
            request.ack()

    @class_request_handler(number=2, direction=USBDirection.IN)
    @to_this_interface
    def handle_get_idle(self, request):
        if request.value & 0xFF or request.length != 1:
            request.stall()
        else:
            request.reply(bytes([device.idle_rate]))

    interface._request_handler_methods.extend(
        (handle_get_interface, handle_set_idle, handle_get_idle))


def attach_report_pump(device):
    """Queue a keyboard report whenever its key state changes.

    The backend calls service_proxy() on every emulation loop iteration, so
    reports no longer depend on the firmware surfacing an IN-NAK event.
    """

    sent = {"report": None, "time": 0.0}

    def pump():
        backend = device.backend
        # device.configuration is assigned before backend.configured() fills
        # configured_endpoints; sending in that window kills the session.
        if (device.configuration is None or backend is None or backend.suspended
                or (0x80 | KEYBOARD_EP_IN) not in backend.configured_endpoints
                or backend.endpoint_busy(KEYBOARD_EP_IN)
                or backend.endpoint_halted(0x80 | KEYBOARD_EP_IN)):
            return
        report = device._generate_hid_report()
        now = time.monotonic()
        idle_due = device.idle_rate and now - sent["time"] >= device.idle_rate * 0.004
        if report == sent["report"] and not idle_due:
            return
        sent["report"] = report
        sent["time"] = now
        device.send(KEYBOARD_EP_IN, report, blocking=False)

    device.service_proxy = pump
    device.handle_data_requested = lambda endpoint: pump()


def prepare_keyboard():
    device = build_keyboard()
    attach_hid_idle_handlers(device)
    attach_report_pump(device)
    return device
