# CONTROL link performance measurement

> **语言 / Language:** [中文](performance.md) · English

`fd21c.benchmark` measures the native PING round-trip latency from the control computer through the CH341 serial port to the MCU. It verifies 0-, 64-, and 256-byte echoes and reports p50/p95/p99 statistics and the payload rate. **This is not a TARGET USB throughput test, nor does it prove that a given USB device or USBProxy reaches the same rate.**

First install this project's host package, stop any other tool occupying the CONTROL serial port, and then explicitly specify this board's port:

```sh
python -m fd21c.benchmark --port /dev/cu.wchusbserialXXXX --count 100 --output control-benchmark.json
# On Windows, use the actual COM port; specify this when comparing a lower-speed session:
python -m fd21c.benchmark --port COM4 --baud 115200 --count 100 --output control-115200.json
# Newer firmware with FAST_UART can additionally test a 2M session and compare with the 921600 result:
python -m fd21c.benchmark --port COM4 --baud 2000000 --count 100 --output control-2m.json
```

The requestable session rates are 115200, 921600, 1500000, and 2000000, defaulting to 921600. 1.5M/2M requires the firmware FAST_UART feature and actual driver support; whether it is stable and how much it helps must be measured, not inferred from the configured value. On an HSE fault, the client stays at 115200 for diagnostics, and the report's `session_baud` records the nominal session rate actually selected rather than the command-line preference; this is not a physically measured baud rate from an instrument.

You cannot benchmark in parallel with a running USBProxy or emulation script; this tool is not an online speed test. The tool identifies the board and negotiates the baud rate through `Client.open`; the unified firmware handshake cleans up any prior USB session and, on close, releases back to the old-protocol standby. It does not auto-enumerate or try other serial ports, does not call TARGET CONNECT, and does not read disks or other USB devices. It connects to the specified board only when you actually run the commands above; the packaged software regression uses a fake client and a fake clock, with no on-board measurement results.

By default, each size is warmed up 3 times and then measured 100 times; warm-ups are not counted in the statistics. `--count` allows 1..1000, `--warmup` allows 0..100, and `--sizes` allows 1..16 distinct sizes from 0..256 bytes. The default total measurement budget is 30 s, with `--max-duration` up to 300 s; `--timeout` is the 0.01..5 s timeout per serial transaction. The total budget is timed from INFO and includes warm-ups; establishing the initial serial/protocol session and the final close are not counted toward the budget. The budget is checked before and after each request, and a request that is waiting may still occupy up to one more transaction timeout.

A failure, timeout, or echo error stops immediately, with no retry and no partial-success report. An existing `--output` file is not overwritten; use a new file name to keep the results of different batches. The report is also printed to the terminal. After a normal exit, you can switch straight back to the old tools; after an abnormal exit, wait silently for at least 5 s as described in the unified protocol before reconnecting.

Report fields:

- `session_baud`, `device`, `host`: the negotiated nominal rate, the firmware-reported parameters, and the computer environment.
- `latency_ms`: the minimum, mean, p50/p95/p99, and maximum latency of a single PING; percentiles are computed by nearest rank (after sorting, take `ceil(p*n)-1`). With few samples, p99 may equal the maximum.
- `payload_bytes_per_second_each_direction`: the echo payload bytes in each direction divided by the entire measurement-loop time; `both_directions` adds the request and the echo together and must not be treated as one-way throughput.
- `native_frame_bytes_sent_and_received`: the theoretical native frame byte count, including the 12-byte-per-frame overhead but excluding UART start/stop bits, CH341 USB transfer overhead, and extra flow-control waits.
- `samples_seconds`: the raw request durations, from which percentiles can be recomputed. The timing includes host scheduling, Python, the serial driver, on-wire transfer, and MCU processing; it is not the MCU execution time alone.

When comparing versions, use the same board, computer, driver, cable, power supply, and port, close other serial users, and record the firmware BIN hash and the report. Repeat several independent batches and compare the latency distributions and errors rather than picking only the fastest run. The actual TARGET enumeration/bulk transfer and the end-to-end performance of USBProxy should be measured separately on hardware with data validation.

A pure host-side CRC micro-benchmark (no board connected) can be run with `python scripts/benchmark_codec.py` to compare the old bit-by-bit algorithm with the standard library's C implementation. The result is only CPU function overhead and cannot be used to extrapolate USB throughput from a speedup factor. For the standard library CRC parameters, see the [Python binascii.crc_hqx documentation](https://docs.python.org/3/library/binascii.html#binascii.crc_hqx).
