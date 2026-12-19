"""Hardware seams for a continuously running production unified C firmware.

No serial constructor/open/close resets the MCU. Only explicit test fixture
power_on() does. USB tokens and UART baud/delivery are modeled, not protocols.
"""
import ctypes
import time
from legacy_support import LegacySerial, cbytes


class UnifiedModel:
    def __init__(self, path):
        self.lib = ctypes.CDLL(str(path))
        pointer = ctypes.POINTER(ctypes.c_uint8)
        self.lib.unified_bridge_io.argtypes = [ctypes.c_uint, pointer, ctypes.c_size_t, pointer, ctypes.c_size_t]
        self.lib.unified_bridge_io.restype = ctypes.c_size_t
        self.lib.unified_bridge_queue.argtypes = [ctypes.c_uint, pointer, ctypes.c_size_t]
        self.lib.unified_bridge_drain.argtypes = [ctypes.c_uint, pointer, ctypes.c_size_t]
        self.lib.unified_bridge_drain.restype = ctypes.c_size_t
        self.lib.bridge_setup.argtypes = [pointer]
        self.lib.bridge_out.argtypes = [ctypes.c_uint, pointer, ctypes.c_uint]
        self.lib.bridge_tx_data.argtypes = [ctypes.c_uint, pointer]

    def __getattr__(self, name):
        # Reuse old test hardware-seam helpers, never their parser/dispatch path.
        if name == 'legacy_bridge_init':
            raise AssertionError('serial opening must not reset unified firmware')
        if name.startswith('legacy_bridge_'):
            name = 'bridge_' + name[len('legacy_bridge_'):]
        return getattr(self.lib, name)

    def power_on(self):
        self.lib.unified_bridge_init()

    def io(self, baud, data=b''):
        output = (ctypes.c_uint8 * 16384)()
        n = self.lib.unified_bridge_io(baud, cbytes(data), len(data), output, len(output))
        assert n <= len(output)
        return bytes(output[:n])

    def queue(self, baud, data):
        self.lib.unified_bridge_queue(baud, cbytes(data), len(data))

    def drain(self, baud):
        output = (ctypes.c_uint8 * 16384)()
        n = self.lib.unified_bridge_drain(baud, output, len(output))
        return bytes(output[:n])


class UnifiedSerial(LegacySerial):
    def __init__(self, native, *, banner=True, port='MODEL-ONLY', baudrate=115200,
                 parity=None, timeout=2, **kwargs):
        self.native = native
        self.port, self.timeout = port, timeout
        self._baudrate = baudrate
        self.rx = bytearray()
        self.is_open = port is not None
        self.dtr = self.rts = None
        self.commands = []
        self.packets = []
        self.counts = [native.bridge_tx_count(ep) for ep in range(8)]
        self.auto_ack = True
        self.before_ack = self.after_ack = self.before_command = None
        self.control_in = False
        self.control_requested = self.control_received = 0
        self.status_outs = 0
        self.baud_history = [baudrate]
        self.reset_count = 0
        self.drop_replies = 0
        if self.is_open:
            self._exchange()

    @property
    def baudrate(self):
        return self._baudrate

    @baudrate.setter
    def baudrate(self, value):
        self._baudrate = value
        self.baud_history.append(value)

    def open(self):
        self.is_open = True
        self._exchange()

    def _exchange(self, data=b''):
        response = self.native.io(self.baudrate, data)
        if response and self.drop_replies:
            self.drop_replies -= 1
        else:
            self.rx.extend(response)
        self.capture()

    def write(self, data):
        assert self.is_open
        return super().write(data)

    def read(self, count):
        assert self.is_open
        # Honor the blocking serial timeout in model time. Upstream legacy
        # clients legitimately wait for the periodic boot banner after a probe.
        tick_ms = max(1, min(10, int((self.timeout or 0.005) * 1000)))
        for _ in range(max(1, int((self.timeout or 0.005) * 1000 / tick_ms))):
            self.advance_usb()
            if len(self.rx) >= count:
                break
            # Modern transport deadlines use wall time. Preserve elapsed time
            # for its short pyserial reads instead of accelerating a 100 ms
            # lost-ACK wait into many seconds of simulated MCU ownership time.
            if self.timeout is not None and self.timeout <= 0.01:
                time.sleep(tick_ms / 1000)
            self.native.unified_bridge_advance(tick_ms)
            self._exchange()
        result = bytes(self.rx[:count])
        del self.rx[:count]
        return result

    @property
    def in_waiting(self):
        self._exchange()
        return len(self.rx)

    def inWaiting(self):
        return self.in_waiting

    def reset_input_buffer(self):
        self.reset_count += 1
        self.rx.clear()
        self.native.drain(self.baudrate)

    def flushInput(self):
        self.reset_input_buffer()

    def flush(self):
        self._exchange()
