# 接入 Web 控制台与扩展 Fuzz 引擎

> **语言 / Language:** 中文 · [English](web_and_fuzz_extension.en.md)

本节说明如何将你新写的设备脚本无缝挂到 Web 控制台，以及如何扩展 Fuzz 工作台的新基设备或自定义 Stage 计划。

## 1. 把自定义脚本接入 `03 设备仿真`

1. 将脚本放入 `examples/`（例如 `examples/my_sensor.py`）；
2. 在 `web-control/server.py` 的 `DEVICES` 字典中添加注册项：

```python
"my_sensor": {
    "script": "my_sensor.py",
    "title": "自定义传感器仿真",
    "detail": "Vendor Bulk 周期上报模拟数据",
    "fields": [
        {"name": "rate", "label": "频率(Hz)", "kind": "number", "default": 5, "min": 1, "max": 50, "env": "FD21C_RATE"},
        {"name": "mode", "label": "模式", "kind": "select", "default": "normal", "options": ["normal", "fault"], "env": "FD21C_MODE"},
    ],
},
```

3. （可选）在 `web-control/app.js` 的 `DEVICE_CATS` 补充一个分类标签（如 `my_sensor: "自定义"`）；
4. 重启 `web-control/server.py` 后，前端会自动生成带参数校验与网格排版的设备卡片。

## 2. 扩展 Fuzz 引擎的新基设备

若要让 `04 Fuzz 工作台` 支持一种新的 USB 设备类（如音频、打印或自定义类）：

1. 在 `examples/fuzz_model.py` 的 `base_device(kind)` 中注册你的 `USBDevice` 类；
2. 在 `web-control/server.py` 的 `BASE_SCRIPT` 中添加对应的基线录制脚本；
3. 在 `examples/fuzz_model.py` 的 `fields_for` 中声明该类特有的描述符字段或类协议变异规则；
4. 在 `web-control/index.html` 的目标预设卡片与基设备下拉框中补充对应选项。

## 3. 自定义 `stages.json` 精准定向测试

如果不改 Python 代码，也可以在项目目录（`fuzz-results/<project>/stages.json`）或 Web 端 **`查看 / 编辑 Stage`** 中直接编写 JSON 精确指定要变异的阶段、出现次序和字段：

```json
{
  "stages": [
    { "stage": "device_descriptor", "occ": 2, "enabled": true, "fields": ["bcdUSB", "bMaxPacketSize0"] },
    { "stage": "configuration_descriptor", "occ": 2, "enabled": true },
    { "stage": "string_descriptor", "occ": 1, "enabled": true }
  ]
}
```

## 4. 本地回归测试

修改前后端后，建议运行内置校验确保没有引入回归：

```bash
python3 -m py_compile web-control/server.py examples/fuzz_model.py examples/hid_automation.py
cd web-control && node --check app.js && node --check automation.js && node test_app.js
```
