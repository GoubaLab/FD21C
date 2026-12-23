# CLI commands and the local HTTP/SSE API

> **语言 / Language:** [中文](cli_and_api.md) · English

## Common CLI commands

| Command | Description |
|---|---|
| `python3 -m fd21c.cli --port PORT info` | Read the firmware version, core/USB clock, and board model |
| `python3 -m fd21c.cli --port PORT uid` | Read the 96-bit chip UID and the derived serial number |
| `python3 -m fd21c.cli --port PORT status` | View the CONTROL configuration state, TARGET VBUS, and error counters |
| `python3 -m fd21c.cli --port PORT selftest` | Run the board self-test |
| `python3 -m fd21c.cli --port PORT recover` | Silently recover the link and reset the session |
| `python3 -m fd21c.runner --port PORT --log out.jsonl examples/<script>.py` | Run any device-emulation script and write a JSONL capture to disk |
| `python3 scripts/fuzz_run.py --port PORT --stage-mode --stages baseline.jsonl --base hid --cases 30` | Run Stage-mode fuzzing from the command line |
| `python3 scripts/host_scan.py --port PORT` | Scan the USB device classes supported by the target host |
| `python3 scripts/fuzz_report.py --out fuzz-results/<run>` | Generate a Kitty-style `report.md` and `report.json` |
| `python3 scripts/verify_board.py --port PORT` | Run the one-click out-of-box acceptance check and generate a Markdown acceptance sheet |
| `python3 scripts/isp_flash.py build/fw/fd21c-revc4.6.bin` | Flash the entire firmware via WCH USB ISP |

## Web Control HTTP / SSE API (127.0.0.1 only)

| Method and path | Description |
|---|---|
| `GET /api/ports` | List the local serial ports and mark the CH341 CONTROL port |
| `GET /api/state` | Get a snapshot of the current task's run state |
| `GET /api/devices` | Get the device list and field definitions for `03 Device Emulation` |
| `GET /api/events` | Real-time Server-Sent Events stream (`state` / `log` / `trace` / `case_start` / `case_end` / `crash` / `scan_*` / `report`) |
| `POST /api/diag` | Run a diagnostic command (`info` / `status` / `uid` / `selftest` / `ping` / `leds` / `recover`) |
| `POST /api/verify_board` | Run the one-click out-of-box acceptance check and return a Markdown acceptance sheet |
| `POST /api/run` | Start the specified device-emulation script |
| `POST /api/stop` | Stop the currently running task |
| `GET/POST /api/fuzz/projects` | Query or create fuzz projects |
| `GET/POST /api/fuzz/projects/stages` | Read, save, or reset a project's custom `stages.json` |
| `POST /api/fuzz/scan` | Start probing the target host's USB device classes |
| `POST /api/fuzz` | Start a fuzz task |
| `POST /api/fuzz/resume` | Resume from a breakpoint in a specified past run |
| `POST /api/fuzz/replay` | Replay a single specified historical case |
| `GET/POST /api/fuzz/report` | Read or regenerate the Kitty-style project report |
| `GET /api/flasher/firmwares` | Dynamically scan all available `.bin` firmware images along with their SHA-256 / CRC32 |
