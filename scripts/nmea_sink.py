#!/usr/bin/env python3
"""Host-side NMEA sink for the emulated USB GPS (CDC-ACM serial port).

Reads the port the OS assigned to the FD21C GPS, validates each sentence's
XOR checksum, classifies malformed input, and optionally logs JSONL. This is
the consumer that makes the emulation useful to testers: on Windows the port
appears as a COM口 via usbser, on Linux as /dev/ttyACM*, on Android only via an
app that claims the CDC interface.

System-location truth: reading this port does not change OS location. To feed
a Linux location stack, point gpsd at the same port instead:
    gpsd -n /dev/ttyACM0
Android system location needs a mock-location app (developer option); iOS has
no USB serial location path at all.

Usage: python scripts/nmea_sink.py COM6 [--out nmea.jsonl] [--count 20]
"""

import argparse
import json
import sys
import time

import serial


def classify(line):
    if not line.startswith(b"$"):
        return "no-start", None
    if b"*" not in line or len(line) < 4:
        return "no-checksum", None
    body, _, cs = line[1:].rpartition(b"*")
    try:
        expect = int(cs[:2], 16)
    except ValueError:
        return "bad-checksum-field", None
    actual = 0
    for char in body:
        actual ^= char
    if actual != expect:
        return "bad-checksum", None
    if len(line) > 82:
        return "overlong", body
    fields = body.split(b",")
    if len(fields) < 2 or not fields[0]:
        return "empty-body", body
    return "ok", body


def main():
    parser = argparse.ArgumentParser(description="Read/validate NMEA from the FD21C GPS port")
    parser.add_argument("port")
    parser.add_argument("--baud", type=int, default=115200, help="ignored by CDC-ACM, kept for real UART GPS")
    parser.add_argument("--out", help="append JSONL records here")
    parser.add_argument("--count", type=int, default=0, help="stop after N sentences (0 = run until Ctrl+C)")
    parser.add_argument("--seconds", type=float, default=30.0)
    args = parser.parse_args()

    handle = serial.Serial(args.port, args.baud, timeout=1)
    sink = open(args.out, "a", encoding="utf-8") if args.out else None
    seen = 0
    deadline = time.monotonic() + args.seconds
    print(f"reading {args.port}; gpsd alternative: gpsd -n {args.port}", flush=True)
    try:
        while time.monotonic() < deadline and (not args.count or seen < args.count):
            line = handle.readline().strip()
            if not line:
                continue
            kind, body = classify(line)
            seen += 1
            record = {"t": time.time(), "kind": kind, "raw": line.decode("ascii", "replace")}
            print(f"{kind:<18} {record['raw'][:90]}", flush=True)
            if sink:
                sink.write(json.dumps(record, ensure_ascii=False) + "\n")
                sink.flush()
    except KeyboardInterrupt:
        pass
    finally:
        handle.close()
        if sink:
            sink.close()
    print(f"sentences={seen}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
