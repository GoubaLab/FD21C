#!/usr/bin/env python3
"""FD21C RevC4.6 开箱验板与 UID 验收单生成脚本。

依次执行：
  1. 串口扫描（list）与自动识别 CH341 端口
  2. 读取固件与板卡信息（info）
  3. 读取 96 位芯片只读 UID 与派生序列号（uid）
  4. 读取链路与 TARGET VBUS 状态（status）
  5. 运行握手与三档 PING 自检（selftest）
  6. 自动输出带时间戳与唯一序列号的 Markdown 验收单
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def run_cli(python_exe: str, args: list[str], timeout: int = 30) -> tuple[int, str, str]:
    cmd = [python_exe, "-m", "fd21c.cli", *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", f"命令超时（>{timeout}s）：{' '.join(cmd)}"
    except Exception as exc:  # noqa: BLE001
        return 1, "", f"执行异常：{exc}"


#: CH341A USB-serial bridge identifiers (the CONTROL port). The VID is the
#: reliable cross-platform signal; names differ per OS (COMx / /dev/ttyUSB* /
#: /dev/cu.wchusbserial*), so never match on the device name alone.
CONTROL_VID = 0x1A86
CONTROL_NAME_HINT = re.compile(r"ch34[01]|1a86|wchusbserial|fd21c", re.IGNORECASE)


def detect_port(list_stdout: str) -> tuple[str | None, list[str]]:
    """Pick the CONTROL port from `fd21c list` output (a JSON array of
    {port, description, vid, pid, serial_number}). Returns (chosen|None, all)."""
    try:
        entries = json.loads(list_stdout)
    except (ValueError, TypeError):
        entries = []
    candidates: list[str] = []
    ch341_candidates: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        port = str(entry.get("port") or "").strip()
        if not port:
            continue
        candidates.append(port)
        blob = f"{port} {entry.get('description') or ''}"
        if entry.get("vid") == CONTROL_VID or CONTROL_NAME_HINT.search(blob):
            ch341_candidates.append(port)
    if len(ch341_candidates) == 1:
        return ch341_candidates[0], candidates
    if len(candidates) == 1:
        return candidates[0], candidates
    return None, candidates


def parse_kv(text: str, *keys: str) -> str:
    for key in keys:
        pattern = re.compile(rf"(?:^|\b){re.escape(key)}\s*[:=]\s*([^\r\n,]+)", re.IGNORECASE)
        m = pattern.search(text)
        if m:
            return m.group(1).strip().strip('"').strip("'")
    return "未提取"


def extract_uid_and_serial(uid_text: str) -> tuple[str, str]:
    serial_match = re.search(r"FD21C-[0-9A-Fa-f]{24}", uid_text)
    serial = serial_match.group(0).upper() if serial_match else "未读取"
    uid_match = re.search(r"\b([0-9A-Fa-f]{24})\b", uid_text)
    if uid_match:
        uid_hex = uid_match.group(1).upper()
    elif serial != "未读取":
        uid_hex = serial.split("-", 1)[1]
    else:
        uid_hex = "未读取"
    return uid_hex, serial


def build_report(
    *,
    timestamp: str,
    operator: str,
    port: str,
    overall_pass: bool,
    firmware: str,
    pcb: str,
    uid_hex: str,
    serial: str,
    steps: list[dict[str, str]],
) -> str:
    verdict = "PASS（开箱验收通过）" if overall_pass else "FAIL（存在未通过项，请排查）"
    lines = [
        "# FD21C RevC4.6 开箱硬件验收单",
        "",
        "| 验收项 | 记录值 |",
        "|---|---|",
        f"| **验收结论** | **{verdict}** |",
        f"| **验收时间** | `{timestamp}` |",
        f"| **执行人员** | {operator} |",
        f"| **测试主机** | `{platform.system()} {platform.release()} ({platform.machine()})` / Python `{platform.python_version()}` |",
        f"| **CONTROL 串口** | `{port}` |",
        f"| **固件版本** | `{firmware}` |",
        f"| **硬件板卡** | `{pcb}` |",
        f"| **96 位芯片只读 UID** | `{uid_hex}` |",
        f"| **派生唯一设备序列号** | `{serial}` |",
        "",
        "## 分项检查明细",
        "",
        "| 序号 | 检查项 | 结果 | 退出码 |",
        "|---:|---|:---:|---:|",
    ]
    for idx, step in enumerate(steps, start=1):
        status_label = "PASS" if step["rc"] == "0" else "FAIL"
        lines.append(f"| {idx} | {step['name']} | **{status_label}** | `{step['rc']}` |")

    lines.extend(["", "## 原始命令输出存证", ""])
    for step in steps:
        lines.append(f"### {step['name']} (`{step['cmd']}`)")
        lines.append("```text")
        body = step["stdout"] or "(无标准输出)"
        if step["stderr"]:
            body = f"{body}\n[stderr]\n{step['stderr']}"
        lines.append(body)
        lines.append("```")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="FD21C RevC4.6 一键开箱验板并生成带 UID 的验收单")
    parser.add_argument("--port", default="", help="CONTROL 串口号（例如 COM3）；省略时自动检测唯一 CH341 端口")
    parser.add_argument("--operator", default=os.environ.get("USERNAME") or os.environ.get("USER") or "未填写", help="验收人姓名")
    parser.add_argument("--out-dir", default=str(ROOT / "acceptance-reports"), help="验收单输出目录")
    parser.add_argument("--python", default=sys.executable, help="用于调用 fd21c.cli 的 Python 解释器路径")
    parser.add_argument("--dry-run", action="store_true", help="离线演练模式：不访问串口，生成一份示例验收单用于校验脚本")
    args = parser.parse_args()

    now = dt.datetime.now()
    ts_display = now.strftime("%Y-%m-%d %H:%M:%S")
    ts_file = now.strftime("%Y%m%d-%H%M%S")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        sample_uid = "00112233445566778899AABB"
        sample_serial = f"FD21C-{sample_uid}"
        report = build_report(
            timestamp=ts_display,
            operator=args.operator,
            port="DRY-RUN",
            overall_pass=True,
            firmware="0.8.0 (dry-run)",
            pcb="RevC4.6",
            uid_hex=sample_uid,
            serial=sample_serial,
            steps=[
                {"name": "示例校验（Dry-Run）", "cmd": "verify_board.py --dry-run", "rc": "0", "stdout": "dry-run ok", "stderr": ""},
            ],
        )
        out_path = out_dir / f"FD21C-Acceptance-DRYRUN-{ts_file}.md"
        out_path.write_text(report, encoding="utf-8")
        print(f"[DRY-RUN] 已生成示例验收单：{out_path}")
        return 0

    steps: list[dict[str, str]] = []
    rc_list, out_list, err_list = run_cli(args.python, ["list"])
    steps.append({"name": "串口扫描 (list)", "cmd": "fd21c list", "rc": str(rc_list), "stdout": out_list, "stderr": err_list})

    port = args.port.strip()
    if not port:
        detected, all_ports = detect_port(out_list)
        if not detected:
            print("未能自动确定唯一的 CONTROL 串口。", file=sys.stderr)
            if all_ports:
                print(f"当前检测到多个串口：{', '.join(all_ports)}", file=sys.stderr)
                print("请显式指定端口重试，例如：.\\verify-board.ps1 -Port COM3", file=sys.stderr)
            else:
                print("未检测到任何串口，请确认已安装 CH341SER 驱动并接好 CONTROL USB-C 线。", file=sys.stderr)
            return 2
        port = detected
        print(f"自动识别 CONTROL 串口：{port}")

    checks = [
        ("固件与板卡信息 (info)", ["--port", port, "info"]),
        ("芯片只读 UID 与序列号 (uid)", ["--port", port, "uid"]),
        ("链路与 TARGET 状态 (status)", ["--port", port, "status"]),
        ("握手与三档 PING 自检 (selftest)", ["--port", port, "selftest"]),
    ]

    outputs: dict[str, str] = {}
    all_ok = rc_list == 0
    for name, cli_args in checks:
        print(f"正在执行：{name} ...")
        rc, out, err = run_cli(args.python, cli_args)
        steps.append({"name": name, "cmd": "fd21c " + " ".join(cli_args), "rc": str(rc), "stdout": out, "stderr": err})
        outputs[cli_args[-1]] = out
        if rc != 0:
            all_ok = False

    info_text = outputs.get("info", "")
    firmware = parse_kv(info_text, "firmware", "fw", "version")
    pcb = parse_kv(info_text, "pcb", "board")
    uid_hex, serial = extract_uid_and_serial(outputs.get("uid", ""))

    report = build_report(
        timestamp=ts_display,
        operator=args.operator,
        port=port,
        overall_pass=all_ok,
        firmware=firmware,
        pcb=pcb,
        uid_hex=uid_hex,
        serial=serial,
        steps=steps,
    )

    safe_id = serial if serial != "未读取" else "UNKNOWN-UID"
    out_path = out_dir / f"FD21C-Acceptance-{safe_id}-{ts_file}.md"
    out_path.write_text(report, encoding="utf-8")

    print("")
    print("=" * 56)
    print(f"验收结论：{'PASS（通过）' if all_ok else 'FAIL（未通过）'}")
    print(f"设备序列号：{serial}")
    print(f"验收单路径：{out_path}")
    print("=" * 56)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
