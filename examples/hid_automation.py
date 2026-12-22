#!/usr/bin/env python3
"""Hardware-level HID Keyboard + Mouse Automation Engine for FD21C RevC4.6.

Run: fd21c-run --port PORT examples/hid_automation.py [workflow.json]

Enumerates as a composite USB HID Keyboard + Mouse (with 5 buttons and scroll
wheel) on TARGET, executing a composable JSON workflow of:
  - Mouse: move, move_rel, click, double_click, hold_click, mouse_down,
           mouse_up, drag, drag_rel, scroll
  - Keyboard: type, key (with modifiers & special keys)
  - Control: wait (fixed or random min..max), loop (count or infinite)

Environment variables:
  FD21C_AUTO_SCRIPT : Path to workflow JSON file
  FD21C_AUTO_MODE   : "abs" (default, 16-bit absolute pointer + wheel) or "rel"
  FD21C_AUTO_WIDTH  : Target screen width in pixels (default 1920)
  FD21C_AUTO_HEIGHT : Target screen height in pixels (default 1080)
  FD21C_AUTO_LOOPS  : Global repeat count (default 1; 0 = infinite)
"""

import asyncio
import json
import os
import random
import struct
import sys

from facedancer import (USBDevice, USBConfiguration, USBInterface, USBEndpoint,
                        USBDescriptor, USBDirection, USBTransferType, DeviceSpeed,
                        use_inner_classes_automatically, main)
from facedancer.classes.hid.descriptor import HIDReportDescriptor
from facedancer.classes.hid.keyboard import KeyboardKeys, KeyboardModifiers
from facedancer.errors import EndEmulation

from hid_common import attach_hid_idle_handlers


KB_EP = 1
MOUSE_EP = 2

KEYBOARD_REPORT_DESCRIPTOR = bytes.fromhex(
    "05 01 09 06 a1 01 "
    "05 07 19 e0 29 e7 15 00 25 01 75 01 95 08 81 02 "
    "75 08 95 01 81 01 "
    "19 00 29 65 15 00 25 65 75 08 95 06 81 00 "
    "c0"
)

# 6-byte report: [buttons(5b+3b pad), abs_x(uint16 LE 0..32767), abs_y(uint16 LE 0..32767), wheel(int8 rel)]
ABS_WHEEL_MOUSE_DESCRIPTOR = bytes.fromhex(
    "05 01 09 02 a1 01 09 01 a1 00 "
    "05 09 19 01 29 05 15 00 25 01 95 05 75 01 81 02 "
    "95 01 75 03 81 01 "
    "05 01 09 30 09 31 16 00 00 26 ff 7f 36 00 00 46 ff 7f 75 10 95 02 81 02 "
    "35 00 45 00 09 38 15 81 25 7f 75 08 95 01 81 06 "
    "c0 c0"
)

# 4-byte report: [buttons(5b+3b pad), rel_x(int8), rel_y(int8), wheel(int8)]
REL_WHEEL_MOUSE_DESCRIPTOR = bytes.fromhex(
    "05 01 09 02 a1 01 09 01 a1 00 "
    "05 09 19 01 29 05 15 00 25 01 95 05 75 01 81 02 "
    "95 01 75 03 81 01 "
    "05 01 09 30 09 31 09 38 15 81 25 7f 75 08 95 03 81 06 "
    "c0 c0"
)

BUTTON_MASK = {
    "left": 0x01, "l": 0x01, "1": 0x01,
    "right": 0x02, "r": 0x02, "2": 0x02,
    "middle": 0x04, "m": 0x04, "3": 0x04,
    "back": 0x08, "4": 0x08,
    "forward": 0x10, "5": 0x10,
}

MODIFIERS = {
    "ctrl": KeyboardModifiers.MOD_LEFT_CTRL,
    "control": KeyboardModifiers.MOD_LEFT_CTRL,
    "shift": KeyboardModifiers.MOD_LEFT_SHIFT,
    "alt": KeyboardModifiers.MOD_LEFT_ALT,
    "option": KeyboardModifiers.MOD_LEFT_ALT,
    "gui": KeyboardModifiers.MOD_LEFT_META,
    "win": KeyboardModifiers.MOD_LEFT_META,
    "cmd": KeyboardModifiers.MOD_LEFT_META,
    "meta": KeyboardModifiers.MOD_LEFT_META,
}

SPECIAL_KEYS = {
    "enter": 0x28, "return": 0x28,
    "esc": 0x29, "escape": 0x29,
    "backspace": 0x2A, "bs": 0x2A,
    "tab": 0x2B,
    "space": 0x2C,
    "capslock": 0x39,
    "f1": 0x3A, "f2": 0x3B, "f3": 0x3C, "f4": 0x3D,
    "f5": 0x3E, "f6": 0x3F, "f7": 0x40, "f8": 0x41,
    "f9": 0x42, "f10": 0x43, "f11": 0x44, "f12": 0x45,
    "printscreen": 0x46, "insert": 0x49, "home": 0x4A, "pageup": 0x4B,
    "delete": 0x4C, "del": 0x4C, "end": 0x4D, "pagedown": 0x4E,
    "right": 0x4F, "left": 0x50, "down": 0x51, "up": 0x52,
}

DEFAULT_WORKFLOW = {
    "name": "默认演练（平滑移动 + 滚轮）",
    "mode": "abs",
    "width": 1920,
    "height": 1080,
    "loops": 1,
    "steps": [
        {"op": "move", "x": 960, "y": 540, "duration": 0.4},
        {"op": "wait", "seconds": 0.5},
        {"op": "scroll", "delta": -3, "steps": 3, "interval": 0.12},
        {"op": "wait", "seconds": 0.5},
        {"op": "scroll", "delta": 3, "steps": 3, "interval": 0.12},
    ],
}


@use_inner_classes_automatically
class FDAutomationDevice(USBDevice):
    vendor_id = 0x1209
    product_id = 0x0006
    manufacturer_string = "FD21C laboratory"
    product_string = "FD21C RevC4.6 HID Automation"
    serial_number_string = "FD21C-C46-AUTO"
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
                raw = bytes.fromhex("09 21 10 01 00 01 22") + len(ABS_WHEEL_MOUSE_DESCRIPTOR).to_bytes(2, "little")

            class ReportDescriptor(HIDReportDescriptor):
                number = 0
                raw = ABS_WHEEL_MOUSE_DESCRIPTOR

            class InEndpoint(USBEndpoint):
                number = MOUSE_EP
                direction = USBDirection.IN
                transfer_type = USBTransferType.INTERRUPT
                max_packet_size = 8
                interval = 10


def build_device(mode="abs"):
    device = FDAutomationDevice()
    report = ABS_WHEEL_MOUSE_DESCRIPTOR if mode == "abs" else REL_WHEEL_MOUSE_DESCRIPTOR
    iface = device.configurations[1].interfaces[(1, 0)]
    for desc in list(iface.attached_descriptors) + list(iface.requestable_descriptors.values()):
        if desc.type_number == 0x22:
            desc.raw = report
        elif desc.type_number == 0x21:
            desc.raw = bytes.fromhex("09 21 10 01 00 01 22") + len(report).to_bytes(2, "little")
    attach_hid_idle_handlers(device)
    device.mouse_mode = mode
    device.kb_state = {"modifiers": 0, "keys": []}
    device.mouse_state = {"buttons": 0, "x": 0, "y": 0, "dx": 0, "dy": 0, "wheel": 0}
    device.cursor_px = [0.0, 0.0]
    device.pending_mouse_reports = []
    return device


def kb_report(device):
    keys = (device.kb_state["keys"] + [0] * 6)[:6]
    return bytes([device.kb_state["modifiers"], 0, *keys])


def mouse_report_bytes(mode, buttons, x, y, dx=0, dy=0, wheel=0):
    w = max(-127, min(127, int(wheel)))
    if mode == "abs":
        ax = max(0, min(32767, int(x)))
        ay = max(0, min(32767, int(y)))
        return struct.pack("<BHHb", buttons & 0x1F, ax, ay, w)
    rx = max(-127, min(127, int(dx)))
    ry = max(-127, min(127, int(dy)))
    return struct.pack("<Bbbb", buttons & 0x1F, rx, ry, w)


def attach_pumps(device):
    sent_kb = {"report": None}

    def pump_kb():
        backend = device.backend
        if (device.configuration is None or backend is None or backend.suspended
                or (0x80 | KB_EP) not in backend.configured_endpoints
                or backend.endpoint_busy(KB_EP)
                or backend.endpoint_halted(0x80 | KB_EP)):
            return
        rep = kb_report(device)
        if rep == sent_kb["report"]:
            return
        sent_kb["report"] = rep
        device.send(KB_EP, rep, blocking=False)

    def pump_mouse():
        backend = device.backend
        if (device.configuration is None or backend is None or backend.suspended
                or (0x80 | MOUSE_EP) not in backend.configured_endpoints
                or backend.endpoint_busy(MOUSE_EP)
                or backend.endpoint_halted(0x80 | MOUSE_EP)
                or not device.pending_mouse_reports):
            return
        rep = device.pending_mouse_reports.pop(0)
        device.send(MOUSE_EP, rep, blocking=False)

    def pump_all():
        pump_kb()
        pump_mouse()

    device.service_proxy = pump_all
    device.handle_data_requested = lambda endpoint: pump_all()


def emit_mouse(device, wheel=0, dx=0, dy=0):
    st = device.mouse_state
    rep = mouse_report_bytes(device.mouse_mode, st["buttons"], st["x"], st["y"], dx=dx, dy=dy, wheel=wheel)
    device.pending_mouse_reports.append(rep)
    del device.pending_mouse_reports[:-64]
    if callable(getattr(device, "service_proxy", None)):
        device.service_proxy()


def resolve_coord(val, max_dim):
    f = float(val)
    if 0.0 <= f <= 1.0 and "." in str(val):
        return f * max_dim
    return max(0.0, min(float(max_dim), f))


def button_bit(name):
    return BUTTON_MASK.get(str(name or "left").strip().lower(), 0x01)


async def move_abs_smooth(device, tx, ty, width, height, duration=0.0):
    sx, sy = device.cursor_px
    steps = max(1, int(float(duration) / 0.02)) if duration and float(duration) > 0.02 else 1
    for i in range(1, steps + 1):
        ratio = i / steps
        cx = sx + (tx - sx) * ratio
        cy = sy + (ty - sy) * ratio
        device.cursor_px = [cx, cy]
        if device.mouse_mode == "abs":
            device.mouse_state["x"] = int(cx * 32767 / max(1, width))
            device.mouse_state["y"] = int(cy * 32767 / max(1, height))
            emit_mouse(device)
        else:
            dx = int(round(cx - sx)) if steps == 1 else int(round((tx - sx) / steps))
            dy = int(round(cy - sy)) if steps == 1 else int(round((ty - sy) / steps))
            await send_rel_delta(device, dx, dy)
        await asyncio.sleep(0.02 if steps > 1 else 0.03)


async def send_rel_delta(device, dx, dy, duration=0.0):
    rem_x, rem_y = int(round(dx)), int(round(dy))
    if duration and float(duration) > 0.02:
        n = max(1, int(float(duration) / 0.02))
        acc_x = acc_y = 0.0
        for _ in range(n):
            acc_x += rem_x / n
            acc_y += rem_y / n
            sx, sy = int(round(acc_x)), int(round(acc_y))
            acc_x -= sx
            acc_y -= sy
            while sx or sy:
                cx = max(-127, min(127, sx))
                cy = max(-127, min(127, sy))
                if device.mouse_mode == "abs":
                    device.cursor_px[0] += cx
                    device.cursor_px[1] += cy
                    device.mouse_state["x"] = max(0, min(32767, int(device.cursor_px[0] * 32767 / max(1, device.screen_w))))
                    device.mouse_state["y"] = max(0, min(32767, int(device.cursor_px[1] * 32767 / max(1, device.screen_h))))
                    emit_mouse(device)
                else:
                    emit_mouse(device, dx=cx, dy=cy)
                sx -= cx
                sy -= cy
            await asyncio.sleep(0.02)
        return
    while rem_x or rem_y:
        cx = max(-127, min(127, rem_x))
        cy = max(-127, min(127, rem_y))
        if device.mouse_mode == "abs":
            device.cursor_px[0] += cx
            device.cursor_px[1] += cy
            device.mouse_state["x"] = max(0, min(32767, int(device.cursor_px[0] * 32767 / max(1, device.screen_w))))
            device.mouse_state["y"] = max(0, min(32767, int(device.cursor_px[1] * 32767 / max(1, device.screen_h))))
            emit_mouse(device)
        else:
            emit_mouse(device, dx=cx, dy=cy)
        rem_x -= cx
        rem_y -= cy
        await asyncio.sleep(0.02)


async def send_key_combo(device, combo, hold=0.06):
    parts = [p.strip().lower() for p in str(combo).split("+") if p.strip()]
    if not parts:
        return
    key_name = parts[-1]
    mods = 0
    for mod in parts[:-1]:
        mods |= int(MODIFIERS.get(mod, 0))
    if key_name in SPECIAL_KEYS:
        code = SPECIAL_KEYS[key_name]
        shift = 0
    else:
        shift, code = KeyboardKeys.get_scancode_for_ascii(key_name[0])
    device.kb_state["modifiers"] = mods | int(shift or 0)
    device.kb_state["keys"] = [int(code)]
    if callable(getattr(device, "service_proxy", None)):
        device.service_proxy()
    await asyncio.sleep(max(0.02, float(hold)))
    device.kb_state["modifiers"] = 0
    device.kb_state["keys"] = []
    if callable(getattr(device, "service_proxy", None)):
        device.service_proxy()
    await asyncio.sleep(0.03)


def emit_status(event_name, **fields):
    print(json.dumps({"event": event_name, **fields}, ensure_ascii=False), flush=True)


async def execute_steps(device, steps, width, height, rng, prefix=""):
    for idx, step in enumerate(steps):
        op = str(step.get("op", "")).strip().lower()
        step_id = f"{prefix}{idx}"
        emit_status("auto_step", step=step_id, op=op, label=step.get("note") or op)

        if op == "move":
            tx = resolve_coord(step.get("x", 0), width)
            ty = resolve_coord(step.get("y", 0), height)
            await move_abs_smooth(device, tx, ty, width, height, duration=float(step.get("duration", 0)))

        elif op == "move_rel":
            await send_rel_delta(device, float(step.get("dx", 0)), float(step.get("dy", 0)),
                                 duration=float(step.get("duration", 0)))

        elif op == "click":
            if step.get("x") is not None and step.get("y") is not None:
                await move_abs_smooth(device, resolve_coord(step["x"], width), resolve_coord(step["y"], height),
                                      width, height, duration=float(step.get("move_duration", 0)))
            bit = button_bit(step.get("button", "left"))
            device.mouse_state["buttons"] |= bit
            emit_mouse(device)
            await asyncio.sleep(max(0.03, float(step.get("hold", 0.06))))
            device.mouse_state["buttons"] &= ~bit
            emit_mouse(device)
            await asyncio.sleep(0.04)

        elif op == "double_click":
            if step.get("x") is not None and step.get("y") is not None:
                await move_abs_smooth(device, resolve_coord(step["x"], width), resolve_coord(step["y"], height),
                                      width, height, duration=float(step.get("move_duration", 0)))
            bit = button_bit(step.get("button", "left"))
            for _ in range(2):
                device.mouse_state["buttons"] |= bit
                emit_mouse(device)
                await asyncio.sleep(0.05)
                device.mouse_state["buttons"] &= ~bit
                emit_mouse(device)
                await asyncio.sleep(0.08)

        elif op == "hold_click":
            if step.get("x") is not None and step.get("y") is not None:
                await move_abs_smooth(device, resolve_coord(step["x"], width), resolve_coord(step["y"], height),
                                      width, height, duration=float(step.get("move_duration", 0)))
            bit = button_bit(step.get("button", "left"))
            device.mouse_state["buttons"] |= bit
            emit_mouse(device)
            await asyncio.sleep(max(0.05, float(step.get("duration", 1.0))))
            device.mouse_state["buttons"] &= ~bit
            emit_mouse(device)
            await asyncio.sleep(0.05)

        elif op == "mouse_down":
            if step.get("x") is not None and step.get("y") is not None:
                await move_abs_smooth(device, resolve_coord(step["x"], width), resolve_coord(step["y"], height),
                                      width, height, duration=float(step.get("move_duration", 0)))
            device.mouse_state["buttons"] |= button_bit(step.get("button", "left"))
            emit_mouse(device)
            await asyncio.sleep(0.04)

        elif op == "mouse_up":
            btn = str(step.get("button", "all")).strip().lower()
            if btn == "all":
                device.mouse_state["buttons"] = 0
            else:
                device.mouse_state["buttons"] &= ~button_bit(btn)
            emit_mouse(device)
            await asyncio.sleep(0.04)

        elif op == "drag":
            bit = button_bit(step.get("button", "left"))
            x1 = resolve_coord(step.get("x1", device.cursor_px[0]), width)
            y1 = resolve_coord(step.get("y1", device.cursor_px[1]), height)
            x2 = resolve_coord(step.get("x2", x1), width)
            y2 = resolve_coord(step.get("y2", y1), height)
            await move_abs_smooth(device, x1, y1, width, height, duration=0.1)
            device.mouse_state["buttons"] |= bit
            emit_mouse(device)
            await asyncio.sleep(max(0.04, float(step.get("hold_before", 0.1))))
            await move_abs_smooth(device, x2, y2, width, height, duration=max(0.1, float(step.get("duration", 0.5))))
            await asyncio.sleep(max(0.04, float(step.get("hold_after", 0.08))))
            device.mouse_state["buttons"] &= ~bit
            emit_mouse(device)
            await asyncio.sleep(0.04)

        elif op == "drag_rel":
            bit = button_bit(step.get("button", "left"))
            device.mouse_state["buttons"] |= bit
            emit_mouse(device)
            await asyncio.sleep(max(0.04, float(step.get("hold_before", 0.1))))
            await send_rel_delta(device, float(step.get("dx", 0)), float(step.get("dy", 120)),
                                 duration=max(0.1, float(step.get("duration", 0.5))))
            await asyncio.sleep(max(0.04, float(step.get("hold_after", 0.08))))
            device.mouse_state["buttons"] &= ~bit
            emit_mouse(device)
            await asyncio.sleep(0.04)

        elif op == "scroll":
            delta = int(step.get("delta", -3))
            ticks = max(1, int(step.get("steps", abs(delta) or 1)))
            per = max(-127, min(127, int(round(delta / ticks)) or (1 if delta > 0 else -1)))
            interval = max(0.02, float(step.get("interval", 0.08)))
            for _ in range(ticks):
                emit_mouse(device, wheel=per)
                await asyncio.sleep(interval)

        elif op == "type":
            text = str(step.get("text", ""))
            interval = max(0.02, float(step.get("interval", 0.04)))
            for ch in text:
                if ch == "\n":
                    await send_key_combo(device, "enter", hold=interval)
                    continue
                try:
                    shift, code = KeyboardKeys.get_scancode_for_ascii(ch)
                except Exception:
                    continue
                device.kb_state["modifiers"] = int(shift or 0)
                device.kb_state["keys"] = [int(code)]
                if callable(getattr(device, "service_proxy", None)):
                    device.service_proxy()
                await asyncio.sleep(interval)
                device.kb_state["modifiers"] = 0
                device.kb_state["keys"] = []
                if callable(getattr(device, "service_proxy", None)):
                    device.service_proxy()
                await asyncio.sleep(interval)

        elif op == "key":
            await send_key_combo(device, step.get("combo", "enter"), hold=float(step.get("hold", 0.06)))

        elif op == "wait":
            if step.get("min") is not None and step.get("max") is not None:
                lo, hi = float(step["min"]), float(step["max"])
                delay = rng.uniform(min(lo, hi), max(lo, hi))
            else:
                delay = float(step.get("seconds", 1.0))
            await asyncio.sleep(max(0.01, delay))

        elif op == "loop":
            count = int(step.get("count", 1))
            sub_steps = step.get("steps") or []
            i = 0
            while count == 0 or i < count:
                i += 1
                await execute_steps(device, sub_steps, width, height, rng, prefix=f"{step_id}.{i}:")


async def run_workflow(device, workflow):
    width = int(workflow.get("width", os.environ.get("FD21C_AUTO_WIDTH", "1920")))
    height = int(workflow.get("height", os.environ.get("FD21C_AUTO_HEIGHT", "1080")))
    loops = int(workflow.get("loops", os.environ.get("FD21C_AUTO_LOOPS", "1")))
    steps = workflow.get("steps") or []
    device.screen_w, device.screen_h = width, height
    rng = random.Random()

    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    await asyncio.sleep(0.8)
    emit_status("auto_start", name=workflow.get("name", "未命名编排"), total_steps=len(steps), loops=loops)

    iteration = 0
    try:
        while loops == 0 or iteration < loops:
            iteration += 1
            emit_status("auto_loop", iteration=iteration, loops=loops)
            await execute_steps(device, steps, width, height, rng)
    finally:
        # Always release any held buttons/keys on exit or interruption.
        device.mouse_state["buttons"] = 0
        device.kb_state["modifiers"] = 0
        device.kb_state["keys"] = []
        emit_mouse(device)
        if callable(getattr(device, "service_proxy", None)):
            device.service_proxy()
        await asyncio.sleep(0.1)

    emit_status("auto_done", iterations=iteration)
    raise EndEmulation("automation workflow complete")


def load_workflow():
    path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("FD21C_AUTO_SCRIPT")
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    return DEFAULT_WORKFLOW


if __name__ == "__main__":
    wf = load_workflow()
    sys.argv = [sys.argv[0]]
    mode = wf.get("mode") or os.environ.get("FD21C_AUTO_MODE", "abs")
    emulated = build_device(mode)
    attach_pumps(emulated)
    main(emulated, run_workflow(emulated, wf))
