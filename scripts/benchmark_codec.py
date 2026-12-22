#!/usr/bin/env python3
"""Host-only CRC microbenchmark; never opens UART/USB or estimates board throughput."""
import argparse
import json
from pathlib import Path
import platform
import statistics
import sys
import timeit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
from fd21c.protocol import crc16


def prior_bitwise_crc(data):
    crc = 0xffff
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xffff
    return crc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iterations', type=int, default=2000)
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.iterations <= 100000 or not 1 <= args.repeats <= 20:
        parser.error('iterations must be1..100000; repeats1..20')
    rows = []
    for length in (8, 72, 264):
        data = bytes(i & 255 for i in range(length))
        assert crc16(data) == prior_bitwise_crc(data)
        times = [statistics.median(timeit.repeat(lambda: f(data), number=args.iterations,
                                                 repeat=args.repeats)) / args.iterations
                 for f in (prior_bitwise_crc, crc16)]
        rows.append({'bytes':length, 'previous_us':times[0]*1e6,
                     'current_us':times[1]*1e6, 'cpu_function_speedup':times[0]/times[1]})
    print(json.dumps({'scope':'host CRC function only; not USB/UART throughput',
                      'physical_board_tested':False, 'python':platform.python_version(),
                      'machine':platform.machine(), 'iterations':args.iterations,
                      'repeats':args.repeats, 'results':rows}, indent=2))


if __name__ == '__main__':
    main()
