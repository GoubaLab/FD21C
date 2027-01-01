"""Offline guards for CONTROL serial line handling (S1/S2).

Kept UNCOMMITTED alongside transport.py's Linux DTR change until a board
confirms that change. S1 (exclusive access) and S2 (write-timeout -> CommandTimeout)
are OS-independent and need no hardware. A fake serial factory stands in for the
port, so these run on every platform.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "host")]

import serial  # noqa: E402  (bundled pyserial)
from fd21c.transport import SerialTransport  # noqa: E402
from fd21c.protocol import CommandTimeout  # noqa: E402


class _FakeSerial:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.port = kwargs.get("port")
        self.baudrate = kwargs.get("baudrate")
        self.dtr = False
        self.rts = False
        self.is_open = False
        self.in_waiting = 0
        self._write_times_out = False

    def open(self):
        self.is_open = True

    def close(self):
        self.is_open = False

    def reset_input_buffer(self):
        pass

    def write(self, data):
        if self._write_times_out:
            raise serial.SerialTimeoutException("Write timeout")
        return len(data)

    def read(self, _n):
        return b""


class TransportLineTest(unittest.TestCase):
    def test_exclusive_access_requested(self):
        captured = {}

        def factory(**kwargs):
            captured.update(kwargs)
            return _FakeSerial(**kwargs)

        transport = SerialTransport("FAKEPORT", serial_factory=factory)
        try:
            self.assertTrue(captured.get("exclusive"),
                            "POSIX exclusive access must be requested "
                            "(no-op on Windows, enforced on Linux/macOS)")
        finally:
            transport.close()

    def test_write_timeout_becomes_command_timeout(self):
        def factory(**kwargs):
            fake = _FakeSerial(**kwargs)
            fake._write_times_out = True
            return fake

        transport = SerialTransport("FAKEPORT", serial_factory=factory)
        try:
            with self.assertRaises(CommandTimeout):
                transport.request(0x01)
        finally:
            transport.close()


if __name__ == "__main__":
    unittest.main()
