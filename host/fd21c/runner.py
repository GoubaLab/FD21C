"""Run an existing Facedancer script with the FD21C backend registered."""

import argparse
import os
from pathlib import Path
import runpy
import sys
from .client import SESSION_BAUDS
from .telemetry import JsonlTrace, NullTrace, trace_session, validate_max_bytes, DEFAULT_MAX_BYTES


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run a Facedancer USBDevice example on FD21C")
    parser.add_argument("--port", required=True)
    parser.add_argument("--baud", type=int, choices=SESSION_BAUDS, default=921600)
    parser.add_argument("--prefill-in", action="store_true",
                        help="Proactively call legacy IN handlers on empty buffers; NOT observed IN-NAK events")
    parser.add_argument("--log", type=Path, help="Write a new bounded JSONL request log")
    parser.add_argument("--log-max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    parser.add_argument("script", type=Path)
    parser.add_argument("script_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if not args.script.is_file():
        parser.error(f"Script not found: {args.script}")
    try:
        validate_max_bytes(args.log_max_bytes)
    except ValueError as exc:
        parser.error(str(exc))
    # Import before the example imports facedancer. Discovery uses subclasses.
    from .backend import close_all, install_usb_find_guard
    # Keep Facedancer's autodetect from crashing on hosts without libusb
    # (e.g. the bundled Windows venv): some other backends' probes call
    # usb.core.find() and would raise NoBackendError before our serial backend
    # is reached. The FD21C device backend never uses libusb.
    install_usb_find_guard()
    # Open log before changing process state or starting any device.
    trace = JsonlTrace(args.log, max_bytes=args.log_max_bytes) if args.log else NullTrace()
    env = {"BACKEND": "fd21c", "FD21C_PORT": args.port,
           "FD21C_BAUD": str(args.baud), "FD21C_PREFILL_IN": str(int(args.prefill_in))}
    previous = {name: os.environ.get(name) for name in env}
    old_argv, old_path = sys.argv, list(sys.path)
    with trace, trace_session(trace):
        os.environ.update(env)
        sys.argv = [str(args.script)] + args.script_args
        sys.path.insert(0, str(args.script.resolve().parent))
        trace.emit('script_start', script=str(args.script), port=args.port, requested_baud=args.baud)
        try:
            runpy.run_path(str(args.script), run_name="__main__")
        except KeyboardInterrupt:
            trace.emit('script_interrupted')
            return 130
        except BaseException as exc:
            trace.emit('script_error', error_type=type(exc).__name__, message=str(exc))
            raise
        finally:
            try:
                close_all()
            finally:
                sys.argv, sys.path[:] = old_argv, old_path
                for name, value in previous.items():
                    if value is None:
                        os.environ.pop(name, None)
                    else:
                        os.environ[name] = value
                trace.emit('script_end')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
