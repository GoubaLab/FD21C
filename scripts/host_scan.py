#!/usr/bin/env python3
"""Host USB class scanner (umap2scan equivalent) for FD21C RevC4.6.

Sequentially emulates common USB device classes for a short probe window and
reports which classes the connected TARGET host actively configures and
interacts with (class requests / Bulk I/O).

Usage:
    python3 scripts/host_scan.py --port /dev/cu.wchusbserial10
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"

SCAN_PROBES = [
    {"id": "hid", "label": "HID 键盘", "script": "hid_keyboard.py", "timeout": 6},
    {"id": "msc", "label": "MSC 大容量存储", "script": "mass_storage.py", "timeout": 10, "needs_image": True},
    {"id": "cdc", "label": "CDC-ACM 串口", "script": "cdc_acm.py", "timeout": 6},
    {"id": "vendor", "label": "Vendor Bulk", "script": "bulk_loopback.py", "timeout": 6},
]


def parse_probe_trace(path: Path) -> dict:
    info = {
        "enumerated": False,
        "configured": False,
        "setups": 0,
        "class_requests": 0,
        "bulk_io": 0,
        "resets": 0,
        "max_stage": "NO_ENUM",
    }
    if not path.is_file():
        return info
    rank = 0
    stages = ["NO_ENUM", "RESET", "GET_DEVICE", "SET_ADDR", "GET_CONFIG", "SET_CONFIG", "CLASS_REQ", "BULK_IO"]
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        ev = rec.get("event")
        if ev == "usb.reset":
            info["resets"] += 1
            rank = max(rank, 1)
        elif ev == "usb.out" or (ev == "usb.in_submit" and rec.get("endpoint", 0) != 0):
            info["bulk_io"] += 1
            rank = max(rank, 7)
        elif ev == "usb.setup":
            info["setups"] += 1
            raw = (rec.get("data") or {}).get("hex", "")
            if raw[:4] == "8006" and len(raw) >= 8:
                dtype = raw[6:8]
                if dtype == "01":
                    info["enumerated"] = True
                    rank = max(rank, 2)
                elif dtype == "02":
                    rank = max(rank, 4)
            elif raw[:4] == "0005":
                rank = max(rank, 3)
            elif raw[:4] == "0009":
                info["configured"] = True
                rank = max(rank, 5)
            elif raw[:2] in ("21", "a1", "81"):
                info["class_requests"] += 1
                rank = max(rank, 6)
    info["max_stage"] = stages[rank]
    return info


def main():
    parser = argparse.ArgumentParser(description="Scan TARGET host supported USB classes (umap2scan style)")
    parser.add_argument("--port", required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "fuzz-results" / "host-scan-latest.json")
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "host")
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("DYLD_FALLBACK_LIBRARY_PATH", "/opt/homebrew/lib")

    results = []
    print(json.dumps({"event": "scan_start", "total": len(SCAN_PROBES)}, ensure_ascii=False), flush=True)

    for idx, probe in enumerate(SCAN_PROBES):
        trace = args.out.parent / f".scan-{probe['id']}.jsonl"
        trace.unlink(missing_ok=True)
        cmd = [args.python, "-m", "fd21c.runner", "--port", args.port, "--log", str(trace),
               str(EXAMPLES / probe["script"])]
        if probe.get("needs_image"):
            image = ROOT / "base-images" / "msc-base.img"
            if not image.exists():
                sys.path.insert(0, str(EXAMPLES))
                import fuzz_model
                fuzz_model.base_device("msc")
            cmd.append(str(image))
        try:
            subprocess.run(cmd, cwd=str(ROOT), capture_output=True, timeout=probe["timeout"], env=env)
        except subprocess.TimeoutExpired:
            pass
        except Exception:
            pass
        parsed = parse_probe_trace(trace)
        driver_active = parsed["configured"] and (parsed["class_requests"] > 0 or parsed["bulk_io"] > 0)
        row = {
            "id": probe["id"],
            "label": probe["label"],
            "supported": parsed["configured"],
            "driver_active": driver_active,
            **parsed,
        }
        results.append(row)
        print(json.dumps({"event": "scan_item", "index": idx, "total": len(SCAN_PROBES), **row},
                         ensure_ascii=False), flush=True)
        time.sleep(0.6)

    payload = {
        "scanned_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "port": args.port,
        "results": results,
    }
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"event": "scan_done", **payload}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
