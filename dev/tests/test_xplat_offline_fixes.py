"""Offline regression guards for the cross-platform consistency fixes.

No board required. The storage-lifecycle guards need facedancer/umass (the same
optional extra as test_fs_fuzz.py) and skip when it is absent; the usb.core
guard skips without pyusb. These cover the paths that previously had no test:
the connect/disconnect lifecycle the fuzzers actually use, and find_all passed
positionally to the libusb-absent guard.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "examples"), str(ROOT / "host")]

import fat_mutate as fm  # noqa: E402  (stdlib only)

try:
    import fuzz_model  # noqa: E402  (needs facedancer)
    HAVE_FD = True
except Exception:
    HAVE_FD = False

try:
    import usb.core  # noqa: E402,F401  (needs pyusb)
    HAVE_USB = True
except Exception:
    HAVE_USB = False


class _StubBackend:
    """Just enough of a Facedancer backend to drive connect()/disconnect()."""

    def connect(self, device, max_packet_size_ep0=64, device_speed=None):
        pass

    def disconnect(self):
        pass

    def reset(self):
        pass


@unittest.skipUnless(HAVE_FD, "facedancer/umass not installed (optional extra)")
class StorageFuzzLifecycleTest(unittest.TestCase):
    """F0/F1: the storage fuzzers disconnect once before the trial loop and
    reconnect per case; the mounted image must survive a disconnect, and the
    msc base must never open the shared git-tracked image."""

    def _connect_then_disconnect(self, dev):
        # Mirrors emulate() (connects first) + run_fuzz() (one disconnect before
        # the loop). The bug closed the image on this disconnect.
        dev.backend = _StubBackend()
        dev.connect()
        dev.disconnect()

    def test_fs_image_survives_disconnect_and_apply_works(self):
        import os
        os.environ["FD21C_FUZZ_FS"] = "fat16"
        os.environ["FD21C_FUZZ_FS_MIB"] = "16"
        os.environ["FD21C_FUZZ_FS_MBR"] = "1"
        dev = fuzz_model.base_device("fs")
        try:
            self._connect_then_disconnect(dev)
            self.assertIsNotNone(dev.disk_image.image,
                                 "disconnect() must not close the mounted image")
            case = next(c for c in fm.fs_cases(fs_type="fat16", use_mbr=True)
                        if c["mode"] == "bpb-sig-bad")
            # Before the fix this raised TypeError: 'NoneType' not subscriptable.
            restore = fuzz_model.apply_case(dev, None, None, case)
            self.assertTrue(callable(restore))
            restore()
        finally:
            dev.disk_image.close()

    def test_msc_image_survives_disconnect(self):
        dev = fuzz_model.base_device("msc")
        try:
            self._connect_then_disconnect(dev)
            self.assertIsNotNone(dev.disk_image.image,
                                 "disconnect() must not close the mounted image")
        finally:
            dev.disk_image.close()

    def test_msc_opens_private_copy_not_tracked_file(self):
        shared = (ROOT / "base-images" / "msc-base.img").resolve()
        dev = fuzz_model.base_device("msc")
        try:
            opened = Path(dev.disk_image.filename).resolve()
            self.assertNotEqual(opened, shared,
                                "msc fuzz must open a private per-process copy, "
                                "not the git-tracked msc-base.img")
            self.assertTrue(opened.name.startswith("msc-base-"))
        finally:
            dev.disk_image.close()


@unittest.skipUnless(HAVE_FD and HAVE_USB, "needs facedancer + pyusb")
class GuardedFindTest(unittest.TestCase):
    """U2: the NoBackendError guard must honour find_all passed positionally."""

    def test_positional_find_all_returns_iterable(self):
        import fd21c.backend as backend
        import usb.core as usb_core

        original = usb_core.find

        def boom(*args, **kwargs):
            raise usb_core.NoBackendError("no libusb backend")

        usb_core.find = boom
        try:
            backend.install_usb_find_guard()
            # find(True): positional find_all must yield an (empty) iterable.
            self.assertEqual(list(usb_core.find(True)), [])
            # keyword form keeps working
            self.assertEqual(list(usb_core.find(find_all=True)), [])
            # a single-device lookup still returns None
            self.assertIsNone(usb_core.find(idVendor=0x1209))
        finally:
            usb_core.find = original


if __name__ == "__main__":
    unittest.main()
