# Complete Web console guide
> **语言 / Language:** [中文](web_console.md) · English

The Web console (`web-control/server.py`) is built on the Python standard library's HTTP + SSE, with zero external web-framework dependencies, and provides eight all-in-one working views:

| No. | View name | Key features |
|---|---|---|
| `01` | **Bench overview** | Serial-port status, currently running task, recent fuzz run history, quick links |
| `02` | **Diagnostics & Identity** | `INFO / STATE / UID / SELFTEST / recover link`, LED control, PING payload, one-click out-of-box acceptance report |
| `03` | **Device emulation** | A categorized card grid manages all emulated devices, with parameter configuration, one-click image generation, and run highlighting |
| `03+` | **Input automation (HID automation)** | Hardware-level input-automation workbench: default `rel` relative mode (with `abs` support), tap-to-add colored building blocks, a portrait/landscape-adaptive gesture canvas, inline parameter editing, and a "My presets" library with search/copy/import-export/bulk-delete |
| `04` | **Fuzz workbench** | A 4-step workflow: target and probing → baseline and Stage editing → tier and expert parameters → idle standby/history review/delete and the dynamic coverage map |
| `05` | **Reports & Crashes** | Kitty-style conclusion banner, four KPIs, protocol coverage matrix, crash evidence, one-click replay, and MD/JSON export |
| `06` | **Logs & Requests** | Real-time event stream of script stdout/stderr and low-level USB `SETUP / IN / OUT / STALL / RESET`, with filtering and export |
| `07` | **AI Agent** | Can connect to a local Ollama or any OpenAI-compatible model, with tool calling, analysis reports, and directory-scoped code collaboration |
| `08` | **Firmware update** | Combines single-wire Web Serial update, WebUSB ISP rescue, WebUSB driver-free health check, and blink-to-locate |

## Mutex and security mechanisms

- **Single-task mutual exclusion**: only one emulation, fuzz, or diagnostic task may hold the CONTROL serial port at any moment, preventing concurrent contention from corrupting the protocol.
- **Watchdog protection**: after a task stops or the serial port disconnects abnormally, the firmware automatically releases the TARGET D+ pull-up in about 5 seconds; if needed, click **`Recover link`** under `02 Diagnostics & Identity`.
- **Loopback protection**: the backend strictly verifies that `Host` and `Origin` are the loopback address, preventing cross-site request forgery (CSRF) or DNS rebinding.
