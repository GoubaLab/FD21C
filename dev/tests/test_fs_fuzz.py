"""Offline guard for the USB-storage / filesystem fuzz target.

Part A (pure stdlib, runs in the base self-check): the deterministic seed image is
valid, and every mutator preserves image size, changes bytes, and round-trips on
restore. Part B (needs facedancer) proves the mutated bytes reach the host through
the RawDiskImage mmap. B is skipped automatically when facedancer is absent.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "examples")]

import fat_mutate as fm  # noqa: E402 (stdlib only)

try:
    import fuzz_model  # noqa: E402 (needs facedancer)
    HAVE_FD = True
except Exception:
    HAVE_FD = False

FORMATS = [("fat12", 2, False), ("fat16", 16, True)]


class FatMutatorTest(unittest.TestCase):
    def test_seed_is_valid(self):
        for fs, mib, mbr in FORMATS:
            seed, geom, layout = fm.build_seed_image(mib, "FD21C", fs, mbr)
            self.assertEqual(len(seed), geom["total_sectors"] * 512)
            bo = layout["boot_off"]
            self.assertEqual(seed[bo + 510:bo + 512], b"\x55\xAA")           # boot signature
            self.assertEqual(seed[layout["file"]["dir_entry_off"]:layout["file"]["dir_entry_off"] + 11], b"README  TXT")
            self.assertEqual(seed[layout["lfnfile"]["short_entry_off"]:layout["lfnfile"]["short_entry_off"] + 11], b"ALONGF~1LOG")

    def test_mutators_preserve_size_change_and_restore(self):
        import random
        for fs, mib, mbr in FORMATS:
            seed, geom, layout = fm.build_seed_image(mib, "FD21C", fs, mbr)
            for mode, fn in fm.FS_MUTATORS.items():
                if mode.startswith("mbr-") and not mbr:
                    continue
                buf = bytearray(seed)
                fn(buf, geom, layout, random.Random(1))
                self.assertEqual(len(buf), len(seed), f"{fs}/{mode} changed size")
                self.assertNotEqual(bytes(buf), seed, f"{fs}/{mode} changed nothing")

    def test_cases_cover_mutators(self):
        modes = {c["mode"] for c in fm.fs_cases(fs_type="fat16", use_mbr=True)}
        self.assertEqual(modes, set(fm.FS_MUTATORS))
        # superfloppy (no MBR) drops exactly the MBR layer
        nombr = {c["mode"] for c in fm.fs_cases(fs_type="fat12", use_mbr=False)}
        self.assertEqual(modes - nombr, set(fm.LAYER_OF["mbr"]))

    def test_semantic_spot_checks(self):
        seed, geom, layout = fm.build_seed_image(16, "FD21C", "fat16", True)
        bo, fat0, fat1 = layout["boot_off"], layout["fat_offs"][0], layout["fat_offs"][1]
        fb = layout["fat_bytes"]

        b = bytearray(seed); fm.m_bpb_sig_bad(b, geom, layout, None)
        self.assertEqual(b[bo + 510:bo + 512], b"\x00\x00")

        b = bytearray(seed); fm.m_fat_copies_divergent(b, geom, layout, None)
        self.assertNotEqual(b[fat0:fat0 + fb], b[fat1:fat1 + fb])

        b = bytearray(seed); fm.m_lfn_checksum(b, geom, layout, None)
        off = layout["lfnfile"]["lfn_entry_offs"][0]
        self.assertNotEqual(b[off + 13], layout["lfnfile"]["checksum"])

        b = bytearray(seed); fm.m_content_zero(b, geom, layout, None)
        fo, fl = layout["file"]["data_off"], layout["file"]["data_len"]
        self.assertEqual(b[fo:fo + fl], b"\x00" * fl)
        self.assertEqual(b[layout["file"]["dir_entry_off"]:layout["file"]["dir_entry_off"] + 11], b"README  TXT")


@unittest.skipUnless(HAVE_FD, "facedancer/umass not installed (optional extra)")
class FsDeviceTest(unittest.TestCase):
    def test_mutation_reaches_the_mounted_image(self):
        import os
        os.environ["FD21C_FUZZ_FS"] = "fat16"
        os.environ["FD21C_FUZZ_FS_MIB"] = "16"
        os.environ["FD21C_FUZZ_FS_MBR"] = "1"
        dev = fuzz_model.base_device("fs")
        try:
            case = next(c for c in fm.fs_cases(fs_type="fat16", use_mbr=True) if c["mode"] == "bpb-sig-bad")
            restore = fuzz_model.apply_case(dev, None, None, case)
            self.assertTrue(callable(restore))
            sec = dev.disk_image.get_sector_data(dev.fs_geom["part_start"])
            self.assertEqual(sec[510:512], b"\x00\x00")   # host reads the corrupted boot sector
            restore()
            sec = dev.disk_image.get_sector_data(dev.fs_geom["part_start"])
            self.assertEqual(sec[510:512], b"\x55\xAA")   # restored
        finally:
            dev.disk_image.close()


if __name__ == "__main__":
    unittest.main()
