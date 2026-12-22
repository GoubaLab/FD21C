#!/usr/bin/env python3
"""Single-variant bisect of the MSC host-wedge finding.

For each variant: run msc_repro (bounded), recover the CONTROL link, then run a
known-good baseline probe to decide whether the host survived. Records wedge
signature + post-variant host liveness per variant into research/bisect.json.

SAFETY: intentionally misbehaves towards the host. The target is whatever is
plugged into TARGET; the operator owns that choice. A wedge is recoverable by
replugging TARGET.

Usage: python scripts/msc_bisect.py --port COM5 --image disk-images/x.img
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from fuzz_run import parse_trace, wedge_signature  # noqa: E402

VARIANTS = ("inquiry-addl", "modesense6", "modesense10", "csw-residue")


def run(argv, timeout):
    try:
        proc = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
        return proc.returncode, proc.stdout
    except subprocess.TimeoutExpired:
        return -1, ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--seconds", type=float, default=25.0)
    parser.add_argument("--variants", nargs="*", default=list(VARIANTS))
    args = parser.parse_args()

    out = ROOT / "research"
    out.mkdir(exist_ok=True)
    python = sys.executable
    results = []
    for variant in args.variants:
        trace = out / f"bisect-{variant}.jsonl"
        trace.unlink(missing_ok=True)
        env = dict(os.environ, FD21C_MSC_VARIANT=variant)
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        run([python, "-m", "fd21c.runner", "--port", args.port, "--log", str(trace),
             str(ROOT / "examples/msc_repro.py"), args.image], args.seconds)
        stats = parse_trace(trace)
        wedge = wedge_signature(stats)
        run([python, "-m", "fd21c.cli", "--port", args.port, "recover"], 60)
        probe = out / f"bisect-{variant}-probe.jsonl"
        probe.unlink(missing_ok=True)
        run([python, str(ROOT / "scripts/fuzz_run.py"), "--port", args.port, "--cases", "1",
             "--out", str(out / f"bisect-{variant}-probe-dir")], 90)
        probe_trace = out / f"bisect-{variant}-probe-dir" / "case-00.jsonl"
        alive = parse_trace(probe_trace)["set_configuration"] >= 1 if probe_trace.exists() else False
        row = {"variant": variant, "started_utc": started, "wedge": wedge,
               "host_alive_after": alive, "setups": stats["setups"],
               "resets": stats["resets"], "trace": str(trace)}
        results.append(row)
        (out / "bisect.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")
        print(f"{variant:<14} wedge={str(wedge):<20} alive_after={alive}", flush=True)
    print(f"\nbisect -> {out / 'bisect.json'}")


if __name__ == "__main__":
    main()
