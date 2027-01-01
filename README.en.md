# FD21C RevC4.6 — Open-Source Release
> **语言 / Language:** [中文](README.md) · English

> **Test status:** This build has been tested successfully on **macOS arm64 (Apple Silicon)** and **Windows x64**. **Linux still has known bugs** and is not yet verified as usable.

Start with [00-开箱与恢复手册.pdf](00-开箱与恢复手册.pdf) (Unboxing & Recovery Manual). Top side up, both buttons in the top-right corner. The left CONTROL port goes to the computer; leave the right TARGET port empty for now. The button next to the heat-sink slot is BOOT, the one by the right edge is RESET. Firmware is preloaded — no flashing is needed the first time you open the box.

**Only slipped into ISP, nothing erased yet** — Release BOOT, press RESET once, and wait about 3 seconds for the self-test. If an erase, write, or verify is in progress, keep the board connected and powered and wait until the tool clearly finishes.

![Port and button layout](web/assets/map.svg)

## Getting started

Extract the whole package. Have Python 3.10 or later ready (3.11 recommended), desktop Chrome or Edge, and a system serial driver that recognizes CH341. The basic self-test needs no Python dependencies.

- Windows 10 / 11 x64: double-click `start-windows.cmd`. The command-line fallback is `python start.py`.
- macOS: run `bash start-mac.command` from a terminal in this folder. The fallback is `python3 start.py`.
- Keep the window open and go to http://127.0.0.1:8712/ in your browser. Select the CH341 serial port that appears after you plug the board in, then click **Out-of-box self-test**. Only connect TARGET for a demo after the self-test passes. Do not run several tools at once.
- To reinstall, see the [Recovery quick reference](guide/恢复速查.md) and pages 4–6 of the manual. For support, fill in the [support record](guide/售后记录.txt) and go through your original purchase or delivery channel.

**Windows serial driver (CH341)**: CONTROL (the left port) is a CH341 USB-to-serial bridge. On Windows it needs the WCH driver before it appears under *Device Manager → Ports (COM & LPT)* as a COMx; without a COMx neither the self-test page nor the `fd21c` CLI can see the board. Most online Win10 / 11 machines install it automatically through Windows Update; if not, run the bundled [`drivers/CH341SER.EXE`](drivers/CH341SER.EXE) (WCH's officially signed installer) → click Install → replug the left port. Official download: <https://file.wch.cn/download/file?id=65>. SHA-256: `458c37bdafbe4ce3cd0baf728c232b4b765b36d7463956e9b94cdf099212cad1`. macOS / Linux usually ship a CH34x driver, so this step is not needed. See [drivers/README.md](drivers/README.md).

## File map

| Contents | Entry point |
|---|---|
| Double-sided print card, phone images | [Double-sided card](guide/FD21C-双面开箱卡.pdf), [port diagram](guide/01-接口按键与误入ISP.png), [rescue quick-reference image](guide/02-开箱与救援速查.png) |
| Unboxing, redacted report, LED blink, basic enumeration | start.py, host/, web/ |
| Shipped recovery images | factory-install and factory-app under web/flash/firmware/. The batch identifier is the first eight hex digits of the full image SHA-256: 8f2aa03c |
| Downstream development | [Development guide](dev/开发指南.md), [project rules](AGENTS.md), [AI tasks](dev/PROMPTS.md) |
| 教程 / Tutorial (beginner scripts) | [docs/tutorial/](docs/tutorial/README.md) — bilingual, from running your first device to reusing legacy Facedancer scripts |
| Full Web Control (8713) | [web-control/](web-control/), [examples/](examples/), [scripts/](scripts/), [docs/](docs/) |
| MCU project | [Firmware build and test](firmware/revc4.6/README.md) |
| Design originals and unmarked cover | [Hardware directory](hardware/README.md) |
| Third-party notes and scope | [Licenses and sources](licenses/README.md) |

## Web Control (8713, full console)

Web Control is FD21C's local web console. `web-control/server.py` is a Python standard-library HTTP + SSE service that listens only on `127.0.0.1`: actions in the browser are turned into `fd21c` CLI/runner CONTROL serial commands, the browser never opens the serial port itself, and nothing is uploaded. The full suite also includes `examples/`, `scripts/`, `docs/`, `web-flasher/`, `automation-scripts/`, `base-images/`, and `Binaries/`. The dedicated security experiments in device emulation — usb2shell (CVE-2026-98232), Tesla ISW REMOVE_CMD, the usb2shell full chain — are only for use on targets you own or are explicitly authorized to test.

### Port 8712 vs. port 8713

**The day-to-day working port is 8713** (the full console). Port 8712 is the lightweight unboxing / flasher page, used only for first unboxing and recovery. They use different ports, do not interfere with each other, and can run at the same time.

| Port | How to start | What it serves | Purpose | Dependencies |
|---|---|---|---|---|
| **8712** | `start-windows.cmd` / `python start.py`; or `serve-web.ps1` / `serve-web.sh` | Unboxing self-check page (`web/`) / web flasher page (`web-flasher/`) | Unboxing self-check, driver-free health check, Web Serial / WebUSB firmware flashing and LED blink | Python standard library only, **no `.venv` needed** |
| **8713** | `serve-control.ps1` / `serve-control.sh` (after `setup`) | Full Web Control (`web-control/`, and proxies the 8712 flasher page) | Diagnostics & identity, 14 device emulations, keyboard/mouse choreography, fuzz workbench, reports & crashes, logs & requests, AI Agent, firmware update | Needs `.venv` (pyserial; device emulation also needs facedancer) |

In short: use **8712** for unboxing and flashing only; use **8713** for the full feature set — diagnostics, emulation, fuzzing, AI Agent, and more.

![Web Control bench overview](docs/images/web-control-overview.png)

| View | What it does |
|---|---|
| 01 Bench overview | CONTROL status, current job, recent fuzz runs, and quick-access shortcuts |
| 02 Diagnostics & identity | INFO / STATE / UID / SELFTEST / PING / LED / link recovery, plus a one-click out-of-box acceptance sheet |
| 03 Device emulation | 14 device emulations: HID keyboard/mouse, composite device, bulk loopback, mass storage, CDC-ACM, FTDI, HackRF, GPS, BadUSB, plus usb2shell, Tesla ISW REMOVE_CMD, and the usb2shell full chain |
| 03+ Input automation | Block-based hardware HID automation: relative/absolute mouse, drag, scroll wheel, text, shortcuts, a gesture canvas, and a routine library |
| 04 Fuzz workbench | A four-step device-side fuzz flow: target and probe → baseline and stage → tier and expert parameters → graph; covers descriptor/structure mutation, UAS+CDL |
| 05 Reports & crash | Crash conclusions, coverage matrix, per-case evidence, replay, and Markdown/JSON export |
| 06 Logs & requests | Script output and a live USB SETUP / IN / OUT / STALL / RESET event stream, filterable and exportable |
| 07 AI Agent | Connects to Ollama or any OpenAI-compatible endpoint: query docs/traces, run diagnostics/emulation/fuzz, and edit code within allowed directories |
| 08 Firmware upgrade | Web Serial single-wire CONTROL upgrade, WebUSB TARGET ISP first-time install/rescue, driver-free health check, and LED blink |

![Web Control device emulation](docs/images/web-control-devices.png)

![Web Control input automation](docs/images/web-control-automation.png)

![Web Control fuzz workbench](docs/images/web-control-fuzz.png)

Only one emulation, fuzz, or diagnostic job may hold CONTROL at a time; the server checks that `Host`/`Origin` come from the local loopback address. For the full view-by-view reference, see the [Web console guide](docs-site/guides/web_console.md).

First-time use (macOS / Linux):

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e './host[facedancer,test]'
.venv/bin/python web-control/server.py --port 8713
```

Or run `./setup.sh` then `./serve-control.sh`. Open http://127.0.0.1:8713/ in your browser. Python 3.10+ is required; the rest of the features work normally even when you do not configure a model and API key in the AI Agent.

If a Windows unzip tool turns `setup.sh` into CRLF and bash reports a `\r` error, run `perl -pi -e 's/\r$//' *.sh` and retry. `.gitattributes` enforces LF for `*.sh` and `*.command`.

First-time use (Windows 10 / 11 x64), in PowerShell from the package root:

```powershell
.\setup.ps1            # builds .venv, installs pyserial offline from dev\packages, makes fd21c importable, lists COM ports
.\serve-control.ps1    # starts the 8713 console; add -Port 8713 to override
```

Or just double-click `setup.cmd` then `serve-control.cmd` (they call PowerShell with `-ExecutionPolicy Bypass`, so you do not have to change your execution policy). Open http://127.0.0.1:8713/ in Chrome or Edge. The core console, diagnostics, and fuzz reports install fully offline; `setup.ps1` additionally tries to install `facedancer` (needed only for device emulation), which pulls its transitive dependencies from the network — if you are offline it is skipped and everything else still works. Companion wrappers mirror the shell scripts: `serve-web.ps1` (8712 flasher), `run-cli.ps1`, `run-keyboard.ps1`, `run-fuzz.ps1`, `verify-board.ps1`.

This release provides the unboxing tools, firmware recovery, development source, standard experiment examples, and the full Web Control (with automation, AI Agent, and dedicated security experiments). No online AI account is needed. The enclosure identification images are engineering views. Development/test and real-hardware limits are on the last page of the manual.

## Verify the package

Run `python verify.py` in the package root (`python3 verify.py` on macOS). Every original release file is listed in SHA256SUMS.txt, and the verifier is read-only. After editing the source, keep the originals for comparison. SHA-256 only confirms that content matches; the trustworthiness of the source must be confirmed through your delivery channel.

## License

The project's own software (except `web/flash/` and `web-flasher/`) is licensed under Apache-2.0; `web/flash/` and `web-flasher/` are licensed under GPL-2.0-only; the hardware design is licensed under CERN-OHL-P-2.0; and the documentation is licensed under CC-BY-4.0. The third-party WCH SDK, the official KiCad libraries, and the bundled wheel keep their own original licenses. For the full scope, license texts, and sources, see [licenses/README.md](licenses/README.md).

This open-source release is based on the 2026-12-14 customer delivery package, with the full Web Control from 2026-12-17 folded in: the real board UID used during testing was replaced with a synthetic test value, license and source notes were added, broken document paths were fixed, and SHA256SUMS.txt was recomputed. The shipped app / install BIN files in the package are unchanged.
