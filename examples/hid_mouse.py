#!/usr/bin/env python3
"""HID mouse with configurable resolution for FD21C RevC4.6.

Run: fd21c-run --port PORT examples/hid_mouse.py

Two report modes:
- abs: 16-bit absolute X/Y with logical/physical min-max (the VM-style absolute
  pointer), so a script can address exact screen coordinates at the configured
  resolution. Host mapping of absolute mice varies (Android may treat it as a
  pointer rather than touch).
- rel: classic 8-bit relative deltas; exact coordinates need dead reckoning.

Behaviour is a script of move/click/scroll/delay actions (FD21C_MOUSE_SCRIPT,
JSON). Random clicking is opt-in via FD21C_MOUSE_RANDOM=1 because clicks really
operate the host UI and are not reversible. The default demo only moves.
"""

import asyncio
import json
import os
import random

from facedancer import (USBDevice, USBConfiguration, USBInterface, USBEndpoint,
                        USBDescriptor, USBDirection, USBTransferType, DeviceSpeed,
                        use_inner_classes_automatically, main)
from facedancer.classes.hid.descriptor import HIDReportDescriptor

from hid_common import attach_hid_idle_handlers


MOUSE_EP_IN = 1

ABS_REPORT_DESCRIPTOR = bytes.fromhex(
    "05 01 09 02 a1 01 09 01 a1 00 05 09 19 01 29 03 15 00 25 01 "
    "95 03 75 01 81 02 95 01 75 05 81 01 05 01 09 30 09 31 16 00 00 "
    "26 ff 7f 36 00 00 46 ff 7f 75 10 95 02 81 02 c0 c0")
REL_REPORT_DESCRIPTOR = bytes.fromhex(
    "05 01 09 02 a1 01 09 01 a1 00 05 09 19 01 29 03 15 00 25 01 "
    "95 03 75 01 81 02 95 01 75 05 81 01 05 01 09 30 09 31 15 81 "
    "25 7f 75 08 95 02 81 06 c0 c0")

DEFAULT_SCRIPT = [
    {"move": [0.1, 0.1]}, {"delay": 0.3},
    {"move": [0.9, 0.1]}, {"delay": 0.3},
    {"move": [0.9, 0.9]}, {"delay": 0.3},
    {"move": [0.1, 0.9]}, {"delay": 0.3},
    {"move": [0.5, 0.5]},
]


@use_inner_classes_automatically
class FDMouse(USBDevice):
    vendor_id = 0x1209
    product_id = 0x0003
    manufacturer_string = "FD21C laboratory"
    product_string = "FD21C RevC4.6 mouse"
    serial_number_string = "FD21C-C46-MOUSE"
    device_speed = DeviceSpeed.FULL

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True
        supports_remote_wakeup = False
        max_power = 2

        class MouseInterface(USBInterface):
            number = 0
            class_number = 3
            subclass_number = 0
            protocol_number = 0

            class HIDDescriptor(USBDescriptor):
                number = 0
                type_number = 0x21
                include_in_config = True
                raw = bytes.fromhex("09 21 10 01 00 01 22") + (0).to_bytes(2, "little")

            class ReportDescriptor(HIDReportDescriptor):
                number = 0
                raw = ABS_REPORT_DESCRIPTOR

            class InEndpoint(USBEndpoint):
                number = MOUSE_EP_IN
                direction = USBDirection.IN
                transfer_type = USBTransferType.INTERRUPT
                max_packet_size = 8
                interval = 10


def build_mouse(mode):
    device = FDMouse()
    configuration = device.configurations[1]
    interface = configuration.interfaces[(0, 0)]
    report = ABS_REPORT_DESCRIPTOR if mode == "abs" else REL_REPORT_DESCRIPTOR
    for descriptor in list(interface.attached_descriptors) + list(interface.requestable_descriptors.values()):
        if descriptor.type_number == 0x22:
            descriptor.raw = report
        elif descriptor.type_number == 0x21:
            descriptor.raw = bytes.fromhex("09 21 10 01 00 01 22") + len(report).to_bytes(2, "little")
    attach_hid_idle_handlers(device)
    device.mouse_state = {"buttons": 0, "x": 0, "y": 0}
    device.mouse_mode = mode
    return device


def mouse_report(device):
    state = device.mouse_state
    if device.mouse_mode == "abs":
        return bytes([state["buttons"]]) + int(state["x"]).to_bytes(2, "little") + int(state["y"]).to_bytes(2, "little")
    return bytes([state["buttons"], state["x"] & 0xFF, state["y"] & 0xFF])


def attach_mouse_pump(device):
    sent = {"report": None}

    def pump():
        backend = device.backend
        if (device.configuration is None or backend is None or backend.suspended
                or (0x80 | MOUSE_EP_IN) not in backend.configured_endpoints
                or backend.endpoint_busy(MOUSE_EP_IN)
                or backend.endpoint_halted(0x80 | MOUSE_EP_IN)):
            return
        report = mouse_report(device)
        if report == sent["report"]:
            return
        sent["report"] = report
        device.send(MOUSE_EP_IN, report, blocking=False)

    device.service_proxy = pump
    device.handle_data_requested = lambda endpoint: pump()


async def move_to(device, fx, fy, width, height):
    tx, ty = int(fx * width), int(fy * height)
    if device.mouse_mode == "abs":
        device.mouse_state["x"] = max(0, min(32767, tx * 32767 // max(1, width)))
        device.mouse_state["y"] = max(0, min(32767, ty * 32767 // max(1, height)))
        await asyncio.sleep(0.05)
        return
    # Relative mode: step toward the target in <=127 deltas from dead reckoning.
    while device.mouse_state["x"] != tx or device.mouse_state["y"] != ty:
        dx = max(-127, min(127, tx - device.mouse_state["x"]))
        dy = max(-127, min(127, ty - device.mouse_state["y"]))
        device.mouse_state["x"] += dx
        device.mouse_state["y"] += dy
        await asyncio.sleep(0.02)
    device.mouse_state["x"] = 0
    device.mouse_state["y"] = 0


async def run_action(device, action, width, height):
    if "move" in action:
        await move_to(device, action["move"][0], action["move"][1], width, height)
    elif "click" in action:
        button = int(action["click"])
        device.mouse_state["buttons"] = 1 << (button - 1)
        await asyncio.sleep(0.08)
        device.mouse_state["buttons"] = 0
        await asyncio.sleep(0.08)
    elif "delay" in action:
        await asyncio.sleep(float(action["delay"]))


async def mouse_behaviour(device):
    width = int(os.environ.get("FD21C_MOUSE_WIDTH", "1920"))
    height = int(os.environ.get("FD21C_MOUSE_HEIGHT", "1080"))
    interval = float(os.environ.get("FD21C_MOUSE_INTERVAL", "4"))
    random_clicks = os.environ.get("FD21C_MOUSE_RANDOM", "0") == "1"
    script = json.loads(os.environ.get("FD21C_MOUSE_SCRIPT", "null")) or DEFAULT_SCRIPT
    rng = random.Random(0xFD21C)

    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    await asyncio.sleep(1.0)

    while True:
        try:
            if random_clicks:
                await move_to(device, rng.random(), rng.random(), width, height)
                await run_action(device, {"click": 1}, width, height)
            else:
                for action in script:
                    await run_action(device, action, width, height)
        except Exception:
            # A detached/reconfigured TARGET must not end the emulation.
            pass
        await asyncio.sleep(interval)


if __name__ == "__main__":
    mode = os.environ.get("FD21C_MOUSE_MODE", "abs")
    emulated = build_mouse(mode)
    attach_mouse_pump(emulated)
    main(emulated, mouse_behaviour(emulated))
