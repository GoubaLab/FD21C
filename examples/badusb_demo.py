#!/usr/bin/env python3
"""BadUSB-style payload demo: composite HID keyboard + mouse on FD21C RevC4.6.

Run: fd21c-run --port PORT examples/badusb_demo.py [payload.json]

A payload is a JSON list of steps:
  {"type": "text"}          type text (US scancodes; host IME decides rendering)
  {"key": "gui+r"}          modifier combo + key (ctrl/alt/shift/gui + a-z0-9 etc.)
  {"delay": 0.5}            wait seconds
  {"move": [0.5, 0.5]}      move absolute pointer to fraction of resolution
  {"click": 1}              click button 1 (left)
  {"scroll": -3}            wheel ticks

DEFAULT payload is BENIGN: types a label into whatever has focus and moves the
pointer in a square. It never opens shells or submits forms. Supplying your own
payload (e.g. payloads/notepad.json) executes real host actions -- only against
a designated test host.

Env: FD21C_PAYLOAD (path), FD21C_MOUSE_WIDTH/HEIGHT (resolution for move).
"""

import asyncio
import json
import os
import sys

from facedancer import (USBDevice, USBConfiguration, USBInterface, USBEndpoint,
                        USBDescriptor, USBDirection, USBTransferType, DeviceSpeed,
                        use_inner_classes_automatically, main)
from facedancer.classes.hid.descriptor import HIDReportDescriptor
from facedancer.classes.hid.keyboard import KeyboardKeys, KeyboardModifiers

from hid_common import attach_hid_idle_handlers
from hid_mouse import ABS_REPORT_DESCRIPTOR


KEYBOARD_REPORT_DESCRIPTOR = bytes.fromhex(
    "05 01 09 06 a1 01 05 07 19 e0 29 e7 15 00 25 01 75 01 95 08 81 02 "
    "75 08 95 01 81 01 19 00 29 65 15 00 25 65 75 08 95 08 81 00 c0")
KB_EP, MOUSE_EP = 1, 2
MODIFIERS = {"ctrl": KeyboardModifiers.MOD_LEFT_CTRL, "shift": KeyboardModifiers.MOD_LEFT_SHIFT,
             "alt": KeyboardModifiers.MOD_LEFT_ALT, "gui": KeyboardModifiers.MOD_LEFT_META}
DEFAULT_PAYLOAD = [
    {"type": "FD21C BadUSB demo (benign) "},
    {"delay": 0.3},
    {"move": [0.2, 0.2]}, {"delay": 0.2},
    {"move": [0.8, 0.2]}, {"delay": 0.2},
    {"move": [0.8, 0.8]}, {"delay": 0.2},
    {"move": [0.2, 0.8]}, {"delay": 0.2},
    {"move": [0.5, 0.5]},
]


@use_inner_classes_automatically
class BadUSBDevice(USBDevice):
    vendor_id = 0x1209
    product_id = 0x0005
    manufacturer_string = "FD21C laboratory"
    product_string = "FD21C RevC4.6 BadUSB demo"
    serial_number_string = "FD21C-C46-BADUSB"
    device_speed = DeviceSpeed.FULL

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True
        supports_remote_wakeup = False
        max_power = 2

        class KeyboardInterface(USBInterface):
            number = 0
            class_number = 3
            subclass_number = 1
            protocol_number = 1

            class HIDDescriptor(USBDescriptor):
                type_number = 0x21
                include_in_config = True
                raw = bytes.fromhex("09 21 10 01 00 01 22") + len(KEYBOARD_REPORT_DESCRIPTOR).to_bytes(2, "little")

            class ReportDescriptor(HIDReportDescriptor):
                number = 0
                raw = KEYBOARD_REPORT_DESCRIPTOR

            class InEndpoint(USBEndpoint):
                number = KB_EP
                direction = USBDirection.IN
                transfer_type = USBTransferType.INTERRUPT
                max_packet_size = 8
                interval = 10

        class MouseInterface(USBInterface):
            number = 1
            class_number = 3
            subclass_number = 0
            protocol_number = 0

            class HIDDescriptor(USBDescriptor):
                type_number = 0x21
                include_in_config = True
                raw = bytes.fromhex("09 21 10 01 00 01 22") + len(ABS_REPORT_DESCRIPTOR).to_bytes(2, "little")

            class ReportDescriptor(HIDReportDescriptor):
                number = 0
                raw = ABS_REPORT_DESCRIPTOR

            class InEndpoint(USBEndpoint):
                number = MOUSE_EP
                direction = USBDirection.IN
                transfer_type = USBTransferType.INTERRUPT
                max_packet_size = 8
                interval = 10


def build_badusb():
    device = BadUSBDevice()
    attach_hid_idle_handlers(device)
    device.kb_state = {"modifiers": 0, "keys": []}
    device.mouse_state = {"buttons": 0, "x": 0, "y": 0}
    return device


def kb_report(device):
    state = device.kb_state
    keys = (state["keys"] + [0] * 6)[:6]
    return bytes([state["modifiers"], 0, *keys])


def mouse_report(device):
    state = device.mouse_state
    return bytes([state["buttons"]]) + int(state["x"]).to_bytes(2, "little") + int(state["y"]).to_bytes(2, "little")


def attach_pumps(device):
    sent = {}

    def pump(endpoint, report_fn):
        backend = device.backend
        if (device.configuration is None or backend is None or backend.suspended
                or (0x80 | endpoint) not in backend.configured_endpoints
                or backend.endpoint_busy(endpoint)
                or backend.endpoint_halted(0x80 | endpoint)):
            return
        report = report_fn()
        if sent.get(endpoint) == report:
            return
        sent[endpoint] = report
        device.send(endpoint, report, blocking=False)

    device.service_proxy = lambda: (pump(KB_EP, lambda: kb_report(device)),
                                    pump(MOUSE_EP, lambda: mouse_report(device)))
    device.handle_data_requested = lambda endpoint: device.service_proxy()


async def run_payload(device, payload, width, height):
    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    await asyncio.sleep(1.0)
    for step in payload:
        if "type" in step:
            for char in step["type"]:
                shift, code = KeyboardKeys.get_scancode_for_ascii(char)
                device.kb_state["modifiers"] = int(shift or 0)
                device.kb_state["keys"] = [int(code)]
                await asyncio.sleep(0.04)
                device.kb_state["keys"] = []
                device.kb_state["modifiers"] = 0
                await asyncio.sleep(0.04)
        elif "key" in step:
            parts = step["key"].lower().split("+")
            key = parts[-1]
            mods = 0
            for name in parts[:-1]:
                mods |= int(MODIFIERS.get(name, 0))
            shift, code = KeyboardKeys.get_scancode_for_ascii(key)
            device.kb_state["modifiers"] = mods | int(shift or 0)
            device.kb_state["keys"] = [int(code)]
            await asyncio.sleep(0.08)
            device.kb_state["keys"] = []
            device.kb_state["modifiers"] = 0
            await asyncio.sleep(0.08)
        elif "move" in step:
            device.mouse_state["x"] = int(step["move"][0] * width) * 32767 // max(1, width)
            device.mouse_state["y"] = int(step["move"][1] * height) * 32767 // max(1, height)
            await asyncio.sleep(0.05)
        elif "click" in step:
            device.mouse_state["buttons"] = 1 << (int(step["click"]) - 1)
            await asyncio.sleep(0.08)
            device.mouse_state["buttons"] = 0
            await asyncio.sleep(0.08)
        elif "scroll" in step:
            # wheel is not in the abs mouse report; emit as keyboard-free noop
            await asyncio.sleep(0.05)
        elif "delay" in step:
            await asyncio.sleep(float(step["delay"]))
    # idle forever after payload; host keeps the device enumerated
    while True:
        await asyncio.sleep(1.0)


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("FD21C_PAYLOAD")
    payload = json.loads(open(path, encoding="utf-8").read()) if path else DEFAULT_PAYLOAD
    sys.argv = [sys.argv[0]]
    width = int(os.environ.get("FD21C_MOUSE_WIDTH", "1920"))
    height = int(os.environ.get("FD21C_MOUSE_HEIGHT", "1080"))
    emulated = build_badusb()
    attach_pumps(emulated)
    main(emulated, run_payload(emulated, payload, width, height))
