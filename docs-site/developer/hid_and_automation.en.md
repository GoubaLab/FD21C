# HID keyboard/mouse and input automation development

> **语言 / Language:** [中文](hid_and_automation.md) · English

This section describes how to write a composite HID keyboard/mouse device, and how to directly author or extend the JSON input-automation protocol of **`examples/hid_automation.py`**.

## 1. Key points for the composite HID report descriptor

`examples/hid_automation.py` exposes two HID interfaces at once:
- **Interface 0 (EP1 IN)**: standard 8-byte Boot keyboard (`[modifiers, reserved, key1..key6]`)
- **Interface 1 (EP2 IN)**: 5-button mouse with a scroll wheel, supporting two modes:
  - **`rel` (recommended; the most reliable choice across phones and desktops)**: 4-byte report `[buttons, dx(int8), dy(int8), wheel(int8)]`
  - **`abs` (absolute positioning on the desktop)**: 6-byte report `[buttons, abs_x(uint16 LE 0..32767), abs_y(uint16 LE 0..32767), wheel(int8)]`

> **Note**: After configuring `Physical Min/Max (0..32767)` in the absolute-coordinate mouse descriptor, be sure to reset `Physical Min/Max` with `35 00 45 00` before declaring the scroll wheel (`09 38`), to prevent the host from scaling the wheel incorrectly.

## 2. Input-automation JSON schema

You can author scripts directly in the Web Control console under **`03+ Input Automation`** and save them to `automation-scripts/*.json`, or generate JSON in bulk with a script and then run it from the command line or by importing it in the web UI:

```json
{
  "name": "Phone portrait swipe test",
  "mode": "rel",
  "width": 1440,
  "height": 3200,
  "loops": 3,
  "steps": [
    { "op": "hold_click", "button": "left", "duration": 2.0 },
    { "op": "wait", "seconds": 1.0 },
    { "op": "drag_rel", "button": "left", "dx": 0, "dy": 260, "duration": 0.6 },
    { "op": "scroll", "delta": -5, "steps": 5, "interval": 0.08 },
    { "op": "wait", "min": 1.0, "max": 2.5 },
    { "op": "type", "text": "FD21C", "interval": 0.04 },
    { "op": "key", "combo": "enter", "hold": 0.06 }
  ]
}
```

### All supported `op` action primitives

| `op` | Key parameters | Effect |
|---|---|---|
| `click` / `double_click` | `button` (`left`/`right`/`middle`), optional `x, y`, `hold` | Single or double click |
| `hold_click` | `button`, `duration`, optional `x, y` | Hold for the given number of seconds, then release |
| `mouse_down` / `mouse_up` | `button` (`left`/`right`/`middle`/`all`) | Separate press and release |
| `move` / `move_rel` | `x, y` or `dx, dy`, `duration` | Smooth absolute move or relative-offset move |
| `drag` / `drag_rel` | `button`, `x1,y1,x2,y2` or `dx,dy`, `duration` | Smooth press-and-drag |
| `scroll` | `delta` (positive = up, negative = down), `steps`, `interval` | Smooth wheel scrolling |
| `type` / `key` | `text` or `combo` (e.g. `ctrl+c`, `gui+space`, `esc`, `enter`) | Keyboard text entry and shortcut combinations |
| `wait` | `seconds` or `min` + `max` | Fixed wait or random wait within a range |
| `loop` | `count` (`0` = infinite), `steps` (array of sub-steps) | Nested loop block |

## 3. Running an automation file directly from the command line

```bash
python3 -m fd21c.runner --port /dev/cu.wchusbserial10 examples/hid_automation.py automation-scripts/my_flow.json
```
