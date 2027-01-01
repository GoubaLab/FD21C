"""Guard: Facedancer autodetect must reach the FD21C serial backend even when
the host has no libusb (the bundled Windows venv ships PyUSB but no libusb DLL).

Facedancer's autodetect probes every registered backend; some probes
(hydradancer's among them) call ``usb.core.find()`` *before* checking the
requested backend name, which raises ``NoBackendError`` with no PyUSB backend
and aborts autodetect before the serial FD21C backend is reached.
``install_usb_find_guard()`` neutralises only that failure so ``BACKEND=fd21c``
wins. The suite is skipped automatically when facedancer / pyusb are absent.
"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "host")]

try:
    import usb.core  # noqa: E402
    import facedancer.backends.hydradancer  # register the probing backend  # noqa: E402,F401
    from facedancer.core import FacedancerApp  # noqa: E402
    from fd21c.backend import install_usb_find_guard, FD21CBackend  # noqa: E402
    HAVE_FD = True
except Exception:
    HAVE_FD = False


@unittest.skipUnless(HAVE_FD, "facedancer/pyusb not installed")
class UsbFindGuardTest(unittest.TestCase):
    def setUp(self):
        self._orig_find = usb.core.find

    def tearDown(self):
        usb.core.find = self._orig_find
        for key in ("BACKEND", "FD21C_PORT"):
            os.environ.pop(key, None)

    def _simulate_no_libusb(self):
        def raising(*args, **kwargs):
            raise usb.core.NoBackendError("No backend available")
        usb.core.find = raising

    def test_guard_swallows_nobackend_single(self):
        self._simulate_no_libusb()
        install_usb_find_guard()
        self.assertIsNone(usb.core.find(idVendor=0x16c0, idProduct=0x27d8))

    def test_guard_swallows_nobackend_find_all(self):
        self._simulate_no_libusb()
        install_usb_find_guard()
        self.assertEqual(list(usb.core.find(find_all=True)), [])

    def test_guard_passes_through_real_results(self):
        sentinel = object()
        usb.core.find = lambda *a, **k: sentinel
        install_usb_find_guard()
        self.assertIs(usb.core.find(idVendor=1), sentinel)

    def test_guard_is_idempotent(self):
        self._simulate_no_libusb()
        install_usb_find_guard()
        install_usb_find_guard()  # re-wrapping must reuse the original, not nest
        self.assertIsNone(usb.core.find(idVendor=1))

    def test_autodetect_reaches_fd21c_without_libusb(self):
        # The real facedancer autodetect search: with no libusb and the guard
        # installed, probing falls through hydradancer (whose probe would
        # otherwise raise) and selects the FD21C serial backend.
        self._simulate_no_libusb()
        install_usb_find_guard()
        os.environ["BACKEND"] = "fd21c"
        os.environ["FD21C_PORT"] = "COM_TEST"
        chosen = FacedancerApp._find_appropriate_subclass("fd21c")
        self.assertIs(chosen, FD21CBackend)


if __name__ == "__main__":
    unittest.main()
