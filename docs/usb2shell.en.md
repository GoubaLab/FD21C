# usb2shell (CVE-2026-98232) device emulation

> **语言 / Language:** [中文](usb2shell.md) · English

FD21C enumerates the TARGET port as a **UAS (USB Attached SCSI) mass storage device** to verify
whether the target Linux kernel performs the CVE-2026-98232 out-of-bounds read/write while
**automatically scanning** a newly inserted device.

> Use only on devices you own or that you are explicitly authorized to test. The device actively
> solicits stack contents from the target kernel; do not use it against unauthorized hosts.

## 1. Background

The SCSI core in Linux 6.5+ calls `scsi_cdl_enable()` when it scans a device that "claims to be ATA
and supports CDL." This function performs unsigned subtraction on the MODE SENSE length field
returned by the device:

```c
len      = min(64, data.length - data.header_length -
                   data.block_descriptor_length);   // underflow -> 64
buf_data = buf + data.header_length +
                   data.block_descriptor_length;     // points past the 64-byte stack buffer
```

If the device reports `data.length` as smaller than `header_length + block_descriptor_length`, the
kernel sends the 64 bytes starting at `buf_data` (the kernel stack) back to the device through the
MODE SELECT parameter list.

**Why it must be UAS**: the `scsiglue.c` in the `usb-storage` (BOT) driver forces
`sdev->skip_vpd_pages = !try_vpd_pages` and `sdev->no_report_opcodes = 1`, so
`scsi_cdl_check()` returns before issuing any SCSI command, and a BOT device cannot trigger the bug.
UAS disables RSOC only when the device carries the `US_FL_NO_REPORT_OPCODES` quirk, so an ordinary
UAS device (a VID/PID not in the quirk table) can reach the vulnerable code path.

## 2. Running

### 2.1 Web console

1. Start `web-control` and connect to the CONTROL serial port;
2. Open the **Device emulation** page, find the **usb2shell · CVE-2026-98232** card, and click **Start**;
3. Plug the TARGET port into the Linux host under test (kernel 6.5+, unpatched, and able to auto-load `uas`);
4. After the host scans automatically, the **usb2shell · kernel stack leak** panel at the bottom of
   the device page shows the 64-byte hex, kernel addresses, and canary candidates; click **Copy hex**
   to copy the raw bytes.

On the target machine, confirm that `uas` is loaded:

```sh
lsmod | grep uas          # if absent, modprobe uas
dmesg | tail              # should show "scsi host0: uas" and "Direct-Access USB2SHL"
```

### 2.2 Command line

```sh
fd21c-run --port /dev/cu.wchusbserialXXXX examples/usb2shell.py
```

Or start it from the same entry point in the Web console. The device keeps running until you click
stop on the page.

## 3. Parameters

| Field | Environment variable | Default | Description |
| --- | --- | --- | --- |
| MODE SENSE(6) bd | `FD21C_USB2SHELL_BD6` | 55 | block descriptor length for the 6-byte MODE SENSE (0..255) |
| MODE SENSE(10) bd | `FD21C_USB2SHELL_BD10` | 51 | block descriptor length for the 10-byte MODE SENSE (0..65535) |
| Write offset | `FD21C_USB2SHELL_OFFSET` | -1 | -1 means a safe offset (the write lands within `buf[63]`); when ≥0, the 1-byte write is moved to `buf+OFFSET` |

The default makes the 1-byte write land on the last byte of the 64-byte stack buffer (`buf[63]`,
without corrupting the stack), while MODE SELECT reads starting from `buf[59]`, so **59 of the 64
bytes come from outside the buffer**.

## 4. Interpreting the output

```
[USB2SHELL] MODE SENSE(6) page 0x0a/0xf2 length=0 bd=55 (wrap -> len=64)
[USB2SHELL] MODE SELECT(6) 68 bytes, expect 64-byte stack payload
[USB2SHELL] MODE_SELECT leak #1: 64 bytes (header 4)
[USB2SHELL] LEAK64 000000000000f9e2f1cc80bb7fb03909...
[USB2SHELL] PTR 13 0xffff8000800939b0
[USB2SHELL] CANARY 5 0x7fbb80ccf1e2f900
[USB2SHELL] HEX 0000 00 00 00 00 00 00 f9 e2 ... |........|
[USB2SHELL] LEAK_DONE
```

- `LEAK64`: the 64 bytes the kernel returns through MODE SELECT; the first 5 bytes are `buf[59..63]`
  inside the buffer, and the remaining 59 bytes come from the stack.
- `PTR`: a kernel virtual address of the form `0xffff....` within the window (such as
  `0xffff8000_80xxxxxx`).
- `CANARY`: an 8-byte random value whose low byte is 0, usually the stack canary; leaking it is
  enough to bypass stack protection.
- `HEX`: a hex dump with ASCII.

## 5. Compatibility and limitations

- Triggering is only guaranteed on **6.5 ≤ kernel < the fixed version**
  (6.6.158 / 6.12.112 / 6.18.54 / 7.2.8 / 7.3). A patched kernel returns `-EINVAL` outright, and the
  device never receives MODE SELECT.
- Newer 6.12.y has a "return once the CDL state is already consistent" short-circuit; the script
  sets the target byte to `0x01` to force entry into MODE SELECT, and it is equally compatible with
  versions that lack the short-circuit, such as 6.12.22.
- The target host must be able to auto-load `uas`; a host that loads only `usb-storage` will not
  trigger it (see section 1).
- This device does not implement a full root exploit chain; it only reproduces the CVE's
  "out-of-bounds read + 1-byte write" primitive. A full chain is probabilistic and must be customized
  for the specific kernel layout.
- FD21C has only a full-speed (12 Mbps) device port; UAS works fine at full speed. Large READs are
  slower, but the scan phase involves only small transfers.

## 6. Related files

- `examples/usb2shell.py`: the UAS device and its endpoints/descriptors;
- `examples/usb2shell_uas.py`: UAS IU and SCSI response logic (pure Python, testable offline);
- `tests/test_usb2shell.py`: unit tests for the protocol, descriptors, and leak decoding;
- `tests/test_usb2shell_integration.py`: end-to-end tests through the real Facedancer backend plus
  the unified firmware model (enumeration, UAS command sequence, MODE SELECT leak).
