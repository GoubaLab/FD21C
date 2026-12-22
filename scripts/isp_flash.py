#!/usr/bin/env python3
"""Minimal WCH USB ISP flasher for FD21C RevC4.6 (CH32V305RBT6)."""

import argparse
import os
import struct
import sys
import time
import usb.core
import usb.util

CHIP_ID = 0x50
CHIP_FAMILY = 0x17
FLASH_BYTES = 128 * 1024
CHUNK = 56
VIDS = (0x4348, 0x1A86)
PID = 0x55E0


def packet(cmd: int, payload: bytes = b"") -> bytes:
    if len(payload) > 61:
        raise ValueError("ISP packet payload too long")
    return bytes([cmd, len(payload), 0]) + payload


def parse_response(raw: bytes, cmd: int) -> bytes:
    if len(raw) < 4 or len(raw) > 64:
        raise RuntimeError(f"Invalid ISP response length: {len(raw)}")
    if raw[0] != cmd:
        raise RuntimeError(f"ISP response cmd mismatch: got 0x{raw[0]:02x}, expected 0x{cmd:02x}")
    length = raw[2] + (raw[3] << 8)
    if len(raw) != 4 + length:
        raise RuntimeError(f"Incomplete ISP response: {len(raw)} != {4 + length}")
    if raw[1] != 0 and not (cmd in (0xA1, 0xA7) and raw[1] == 0x82):
        raise RuntimeError(f"ISP cmd 0x{cmd:02x} returned error 0x{raw[1]:02x}")
    return raw[4:]


class WchIsp:
    def __init__(self):
        self.dev = None
        for vid in VIDS:
            self.dev = usb.core.find(idVendor=vid, idProduct=PID)
            if self.dev is not None:
                break
        if self.dev is None:
            raise RuntimeError("No WCH ISP device (0x4348:0x55e0 or 0x1a86:0x55e0) found. Make sure TARGET is connected in ISP mode.")
        try:
            if self.dev.is_kernel_driver_active(0):
                self.dev.detach_kernel_driver(0)
        except (NotImplementedError, usb.core.USBError):
            pass
        self.dev.set_configuration()
        usb.util.claim_interface(self.dev, 0)

    def close(self):
        if self.dev is not None:
            try:
                usb.util.release_interface(self.dev, 0)
            except Exception:
                pass
            usb.util.dispose_resources(self.dev)
            self.dev = None

    def cmd(self, cmd: int, payload: bytes = b"", timeout_ms: int = 5000) -> bytes:
        req = packet(cmd, payload)
        written = self.dev.write(0x02, req, timeout=timeout_ms)
        if written != len(req):
            raise RuntimeError("Short USB write")
        time.sleep(0.001)
        raw = bytes(self.dev.read(0x82, 64, timeout=timeout_ms))
        return parse_response(raw, cmd)

    def probe(self):
        ident_payload = b"\x00\x00" + b"MCU ISP & WCH.CN"
        for _ in range(2):
            ident = self.cmd(0xA1, ident_payload)
            if len(ident) != 2 or ident[0] != CHIP_ID or ident[1] != CHIP_FAMILY:
                raise RuntimeError(f"Unexpected chip ID: {ident.hex()} (expected 5017 for CH32V305RBT6)")
        cfg = self.cmd(0xA7, b"\x1f\x00")
        if len(cfg) < 26 or cfg[0] != 0x1F or cfg[1] != 0x00:
            raise RuntimeError("Invalid chip config response")
        if cfg[2] != 0xA5 or cfg[3] != 0x5A:
            raise RuntimeError(f"Read protection active or bad config (0x{cfg[2]:02x} 0x{cfg[3]:02x})")
        if any(b != 0xFF for b in cfg[10:14]):
            raise RuntimeError(f"Write protection active ({cfg[10:14].hex()})")
        uid = cfg[18:26]
        w = [struct.unpack_from("<H", uid, i)[0] for i in range(0, 8, 2)]
        if all(b == 0 for b in uid) or ((w[0] + w[1] + w[2]) & 0xFFFF) != w[3]:
            raise RuntimeError("Chip UID checksum mismatch")
        s = sum(uid) & 0xFF
        key = bytearray([s] * 8)
        key[7] = (s + CHIP_ID) & 0xFF
        ver = cfg[14:18]
        return uid, bytes(key), f"{ver[0]:x}{ver[1]:x}.{ver[2]:x}{ver[3]:x}"

    def check_key(self, key: bytes):
        checksum = sum(key) & 0xFF
        resp = self.cmd(0xA3, b"\x00" * 30)
        if len(resp) not in (1, 2) or resp[0] != checksum or (len(resp) == 2 and resp[1] != 0):
            raise RuntimeError("ISP key handshake failed")

    def checked(self, cmd: int, payload: bytes, timeout_ms: int = 5000):
        resp = self.cmd(cmd, payload, timeout_ms=timeout_ms)
        if not resp or resp[0] != 0 or any(b != 0 for b in resp[1:]):
            raise RuntimeError(f"ISP 0x{cmd:02x} failed: {resp.hex()}")

    def data_cmd(self, cmd: int, addr: int, data: bytes, key: bytes):
        enc = bytes(b ^ key[i % 8] for i, b in enumerate(data))
        payload = struct.pack("<IB", addr, 0) + enc
        self.checked(cmd, payload)

    def flash(self, raw_bin: bytes, reset: bool = True):
        if not (8 <= len(raw_bin) <= FLASH_BYTES):
            raise ValueError(f"Firmware size {len(raw_bin)} out of range (8..{FLASH_BYTES})")
        padded_len = ((len(raw_bin) + 1023) // 1024) * 1024
        image = raw_bin + b"\x00" * (padded_len - len(raw_bin))

        uid, key, btver = self.probe()
        print(f"Detected CH32V305RBT6 | Bootloader v{btver} | UID {uid.hex()}")
        self.check_key(key)

        sectors = min(128, max(8, padded_len // 1024 + 1))
        print(f"Erasing {sectors} KiB...")
        self.checked(0xA4, struct.pack("<I", sectors), timeout_ms=10000)
        time.sleep(1.0)
        self.check_key(key)

        print(f"Writing {len(raw_bin)} bytes (padded to {padded_len})...")
        for addr in range(0, padded_len, CHUNK):
            self.data_cmd(0xA5, addr, image[addr:addr + CHUNK], key)
        self.data_cmd(0xA5, padded_len, b"", key)

        time.sleep(0.5)
        self.check_key(key)
        print("Verifying...")
        for addr in range(0, padded_len, CHUNK):
            self.data_cmd(0xA6, addr, image[addr:addr + CHUNK], key)
        print("Verify OK!")

        if reset:
            try:
                self.cmd(0xA2, b"\x01")
                print("Sent ISP reset command (if BOOT is released, MCU will boot firmware).")
            except Exception as e:
                print(f"Note: ISP reset step skipped/disconnected ({e}); press RESET once.")


def main():
    parser = argparse.ArgumentParser(description="Flash FD21C RevC4.6 via WCH USB ISP")
    parser.add_argument("firmware", help="Path to firmware .bin file")
    parser.add_argument("--no-reset", action="store_true", help="Do not send ISP_END reset after verify")
    args = parser.parse_args()

    with open(args.firmware, "rb") as f:
        data = f.read()

    isp = WchIsp()
    try:
        isp.flash(data, reset=not args.no_reset)
    finally:
        isp.close()


if __name__ == "__main__":
    main()
