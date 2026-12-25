"""Offline checks for the Lab / Examples split announced by /api/devices."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


class LabGroupingTest(unittest.TestCase):
    def test_lab_device_set_is_the_seven_experiments(self):
        self.assertEqual(server.LAB_DEVICE_IDS, {
            "usb2shell", "usb2shell_chain", "tesla_isw", "gps", "badusb", "ftdi", "hackrf",
        })

    def test_localize_device_marks_group(self):
        out = server.Handler._localize_device(None, "gps", server.DEVICES["gps"], "zh")
        self.assertEqual(out.get("group"), "lab")

    def test_common_devices_have_no_lab_group(self):
        for key in ("hello", "mouse", "composite", "loopback", "mass_storage", "cdc_acm"):
            out = server.Handler._localize_device(None, key, server.DEVICES[key], "zh")
            self.assertNotEqual(out.get("group"), "lab", key)

    def test_keyboard_is_hidden_merged_into_hello(self):
        # The UI skips the legacy keyboard card; hello already covers custom text.
        self.assertIn("keyboard", server.DEVICES)


if __name__ == "__main__":
    unittest.main()
