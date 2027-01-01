#!/usr/bin/env python3
"""Local web control surface for the FD21C RevC4.6 bench package.

Loopback-only HTTP + SSE server on the standard library, so the offline package
needs no new dependency. It drives the same fd21c CLI and runner the PowerShell
wrappers use; the browser never opens the serial port itself, which is what
makes facedancer emulation and fuzz reachable from a web page.

Run: .venv\\Scripts\\python.exe web-control\\server.py [--port 8713]
"""

import argparse
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import zlib
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import messages

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = Path(__file__).resolve().parent
FLASHER_DIR = ROOT / "web-flasher"
EXAMPLES = ROOT / "examples"
RUNS = ROOT / "web-control-runs"
FUZZ_OUT = ROOT / "fuzz-results"
AUTO_DIR = ROOT / "automation-scripts"
VENV_PY = ROOT / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")

sys.path.insert(0, str(EXAMPLES))
from hid_common import IME_SWITCHES  # noqa: E402  single source for the toggle presets

DEVICES = {
    "hello": {"script": "hid_hello_world.py", "title": "HID 键盘 · 自定义文本",
              "detail": "枚举成标准键盘后循环输入指定文本",
              "fields": [
                  {"name": "text", "label": "文本", "kind": "text", "default": "hello world ", "env": "FD21C_TEXT"},
                  {"name": "interval", "label": "间隔(s)", "kind": "number", "default": 5, "min": 0.2, "max": 60, "env": "FD21C_INTERVAL"},
                  {"name": "ime", "label": "切英文", "kind": "select", "default": "none", "options": sorted(IME_SWITCHES), "env": "FD21C_IME"},
              ]},
    "keyboard": {"script": "hid_keyboard.py", "title": "HID 键盘 · 台架问候",
                 "detail": "固定身份键盘，每 2 秒输入 fd21c",
                 "fields": [
                     {"name": "ime", "label": "切英文", "kind": "select", "default": "none", "options": sorted(IME_SWITCHES), "env": "FD21C_IME"},
                 ]},
    "composite": {"script": "composite_hid_bulk.py", "title": "复合 HID + bulk",
                  "detail": "vendor HID 报告回环 + bulk 回环，不产生键鼠输入", "fields": []},
    "loopback": {"script": "bulk_loopback.py", "title": "Bulk 回环",
                 "detail": "EP1 OUT → EP1 IN 回显，配 verify_loopback 使用", "fields": []},
    "mass_storage": {"script": "mass_storage.py", "title": "USB 大容量存储",
                     "detail": "BOT/SCSI bulk-only，挂载指定磁盘镜像", "fields": [], "image": True},
    "usb2shell": {"script": "usb2shell.py", "title": "usb2shell · CVE-2026-98232",
                  "detail": "恶意 UAS 大容量存储：目标内核自动扫描时把 64 字节栈回传给设备（仅授权测试）",
                  "fields": [
                      {"name": "bd6", "label": "MODE SENSE(6) bd", "kind": "number", "default": 55, "min": 0, "max": 255, "integer": True, "env": "FD21C_USB2SHELL_BD6"},
                      {"name": "bd10", "label": "MODE SENSE(10) bd", "kind": "number", "default": 51, "min": 0, "max": 65535, "integer": True, "env": "FD21C_USB2SHELL_BD10"},
                      {"name": "offset", "label": "写偏移(-1=安全)", "kind": "number", "default": -1, "min": -1, "max": 4095, "integer": True, "env": "FD21C_USB2SHELL_OFFSET"},
                  ]},
    "tesla_isw": {"script": "tesla_isw.py", "title": "Tesla ISW REMOVE_CMD（实验）",
                  "detail": "模拟带 Intel ISW 元数据的 U 盘；受影响 build 拔盘时 udev 执行 E:REMOVE_CMD（仅授权测试）",
                  "fields": [
                      {"name": "command", "label": "REMOVE_CMD", "kind": "text", "default": "/bin/sh -c \"printf usb-cmd-ok >/run/usb-cmd-marker\"", "env": "FD21C_ISW_CMD"},
                      {"name": "size_mib", "label": "整盘 MiB", "kind": "number", "default": 32, "min": 18, "max": 256, "integer": True, "env": "FD21C_ISW_SIZE_MIB"},
                      {"name": "fs_mib", "label": "分区 MiB", "kind": "number", "default": 16, "min": 16, "max": 64, "integer": True, "env": "FD21C_ISW_FS_MIB"},
                      {"name": "image", "label": "镜像路径(可空)", "kind": "text", "default": "", "optional": True, "env": "FD21C_ISW_IMAGE"},
                  ]},
    "usb2shell_chain": {"script": "usb2shell_chain.py", "title": "usb2shell · 完整链（实验）",
                        "detail": "CVE-2026-98232 全链规划：KASLR → sdev 重定向 → 伪造结构 → 拔盘回调；需按目标内核校准",
                        "fields": [
                            {"name": "mode", "label": "模式", "kind": "select", "default": "plan", "options": ["plan", "execute"], "env": "FD21C_USB2SHELL_CHAIN_MODE"},
                            {"name": "target", "label": "栈偏移", "kind": "number", "default": 63, "min": 0, "max": 4095, "integer": True, "env": "FD21C_USB2SHELL_OFFSET"},
                            {"name": "cmd", "label": "root 命令", "kind": "text", "default": "id", "env": "FD21C_USB2SHELL_CHAIN_CMD"},
                            {"name": "calib", "label": "calib.json(可空)", "kind": "text", "default": "", "optional": True, "env": "FD21C_USB2SHELL_CALIB"},
                        ]},
    "mouse": {"script": "hid_mouse.py", "title": "HID 鼠标 · 分辨率可配",
              "detail": "绝对/相对坐标，脚本化 move/click；随机乱点需显式开启",
              "fields": [
                  {"name": "width", "label": "宽", "kind": "number", "default": 1920, "min": 100, "max": 10000, "integer": True, "env": "FD21C_MOUSE_WIDTH"},
                  {"name": "height", "label": "高", "kind": "number", "default": 1080, "min": 100, "max": 10000, "integer": True, "env": "FD21C_MOUSE_HEIGHT"},
                  {"name": "mode", "label": "坐标", "kind": "select", "default": "abs", "options": ["abs", "rel"], "env": "FD21C_MOUSE_MODE"},
                  {"name": "interval", "label": "间隔(s)", "kind": "number", "default": 4, "min": 0.2, "max": 60, "env": "FD21C_MOUSE_INTERVAL"},
                  {"name": "random", "label": "随机乱点", "kind": "bool", "default": False, "env": "FD21C_MOUSE_RANDOM"},
              ]},
    "gps": {"script": "gps_nmea.py", "title": "USB GPS · NMEA 串口",
            "detail": "CDC-ACM 串口流 ($GPRMC/$GPGGA)；PC 串口工具可直接读取，安卓需配合模拟定位桥接 App，iOS 不支持串口改系统定位",
            "fields": [
                {"name": "lat", "label": "纬度", "kind": "number", "default": 31.2304, "min": -90, "max": 90, "env": "FD21C_GPS_LAT"},
                {"name": "lon", "label": "经度", "kind": "number", "default": 121.4737, "min": -180, "max": 180, "env": "FD21C_GPS_LON"},
                {"name": "alt", "label": "高度(m)", "kind": "number", "default": 10, "min": -1000, "max": 10000, "env": "FD21C_GPS_ALT"},
                {"name": "speed_kn", "label": "速度(kn)", "kind": "number", "default": 0, "min": 0, "max": 1000, "env": "FD21C_GPS_SPEED_KN"},
                {"name": "course", "label": "航向", "kind": "number", "default": 0, "min": 0, "max": 360, "env": "FD21C_GPS_COURSE"},
                {"name": "rate_hz", "label": "频率(Hz)", "kind": "number", "default": 1, "min": 0.1, "max": 10, "env": "FD21C_GPS_RATE_HZ"},
                {"name": "trajectory", "label": "航迹移动", "kind": "bool", "default": False, "env": "FD21C_GPS_TRAJECTORY"},
                {"name": "mode", "label": "模式", "kind": "select", "default": "clean", "options": ["clean", "fuzz"], "env": "FD21C_GPS_MODE"},
                {"name": "seed", "label": "fuzz seed", "kind": "number", "default": 0, "min": 0, "max": 2 ** 31 - 1, "integer": True, "env": "FD21C_GPS_SEED"},
                {"name": "confirm", "label": "确认测试机", "kind": "bool", "default": False, "env": "FD21C_GPS_CONFIRM_RAW"},
                {"name": "label", "label": "测试机标签", "kind": "text", "default": "", "optional": True, "env": "FD21C_GPS_LABEL"},
            ]},
    "badusb": {"script": "badusb_demo.py", "title": "BadUSB payload 演示",
               "detail": "键盘+鼠标复合 HID；默认 benign payload；自定义 payload 会真实操作主机",
               "fields": [{"name": "payload", "label": "payload 路径(可空)", "kind": "text",
                           "default": "", "optional": True, "env": "FD21C_PAYLOAD"}]},
    "cdc_acm": {"script": "cdc_acm.py", "title": "CDC-ACM 虚拟串口回环",
                "detail": "标准免驱虚拟串口（115200 8N1，带完整 ACM 类请求），收到的数据原样回显", "fields": []},
    "ftdi": {"script": "ftdi_echo.py", "title": "FTDI 串口回环",
             "detail": "FTDI vendor 请求 + bulk 回环（无实物仪器仅枚举验证）", "fields": []},
    "hackrf": {"script": "hackrf_info.py", "title": "HackRF 信息",
               "detail": "HackRF vendor 控制请求（无实物仪器仅枚举验证）", "fields": []},
}
DIAG_COMMANDS = {"info", "status", "uid", "selftest", "ping", "leds", "recover"}
PORT_RE = re.compile(r"COM\d{1,3}|/dev/[A-Za-z0-9._\-]+")


class Hub:
    """Fan-out of server events to every connected SSE client."""

    def __init__(self):
        self._subscribers = []
        self._lock = threading.Lock()

    def subscribe(self):
        channel = queue.Queue(maxsize=2000)
        with self._lock:
            self._subscribers.append(channel)
        return channel

    def unsubscribe(self, channel):
        with self._lock:
            if channel in self._subscribers:
                self._subscribers.remove(channel)

    def publish(self, event, data):
        payload = (event, data)
        with self._lock:
            subscribers = list(self._subscribers)
        for channel in subscribers:
            try:
                channel.put_nowait(payload)
            except queue.Full:
                pass


HUB = Hub()
STATE_LOCK = threading.Lock()
JOB = None          # running job, or None
LAST = None         # most recent finished job, for the UI after exit

import agent as agent_mod  # noqa: E402  same directory, stdlib-only

AGENT = agent_mod.Agent(HUB, {
    "diag": lambda a: run_diag(a["port"], a["command"],
                               [str(a["mask"])] if a.get("mask") is not None
                               else ([a["payload"]] if a.get("payload") else [])),
    "run": lambda a: Handler._run(None, {"port": a["port"], "device": a["device"],
                                         **a.get("params", {})}),
    "stop": lambda: stop_job(),
    "fuzz": lambda a: Handler._fuzz(None, {"port": a["port"], "cases": a.get("cases", 5),
                                           "model": a.get("model", False),
                                           "base": a.get("base", "vendor"),
                                           "seed": a.get("seed", 0),
                                           "confirm": a.get("confirm_test_host"),
                                           "label": a.get("target_label")}),
    "state": lambda: state_snapshot(),
})


def tail_trace(path, job, stop):
    """Follow the runner's JSONL request log and batch events to the browser."""

    handle = None
    batch = []
    last_flush = time.monotonic()
    while not stop.is_set():
        try:
            if handle is None and path.exists():
                handle = path.open("r", encoding="utf-8")
            if handle is not None:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    batch.append({k: record.get(k) for k in
                                  ("seq", "event", "endpoint", "bmRequestType", "bRequest",
                                   "wValue", "wIndex", "wLength", "source")})
            now = time.monotonic()
            if batch and (len(batch) >= 200 or now - last_flush >= 0.25):
                HUB.publish("trace", {"job": job["id"], "events": batch})
                batch = []
                last_flush = now
        except OSError:
            pass
        stop.wait(0.2)
    if handle is not None:
        handle.close()
    if batch:
        HUB.publish("trace", {"job": job["id"], "events": batch})


def pump_output(job, stop):
    proc = job["proc"]
    for line in proc.stdout:
        line = line.rstrip("\r\n")
        job["lines"].append(line)
        structured = None
        if line.startswith("{"):
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                record = None
            if record and record.get("event") in (
                "case_start", "case_end", "crash", "run_aborted",
                "scan_start", "scan_item", "scan_done",
                "auto_start", "auto_loop", "auto_step", "auto_done"
            ):
                structured = record
        if structured:
            if structured.get("event") == "case_end":
                job.setdefault("live_cases", []).append({
                    "case": structured.get("case"),
                    "name": structured.get("mutation"),
                    "target": structured.get("target"),
                    "field": structured.get("field"),
                    "strategy": structured.get("strategy"),
                    "configured": structured.get("configured"),
                    "wedge": structured.get("wedge"),
                    "alive": structured.get("host_alive"),
                })
            HUB.publish(structured["event"], structured)
        else:
            HUB.publish("log", {"job": job["id"], "line": line})
    rc = proc.wait()
    job["returncode"] = rc
    job["ended"] = time.time()
    stop.set()
    if job["kind"] == "fuzz":
        run_dir = (FUZZ_OUT / job["run_id"]) if job.get("run_id") else FUZZ_OUT
        summary = run_dir / "summary.json"
        if not summary.exists():
            summary = FUZZ_OUT / "summary.json"
        if summary.exists():
            try:
                job["results"] = json.loads(summary.read_text(encoding="utf-8"))
                HUB.publish("fuzz", {"job": job["id"], "run": job.get("run_id"),
                                     "results": job["results"]})
            except (OSError, json.JSONDecodeError):
                pass
        report_out = FUZZ_OUT / job["run_id"] if job.get("run_id") else FUZZ_OUT
        report = subprocess.run([str(VENV_PY), str(ROOT / "scripts/fuzz_report.py"),
                                 "--out", str(report_out)], cwd=str(ROOT), capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=60,
                                env=child_env())
        if report.returncode == 0:
            HUB.publish("report", {"path": report.stdout.strip(), "run": job.get("run_id")})
    with STATE_LOCK:
        global JOB, LAST
        if JOB is job:
            JOB = None
            LAST = job
    HUB.publish("state", state_snapshot())


def load_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def fuzz_dir(run_id=None):
    """Project directory for a fuzz run; default = newest project."""

    if run_id == "legacy":
        return FUZZ_OUT
    if run_id:
        if not RUN_ID_RE.fullmatch(run_id):
            raise BadRequest("srv.run_id_invalid")
        directory = FUZZ_OUT / run_id
        if not directory.is_dir():
            raise BadRequest("srv.project_not_found", run_id=run_id)
        return directory
    projects = [d for d in FUZZ_OUT.iterdir()
                if d.is_dir() and ((d / "run.json").exists() or (d / "summary.json").exists())]
    if projects:
        return max(projects, key=lambda d: d.stat().st_mtime)
    return FUZZ_OUT


PROJECTS_PATH = FUZZ_OUT / "projects.json"
BASE_SCRIPT = {"vendor": "bulk_loopback.py", "hid": "hid_keyboard.py",
               "msc": "mass_storage.py", "cdc": "cdc_acm.py", "uas": "usb2shell.py",
               "fs": "mass_storage.py"}


def load_projects():
    return load_json(PROJECTS_PATH, [])


def save_projects(projects):
    PROJECTS_PATH.write_text(json.dumps(projects, ensure_ascii=False, indent=2) + chr(10),
                             encoding="utf-8")


def ensure_project(base, name=None, mode="legacy", seed=0):
    projects = load_projects()
    pid = f"auto-{base}"
    for entry in projects:
        if entry["id"] == pid:
            return entry
    entry = {"id": pid, "name": name or f"自动 · {base}", "base": base, "mode": mode,
             "seed": seed, "initialized": False,
             "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    projects.append(entry)
    save_projects(projects)
    (FUZZ_OUT / pid).mkdir(parents=True, exist_ok=True)
    return entry


def pick_stage_baseline(project, base):
    """Return this project's own stage source, or None.

    There is deliberately no fallback to an unrelated trace in web-control-runs:
    a trace from another host/base must not be presented as this target's
    baseline. Re-record the baseline in the current project instead.
    """
    pdir = FUZZ_OUT / project["id"]
    custom_stages = pdir / "stages.json"
    if custom_stages.is_file() and custom_stages.stat().st_size > 0:
        return custom_stages
    baseline = pdir / "baseline.jsonl"
    if baseline.is_file() and baseline.stat().st_size > 0:
        meta = load_json(pdir / "baseline.meta.json", {}) or {}
        if (meta.get("project") not in (None, project["id"])
                or meta.get("base") not in (None, base)):
            raise BadRequest("srv.stage_baseline_mismatch")
        return baseline
    return None


def capture_baseline(entry, port):
    baseline = FUZZ_OUT / entry["id"] / "baseline.jsonl"
    baseline.unlink(missing_ok=True)
    command = [str(VENV_PY), "-m", "fd21c.runner", "--port", port,
               "--log", str(baseline), str(EXAMPLES / BASE_SCRIPT[entry["base"]])]
    if entry["base"] == "msc":
        image = ROOT / "base-images" / "msc-base.img"
        if not image.exists():
            import fuzz_model
            fuzz_model.base_device("msc")
        command.append(str(image))
    elif entry["base"] == "fs":
        # Build a dedicated baseline image directly (no device/mmap held here),
        # so recording never contends with the per-process fuzz seed files.
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "scripts"))
        from fat_mutate import build_seed_image
        image = ROOT / "base-images" / f"fs-baseline-{entry['id']}.img"
        image.write_bytes(build_seed_image(16, "FD21C", "fat16", True)[0])
        command.append(str(image))
    try:
        subprocess.run(command, cwd=str(ROOT), capture_output=True,
                       timeout=20 if entry["base"] in ("msc", "fs") else 8, env=child_env())
    except subprocess.TimeoutExpired:
        pass
    except Exception:
        pass
    configured = False
    if baseline.exists():
        for line in baseline.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("event") == "usb.setup" and record.get("bRequest") == 9:
                configured = True
    try:
        (FUZZ_OUT / entry["id"] / "baseline.meta.json").write_text(json.dumps({
            "schema": "fd21c-baseline-v1",
            "project": entry["id"],
            "base": entry["base"],
            "port": port,
            "configured": configured,
            "captured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    projects = load_projects()
    for item in projects:
        if item["id"] == entry["id"]:
            item["initialized"] = configured
    save_projects(projects)
    HUB.publish("project", {"id": entry["id"], "initialized": configured})


FUZZABLE_STAGE_NAMES = {
    "device_descriptor", "configuration_descriptor", "string_descriptor",
    "string_descriptor_zero", "hid_report_descriptor",
    "scsi_test_unit_ready", "scsi_request_sense", "scsi_inquiry",
    "scsi_mode_sense_6", "scsi_mode_sense_10", "scsi_read_capacity",
    "scsi_read_capacity_16", "scsi_read_10", "scsi_read_16",
}
MSC_OP_STAGE_MAP = {
    0x00: "scsi_test_unit_ready", 0x03: "scsi_request_sense", 0x12: "scsi_inquiry",
    0x1A: "scsi_mode_sense_6", 0x5A: "scsi_mode_sense_10", 0x25: "scsi_read_capacity",
    0x9E: "scsi_read_capacity_16", 0x28: "scsi_read_10", 0x88: "scsi_read_16",
}


def extract_stages_from_jsonl(path: Path):
    out = []
    counts = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("event") == "usb.out":
            raw = (record.get("data") or {}).get("hex", "")
            if len(raw) >= 32 and raw[:8] == "55534243":
                stage = MSC_OP_STAGE_MAP.get(int(raw[30:32], 16))
                if stage:
                    counts[stage] = counts.get(stage, 0) + 1
                    out.append({"stage": stage, "occ": counts[stage], "enabled": True, "fuzzable": True})
            continue
        if record.get("event") != "usb.setup":
            continue
        rt, req, val = record.get("bmRequestType"), record.get("bRequest"), record.get("wValue", 0)
        stage = None
        if rt == 0x80 and req == 6:
            stage = {1: "device_descriptor", 2: "configuration_descriptor",
                     3: "string_descriptor", 6: "device_qualifier_descriptor"}.get(val >> 8)
        elif rt == 0x81 and req == 6 and (val >> 8) == 0x22:
            stage = "hid_report_descriptor"
        elif rt == 0x00 and req == 5:
            stage = "set_address"
        elif rt == 0x00 and req == 9:
            stage = "set_configuration"
        if stage:
            counts[stage] = counts.get(stage, 0) + 1
            fuzzable = stage in FUZZABLE_STAGE_NAMES
            out.append({"stage": stage, "occ": counts[stage], "enabled": fuzzable, "fuzzable": fuzzable})
    return out


def load_project_stages(project_id: str):
    if not RUN_ID_RE.fullmatch(project_id or ""):
        raise BadRequest("srv.project_id_invalid")
    pdir = FUZZ_OUT / project_id
    custom_path = pdir / "stages.json"
    baseline_path = pdir / "baseline.jsonl"
    has_baseline = baseline_path.is_file() and baseline_path.stat().st_size > 0
    if custom_path.is_file():
        data = load_json(custom_path, {})
        entries = data.get("stages", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        stages = []
        for item in entries:
            if not isinstance(item, dict) or not item.get("stage"):
                continue
            st = str(item["stage"])
            stages.append({
                "stage": st,
                "occ": int(item.get("occ", 1)),
                "enabled": bool(item.get("enabled", True)),
                "fuzzable": st in FUZZABLE_STAGE_NAMES,
                "fields": item.get("fields") or [],
            })
        return {"project": project_id, "source": "custom", "has_baseline": has_baseline,
                "stages": stages, "available_stages": sorted(FUZZABLE_STAGE_NAMES)}
    stages = extract_stages_from_jsonl(baseline_path) if has_baseline else []
    return {"project": project_id, "source": "baseline" if has_baseline else "empty",
            "has_baseline": has_baseline, "stages": stages,
            "available_stages": sorted(FUZZABLE_STAGE_NAMES)}


def ensure_fuzz_report(directory: Path, lang: str = "zh", force: bool = False):
    # The Markdown report is language-specific and cached per language
    # (report.md for zh, report.<lang>.md otherwise); report.json is neutral.
    lang = lang if lang in ("zh", "en") else "zh"
    md_path = directory / ("report.md" if lang == "zh" else f"report.{lang}.md")
    js_path = directory / "report.json"
    if force or not md_path.is_file() or not js_path.is_file():
        if not (directory / "summary.json").is_file() and not (directory / "run.json").is_file():
            return None
        proc = subprocess.run(
            [str(VENV_PY), str(ROOT / "scripts/fuzz_report.py"), "--out", str(directory),
             "--lang", lang, "--report", str(md_path)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=60, env=child_env()
        )
        if proc.returncode != 0:
            raise BadRequest("srv.report_gen_failed", detail=(proc.stderr or proc.stdout)[-300:])
    if not md_path.is_file():
        return None
    return {
        "path": str(md_path),
        "run": directory.name,
        "markdown": md_path.read_text(encoding="utf-8", errors="replace"),
        "structured": load_json(js_path, None),
    }


def discover_firmwares():
    """Dynamically scan all .bin firmware images (no hardcoded v0.8.0 lock)."""
    candidates = [
        (ROOT / "build" / "iap-app", "update", "本地编译 IAP 应用"),
        (ROOT / "build" / "fw", "install", "本地编译直刷全片"),
        (ROOT / "Binaries", None, "交付固件目录"),
        (FLASHER_DIR / "firmware", None, "内置固件目录"),
    ]
    found = []
    seen_paths = set()
    for directory, default_role, group_label in candidates:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.bin"), key=lambda p: p.stat().st_mtime, reverse=True):
            resolved = path.resolve()
            if resolved in seen_paths or not path.is_file():
                continue
            seen_paths.add(resolved)
            name_lower = path.name.lower()
            if default_role:
                role = default_role
            elif "-app" in name_lower or "update" in name_lower:
                role = "update"
            elif "-install" in name_lower:
                role = "install"
            else:
                role = "any"
            data = path.read_bytes()
            stat = path.stat()
            rel = path.relative_to(ROOT).as_posix()
            fw_id = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:12]
            found.append({
                "id": fw_id,
                "filename": path.name,
                "relpath": rel,
                "label": f"{group_label} · {path.name}",
                "role": role,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "crc32": zlib.crc32(data) & 0xFFFFFFFF,
                "mtime": int(stat.st_mtime),
                "url": f"/api/flasher/firmware?id={fw_id}",
            })
    found.sort(key=lambda item: (0 if item["relpath"].startswith("build/") else 1, -item["mtime"]))
    return found


def fuzz_projects():
    out = []
    for directory in sorted(FUZZ_OUT.iterdir(), key=lambda d: d.stat().st_mtime, reverse=True):
        if directory.is_dir() and ((directory / "run.json").exists() or (directory / "summary.json").exists()):
            meta = load_json(directory / "run.json", {})
            meta["id"] = directory.name
            meta["crashes"] = len(load_json(directory / "crashes.json", []))
            meta.setdefault("project", f"hist-{meta.get('base', 'vendor')}")
            out.append(meta)
    if (FUZZ_OUT / "summary.json").exists():
        out.append({"id": "legacy", "mode": "legacy", "crashes": len(load_json(FUZZ_OUT / "crashes.json", []))})
    return out


def state_snapshot():
    with STATE_LOCK:
        job = JOB or LAST
        running = JOB is not None
    if job is None:
        return {"running": False, "job": None}
    return {"running": running, "job": {
        "id": job["id"], "kind": job["kind"], "port": job["port"],
        "device": job.get("device"), "started": job["started"], "ended": job.get("ended"),
        "returncode": job.get("returncode"), "run_id": job.get("run_id"),
        "log_path": str(job["log_path"]) if job["log_path"] else None,
        "line_count": len(job["lines"]), "results": job.get("results"),
    }}


def child_env(extra=None):
    # Windows children otherwise emit GBK on stderr, which garbles the UI.
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


def start_job(kind, port, command, env=None, device=None, log_path=None):
    global JOB
    with STATE_LOCK:
        if JOB is not None:
            raise BusyError("srv.busy_start")
        RUNS.mkdir(parents=True, exist_ok=True)
        job = {"id": f"{kind}-{int(time.time())}", "kind": kind, "port": port, "device": device,
               "started": time.time(), "ended": None, "returncode": None, "lines": deque(maxlen=4000),
               "log_path": log_path, "results": None}
        proc = subprocess.Popen(command, cwd=str(ROOT), env=child_env(env), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", bufsize=1)
        job["proc"] = proc
        JOB = job
    stop = threading.Event()
    job["stop"] = stop
    threading.Thread(target=pump_output, args=(job, stop), daemon=True).start()
    if log_path is not None:
        threading.Thread(target=tail_trace, args=(log_path, job, stop), daemon=True).start()
    HUB.publish("state", state_snapshot())
    return job


def stop_job():
    with STATE_LOCK:
        job = JOB
    if job is None:
        raise BusyError("srv.no_running_job")
    proc = job["proc"]
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    return state_snapshot()


class AppError(RuntimeError):
    """A user-facing error carrying a catalog key; localized at the response boundary."""

    def __init__(self, key, **params):
        self.key = key
        self.params = params
        super().__init__(messages.t(key, **params))  # str(exc) uses the default language

    def localize(self, lang):
        return messages.t(self.key, lang, **self.params)


class BusyError(AppError):
    pass


class BadRequest(AppError):
    pass


def list_ports():
    from serial.tools import list_ports

    return [{"port": p.device, "description": p.description, "vid": p.vid, "pid": p.pid,
             "serial_number": p.serial_number,
             "looks_like_control": p.vid == 0x1A86} for p in list_ports.comports()]


def run_diag(port, command, args):
    if command not in DIAG_COMMANDS:
        raise BadRequest("srv.unknown_diag", command=command)
    argv = [str(VENV_PY), "-m", "fd21c.cli", "--port", port, command] + args
    with STATE_LOCK:
        if JOB is not None:
            raise BusyError("srv.busy_diag")
    try:
        proc = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60, env=child_env())
    except subprocess.TimeoutExpired:
        raise BadRequest("srv.diag_timeout")
    return {"command": command, "port": port, "returncode": proc.returncode,
            "stdout": proc.stdout, "stderr": proc.stderr}


def checked_port(value):
    if not isinstance(value, str) or not PORT_RE.fullmatch(value):
        raise BadRequest("srv.port_invalid")
    return value


def checked_text(value, limit=200):
    if not isinstance(value, str) or not value or len(value) > limit:
        raise BadRequest("srv.text_len", limit=limit)
    if any(ord(c) < 0x20 or ord(c) > 0x7E for c in value):
        raise BadRequest("srv.text_ascii_only")
    return value


def validate_field(field, value):
    kind = field["kind"]
    if kind == "text":
        if value == "" and field.get("optional"):
            return ""
        return checked_text(value, 200)
    if kind == "number":
        return str(checked_number(value, field["min"], field["max"],
                                  integer=field.get("integer", False)))
    if kind == "select":
        if value not in field["options"]:
            raise BadRequest("srv.field_select_oneof", label=field["label"], options=field["options"])
        return str(value)
    if kind == "bool":
        return "1" if value in (True, 1, "1", "true") else "0"
    raise BadRequest("srv.unknown_field_kind", kind=kind)


def checked_image(value):
    if not isinstance(value, str) or not value:
        raise BadRequest("srv.image_required")
    path = Path(value)
    if path.suffix.lower() not in (".img", ".bin", ".iso"):
        raise BadRequest("srv.image_ext")
    if not path.is_file():
        raise BadRequest("srv.image_missing", path=path)
    return path.resolve()


def checked_number(value, low, high, integer=False):
    try:
        number = int(value) if integer else float(value)
    except (TypeError, ValueError):
        raise BadRequest("srv.number_invalid")
    if not low <= number <= high:
        raise BadRequest("srv.number_range", low=low, high=high)
    return number


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "FD21CControl/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def handle_one_request(self):
        # A browser dropping an idle keep-alive socket otherwise logs a traceback.
        try:
            super().handle_one_request()
        except ConnectionError:
            self.close_connection = True

    # -- helpers ---------------------------------------------------------

    def _local_only(self):
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            self._json(403, {"error": messages.t("srv.loopback_only", self._lang())})
            return False
        return True

    def _host_ok(self):
        # Under DNS rebinding both the page origin and Host are the attacker's
        # domain, so the Origin check only means something for a loopback Host.
        host = self.headers.get("Host", "")
        if not host:
            return True
        names = ("127.0.0.1", "localhost", "[::1]")
        port = self.server.server_port
        allowed = {f"{name}:{port}" for name in names}
        if port == 80:
            allowed.update(names)
        return host in allowed

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return urlparse(origin).netloc == self.headers.get("Host", "")

    def _json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _query(self, name, default=None):
        query = dict(pair.split("=", 1) for pair in urlparse(self.path).query.split("&") if "=" in pair)
        return query.get(name, default)

    def _lang(self):
        # Per-request UI language: ?lang=.. first, then the X-Lang header, else the default (zh).
        lang = self._query("lang") or self.headers.get("X-Lang") or messages.DEFAULT_LANG
        return messages.normalize_lang(lang)

    def _localize_device(self, key, spec, lang):
        # Translate only the human-readable values; keys, script and field structure stay intact.
        out = dict(id=key, **spec)
        out["title"] = messages.t(f"srv.dev.{key}.title", lang)
        out["detail"] = messages.t(f"srv.dev.{key}.detail", lang)
        if spec.get("fields"):
            out["fields"] = [dict(field, label=messages.t(f"srv.dev.{key}.field.{field['name']}", lang))
                             for field in spec["fields"]]
        return out

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 64 * 1024:
            raise BadRequest("srv.body_too_large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            raise BadRequest("srv.body_not_json")
        if not isinstance(data, dict):
            raise BadRequest("srv.body_not_object")
        return data

    def _static(self, name, base_dir=WEB_DIR):
        target = (base_dir / name).resolve()
        if not target.is_relative_to(base_dir.resolve()) or not target.is_file():
            self._json(404, {"error": "not found"})
            return
        kinds = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
                 ".json": "application/json; charset=utf-8", ".png": "image/png",
                 ".bin": "application/octet-stream", ".md": "text/markdown; charset=utf-8"}
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", kinds.get(target.suffix.lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # -- routes ----------------------------------------------------------

    def do_GET(self):
        if not self._local_only():
            return
        if not self._host_ok():
            return self._json(403, {"error": messages.t("srv.host_loopback", self._lang())})
        try:
            return self._get()
        except BadRequest as exc:
            return self._json(400, {"error": exc.localize(self._lang())})
        except Exception as exc:
            return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

    def _get(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._static("index.html")
        if path in ("/app.js", "/style.css", "/flasher.js", "/automation.js",
                    "/i18n.js", "/i18n-strings.js"):
            return self._static(path.lstrip("/"))
        if path == "/api/flasher/firmwares":
            return self._json(200, {"firmwares": discover_firmwares()})
        if path == "/api/flasher/firmware":
            fw_id = self._query("id")
            match = next((f for f in discover_firmwares() if f["id"] == fw_id), None)
            if match is None:
                return self._json(404, {"error": messages.t("srv.firmware_not_found", self._lang())})
            body = (ROOT / match["relpath"]).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/flasher":
            self.send_response(302)
            self.send_header("Location", "/flasher/")
            self.end_headers()
            return
        if path.startswith("/flasher/"):
            rel = path[len("/flasher/"):] or "index.html"
            return self._static(rel, base_dir=FLASHER_DIR)
        if path == "/api/ports":
            return self._json(200, {"ports": list_ports()})
        if path == "/api/state":
            return self._json(200, state_snapshot())
        if path == "/api/devices":
            lang = self._lang()
            return self._json(200, {"devices": [self._localize_device(key, spec, lang)
                                                for key, spec in DEVICES.items()]})
        if path == "/api/automation/scripts":
            return self._json(200, {"scripts": self._list_automations()})
        if path == "/api/log":
            with STATE_LOCK:
                job = JOB or LAST
            lines = list(job["lines"]) if job else []
            return self._json(200, {"job": job["id"] if job else None, "lines": lines})
        if path == "/api/fuzz/projects":
            projects = load_projects()
            runs = fuzz_projects()
            for entry in projects:
                entry["runs"] = sum(1 for r in runs if r.get("project") == entry["id"])
                entry["has_custom_stages"] = (FUZZ_OUT / entry["id"] / "stages.json").is_file()
            return self._json(200, {"projects": projects})
        if path == "/api/fuzz/projects/stages":
            project_id = self._query("project")
            if not project_id:
                raise BadRequest("srv.missing_project_param")
            return self._json(200, load_project_stages(project_id))
        if path == "/api/fuzz/runs":
            project = self._query("project")
            runs = fuzz_projects()
            if project:
                runs = [r for r in runs if r.get("project") == project]
            return self._json(200, {"runs": runs})
        if path == "/api/fuzz/results":
            directory = fuzz_dir(self._query("run"))
            summary = directory / "summary.json"
            if not summary.exists():
                return self._json(200, {"results": [], "cases": [], "run": directory.name})
            try:
                results = json.loads(summary.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                return self._json(500, {"error": messages.t("srv.summary_read_failed", self._lang(), detail=exc)})
            cases = [{"case": r["case"],
                      "stderr": (directory / f"case-{r['case']:02d}.stderr.txt").exists()}
                     for r in results]
            return self._json(200, {"results": results, "cases": cases, "run": directory.name})
        if path == "/api/fuzz/crashes":
            directory = fuzz_dir(self._query("run"))
            return self._json(200, {"crashes": load_json(directory / "crashes.json", []),
                                    "run": directory.name})
        if path == "/api/fuzz/graph":
            directory = fuzz_dir(self._query("run"))
            query = dict(pair.split("=", 1) for pair in urlparse(self.path).query.split("&") if "=" in pair)
            run_meta = load_json(directory / "run.json", {})
            base = query.get("base") or run_meta.get("base") or "vendor"
            if base not in ("vendor", "hid", "msc", "cdc", "uas", "fs"):
                return self._json(400, {"error": messages.t("srv.base_oneof", self._lang())})
            device = None
            try:
                import fuzz_model
                device = fuzz_model.base_device(base)
                configuration = device.configurations[1]
                blobs, report = fuzz_model.base_descriptors(device)
                tree = {"id": "device", "label": f"device {device.vendor_id:04x}:{device.product_id:04x}",
                        "children": [{"id": "config", "label": f"config ({len(blobs['config'])}B)", "children": []}]}
                for interface in configuration.get_interfaces():
                    node = {"id": f"iface{interface.number}",
                            "label": f"iface{interface.number} class={interface.class_number}", "children": []}
                    for endpoint in interface.get_endpoints():
                        node["children"].append({"id": f"ep{endpoint.number}",
                                                 "label": f"ep{endpoint.number} {'IN' if endpoint.direction == 1 else 'OUT'}",
                                                 "children": []})
                    if report is not None and interface.number == 0:
                        node["children"].append({"id": "hid_report",
                                                 "label": f"HID report ({len(blobs.get('hid_report', b''))}B)",
                                                 "children": []})
                    tree["children"][0]["children"].append(node)
            except Exception:
                tree = {
                    "id": "device", "label": f"device ({base})",
                    "children": [
                        {"id": "config", "label": "config", "children": [
                            {"id": "iface0", "label": "iface0", "children": [
                                {"id": "ep1", "label": "ep1", "children": []},
                            ]},
                        ]},
                    ],
                }
            finally:
                # fs/msc base devices hold a RawDiskImage mmap + a per-process
                # image file; this long-lived server builds a tree per request,
                # so release the handle instead of leaking it (and letting the
                # next same-pid rewrite hit Windows' mmap lock). Non-storage
                # bases have no disk_image.
                image = getattr(device, "disk_image", None) if device is not None else None
                if image is not None:
                    try:
                        image.close()
                    except Exception:
                        pass
            summary = load_json(directory / "summary.json", [])
            cases = [{"case": r["case"], "name": r["mutation"], "target": r.get("target"),
                      "field": r.get("field"), "strategy": r.get("strategy"),
                      "configured": r.get("configured"), "wedge": r.get("wedge"),
                      "alive": r.get("host_alive")} for r in summary]
            with STATE_LOCK:
                live_job = JOB
            if live_job and live_job.get("kind") == "fuzz" and live_job.get("run_id") == directory.name:
                by_case = {c["case"]: c for c in cases}
                for lc in live_job.get("live_cases", []):
                    by_case[lc["case"]] = lc
                cases = [by_case[k] for k in sorted(by_case)]
            return self._json(200, {"tree": tree, "cases": cases, "run": directory.name, "base": base,
                                    "crashes": load_json(directory / "crashes.json", [])})
        if path == "/api/fuzz/scan":
            return self._json(200, load_json(FUZZ_OUT / "host-scan-latest.json", {"results": []}))
        if path == "/api/fuzz/report":
            directory = fuzz_dir(self._query("run"))
            data = ensure_fuzz_report(directory, self._lang(), force=False)
            if data is None:
                return self._json(404, {"error": messages.t("srv.no_report_yet", self._lang())})
            return self._json(200, data)
        if re.fullmatch(r"/api/fuzz/case/\d{1,2}/packets", path):
            index = int(path.split("/")[4])
            trace = fuzz_dir(self._query("run")) / f"case-{index:02d}.jsonl"
            if not trace.is_file():
                return self._json(404, {"error": messages.t("srv.case_no_trace", self._lang())})
            packets = []
            pending = None
            for line in trace.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                event = record.get("event")
                if event == "usb.setup":
                    pending = (f"rt={record['bmRequestType']:02x} req={record['bRequest']:02x} "
                               f"v={record['wValue']:04x} i={record['wIndex']:04x} l={record['wLength']} "
                               f"raw={(record.get('data') or {}).get('hex', '')}")
                elif event == "usb.in_submit":
                    packets.append({"setup": pending or "(non-control)", "endpoint": record.get("endpoint"),
                                    "response": (record.get("data") or {}).get("hex", "")})
                    pending = None
                elif event == "usb.out":
                    packets.append({"setup": "(host OUT)", "endpoint": record.get("endpoint"),
                                    "response": (record.get("data") or {}).get("hex", "")})
            return self._json(200, {"case": index, "packets": packets})
        if path.startswith("/api/fuzz/case/"):
            match = re.fullmatch(r"/api/fuzz/case/(\d{1,2})/(stderr|stdout|trace)", path)
            if not match:
                return self._json(404, {"error": "not found"})
            index, kind = int(match.group(1)), match.group(2)
            name = f"case-{index:02d}." + {"stderr": "stderr.txt", "stdout": "stdout.txt",
                                          "trace": "jsonl"}[kind]
            target = fuzz_dir(self._query("run")) / name
            if not target.is_file():
                return self._json(404, {"error": messages.t("srv.case_no_file", self._lang())})
            return self._json(200, {"case": index, "kind": kind, "text": target.read_text(encoding="utf-8", errors="replace")})
        if path == "/api/agent/config":
            config = agent_mod.load_config()
            return self._json(200, {"base_url": config.get("base_url", ""),
                                    "model": config.get("model", ""),
                                    "has_key": bool(config.get("api_key")),
                                    "write_dirs": config.get("write_dirs", agent_mod.DEFAULT_WRITE_DIRS),
                                    "busy": AGENT.busy()})
        if path == "/api/events":
            return self._sse()
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._local_only():
            return
        if not self._host_ok():
            return self._json(403, {"error": messages.t("srv.host_loopback", self._lang())})
        if not self._origin_ok():
            return self._json(403, {"error": messages.t("srv.cross_origin", self._lang())})
        path = urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/diag":
                return self._json(200, self._diag(body))
            if path == "/api/run":
                return self._json(200, self._run(body))
            if path == "/api/fuzz":
                return self._json(200, self._fuzz(body))
            if path == "/api/fuzz/scan":
                return self._json(200, self._fuzz_scan(body))
            if path == "/api/fuzz/resume":
                return self._json(200, self._fuzz_resume(body))
            if path == "/api/fuzz/replay":
                return self._json(200, self._fuzz_replay(body))
            if path == "/api/fuzz/runs/delete":
                return self._json(200, self._delete_fuzz_run(body))
            if path == "/api/make_image":
                return self._json(200, self._make_image(body))
            if path == "/api/fuzz/report":
                directory = fuzz_dir(body.get("run"))
                data = ensure_fuzz_report(directory, self._lang(), force=True)
                if data is None:
                    raise BadRequest("srv.no_case_data")
                return self._json(200, data)
            if path == "/api/stop":
                return self._json(200, stop_job())
            if path == "/api/automation/scripts":
                return self._json(200, self._save_automation(body))
            if path == "/api/automation/scripts/delete":
                return self._json(200, self._delete_automation(body))
            if path == "/api/automation/scripts/batch_delete":
                return self._json(200, self._batch_delete_automations(body))
            if path == "/api/automation/scripts/duplicate":
                return self._json(200, self._duplicate_automation(body))
            if path == "/api/automation/run":
                return self._json(200, self._run_automation(body))
            if path == "/api/fuzz/projects/stages":
                pid = str(body.get("project", "")).strip()
                if not RUN_ID_RE.fullmatch(pid):
                    raise BadRequest("srv.project_id_invalid")
                pdir = FUZZ_OUT / pid
                pdir.mkdir(parents=True, exist_ok=True)
                custom_path = pdir / "stages.json"
                if body.get("reset"):
                    custom_path.unlink(missing_ok=True)
                    return self._json(200, load_project_stages(pid))
                raw_stages = body.get("stages")
                if not isinstance(raw_stages, list):
                    raise BadRequest("srv.stages_array")
                cleaned = []
                for idx, item in enumerate(raw_stages):
                    if not isinstance(item, dict) or not str(item.get("stage", "")).strip():
                        raise BadRequest("srv.stage_missing_name", n=idx + 1)
                    st = str(item["stage"]).strip()
                    occ = checked_number(item.get("occ", 1), 1, 999, integer=True)
                    entry = {"stage": st, "occ": occ, "enabled": bool(item.get("enabled", True))}
                    if isinstance(item.get("fields"), list) and item["fields"]:
                        entry["fields"] = [str(f).strip() for f in item["fields"] if str(f).strip()]
                    cleaned.append(entry)
                custom_path.write_text(json.dumps({
                    "project": pid,
                    "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "stages": cleaned,
                }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                return self._json(200, load_project_stages(pid))
            if path == "/api/fuzz/projects":
                name = str(body.get("name", "")).strip()
                base = body.get("base", "vendor")
                if not name or len(name) > 40:
                    raise BadRequest("srv.project_name_len")
                if base not in BASE_SCRIPT:
                    raise BadRequest("srv.base_device_oneof")
                slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-") or "project"
                pid = f"{slug}-{time.strftime('%H%M%S')}"
                projects = load_projects()
                projects.append({"id": pid, "name": name, "base": base,
                                 "mode": body.get("mode", "stage"),
                                 "seed": checked_number(body.get("seed", 0), 0, 2 ** 31 - 1, integer=True),
                                 "initialized": False,
                                 "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
                save_projects(projects)
                (FUZZ_OUT / pid).mkdir(parents=True, exist_ok=True)
                return self._json(200, {"id": pid})
            if path == "/api/fuzz/projects/init":
                projects = load_projects()
                entry = next((e for e in projects if e["id"] == body.get("project")), None)
                if entry is None:
                    raise BadRequest("srv.project_missing")
                with STATE_LOCK:
                    if JOB is not None:
                        raise BusyError("srv.busy_init")
                threading.Thread(target=capture_baseline, args=(entry, checked_port(body.get("port"))),
                                 daemon=True).start()
                return self._json(200, {"started": True})
            if path == "/api/agent/config":
                config = agent_mod.load_config()
                for key in ("base_url", "model", "api_key"):
                    if key in body:
                        config[key] = str(body[key])
                if "write_dirs" in body:
                    dirs = body["write_dirs"]
                    if not isinstance(dirs, list) or not dirs:
                        raise BadRequest("srv.write_dirs_list")
                    for entry in dirs:
                        resolved = (ROOT / entry).resolve()
                        if ROOT not in resolved.parents or resolved.name in (".venv", "Binaries"):
                            raise BadRequest("srv.write_dirs_forbidden", entry=entry)
                    config["write_dirs"] = dirs
                agent_mod.save_config(config)
                return self._json(200, {"ok": True})
            if path == "/api/agent/chat":
                message = str(body.get("message", "")).strip()
                if not message:
                    raise BadRequest("srv.message_empty")
                AGENT.start(message)
                return self._json(200, {"ok": True})
            if path == "/api/agent/stop":
                AGENT.stop.set()
                return self._json(200, {"ok": True})
            if path == "/api/agent/reset":
                if AGENT.busy():
                    raise BusyError("srv.busy_reset")
                AGENT.history.clear()
                return self._json(200, {"ok": True})
            if path == "/api/verify_board":
                return self._json(200, self._verify_board(body))
        except BadRequest as exc:
            return self._json(400, {"error": exc.localize(self._lang())})
        except BusyError as exc:
            return self._json(409, {"error": exc.localize(self._lang())})
        except Exception as exc:
            return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
        return self._json(404, {"error": "not found"})

    def _diag(self, body):
        port = checked_port(body.get("port"))
        command = body.get("command")
        args = []
        if command == "leds":
            args = [str(checked_number(body.get("mask"), 0, 3, integer=True))]
        elif command == "ping":
            payload = body.get("payload")
            if payload:
                args = [checked_text(payload, limit=64)]
        return run_diag(port, command, args)

    def _verify_board(self, body):
        port = checked_port(body.get("port"))
        operator = str(body.get("operator", "")).strip()[:40] or "WebConsole"
        with STATE_LOCK:
            if JOB is not None:
                raise BusyError("srv.busy_verify")
        script = ROOT / "scripts" / "verify_board.py"
        if not script.is_file():
            raise BadRequest("srv.verify_script_missing")
        out_dir = ROOT / "acceptance-reports"
        out_dir.mkdir(parents=True, exist_ok=True)
        before = {p.name for p in out_dir.glob("*.md")}
        argv = [str(VENV_PY), str(script), "--port", port, "--operator", operator,
                "--out-dir", str(out_dir), "--python", str(VENV_PY)]
        try:
            proc = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=90, env=child_env())
        except subprocess.TimeoutExpired:
            raise BadRequest("srv.verify_timeout")
        after = sorted((p for p in out_dir.glob("*.md") if p.name not in before),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        report_path = after[0] if after else None
        markdown = report_path.read_text(encoding="utf-8") if report_path else ""
        return {"ok": proc.returncode == 0, "returncode": proc.returncode,
                "report_path": str(report_path) if report_path else None,
                "markdown": markdown, "stdout": proc.stdout, "stderr": proc.stderr}

    def _run(self, body):
        port = checked_port(body.get("port"))
        device = body.get("device")
        if device not in DEVICES:
            raise BadRequest("srv.unknown_device")
        spec = DEVICES[device]
        env = dict(os.environ)
        for field in spec.get("fields", []):
            env[field["env"]] = validate_field(field, body.get(field["name"], field["default"]))
        if device == "gps" and body.get("mode", "clean") == "fuzz":
            env["FD21C_GPS_CONFIRM"] = "test-host"
            env["FD21C_GPS_LABEL"] = str(body.get("label", "") or "bench")
        if device == "badusb" and str(body.get("payload", "")).strip():
            payload = Path(str(body["payload"]).strip())
            if not payload.is_file() or payload.suffix != ".json":
                raise BadRequest("srv.payload_json")
            env["FD21C_PAYLOAD"] = str(payload.resolve())
        image_arg = checked_image(body.get("image")) if spec.get("image") else None
        log_path = None
        if body.get("log", True):
            log_path = RUNS / f"{device}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
        command = [str(VENV_PY), "-m", "fd21c.runner", "--port", port]
        if log_path is not None:
            command += ["--log", str(log_path)]
        command.append(str(EXAMPLES / spec["script"]))
        if image_arg is not None:
            command.append(str(image_arg))
        job = start_job("emulation", port, command, env=env, device=device, log_path=log_path)
        return state_snapshot() | {"job_id": job["id"]}

    def _validate_automation(self, body):
        steps = body.get("steps")
        if not isinstance(steps, list) or not steps:
            raise BadRequest("srv.auto_need_step")
        mode = body.get("mode", "abs")
        if mode not in ("abs", "rel"):
            raise BadRequest("srv.coord_mode")
        untitled = messages.t("srv.untitled_flow", self._lang())
        return {
            "name": str(body.get("name", untitled)).strip()[:60] or untitled,
            "mode": mode,
            "width": checked_number(body.get("width", 1920), 100, 10000, integer=True),
            "height": checked_number(body.get("height", 1080), 100, 10000, integer=True),
            "loops": checked_number(body.get("loops", 1), 0, 10000, integer=True),
            "steps": steps,
        }

    def _list_automations(self):
        AUTO_DIR.mkdir(parents=True, exist_ok=True)
        items = []
        for p in sorted(AUTO_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            data = load_json(p, None)
            if isinstance(data, dict):
                data["id"] = p.stem
                data["updated_utc"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime))
                items.append(data)
        return items

    def _resolve_auto_file(self, script_id):
        sid = str(script_id or "").strip()
        if not sid or "/" in sid or "\\" in sid or ".." in sid:
            raise BadRequest("srv.flow_id_invalid")
        target = (AUTO_DIR / f"{sid}.json").resolve()
        if AUTO_DIR.resolve() not in target.parents:
            raise BadRequest("srv.flow_path_oob")
        return target

    def _save_automation(self, body):
        wf = self._validate_automation(body)
        AUTO_DIR.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "-", wf["name"]).strip("-") or f"flow-{int(time.time())}"
        target = AUTO_DIR / f"{slug}.json"
        target.write_text(json.dumps(wf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        old_id = str(body.get("old_id", "")).strip()
        if old_id and old_id != slug:
            old_file = self._resolve_auto_file(old_id)
            if old_file.is_file():
                old_file.unlink()
        return {"id": slug, "path": str(target), "workflow": wf, "scripts": self._list_automations()}

    def _delete_automation(self, body):
        target = self._resolve_auto_file(body.get("id"))
        if not target.is_file():
            raise BadRequest("srv.flow_missing")
        target.unlink()
        return {"deleted": body.get("id"), "scripts": self._list_automations()}

    def _batch_delete_automations(self, body):
        ids = body.get("ids")
        if not isinstance(ids, list) or not ids:
            raise BadRequest("srv.flow_pick_delete")
        deleted = []
        for sid in ids:
            target = self._resolve_auto_file(sid)
            if target.is_file():
                target.unlink()
                deleted.append(sid)
        return {"deleted": deleted, "scripts": self._list_automations()}

    def _duplicate_automation(self, body):
        src = self._resolve_auto_file(body.get("id"))
        if not src.is_file():
            raise BadRequest("srv.flow_src_missing")
        data = load_json(src, None)
        if not isinstance(data, dict):
            raise BadRequest("srv.flow_src_corrupt")
        base_name = str(data.get("name", src.stem)).strip()
        data["name"] = messages.t("srv.copy_suffix", self._lang(), name=base_name)
        return self._save_automation(data)

    def _run_automation(self, body):
        port = checked_port(body.get("port"))
        wf = self._validate_automation(body)
        RUNS.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        wf_path = RUNS / f"automation-{stamp}.json"
        wf_path.write_text(json.dumps(wf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log_path = RUNS / f"automation-{stamp}.jsonl"
        env = {
            "FD21C_AUTO_SCRIPT": str(wf_path),
            "FD21C_AUTO_MODE": wf["mode"],
            "FD21C_AUTO_WIDTH": str(wf["width"]),
            "FD21C_AUTO_HEIGHT": str(wf["height"]),
            "FD21C_AUTO_LOOPS": str(wf["loops"]),
        }
        command = [str(VENV_PY), "-m", "fd21c.runner", "--port", port, "--log", str(log_path),
                   str(EXAMPLES / "hid_automation.py"), str(wf_path)]
        job = start_job("automation", port, command, env=env,
                        device=messages.t("srv.job_automation", self._lang(), name=wf["name"]), log_path=log_path)
        return state_snapshot() | {"job_id": job["id"], "script": str(wf_path)}

    def _fuzz(self, body):
        port = checked_port(body.get("port"))
        cases = checked_number(body.get("cases", 30), 1, 5000, integer=True)
        timeout = checked_number(body.get("timeout", 40), 5, 120)
        command = [str(VENV_PY), str(ROOT / "scripts/fuzz_run.py"), "--port", port,
                   "--cases", str(cases), "--timeout", str(timeout), "--out", str(FUZZ_OUT)]
        mode = body.get("model") or "stage"
        base = body.get("base", "vendor")
        if base not in BASE_SCRIPT:
            raise BadRequest("srv.base_device_oneof")
        if base == "fs":
            mode = "model"  # filesystem fuzzing has no stage mode
        seed = checked_number(body.get("seed", 0), 0, 2 ** 31 - 1, integer=True)
        project = ensure_project(base, mode=mode, seed=seed)
        if body.get("project"):
            wanted = body["project"]
            projects = load_projects()
            project = next((e for e in projects if e["id"] == wanted), project)
            if project["base"] != base:
                raise BadRequest("srv.base_project_mismatch")
        command += ["--project", project["id"]]
        if mode in ("model", "stage"):
            max_cases = checked_number(body.get("max_cases", max(400, cases)), 1, 5000, integer=True)
            probe_every = checked_number(body.get("probe_every", 1), 0, 100, integer=True)
            command += ["--base", base, "--seed", str(seed), "--max-cases", str(max_cases)]
            if base == "fs":
                fs = body.get("fs") or {}
                fs_type = fs.get("type") if fs.get("type") in ("fat12", "fat16") else "fat16"
                command += ["--fs-type", fs_type,
                            "--fs-size-mib", str(checked_number(fs.get("size_mib", 16), 1, 512, integer=True))]
                layout = fs.get("layout")
                if layout == "mbr":
                    command += ["--fs-mbr"]
                elif layout == "superfloppy":
                    command += ["--no-fs-mbr"]
                valid = ("mbr", "bpb", "fat", "dir", "lfn", "chain", "content")
                layers = [x for x in (fs.get("layers") or []) if x in valid]
                if layers:
                    command += ["--fs-layers", ",".join(layers)]
            if probe_every:
                command += ["--probe-every", str(probe_every)]
            traces = sorted(RUNS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
            if mode == "stage":
                picked = pick_stage_baseline(project, base)
                if picked is None:
                    raise BadRequest("srv.stage_need_baseline")
                command += ["--stage-mode", "--stages", str(picked),
                            "--count-cap", str(checked_number(body.get("count_cap", 2), 1, 10, integer=True))]
            else:
                command += ["--model"]
                if body.get("stages", True) and traces:
                    command += ["--stages", str(traces[-1])]
        run_id = f"{mode}-{base}-{seed}-{time.strftime('%Y%m%d-%H%M%S')}"
        run_dir = FUZZ_OUT / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "run.json").write_text(json.dumps({
            "run": run_id, "project": project["id"], "port": port, "mode": mode,
            "base": base, "seed": seed, "cases": cases,
            "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
        command += ["--run-id", run_id]
        job = start_job("fuzz", port, command)
        job["run_id"] = run_id
        return state_snapshot() | {"job_id": job["id"], "run_id": run_id}

    def _fuzz_scan(self, body):
        port = checked_port(body.get("port"))
        out_path = FUZZ_OUT / "host-scan-latest.json"
        command = [str(VENV_PY), str(ROOT / "scripts/host_scan.py"), "--port", port,
                   "--out", str(out_path), "--python", str(VENV_PY)]
        job = start_job("scan", port, command)
        return state_snapshot() | {"job_id": job["id"]}

    def _fuzz_resume(self, body):
        port = checked_port(body.get("port"))
        run_id = str(body.get("run", "")).strip()
        if not run_id:
            raise BadRequest("srv.resume_pick_run")
        directory = fuzz_dir(run_id)
        meta = load_json(directory / "run.json", {})
        if not meta:
            raise BadRequest("srv.resume_no_runjson")
        cases = int(meta.get("cases", 30))
        mode = meta.get("mode") or "stage"
        base = meta.get("base") or "vendor"
        seed = int(meta.get("seed", 0))
        probe_every = int(meta.get("probe_every", 1))
        count_cap = int(meta.get("count_cap", 2))
        command = [str(VENV_PY), str(ROOT / "scripts/fuzz_run.py"), "--port", port,
                   "--cases", str(cases), "--out", str(FUZZ_OUT), "--run-id", directory.name,
                   "--resume"]
        if meta.get("project"):
            command += ["--project", str(meta["project"])]
        if mode in ("model", "stage"):
            command += ["--base", base, "--seed", str(seed), "--max-cases", str(max(400, cases))]
            if probe_every:
                command += ["--probe-every", str(probe_every)]
            if mode == "stage":
                stages_file = meta.get("stages")
                if not stages_file or not Path(stages_file).is_file():
                    raise BadRequest("srv.resume_no_stages")
                command += ["--stage-mode", "--stages", str(stages_file), "--count-cap", str(count_cap)]
            else:
                command += ["--model"]
                if meta.get("stages") and Path(meta["stages"]).is_file():
                    command += ["--stages", str(meta["stages"])]
        job = start_job("fuzz", port, command)
        job["run_id"] = directory.name
        return state_snapshot() | {"job_id": job["id"], "run_id": directory.name}

    def _fuzz_replay(self, body):
        port = checked_port(body.get("port"))
        run_id = str(body.get("run", "")).strip()
        case_idx = checked_number(body.get("case"), 0, 10000, integer=True)
        directory = fuzz_dir(run_id or None)
        meta = load_json(directory / "run.json", {})
        summary = load_json(directory / "summary.json", [])
        row = next((r for r in summary if int(r.get("case", -1)) == case_idx), None)
        if row is None:
            raise BadRequest("srv.case_not_found", run=directory.name, case=case_idx)
        base = meta.get("base") or "vendor"
        env = {"PYTHONPATH": str(ROOT / "host"), "FD21C_FUZZ_BASE": base}
        spec_key = row.get("spec_key")
        if spec_key and "spec" in row:
            env[spec_key] = json.dumps(row["spec"]) if isinstance(row["spec"], dict) else str(row["spec"])
        else:
            env["FD21C_FUZZ_CASE"] = str(case_idx)
        log_path = RUNS / f"replay-{directory.name}-case{case_idx:02d}-{time.strftime('%H%M%S')}.jsonl"
        command = [str(VENV_PY), "-m", "fd21c.runner", "--port", port, "--log", str(log_path),
                   str(EXAMPLES / "fuzz_descriptors.py")]
        job = start_job("replay", port, command, env=env, device=f"replay case {case_idx}", log_path=log_path)
        return state_snapshot() | {"job_id": job["id"], "case": case_idx, "run": directory.name}

    def _delete_fuzz_run(self, body):
        import shutil
        run_id = str(body.get("run", "")).strip()
        if not run_id or run_id == "legacy" or not RUN_ID_RE.fullmatch(run_id):
            raise BadRequest("srv.run_undeletable")
        with STATE_LOCK:
            if JOB is not None and JOB.get("run_id") == run_id:
                raise BusyError("srv.run_busy_delete")
        target = (FUZZ_OUT / run_id).resolve()
        if FUZZ_OUT.resolve() not in target.parents or not target.is_dir():
            raise BadRequest("srv.run_missing")
        shutil.rmtree(target)
        return {"deleted": run_id}

    def _make_image(self, body):
        size = checked_number(body.get("size_mib", 1), 1, 64, integer=True)
        label = body.get("label", "FD21C")
        if (not isinstance(label, str) or not 1 <= len(label) <= 11
                or any(ord(c) < 0x20 or ord(c) > 0x7E for c in label)):
            raise BadRequest("srv.label_len")
        directory = ROOT / "disk-images"
        directory.mkdir(exist_ok=True)
        target = directory / f"fd21c-{size}mib-{time.strftime('%Y%m%d-%H%M%S')}.img"
        proc = subprocess.run([str(VENV_PY), str(ROOT / "scripts/make_disk_image.py"),
                               str(target), "--size-mib", str(size), "--label", label],
                              cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60, env=child_env())
        if proc.returncode != 0 or not target.is_file():
            raise BadRequest("srv.image_gen_failed", detail=(proc.stderr or proc.stdout)[-400:])
        return {"path": str(target), "size_mib": size}

    def _sse(self):
        channel = HUB.subscribe()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            self.wfile.write(b"event: state\ndata: " +
                             json.dumps(state_snapshot(), ensure_ascii=False).encode("utf-8") + b"\n\n")
            self.wfile.flush()
            # A reconnect must not lose the output published while it was down.
            with STATE_LOCK:
                job = JOB or LAST
            if job is not None and job["lines"]:
                backlog = {"job": job["id"], "lines": list(job["lines"])}
                self.wfile.write(b"event: backlog\ndata: " +
                                 json.dumps(backlog, ensure_ascii=False).encode("utf-8") + b"\n\n")
                self.wfile.flush()
            while True:
                try:
                    event, data = channel.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                    continue
                self.wfile.write(f"event: {event}\ndata: ".encode("utf-8") +
                                 json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            HUB.unsubscribe(channel)


def main():
    parser = argparse.ArgumentParser(description=messages.t("srv.cli_description"))
    parser.add_argument("--port", type=int, default=8713)
    parser.add_argument("--host", default="127.0.0.1", help=messages.t("srv.cli_host_help"))
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "::1", "localhost"):
        parser.error(messages.t("srv.cli_bind_loopback"))
    if not VENV_PY.is_file():
        parser.error(messages.t("srv.cli_venv_missing", path=VENV_PY))
    RUNS.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    print(messages.t("srv.startup", host=args.host, port=args.port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with STATE_LOCK:
            job = JOB
        if job is not None:
            job["proc"].terminate()
        server.server_close()


if __name__ == "__main__":
    main()
