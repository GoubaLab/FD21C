"""Explicit-port board inspection. `list` is passive; other commands handshake."""

import argparse
from dataclasses import asdict
import json
import sys

from .client import Client, SESSION_BAUDS
from .recovery import recover_link


def list_ports():
    from serial.tools import list_ports as serial_ports
    return [{"port": p.device, "description": p.description,
             "vid": p.vid, "pid": p.pid, "serial_number": p.serial_number}
            for p in serial_ports.comports()]


def selftest(client):
    """Transport/clock smoke test only; not a physical TARGET enumeration test."""
    info = client.info()
    for payload in (b"", b"FD21C-RevC4.6", bytes(range(256))):
        client.ping(payload)
    state = client.state()
    clocks = (info.sysclk_hz, info.usbclk_hz) == (144_000_000, 48_000_000)
    ok = clocks and bool(state.flags & (1 << 5)) and not bool(state.flags & (1 << 7))
    return {"passed": ok, "scope": "CONTROL handshake, three PING lengths, reported clocks/state only",
            "target_usb_tested": False, "info": asdict(info), "state": state.as_dict()}


def main(argv=None):
    parser = argparse.ArgumentParser(description="FD21C RevC4.6 CONTROL serial tools")
    parser.add_argument("--port", help="Explicit CONTROL port, e.g. /dev/cu.wchusbserial... or COM4")
    parser.add_argument("--baud", type=int, choices=SESSION_BAUDS, default=921600,
                        help="Preferred session baud; 1.5M/2M need board/driver verification")
    parser.add_argument("--timeout", type=float, default=0.5)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="List OS ports without opening any device")
    sub.add_parser("info")
    sub.add_parser("status")
    sub.add_parser("uid", help="Read the chip's factory 96-bit unique ID and the serial derived from it")
    ping = sub.add_parser("ping")
    ping.add_argument("text", nargs="?", default="FD21C")
    sub.add_parser("selftest")
    sub.add_parser("recover", help="After other clients stop: wait 5.25 seconds, open and verify a fresh detached session")
    leds = sub.add_parser("leds")
    leds.add_argument("mask", type=int, choices=range(4), help="Bit0=PWR, bit1=ACT")
    args = parser.parse_args(argv)
    if args.command == "list":
        print(json.dumps(list_ports(), indent=2, ensure_ascii=False))
        return 0
    if not args.port:
        parser.error("--port is required; serial devices are not probed automatically")
    try:
        if args.command == "recover":
            print("Waiting 5.25 seconds with CONTROL closed; stop other clients. No previous command will be replayed.", file=sys.stderr)
            result = recover_link(args.port, timeout=args.timeout, baud=args.baud)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result["ready"] else 1
        with Client.open(args.port, timeout=args.timeout, baud=args.baud) as client:
            code = 0
            if args.command == "info":
                result = asdict(client.info())
            elif args.command == "status":
                result = client.state().as_dict()
            elif args.command == "uid":
                uid = client.uid()
                result = {
                    "uid": uid.hex().upper(),
                    "serial": "FD21C-" + uid.hex().upper(),
                    "source": "CH32V305 ESIG factory unique ID (read-only)",
                }
            elif args.command == "ping":
                result = {"echo": client.ping(args.text.encode()).decode()}
            elif args.command == "selftest":
                result = selftest(client)
                code = 0 if result["passed"] else 1
            else:
                client.leds(args.mask)
                result = {"led_mask": args.mask}
            result["session_baud"] = getattr(client.transport, "baud", None)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return code
    except Exception as exc:
        print(f"fd21c: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
