"""Offline guard for the MSC write-path fuzz cases (examples/fuzz_model.py).

Drives the umass SCSI handler with a WRITE(10) and asserts each injected
anomaly produces the intended device behaviour (CSW status/residue, early CSW,
command-phase reject, or a bulk-OUT stall). Needs facedancer (umass imports it);
skipped automatically when it is not installed.
"""
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "examples"), str(ROOT / "scripts")]

try:
    import fuzz_model
    import umass.umass as U
    from facedancer.types import USBDirection
    HAVE_FD = True
except Exception:
    HAVE_FD = False


def write10_cbw(tag=1, lba=0, blocks=1, sector=512):
    cb = bytearray(16)
    cb[0] = 0x2a  # WRITE(10)
    struct.pack_into(">I", cb, 2, lba)
    struct.pack_into(">H", cb, 7, blocks)
    return struct.pack("<4sIIBBB", b"USBC", tag, blocks * sector, 0x00, 0, 10) + bytes(cb)


class FakeDisk:
    def __init__(self, sector=512):
        self.sector = sector
        self.written = []

    def get_sector_size(self):
        return self.sector

    def put_data(self, lba, data):
        self.written.append((lba, bytes(data)))

    def get_sector_data(self, lba):
        return bytes(self.sector)

    def close(self):
        pass


class FakeBackend:
    def __init__(self):
        self.stalled = []

    def stall_endpoint(self, number, direction):
        self.stalled.append((number, direction))


class FakeDevice:
    def __init__(self):
        self.backend = FakeBackend()
        self.sent = []

    def send(self, ep, data, blocking=False):
        self.sent.append((ep, bytes(data)))


@unittest.skipUnless(HAVE_FD, "facedancer/umass not installed (optional extra)")
class MscWriteFuzzTest(unittest.TestCase):
    EXPECTED_MODES = {"write-reject", "write-fail", "write-phase",
                      "write-residue", "write-early-csw", "write-stall"}

    def _simulate(self, mode):
        dev = FakeDevice()
        handler = U.ScsiCommandHandler(dev, FakeDisk(), verbose=0)
        case = next(c for c in fuzz_model.msc_write_cases() if c["mode"] == mode)
        restore = fuzz_model._apply_msc_protocol_case(dev, case)
        try:
            handler.handle_data_received(write10_cbw())       # CBW (command phase)
            if handler.is_write_in_progress:
                handler.handle_data_received(b"\xab" * 512)   # data-out phase
        finally:
            restore()
        csws = [d for ep, d in dev.sent
                if ep == U.ENDPOINT_IN and len(d) >= 13 and d[:4] == b"USBS"]
        return dev, handler, csws

    def test_cases_registered_and_dispatched(self):
        self.assertEqual({c["mode"] for c in fuzz_model.msc_write_cases()}, self.EXPECTED_MODES)
        case = fuzz_model.msc_write_cases()[0]
        restore = fuzz_model.apply_case(FakeDevice(), None, None, case)
        self.assertTrue(callable(restore))
        restore()

    def test_baseline_write_succeeds(self):
        dev = FakeDevice()
        disk = FakeDisk()
        handler = U.ScsiCommandHandler(dev, disk, verbose=0)
        handler.handle_data_received(write10_cbw())
        handler.handle_data_received(b"\xab" * 512)
        csws = [d for ep, d in dev.sent if ep == U.ENDPOINT_IN and d[:4] == b"USBS"]
        self.assertEqual(csws[-1][12], 0x00)                    # CSW status OK
        self.assertEqual(disk.written[-1], (0, b"\xab" * 512))  # data persisted

    def test_write_command_failed(self):
        _, _, csws = self._simulate("write-fail")
        self.assertEqual(csws[-1][12], 0x01)

    def test_write_phase_error(self):
        _, _, csws = self._simulate("write-phase")
        self.assertEqual(csws[-1][12], 0x02)

    def test_write_residue_overclaim(self):
        _, _, csws = self._simulate("write-residue")
        self.assertEqual(csws[-1][12], 0x00)
        self.assertEqual(int.from_bytes(csws[-1][8:12], "little"), 512)

    def test_write_reject_at_command_phase(self):
        _, handler, csws = self._simulate("write-reject")
        self.assertEqual(csws[-1][12], 0x01)
        self.assertFalse(handler.is_write_in_progress)

    def test_write_early_csw(self):
        _, handler, csws = self._simulate("write-early-csw")
        self.assertEqual(csws[-1][12], 0x00)
        self.assertFalse(handler.is_write_in_progress)

    def test_write_dataout_stall(self):
        dev, handler, csws = self._simulate("write-stall")
        self.assertEqual(csws, [])                               # no CSW: endpoint halted
        self.assertIn((U.ENDPOINT_OUT, USBDirection.OUT), dev.backend.stalled)
        self.assertFalse(handler.is_write_in_progress)


if __name__ == "__main__":
    unittest.main()
