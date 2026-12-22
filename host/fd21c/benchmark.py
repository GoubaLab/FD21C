"""Bounded CONTROL PING round-trip measurements; not a TARGET USB benchmark."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import platform
import sys
import time

from . import __version__
from .client import Client, SESSION_BAUDS
from .protocol import MAX_PAYLOAD, ProtocolError

MAX_COUNT = 1000
MAX_WARMUP = 100
MAX_DURATION = 300.0
DEFAULT_PAYLOAD_SIZES = (0, 64, 256)


class BenchmarkDeadlineExceeded(TimeoutError):
    """A measurement was stopped before starting any more requests."""


def _finite_number(value, name, *, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return float(value)


def validate_parameters(count, warmup, payload_sizes, max_duration):
    """Validate before any serial connection or command is attempted."""
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_COUNT:
        raise ValueError(f"count must be an integer between 1 and {MAX_COUNT}")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or not 0 <= warmup <= MAX_WARMUP:
        raise ValueError(f"warmup must be an integer between 0 and {MAX_WARMUP}")
    sizes = tuple(payload_sizes)
    if not sizes or len(sizes) > 16:
        raise ValueError("Provide 1..16 distinct payload sizes")
    if any(isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= MAX_PAYLOAD
           for size in sizes):
        raise ValueError(f"payload sizes must be integers between 0 and {MAX_PAYLOAD}")
    if len(set(sizes)) != len(sizes):
        raise ValueError("Provide 1..16 distinct payload sizes")
    duration = _finite_number(max_duration, "max_duration", minimum=0.001, maximum=MAX_DURATION)
    return sizes, duration


def summarize_samples(payload_size, durations_seconds, elapsed_seconds):
    """Pure statistics. Percentiles use nearest rank: sorted[ceil(p*n)-1].

    Throughput uses total loop elapsed time, including time between PING calls.
    The echoed payload is counted once for each direction, not as USB traffic.
    """
    if isinstance(payload_size, bool) or not isinstance(payload_size, int) or not 0 <= payload_size <= MAX_PAYLOAD:
        raise ValueError("Invalid payload size")
    durations = list(durations_seconds)
    if not durations:
        raise ValueError("At least one completed sample is required")
    for value in durations:
        _finite_number(value, "sample duration", minimum=0.0, maximum=float("inf"))
    elapsed = _finite_number(elapsed_seconds, "elapsed_seconds", minimum=0.0, maximum=float("inf"))
    if elapsed == 0:
        raise ValueError("elapsed_seconds must be positive")
    # A backwards clock or inconsistent external input would exaggerate rates.
    if elapsed + max(1e-12, elapsed * 1e-9) < sum(durations):
        raise ValueError("elapsed_seconds cannot be less than the summed request durations")
    ordered = sorted(durations)
    n = len(ordered)
    percentile_ms = lambda p: ordered[math.ceil(p * n) - 1] * 1000.0
    payload_bytes = payload_size * n
    return {
        "payload_bytes": payload_size,
        "completed_round_trips": n,
        "elapsed_seconds": elapsed,
        "latency_ms": {
            "minimum": ordered[0] * 1000.0,
            "mean": sum(ordered) * 1000.0 / n,
            "p50": percentile_ms(0.50),
            "p95": percentile_ms(0.95),
            "p99": percentile_ms(0.99),
            "maximum": ordered[-1] * 1000.0,
        },
        "round_trips_per_second": n / elapsed,
        "payload_bytes_per_second_each_direction": payload_bytes / elapsed,
        "payload_bytes_per_second_both_directions": 2 * payload_bytes / elapsed,
        "native_frame_bytes_sent_and_received": 2 * (payload_size + 12) * n,
        "samples_seconds": durations,
    }


def run_benchmark(client, *, count=100, warmup=3,
                  payload_sizes=DEFAULT_PAYLOAD_SIZES, max_duration=30.0,
                  clock=time.perf_counter):
    """Measure an already-open client; caller retains ownership of its lifetime.

    Only INFO and PING are issued. Any error propagates immediately, without
    retries or an incomplete success report. A deadline is checked before and
    after each request; a blocked request remains bounded by the client's own
    transport timeout. Warmups and INFO count toward this overall deadline.
    """
    sizes, duration = validate_parameters(count, warmup, payload_sizes, max_duration)
    started = clock()
    deadline = started + duration

    def check_deadline():
        now = clock()
        if now < started:
            raise ValueError("Benchmark clock moved backwards")
        if now >= deadline:
            raise BenchmarkDeadlineExceeded("CONTROL benchmark deadline exceeded; stopped without retries")
        return now

    check_deadline()
    info = client.info()
    check_deadline()
    results = []
    for size in sizes:
        payload = bytes((index * 37 + 11) & 0xFF for index in range(size))
        for _ in range(warmup):
            check_deadline()
            if client.ping(payload) != payload:
                raise ProtocolError("CONTROL benchmark PING echo mismatch")
            check_deadline()
        samples = []
        measure_started = check_deadline()
        for _ in range(count):
            before = check_deadline()
            if client.ping(payload) != payload:
                raise ProtocolError("CONTROL benchmark PING echo mismatch")
            after = check_deadline()
            if after < before:
                raise ValueError("Benchmark clock moved backwards")
            samples.append(after - before)
        elapsed = clock() - measure_started
        results.append(summarize_samples(size, samples, elapsed))
    return {
        "schema": "fd21c-control-benchmark-v1",
        "scope": "Sequential CONTROL UART native PING echo round trips; not TARGET USB throughput",
        "target_usb_tested": False,
        "percentile_method": "nearest rank: sorted[ceil(p*n)-1]",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "host": {"fd21c_version": __version__, "python": platform.python_version(),
                 "platform": platform.platform()},
        "device": asdict(info),
        "session_baud": getattr(client.transport, "baud", None),
        "settings": {"count_per_payload": count, "warmup_per_payload": warmup,
                     "max_duration_seconds": duration,
                     "transport_timeout_seconds": getattr(client.transport, "timeout", None)},
        "benchmark_elapsed_seconds": clock() - started,
        "measurements": results,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="Explicit CONTROL serial port; no automatic port probing")
    parser.add_argument("--baud", type=int, choices=SESSION_BAUDS, default=921600,
                        help="Preferred session baud; unified firmware negotiates automatically")
    parser.add_argument("--timeout", type=float, default=0.5,
                        help="Per-transaction timeout, 0.01..5 seconds (default: 0.5)")
    parser.add_argument("--count", type=int, default=100, help="Measured requests per size, 1..1000")
    parser.add_argument("--warmup", type=int, default=3, help="Unmeasured requests per size, 0..100")
    parser.add_argument("--sizes", type=int, nargs="+", default=DEFAULT_PAYLOAD_SIZES,
                        help="Distinct payload sizes, 0..256 (default: 0 64 256)")
    parser.add_argument("--max-duration", type=float, default=30.0,
                        help="Total INFO/warmup/measurement budget, at most 300 seconds")
    parser.add_argument("--output", type=Path, help="Write JSON to a new file; existing files are not overwritten")
    args = parser.parse_args(argv)
    try:
        if not args.port.strip():
            raise ValueError("--port must not be empty")
        validate_parameters(args.count, args.warmup, args.sizes, args.max_duration)
        _finite_number(args.timeout, "timeout", minimum=0.01, maximum=5.0)
        if args.output is not None and args.output.exists():
            raise ValueError(f"Output already exists: {args.output}")
    except ValueError as exc:
        parser.error(str(exc))
    try:
        with Client.open(args.port, baud=args.baud, timeout=args.timeout) as client:
            result = run_benchmark(client, count=args.count, warmup=args.warmup,
                                   payload_sizes=args.sizes, max_duration=args.max_duration)
        # A report is emitted only after the session was closed successfully.
        encoded = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if args.output is not None:
            with args.output.open("x", encoding="utf-8") as output:
                output.write(encoded)
        print(encoded, end="")
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print(f"fd21c-benchmark: {exc or 'interrupted'}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
