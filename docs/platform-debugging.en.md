# General-purpose request logging, unhandled-request hints, and recovery

> **语言 / Language:** [中文](platform-debugging.md) · English

This set of capabilities is for writing and debugging any USB device protocol within the supported scope; it has no built-in commands, EEPROM, or authentication logic for a specific instrument. It is still limited to the current PCB's full-speed device mode and bulk/interrupt endpoints; logging adds no physical-bus analysis capability.

## Enabling request logging

```sh
fd21c-run --port PORT --log session.jsonl examples/bulk_loopback.py
fd21c-proxy --port PORT --vid 0x1234 --pid 0x5678 --request-log requests.jsonl
# USBProxy can keep the original transaction log at the same time; its format/append behavior is unchanged.
fd21c-proxy --port PORT --vid 0x1234 --pid 0x5678 --log transfers.jsonl --request-log requests-new.jsonl
```

In the GUI, fill in the "request log" path and then start; script mode uses `--log`, and proxy mode uses `--request-log`. Choose a new file that does not yet exist; do not overwrite historical records. The default is 16MiB, adjustable via `--log-max-bytes` or the proxy's `--request-log-max-bytes`, in the range 1024B to 1GiB. When logging is off, the default is a no-op implementation. If the log file fails to open, an error is raised before device operation begins; reaching the limit or a storage failure during a run only stops logging and warns, while the USB session continues.

Each line is a JSON object with a fixed `schema=fd21c-request-log-v1`. `session` is a random session identifier; `seq` increments; `time_utc` and `time_monotonic` are host-observed times, not precise timestamps on the USB wire. For backend events, `backend_id` distinguishes different backend instances within the same script, `generation` distinguishes the generation after a connect/reset/VBUS loss, and `control_id` ties control transfers together. For long-term use, you cannot correlate across sessions by the 16-bit `control_id` alone; you must combine it with the session and event order.

|Event|Meaning|
|---|---|
|`usb.setup`|a SETUP fetched by the firmware, including the 8-byte raw data and bmRequestType/bRequest/wValue/wIndex/wLength|
|`request.unhandled`|the upstream, by design, reports that no handler matched; key fields attached|
|`usb.out`|an OUT packet was received; it does not mean the application handler executed successfully|
|`usb.in_submit`|data was successfully queued to the firmware; it does not mean the USB host has received it|
|`usb.in_complete`|the firmware reports that this IN packet completed|
|`usb.stall` / `usb.clear_halt`|the script or backend issued a STALL / cleared a halt|
|`usb.in_nak`|a firmware-latched IN-NAK demand event, not every NAK on the bus|
|`usb.reset` / `usb.vbus` / `usb.suspend` / `usb.resume`|bus/power/suspend state changes|
|`usb.error` / `session.failure`|a firmware fault or a host-side processing exception|
|`session.failed_closed`|the software queue has been cleared; target_detached is true only when the disconnect command succeeds|
|`trace_truncated`|the log capacity was reached; subsequent sessions were not fully recorded|

Byte fields are encoded as `{hex,length,truncated}`, recording at most the first 256 bytes; an ordinary SETUP and a single USBFS packet both fit completely. Nesting, strings, and individual records also have limits. `session_end` indicates that the log stream closed normally; it does not mean the USB session had no errors. When a fault occurs, check `session.failure`/`script_error` first. A file-write failure may prevent the end marker from being written, in which case the terminal/GUI warning and `JsonlTrace.status` will indicate that it is incomplete.

The recording scope is the events and actions observed by the modern FD21C backend. It does not capture scripts that are not running, other USB devices, or every low-level token/handshake/retry, and it does not record requests internal to the original GoodFET tools. Legacy original scripts still communicate directly in their standalone 2.9 environment, with no need to change the source or reflash a different firmware.

## Unhandled-request hints

By design, the Facedancer upstream returns False when no handler matches; the backend records `request.unhandled` accordingly and surfaces the fields. You cannot judge that a request is unimplemented from a STALL alone. A deliberate STALL, or a normal custom handler returning None, is not falsely reported.

Within one connection, the terminal deduplicates the most recent 128 request signatures to avoid flooding the screen during repeated enumeration; the JSONL still records each one. A signature comprises five SETUP fields. Use these fields to decide whether to add descriptors or standard/class/vendor handlers; the original script's `--suggest` can still be passed through `fd21c-run` and use the upstream skeleton suggestions. Do not automatically return "success" based on a single unhandled hint, as that would mask unimplemented device behavior.

## Exception recovery

1. A script handler exception, a firmware error, or uncertain serial delivery ends the current backend session. The queue is cleared and a single DISCONNECT is sent on a best-effort basis; if the serial port is already poisoned, no further application commands are sent. The serial port is finally closed, relying on the firmware watchdog to complete the disconnect. The original exception is preserved and is not overwritten by a cleanup failure.
2. Stop all tools occupying CONTROL; in the GUI, click "stop" first. An ordinary reset or a new SETUP canceling an old control transfer is a normal state change and does not trigger application replay.
3. Run `fd21c --port PORT recover` or use the GUI's "recover link." The recovery tool keeps the serial port closed for 5.25 s to let the firmware complete its 5 s idle recovery, then establishes a session with a new nonce, reads INFO/STATE, and checks that nothing is attached and that there is no leftover configuration/address/pending-send/pending-receive state; finally it does a normal RELEASE.
4. After you see `recovered=true, ready=true`, restart the script. This only proves the new CONTROL session and the disconnected state; it does not automatically restore script variables, the USB address, or side effects that have already occurred on the proxied device. `ready=false` means the clock/fault state does not meet the working conditions, and even if diagnostic communication is restored, TARGET must not be treated as usable.

A communication failure raises an error immediately; the recovery tool does not loop through other ports and does not resend the last OUT/control OUT/EP_WRITE. Idle recovery is not guaranteed to hold while another process is still sending data. Press RESET when needed; the state of USBProxy's real source device may have changed and should be re-initialized by the application, not guessed at by retrying write operations.

The firmware also fixes an issue where TX-queue backpressure caused the OPEN/RELEASE transition deadline to be skipped: a transition exceeding 2 s must not arrive late and then be counted as a success; restoring the default rate must still satisfy the UART drain barrier and must not switch speed in the middle of half a frame.

## Verification boundary

This round used Python regression tests, a cross-language model of the production C runtime, and ASan/UBSan to verify logging, repeated requests, deliberate STALLs, exception cleanup, idle recovery, and legacy-script/USBProxy switching. No physical USB or serial port was opened. On hardware, you still need to verify the operating-system drivers, power/hotplug/reset, a real HID proxy, and the throughput and latency under prolonged logging.
