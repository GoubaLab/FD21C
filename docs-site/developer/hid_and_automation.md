# HID 键鼠与自动化编排开发

> **语言 / Language:** 中文 · [English](hid_and_automation.en.md)

本节介绍如何编写复合 HID 键鼠设备，以及如何直接编写或扩展 **`examples/hid_automation.py`** 的 JSON 自动化编排协议。

## 1. 复合 HID 报告描述符要点

`examples/hid_automation.py` 同时暴露 2 个 HID 接口：
- **Interface 0 (EP1 IN)**：标准 8 字节 Boot 键盘（`[modifiers, reserved, key1..key6]`）
- **Interface 1 (EP2 IN)**：5 键带滚轮鼠标，支持两种模式：
  - **`rel`（推荐，手机/桌面通用最稳）**：4 字节报告 `[buttons, dx(int8), dy(int8), wheel(int8)]`
  - **`abs`（桌面定点）**：6 字节报告 `[buttons, abs_x(uint16 LE 0..32767), abs_y(uint16 LE 0..32767), wheel(int8)]`

> **注意**：在绝对坐标鼠标描述符里配置 `Physical Min/Max (0..32767)` 后，声明滚轮（`09 38`）之前务必用 `35 00 45 00` 重置 `Physical Min/Max`，防止宿主机滚轮缩放异常。

## 2. 键鼠编排 JSON Schema

你可以直接在 Web 控制台 **`03+ 键鼠编排`** 编写并保存到 `automation-scripts/*.json`，也可以用脚本批量生成 JSON 后通过命令行或 Web 导入执行：

```json
{
  "name": "手机竖屏滑动测试",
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

### 支持的全部 `op` 动作原语

| `op` | 关键参数 | 作用 |
|---|---|---|
| `click` / `double_click` | `button` (`left`/`right`/`middle`), 可选 `x, y`, `hold` | 单击或双击 |
| `hold_click` | `button`, `duration`, 可选 `x, y` | 按住指定秒数后松开 |
| `mouse_down` / `mouse_up` | `button` (`left`/`right`/`middle`/`all`) | 分离式按下与松开 |
| `move` / `move_rel` | `x, y` 或 `dx, dy`, `duration` | 平滑定点移动或相对偏移移动 |
| `drag` / `drag_rel` | `button`, `x1,y1,x2,y2` 或 `dx,dy`, `duration` | 平滑按住拖拽 |
| `scroll` | `delta`（正=上，负=下）, `steps`, `interval` | 平滑滚轮滚动 |
| `type` / `key` | `text` 或 `combo`（如 `ctrl+c`, `gui+space`, `esc`, `enter`） | 键盘文本输入与组合快捷键 |
| `wait` | `seconds` 或 `min` + `max` | 固定等待或随机区间等待 |
| `loop` | `count`（`0`=无限）, `steps`（子步骤数组） | 嵌套循环块 |

## 3. 命令行直接运行编排文件

```bash
python3 -m fd21c.runner --port /dev/cu.wchusbserial10 examples/hid_automation.py automation-scripts/my_flow.json
```
