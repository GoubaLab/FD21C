#!/usr/bin/env python3
"""Runner for the upstream Facedancer test suite ported into this package's test/.

Usage (from anywhere, with the package's offline interpreter):

    .venv/Scripts/python.exe scripts/run_upstream_tests.py           # offline subset only (default)
    .venv/Scripts/python.exe scripts/run_upstream_tests.py --list    # show classification, run nothing
    .venv/Scripts/python.exe scripts/run_upstream_tests.py --all     # attempt ALL tests (needs hardware!)

Porting notes
-------------
test/ is a byte-identical copy of facedancer-main/test/ (all 8 files, verified by
SHA-256). No import adaptations were required:

  * `from facedancer import *` resolves to the facedancer installed in .venv,
    which was verified byte-identical (39/39 .py files) to facedancer-main/facedancer.
  * The relative imports (`from .base import ...`, `from .device import ...`)
    work unchanged because test/ is a package at the package root; this runner
    puts the package root first on sys.path (so the local `test` package also
    takes precedence over any stdlib `test` package).

Classification (based on reading the actual code)
-------------------------------------------------
OFFLINE -- pure object construction / descriptor & code-generation checks;
no usb1 import, no backend, no hardware:

  test/test_descriptors.py  TestDescriptors (3 tests): descriptor reconstruction
                            and generate_code()/exec() round-trip.

HARDWARE -- host-side libusb (usb1) against a physical Facedancer board that must
be running the device-side emulation `python -m test.device` (VID 0x1209 / PID 0x0001):

  test/base.py            FacedancerTestCase.setUpClass() opens usb1.USBContext(),
                          openByVendorIDAndProductID(0x1209, 0x0001) and
                          claimInterface(0); all helpers are bulk/control transfers
                          on the real device handle. (Base class, no own tests.)
  test/test_alternate.py  TestAlternate(FacedancerTestCase), 1 test: alternate
                          interface settings + bulk transfers.
  test/test_stress.py     TestStress(FacedancerTestCase), 1 test: 100 randomized
                          bulk/control transfers.
  test/test_transfers.py  TestTransfers(FacedancerTestCase), 4 tests: bulk OUT/IN,
                          control OUT/IN.
  test/device.py          Device-side emulation script (StressTestDevice). Not a
                          unittest module. Importing it is offline-safe (class
                          definitions only); running it as __main__ calls
                          facedancer.main() -> device.emulate() -> connect(),
                          which opens the board backend (serial/USB). Never run
                          by this script.

Default mode applies a class-level unittest skip to every hardware TestCase, so
setUpClass never executes: no USB context is opened, no device is claimed, no
serial/COM port is touched. Importing the hardware modules themselves is safe:
usb1 only loads the libusb DLL at import time (libusb_init / device open happen
inside setUpClass), and test/device.py only defines classes at import time.

--all removes the forced skips and attempts every test, including the hardware
ones. Only use it when the physical test device is connected AND idle; it will
open the real device via libusb.

Known upstream side effect (kept as-is): importing test/test_transfers.py sets
unittest.TestLoader.sortTestMethodsUsing to a random comparator, so test method
order is randomized process-wide. This affects ordering only, not results.
"""

import argparse
import importlib
import os
import sys
import unittest

PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (module name, kind, description) -- see module docstring for the code evidence.
MODULES = [
    ("test.test_descriptors", "offline",
     "descriptor reconstruction + code generation round-trip (pure object logic)"),
    ("test.test_alternate", "hardware",
     "alternate interface settings via host-side libusb transfers"),
    ("test.test_stress", "hardware",
     "100 randomized bulk/control transfers via host-side libusb"),
    ("test.test_transfers", "hardware",
     "bulk OUT/IN + control OUT/IN via host-side libusb"),
]

HARDWARE_SKIP_REASON = (
    "requires host-side libusb (usb1) access to a physical Facedancer board running "
    "test/device.py (VID 0x1209 / PID 0x0001); hardware tests are disabled in this "
    "offline environment (board in use). Run with --all only when hardware is free."
)


def mark_hardware_skips(module):
    """Apply a class-level unittest skip to TestCases defined in `module`.

    Only classes whose __module__ matches are decorated, so the shared base
    class test.base.FacedancerTestCase (imported into these modules) is left
    untouched. Class-level skip means setUpClass is never called by unittest.
    """
    for name in dir(module):
        obj = getattr(module, name)
        if (isinstance(obj, type)
                and issubclass(obj, unittest.TestCase)
                and obj.__module__ == module.__name__
                and not getattr(obj, "__unittest_skip__", False)):
            unittest.skip(HARDWARE_SKIP_REASON)(obj)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the ported upstream Facedancer tests (offline subset by default).")
    parser.add_argument("--all", action="store_true",
                        help="attempt ALL tests, including hardware tests that open the "
                             "physical device via libusb (requires an idle, connected board)")
    parser.add_argument("--list", action="store_true",
                        help="print the offline/hardware classification and exit without running")
    args = parser.parse_args(argv)

    if args.list:
        print("Upstream test suite classification (package root: %s)" % PACKAGE_ROOT)
        for name, kind, desc in MODULES:
            print("  [%-8s] %-22s %s" % (kind, name, desc))
        print("  [%-8s] %-22s %s" % ("hardware", "test.device (script)",
                                      "device-side emulation; import-safe, __main__ needs the board"))
        print("  [%-8s] %-22s %s" % ("hardware", "test.base (base class)",
                                      "setUpClass opens usb1 context + claims interface 0"))
        return 0

    # Make the package root importable so `test` resolves to the local package.
    sys.path.insert(0, PACKAGE_ROOT)

    if args.all:
        print("WARNING: --all attempts hardware tests; they will open the physical "
              "Facedancer device via libusb (VID 0x1209 / PID 0x0001).")

    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    for name, kind, desc in MODULES:
        module = importlib.import_module(name)
        if kind == "hardware" and not args.all:
            mark_hardware_skips(module)
            print("[skip    ] %s: %s" % (name, HARDWARE_SKIP_REASON), flush=True)
        else:
            print("[run     ] %s (%s): %s" % (name, kind, desc), flush=True)
        suite.addTests(loader.loadTestsFromModule(module))

    print(flush=True)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    passed = result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped)
    print()
    print("Summary: %d passed, %d failed, %d errors, %d skipped (total %d)"
          % (passed, len(result.failures), len(result.errors),
             len(result.skipped), result.testsRun))
    if result.skipped and not args.all:
        print("Skipped tests are hardware-dependent (host-side libusb); see reason above.")

    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())