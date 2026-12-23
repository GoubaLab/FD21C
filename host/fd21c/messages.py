# FD21C 主机层 · 中英文消息目录（host launcher / inspection / enumeration / GUI）。
# Licensed under Apache-2.0, see ../../LICENSE.
# 新增语言：在 MESSAGES 里再加一门语言的键值块即可。默认中文，供测试断言保持稳定。
# 用法：from fd21c.messages import t, normalize_lang；t("insp.unknown_action", lang)。
MESSAGES = {
    "zh": {
        # --- start.py 本机启动器 API 错误 (boot.*) --------------------------
        "boot.bad_request": "请求无效",
        "boot.busy": "当前已有操作，请稍候。",
        "boot.confirm_host": "请先确认测试主机。",
        # --- inspection.py 开箱检查 (insp.*) --------------------------------
        "insp.port_changed": "端口已变化，请刷新列表并重新选择 CONTROL。",
        "insp.selftest_failed_no_demo": "CONTROL 自检未通过，未启动演示。",
        "insp.unknown_action": "未知操作",
        # --- enumeration.py 教学枚举设备 (enum.*) ---------------------------
        "enum.target_lost": "TARGET 连接中断或设备报错。请停止演示，检查接线。",
        "enum.no_vbus": "未检测到 TARGET 电压。保持 CONTROL 连接，用第二根数据线接上测试电脑。",
        # --- gui.py Facedancer / USBProxy 启动器 (gui.*) --------------------
        # 校验错误
        "gui.need_port_and_script": "请填写 CONTROL 串口并选择一个 Python 脚本",
        "gui.hex_required": "{label} 必须是十六进制，例如 1234 或 0x1234",
        "gui.hex_range": "{label} 必须在 0000..FFFF 范围",
        "gui.need_port": "请先选择 CONTROL 串口",
        # 表单标签 / 控件
        "gui.label_control_port": "CONTROL 串口（须手动选择）",
        "gui.btn_refresh": "刷新列表",
        "gui.label_script": "Facedancer 脚本",
        "gui.btn_choose_script": "选择脚本",
        "gui.chk_prefill": "旧 IN handler 预填充（非 NAK 检测）",
        "gui.note_baud": "默认 921600；1.5M / 2M 需先在本机测速验证；旧协议自动保持 115200。",
        "gui.chk_proxy": "USBProxy 模式（全速 HID / 低数据量设备）",
        "gui.label_vid": "VID（十六进制）",
        "gui.label_serial_opt": "序列号（可选）",
        "gui.note_proxy_wiring": "代理接线：真实 USB 设备 → 控制电脑；本板 CONTROL → 控制电脑；TARGET → 目标主机。",
        "gui.label_request_log": "请求日志（可选 JSONL）",
        "gui.btn_choose_new_file": "选择新文件",
        "gui.note_log": "日志默认最多 16 MiB，不覆盖已有文件；恢复会等待 5.25 秒并让 TARGET 断开。",
        # 运行时输出 / 对话框
        "gui.recovering": "正在恢复：保持 CONTROL 静默 5.25 秒，随后验证新会话；不会重放旧请求。",
        "gui.error_prefix": "错误：{exc}",
        "gui.dlg_busy_title": "串口占用",
        "gui.dlg_busy_body": "请先停止当前脚本/等待检查完成。",
        "gui.dlg_pick_title": "选择串口",
        "gui.dlg_pick_body": "请先选择 CONTROL 串口；不会自动试探其他设备。",
        "gui.proc_exit": "进程退出，状态 {code}",
        "gui.dlg_launch_fail_title": "无法启动",
        # 动作按钮
        "gui.btn_status": "状态",
        "gui.btn_selftest": "链路自检",
        "gui.btn_recover": "恢复链路",
        "gui.btn_check_proxy": "检查代理设备",
        "gui.btn_start": "启动",
        "gui.btn_stop": "停止",
        "gui.hint_bottom": "先连接 CONTROL 供电并查看 INFO。TARGET 接待测 USB 主机；链路自检不代表 TARGET 已实测通过。",
    },
    "en": {
        # --- start.py local launcher API errors (boot.*) --------------------
        "boot.bad_request": "Invalid request.",
        "boot.busy": "Another operation is in progress. Please wait.",
        "boot.confirm_host": "Confirm the test host first.",
        # --- inspection.py out-of-box checks (insp.*) -----------------------
        "insp.port_changed": "The port list changed. Refresh and reselect the CONTROL port.",
        "insp.selftest_failed_no_demo": "CONTROL self-test did not pass; the demo was not started.",
        "insp.unknown_action": "Unknown action.",
        # --- enumeration.py teaching enumeration device (enum.*) ------------
        "enum.target_lost": "TARGET link dropped or the device reported an error. Stop the demo and check the cabling.",
        "enum.no_vbus": "No TARGET voltage detected. Keep CONTROL connected and attach a second data cable to the test computer.",
        # --- gui.py Facedancer / USBProxy launcher (gui.*) ------------------
        # Validation errors
        "gui.need_port_and_script": "Enter the CONTROL port and choose a Python script.",
        "gui.hex_required": "{label} must be hexadecimal, e.g. 1234 or 0x1234.",
        "gui.hex_range": "{label} must be in the range 0000..FFFF.",
        "gui.need_port": "Select the CONTROL port first.",
        # Form labels / controls
        "gui.label_control_port": "CONTROL port (choose manually)",
        "gui.btn_refresh": "Refresh",
        "gui.label_script": "Facedancer script",
        "gui.btn_choose_script": "Choose script",
        "gui.chk_prefill": "Legacy IN-handler prefill (not NAK detection)",
        "gui.note_baud": "Default 921600; 1.5M / 2M must be speed-verified on this machine first; the legacy protocol stays at 115200 automatically.",
        "gui.chk_proxy": "USBProxy mode (full-speed HID / low-data devices)",
        "gui.label_vid": "VID (hex)",
        "gui.label_serial_opt": "Serial number (optional)",
        "gui.note_proxy_wiring": "Proxy wiring: real USB device → control computer; this board's CONTROL → control computer; TARGET → target host.",
        "gui.label_request_log": "Request log (optional JSONL)",
        "gui.btn_choose_new_file": "Choose new file",
        "gui.note_log": "The log is capped at 16 MiB by default and never overwrites an existing file; recovery waits 5.25 s and lets TARGET disconnect.",
        # Runtime output / dialogs
        "gui.recovering": "Recovering: keeping CONTROL idle for 5.25 s, then verifying a fresh session; no previous request is replayed.",
        "gui.error_prefix": "Error: {exc}",
        "gui.dlg_busy_title": "Port busy",
        "gui.dlg_busy_body": "Stop the current script or wait for the check to finish first.",
        "gui.dlg_pick_title": "Select port",
        "gui.dlg_pick_body": "Select the CONTROL port first; other devices are never probed automatically.",
        "gui.proc_exit": "Process exited, status {code}",
        "gui.dlg_launch_fail_title": "Cannot start",
        # Action buttons
        "gui.btn_status": "Status",
        "gui.btn_selftest": "Link self-test",
        "gui.btn_recover": "Recover link",
        "gui.btn_check_proxy": "Check proxy device",
        "gui.btn_start": "Start",
        "gui.btn_stop": "Stop",
        "gui.hint_bottom": "Connect CONTROL for power and read INFO first. Attach TARGET to the USB host under test; a link self-test does not mean TARGET is verified.",
    },
}
DEFAULT_LANG = "zh"


def normalize_lang(lang):
    return lang if lang in MESSAGES else DEFAULT_LANG


def t(key, lang=DEFAULT_LANG, **vars):
    lang = normalize_lang(lang)
    table = MESSAGES.get(lang) or {}
    text = table.get(key)
    if text is None:
        text = MESSAGES[DEFAULT_LANG].get(key, key)
    try:
        return text.format(**vars) if vars else text
    except Exception:
        return text
