#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# 教学示例 02：最小 HID 键盘，循环输入一段固定文本
# Tutorial example 02: a minimal HID keyboard that types a fixed string in a loop.
#
# 运行 / Run:
#   python3 -m fd21c.runner --port <CONTROL> examples/tutorial/02_hid_typer.py
#   Windows:  python -m fd21c.runner --port COM4 examples/tutorial/02_hid_typer.py
#
# 改参数不改码 / Tweak without editing code:
#   FD21C_TEXT=hi        要输入的文本 / the text to type
#   FD21C_INTERVAL=3     每轮之间的间隔秒数 / seconds between rounds
#   FD21C_IME=ctrl+space 可选：输入前先按的中英文切换组合键 / optional host IME toggle before typing
#
# 安全提示 / Safety: 这会在 TARGET 主机上真的敲键盘。只接你自己或已获授权的测试主机。
# This really types on the TARGET host. Only attach your own or an authorized test host.

import asyncio
import os
import sys

# hid_common.py 位于上一级 examples/ 目录。runner 只把脚本所在目录（examples/tutorial/）
# 加入 sys.path，所以这里手动把 examples/ 也加进来，才能 import 到它。
# hid_common.py lives in the parent examples/ directory. The runner only adds the script's own
# folder (examples/tutorial/) to sys.path, so we add examples/ here to make the import resolve.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from facedancer import main

# 复用 hid_common 里经实板验证的修正（2026-11-20 对 Android 主机验证）。
# Reuse the board-verified fixes from hid_common (verified 2026-11-20 against an Android host).
#   build_keyboard()          固定身份的标准 HID 键盘 / a standard HID keyboard with a fixed identity
#   attach_hid_idle_handlers  关键修正：应答 SET_IDLE，否则会被 STALL（见下）
#                             the key fix: answer SET_IDLE instead of stalling it (see below)
#   attach_report_pump        让按键报告不依赖主机 IN-NAK 事件即可发出
#                             makes key reports fire without relying on a host IN-NAK event
#   ime_prefix                按 FD21C_IME 先切换一次主机输入法 / optionally toggle the host IME first
from hid_common import build_keyboard, attach_hid_idle_handlers, attach_report_pump, ime_prefix


DEFAULT_TEXT = "fd21c "
DEFAULT_INTERVAL_S = 3.0


async def type_fixed_text(device):
    # 读取可调参数；都走 FD21C_* 环境变量，Web 控制台可零改动驱动同一脚本。
    # Read the tunable params; all via FD21C_* env vars so the Web Console can drive this unchanged.
    text = os.environ.get("FD21C_TEXT", DEFAULT_TEXT)
    interval = float(os.environ.get("FD21C_INTERVAL", DEFAULT_INTERVAL_S))

    # 标准等待枚举写法：等主机发完 SET_CONFIGURATION，configuration 才会被赋值。
    # Standard "wait for enumeration" pattern: configuration stays None until the host has
    # finished SET_CONFIGURATION.
    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    await asyncio.sleep(1.0)       # 给主机一点时间装好 HID 驱动 / let the host bind its HID driver
    await ime_prefix(device)       # 可选的中英文切换 / optional IME toggle

    while True:
        try:
            # type_string 把文本转成按键报告逐个发出；duration 控制每个键的停留时长。
            # type_string turns text into key reports sent one by one; duration is the per-key dwell.
            await device.type_string(text, duration=0.05)
        except Exception:
            # TARGET 被拔出或重新配置时不应让整个仿真崩掉。
            # A detached or reconfigured TARGET must not tear down the whole emulation.
            pass
        await asyncio.sleep(interval)


if __name__ == "__main__":
    # 三步组装，对应 hid_common.prepare_keyboard() 的内部步骤，这里拆开写以便看清每一步。
    # Three assembly steps (what hid_common.prepare_keyboard() does internally), spelled out so
    # each step is visible.
    emulated = build_keyboard()

    # 避坑：HID 设备必须应答 SET_IDLE。上游键盘把 "静默 STALL GET_INTERFACE" 的桩注册成了
    # 编号 10 的 class 请求，而 0x0A(=10) 同时是 HID SET_IDLE，于是每个 SET_IDLE 都被 STALL，
    # Windows 的 hidclass 在启动时发 SET_IDLE，失败就可能拒绝设备。attach_hid_idle_handlers 修好它。
    # Pitfall: a HID device must answer SET_IDLE. Upstream registered its "silently stall
    # GET_INTERFACE" stub as class request number 10, but 0x0A(=10) is also HID SET_IDLE, so every
    # SET_IDLE got stalled; Windows' hidclass sends SET_IDLE at startup and may reject the device on
    # failure. attach_hid_idle_handlers fixes that.
    attach_hid_idle_handlers(emulated)

    # 让按键报告在主机轮询时可靠送出（不依赖板子一定上报 IN-NAK 事件）。
    # Make key reports deliver reliably when the host polls (not dependent on an IN-NAK event).
    attach_report_pump(emulated)

    # 把设备和我们的主动协程一起交给 main()：被动响应 + 主动敲字同时进行。
    # Hand both the device and our active coroutine to main(): reactive handling + active typing.
    main(emulated, type_fixed_text(emulated))
