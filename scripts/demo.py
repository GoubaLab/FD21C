#!/usr/bin/env python3
"""Guided demo runner with milestone verification for FD21C RevC4.6.

Runs one emulation demo for N seconds, captures its bus trace, and judges
milestones: enumeration (SET_CONFIGURATION) plus class-specific traffic.
PASS = all milestones; PARTIAL = enumerated but host did not consume the class
traffic (e.g. iOS does not bind CDC/MSC without user action); FAIL = no enum.

Usage: python scripts/demo.py --port COM5 [--demo keyboard|mouse|badusb|msc|gps|loopback|composite|all]
                              [--seconds 12] [--payload path.json]
Traces land in demos/<demo>-<ts>.jsonl; results append to demos/summary.json.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMOS = ROOT / "demos"
VENV = ROOT / (".venv/Scripts/python.exe" if sys.platform == "win32" else ".venv/bin/python")

REGISTRY = {
    "keyboard": {"script": "hid_hello_world.py", "env": {"FD21C_TEXT": "hello world "},
                 "milestones": {"setcfg": 1, "ep_in": {3: 1}}},
    "mouse": {"script": "hid_mouse.py", "env": {},
              "milestones": {"setcfg": 1, "ep_in": {1: 1}}},
    "badusb": {"script": "badusb_demo.py", "env": {},
               "milestones": {"setcfg": 1, "ep_in": {1: 1, 2: 1}}},
    "msc": {"script": "mass_storage.py", "env": {}, "needs_image": True,
            "milestones": {"setcfg": 1, "out": 1}},
    "usb2shell": {"script": "usb2shell.py", "env": {},
                  "milestones": {"setcfg": 1}},
    "usb2shell_chain": {"script": "usb2shell_chain.py", "env": {},
                        "milestones": {"setcfg": 1}},
    "tesla_isw": {"script": "tesla_isw.py", "env": {},
                  "milestones": {"setcfg": 1}},
    "gps": {"script": "gps_nmea.py", "env": {},
            "milestones": {"setcfg": 1, "ep_in": {2: 1}}},
    "loopback": {"script": "bulk_loopback.py", "env": {},
                 "milestones": {"setcfg": 1, "ep_in": {1: 1}}},
    "composite": {"script": "composite_hid_bulk.py", "env": {},
                  "milestones": {"setcfg": 1, "ep_in": {2: 1}}},
}


def judge(trace, milestones):
    counts = {"setcfg": 0, "out": 0, "ep_in": {}}
    for line in trace.open(encoding="utf-8", errors="replace"):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        event = record.get("event")
        if event == "usb.setup" and record.get("bmRequestType") == 0 and record.get("bRequest") == 9:
            counts["setcfg"] += 1
        elif event == "usb.out":
            counts["out"] += 1
        elif event == "usb.in_submit" and record.get("endpoint"):
            ep = record["endpoint"]
            counts["ep_in"][ep] = counts["ep_in"].get(ep, 0) + 1
    missing = []
    if counts["setcfg"] < milestones.get("setcfg", 1):
        missing.append("setcfg")
    if counts["out"] < milestones.get("out", 0):
        missing.append("out")
    for ep, need in milestones.get("ep_in", {}).items():
        if counts["ep_in"].get(ep, 0) < need:
            missing.append(f"ep{ep}_in")
    if "setcfg" in missing:
        return "FAIL", counts, missing
    if missing:
        return "PARTIAL", counts, missing
    return "PASS", counts, missing


def run_demo(name, port, seconds, payload=None):
    spec = REGISTRY[name]
    DEMOS.mkdir(exist_ok=True)
    trace = DEMOS / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    command = [str(VENV), "-m", "fd21c.runner", "--port", port, "--log", str(trace),
               str(ROOT / "examples" / spec["script"])]
    if spec.get("needs_image"):
        image = ROOT / "base-images" / "msc-base.img"
        if not image.exists():
            sys.path.insert(0, str(ROOT / "examples"))
            import fuzz_model
            fuzz_model.base_device("msc")
        command.append(str(image))
    if payload and name == "badusb":
        command.append(str(payload))
    env = dict(__import__("os").environ, PYTHONIOENCODING="utf-8", **spec["env"])
    try:
        subprocess.run(command, cwd=str(ROOT), capture_output=True, timeout=seconds, env=env)
    except subprocess.TimeoutExpired:
        pass
    if not trace.exists():
        return {"demo": name, "verdict": "FAIL", "reason": "no trace (port busy / runner error)"}
    verdict, counts, missing = judge(trace, spec["milestones"])
    return {"demo": name, "verdict": verdict, "counts": counts, "missing": missing,
            "trace": str(trace), "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True)
    parser.add_argument("--demo", default="all", choices=[*REGISTRY, "all"])
    parser.add_argument("--seconds", type=float, default=12.0)
    parser.add_argument("--payload", default=None)
    args = parser.parse_args()
    names = list(REGISTRY) if args.demo == "all" else [args.demo]
    results = []
    for name in names:
        result = run_demo(name, args.port, args.seconds, args.payload)
        results.append(result)
        print(f"{name:<10} {result['verdict']:<8} missing={result.get('missing', [])} "
              f"counts={result.get('counts', {})}", flush=True)
    summary = DEMOS / "summary.json"
    history = json.loads(summary.read_text(encoding="utf-8")) if summary.exists() else []
    history.extend(results)
    summary.write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 1 if any(r["verdict"] == "FAIL" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
