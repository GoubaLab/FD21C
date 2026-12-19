# Protocol provenance and validation scope

## FD21C customer revision, 2026-12-14
This source and GPL-2.0-only license accompany this tool. index.html, app.js, release.js and device-identity.js are adapted for the customer package. A dimension-based unmarked map replaces the old image. Local BIN import and dynamic discovery have been removed. Only the shipping install/application pair is accepted by the UI. Board confirmation clears on a fresh connection. Session logs omit the full application UID. isp.js and serial.js are unchanged. Paths below refer to the upstream project. Current manifests come from the supplied production image, see ../../dev/factory-layout.json. Historical validation details are not physical acceptance results for this delivery.

## TARGET / WebUSB manufacturer ISP

Reviewed on 2026-11-15. `isp.js` is a CH32V305RBT6-only WebUSB adaptation of the WCH ISP protocol in [ch32-rs/wchisp](https://github.com/ch32-rs/wchisp), pinned to commit **f51b1ce729d1b3e85e3756ce41c1fb29f1a39dd8**. The reference tree was fetched from GitHub and its commit ID was checked locally. The protocol implementation `isp.js` carries `SPDX-License-Identifier: GPL-2.0-only`; the upstream GPL version 2 license is included as `LICENSE`. The standalone JavaScript source, rather than a minified binary-only bundle, is included with this page.

Reference source files at the pinned commit:

- [`src/protocol.rs`](https://github.com/ch32-rs/wchisp/blob/f51b1ce729d1b3e85e3756ce41c1fb29f1a39dd8/src/protocol.rs): command IDs, request and response framing, response status handling.
- [`src/flashing.rs`](https://github.com/ch32-rs/wchisp/blob/f51b1ce729d1b3e85e3756ce41c1fb29f1a39dd8/src/flashing.rs): two initial Identify requests, ReadConfig offsets, UID checksum, all-zero ISP seed, XOR key, 56-byte transfers, final empty Program packet, separate Verify key phase.
- [`src/main.rs`](https://github.com/ch32-rs/wchisp/blob/f51b1ce729d1b3e85e3756ce41c1fb29f1a39dd8/src/main.rs): zero-padding to 1024-byte boundaries, erase count, post-erase and post-program settling delays.
- [`src/device.rs`](https://github.com/ch32-rs/wchisp/blob/f51b1ce729d1b3e85e3756ce41c1fb29f1a39dd8/src/device.rs): 8-byte UID and minimum eight erase sectors for this family.
- [`src/transport/usb.rs`](https://github.com/ch32-rs/wchisp/blob/f51b1ce729d1b3e85e3756ce41c1fb29f1a39dd8/src/transport/usb.rs): 4348:55e0 / 1a86:55e0, configuration 1, interface 0, OUT 0x02 / IN 0x82, 64-byte transfers.
- [`devices/0x17-CH32V30x.yaml`](https://github.com/ch32-rs/wchisp/blob/f51b1ce729d1b3e85e3756ce41c1fb29f1a39dd8/devices/0x17-CH32V30x.yaml): **CH32V305RBT6, chip ID 0x50, family 0x17, 128 KiB**. Its general family option-byte descriptions are not applied to this board.

This release does not include the development workspace's research checkout or receipt. The pinned upstream commit above is the reference; the upstream source can be fetched from that commit.

## Independent response-shape checks

The upstream flasher consumes only the first byte of the ISP_KEY payload and does not constrain its total length. Actual user-submitted traces in [issue 29](https://github.com/ch32-rs/wchisp/issues/29) (CH32V208) and [issue 68](https://github.com/ch32-rs/wchisp/issues/68) (CH32X035) contain **two-byte** key acknowledgments: for example `a3 00 02 00 98 00`. Erase/Program/Verify likewise use two-byte operation results such as `a5 00 02 00 00 00`, with nonzero payload error results on failure. These traces corroborate framing; they are not FD21C hardware test results.

[Issue 4](https://github.com/ch32-rs/wchisp/issues/4) documents CH54x/CH55x responses with other second-header-byte values. The maintainer explains that those families differ from CH32Vx, where this byte participates in error detection. This implementation deliberately restricts the target to CH32V305RBT6; CH55x behavior is not a reason to ignore response errors here. The pinned upstream accepts header 0x00 and 0x82; this page accepts 0x82 only on Identify/ReadConfig and requires 0x00 on mutation commands. Each Program/Verify payload is checked separately as well.

## Adaptation boundaries

- Only raw BIN images for the frozen FD21C RevC4.6 CH32V305RBT6 build are accepted. TARGET installation uses logical flash offset zero and the complete v0.8.0 install image; the relocated application BIN is not accepted in this mode.
- Firmware length is capped at 128 KiB before any mutation; sector padding and the erase count are capped at that same capacity.
- This version refuses enabled read/write protection and never issues WRITE_CONFIG, Data Flash commands, or OTP writes. In particular, it does not copy the family YAML reset settings or change SRAM/Flash partition bits.
- The key is validated before erase, re-established for writing, and re-established again for full device-side verification.
- The reference emits ISP_END to reboot. This page closes the verified session and asks the user to release BOOT and press RESET, so a missing response on reboot cannot be mistaken for a successful flash.
- The upstream tested-chip list includes CH32V305 RBT6. It provides no bootloader-version compatibility matrix for this exact board. No browser/OS/ROM combination is labeled as physically tested on the strength of that list.

**Validation limit:** source review, automated host tests and browser checks are separate from an actual RevC4.6 first flash. A software test pass does not establish physical USB timing, operating-system driver access, successful startup, or application USB enumeration.

## CONTROL / Web Serial updater (v0.2.0)

`serial.js` was authored for this project against `../../dev/control-update-protocol.md`. It implements the FD21C CONTROL bootloader protocol, reusing the project's FD version-1 frame and CRC16 with HELLO/BEGIN/WRITE/COMMIT/RUN commands. This is a distinct transport and protocol from WCH manufacturer ISP; the first full installation still uses `isp.js` and its existing attribution/license above.

The updater uses CH341 / USART3 at 115200 8N1 with DTR reset or manual RESET. It validates protocol version 1, board ID `0xc4063050`, nonzero nonce, physical application address `0x08004000`, 108 KiB capacity and 248-byte chunks. Only HELLO is retried. Application writes are strictly sequential and require matching ACKs; device-side Flash CRC32 and COMMIT acknowledgement establish the verified result. Missing RUN acknowledgement remains a separate startup uncertainty.

The paired `update-manifest.json` and `install-manifest.json` are generated by `../../firmware/revc4.6/scripts/package_control_update.py`. The loader validates role, layout, length, SHA-256 and CRC32 before enabling writes. Actual v0.8.0 app/install files, the installation metadata and a full ROM-model install/verify pass are included in the host regression. The CONTROL stream tests use simulated ports; the separate C boot-core bridge result is recorded with the firmware validation. Neither constitutes physical CH341, Flash timing, DTR reset, browser permission or application-startup validation.
