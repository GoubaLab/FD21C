# Hooking into Web Control and extending the fuzz engine

> **语言 / Language:** [中文](web_and_fuzz_extension.md) · English

This section explains how to seamlessly attach a device script you have just written to Web Control, and how to add a new base device to the fuzz workbench or customize the Stage plan.

## 1. Hooking a custom script into `03 Device Emulation`

1. Place the script in `examples/` (e.g. `examples/my_sensor.py`);
2. Add a registration entry to the `DEVICES` dictionary in `web-control/server.py`:

```python
"my_sensor": {
    "script": "my_sensor.py",
    "title": "Custom sensor emulation",
    "detail": "Periodically reports simulated data over Vendor Bulk",
    "fields": [
        {"name": "rate", "label": "Frequency (Hz)", "kind": "number", "default": 5, "min": 1, "max": 50, "env": "FD21C_RATE"},
        {"name": "mode", "label": "Mode", "kind": "select", "default": "normal", "options": ["normal", "fault"], "env": "FD21C_MODE"},
    ],
},
```

3. (Optional) Add a category label to `DEVICE_CATS` in `web-control/app.js` (e.g. `my_sensor: "Custom"`);
4. After restarting `web-control/server.py`, the front end automatically generates a device card with parameter validation and grid layout.

## 2. Adding a new base device to the fuzz engine

To make `04 Fuzz Workbench` support a new USB device class (such as audio, printer, or a custom class):

1. Register your `USBDevice` class in `base_device(kind)` in `examples/fuzz_model.py`;
2. Add the corresponding baseline-recording script to `BASE_SCRIPT` in `web-control/server.py`;
3. In `fields_for` in `examples/fuzz_model.py`, declare the descriptor fields specific to that class or its class-protocol mutation rules;
4. Add the corresponding options to the target-preset cards and the base-device drop-down in `web-control/index.html`.

## 3. Precise targeted testing with a custom `stages.json`

If you do not want to modify the Python code, you can also write JSON directly — either in the project directory (`fuzz-results/<project>/stages.json`) or in the web UI under **`View / Edit Stage`** — to specify exactly which stages, occurrence order, and fields to mutate:

```json
{
  "stages": [
    { "stage": "device_descriptor", "occ": 2, "enabled": true, "fields": ["bcdUSB", "bMaxPacketSize0"] },
    { "stage": "configuration_descriptor", "occ": 2, "enabled": true },
    { "stage": "string_descriptor", "occ": 1, "enabled": true }
  ]
}
```

## 4. Local regression testing

After modifying the front end or back end, it is recommended to run the built-in checks to make sure you have not introduced a regression:

```bash
python3 -m py_compile web-control/server.py examples/fuzz_model.py examples/hid_automation.py
cd web-control && node --check app.js && node --check automation.js && node test_app.js
```
