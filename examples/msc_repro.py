#!/usr/bin/env python3
"""Minimal-reproducer / bisect harness for the MSC host-crash finding.

Replays the mass-storage emulation with exactly ONE upstream SCSI defect
re-introduced at a time, so a host panic can be attributed to a specific
response instead of "MSC crashed the phone". Variants:

  fixed         all compliance fixes in place (control run)
  inquiry-addl  INQUIRY additional length 0x14 + pad to allocation (upstream)
  modesense6    MODE SENSE(6) declares 31 bytes, sends 4 (upstream)
  modesense10   MODE SENSE(10) mode data length 0x0700 (upstream)
  csw-residue   CSW residue forced to 0 on short transfers (upstream)
  reset-dir     Bulk-Only Reset handler declared IN, so OUT stalls (upstream)
  upstream-all  all five defects together (closest to the original crash run)

SAFETY: this intentionally misbehaves towards the host. The target is whatever
is plugged into TARGET; the operator owns that choice. Wedges are recoverable
by replugging TARGET.

Run: fd21c-run --port PORT examples/msc_repro.py
"""

import os
import sys

from facedancer import main

from umass import RawDiskImage, USBMassStorageDevice
from umass.umass import ScsiCommandHandler


VARIANTS = ("fixed", "inquiry-addl", "modesense6", "modesense10", "csw-residue", "reset-dir",
            "upstream-all", "scsi-all")


def apply_variant(device, name):
    if name == "upstream-all":
        for single in ("inquiry-addl", "modesense6", "modesense10", "csw-residue", "reset-dir"):
            apply_variant(device, single)
        return
    if name == "scsi-all":
        # The original crash run had correct reset direction but broken SCSI
        # length/residue fields, so the host reached TUR/INQUIRY before dying.
        for single in ("inquiry-addl", "modesense6", "modesense10", "csw-residue"):
            apply_variant(device, single)
        return
    interface = device.configurations[1].interfaces[(0, 0)]

    if name == "inquiry-addl":
        original = ScsiCommandHandler.handle_inquiry

        def inquiry(self, cbw):
            status, response = original(self, cbw)
            broken = bytearray(response)
            broken[4] = 0x14
            broken += bytes(max(0, cbw.data_transfer_length - len(broken)))
            return status, bytes(broken)
        ScsiCommandHandler.handle_inquiry = inquiry

    elif name == "modesense6":
        def mode6(self, cbw):
            return self.STATUS_OKAY, b'\x03\x00\x00\x1c'
        ScsiCommandHandler.handle_mode_sense_6 = mode6

    elif name == "modesense10":
        def mode10(self, cbw):
            return self.STATUS_OKAY, b'\x07\x00\x00\x00\x00\x00\x00\x1c'
        ScsiCommandHandler.handle_mode_sense_10 = mode10

    elif name == "csw-residue":
        original_send = device.send

        def send(endpoint_number, data, *, blocking=False):
            data = bytes(data)
            if data[:4] == b"USBS":
                data = data[:8] + b"\x00\x00\x00\x00" + data[12:]
            return original_send(endpoint_number, data, blocking=blocking)
        device.send = send

    elif name == "reset-dir":
        # Drop the correct OUT handler; the OUT reset then goes unhandled and
        # stalls, reproducing the upstream stall/reset loop.
        interface._request_handler_methods = [
            h for h in interface._request_handler_methods
            if not (getattr(h, "_condition", None) and _is_reset_handler(h))
        ]


def _is_reset_handler(handler):
    # The reset handler is the only class handler numbered 255 on this interface.
    func = getattr(handler, "_handler", None)
    return getattr(func, "__qualname__", "").endswith("handle_bulk_only_mass_storage_reset_request")


if __name__ == "__main__":
    variant = os.environ.get("FD21C_MSC_VARIANT", "fixed")
    if variant not in VARIANTS:
        sys.exit(f"FD21C_MSC_VARIANT 需为 {VARIANTS} 之一")
    image = sys.argv[1] if len(sys.argv) > 1 else None
    if not image:
        sys.exit("usage: msc_repro.py disk.img")
    sys.argv = [sys.argv[0]]

    emulated = USBMassStorageDevice(RawDiskImage(image, 512, verbose=1))
    configuration = emulated.configurations[1]
    configuration.self_powered = True
    configuration.supports_remote_wakeup = False
    configuration.max_power = 2
    apply_variant(emulated, variant)
    print(f"msc_repro variant={variant} target={os.environ['FD21C_MSC_TARGET']}", flush=True)
    main(emulated)
