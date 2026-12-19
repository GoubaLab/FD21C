"""ctypes UART/USB hardware model for production GoodFET compatibility sources."""
import ctypes
import struct
import time


def cbytes(data):
    return (ctypes.c_uint8 * len(data)).from_buffer_copy(data)


def load_native(path):
    native = ctypes.CDLL(str(path))
    pointer = ctypes.POINTER(ctypes.c_uint8)
    native.legacy_bridge_uart.argtypes = [pointer, ctypes.c_size_t, pointer, ctypes.c_size_t]
    native.legacy_bridge_uart.restype = ctypes.c_size_t
    native.legacy_bridge_banner.argtypes = [pointer]
    native.legacy_bridge_banner.restype = ctypes.c_size_t
    native.legacy_bridge_setup.argtypes = [pointer]
    native.legacy_bridge_out.argtypes = [ctypes.c_uint, pointer, ctypes.c_uint]
    native.legacy_bridge_tx_data.argtypes = [ctypes.c_uint, pointer]
    return native


def wire(app, verb, data=b''):
    return struct.pack('<BBH', app, verb, len(data)) + bytes(data)


class LegacySerial:
    """Serial drop-in; only byte IO/modem lines and TARGET tokens are mocked.

    The serial factory is injected into upstream pyserial at the hardware seam.
    It does not replace upstream frame parsing, backend logic or USB handlers.
    """
    def __init__(self, native, *, banner=True, port='MODEL-ONLY', baudrate=115200,
                 parity=None, timeout=2, **kwargs):
        self.native = native
        native.legacy_bridge_init()
        self.port, self.baudrate, self.timeout = port, baudrate, timeout
        self.rx = bytearray()
        self.is_open = True
        self.dtr = self.rts = None
        self.commands = []
        self.packets = []
        self.counts = [0] * 8
        self.auto_ack = True
        self.before_ack = self.after_ack = self.before_command = None
        self.control_in = False
        self.control_requested = self.control_received = 0
        self.status_outs = 0
        if banner:
            output = (ctypes.c_uint8 * 768)()
            n = native.legacy_bridge_banner(output)
            self.rx.extend(bytes(output[:n]))

    def setDTR(self, value):
        # Record the original client's modem-line calls; do not pretend that a
        # sub-60ms DTR pulse resets this physical PCB.
        self.dtr = value

    def setRTS(self, value):
        self.rts = value

    def open(self):
        self.is_open = True

    def close(self):
        self.is_open = False

    def inWaiting(self):
        return len(self.rx)

    @property
    def in_waiting(self):
        return len(self.rx)

    def flushInput(self):
        self.rx.clear()

    def flushOutput(self):
        pass

    def _exchange(self, data=b''):
        output = (ctypes.c_uint8 * 4096)()
        n = self.native.legacy_bridge_uart(cbytes(data), len(data), output, len(output))
        assert n <= len(output), 'C bridge output overflow or pipelined BUSY requests'
        self.rx.extend(bytes(output[:n]))
        self.capture()

    def write(self, data):
        data = bytes(data)
        self.commands.append(data)
        if self.before_command:
            self.before_command(data)
        self._exchange(data)
        return len(data)

    def capture(self):
        for ep in range(8):
            count = self.native.legacy_bridge_tx_count(ep)
            if count == self.counts[ep]:
                continue
            assert count == self.counts[ep] + 1
            self.counts[ep] = count
            out = (ctypes.c_uint8 * 64)()
            n = self.native.legacy_bridge_tx_data(ep, out)
            self.packets.append((ep, bytes(out[:n])))

    def advance_usb(self):
        self.capture()
        if self.auto_ack:
            busy = self.native.legacy_bridge_busy()
            for ep in range(8):
                if not busy & (1 << ep):
                    continue
                n = 0
                if ep == 0 and self.control_in:
                    out = (ctypes.c_uint8 * 64)()
                    n = self.native.legacy_bridge_tx_data(0, out)
                    self.control_received += n
                if self.before_ack:
                    self.before_ack(ep)
                assert self.native.legacy_bridge_ack(ep)
                if self.after_ack:
                    self.after_ack(ep)
                if (ep == 0 and self.control_in and
                        (n < 64 or self.control_received >= self.control_requested)):
                    if self.native.legacy_bridge_armed(0):
                        assert self.native.legacy_bridge_out(0, cbytes(b''), 0)
                        self.control_in = False
                        self.status_outs += 1
        self._exchange()

    def read(self, count):
        deadline = time.monotonic() + 0.5
        while len(self.rx) < count:
            self.advance_usb()
            if time.monotonic() >= deadline:
                break
            if len(self.rx) < count:
                time.sleep(0.0001)
        self.advance_usb()
        result = bytes(self.rx[:count])
        del self.rx[:count]
        return result

    def setup(self, bmrequest, number, value=0, index=0, length=0):
        self.control_in = bool(bmrequest & 0x80) and bool(length)
        self.control_requested, self.control_received = length, 0
        self.native.legacy_bridge_setup(cbytes(struct.pack('<BBHHH', bmrequest, number, value, index, length)))

    def out(self, ep, data):
        assert self.native.legacy_bridge_out(ep, cbytes(data), len(data)) == 1

    def read_frame(self):
        head = self.read(4)
        assert len(head) == 4, ('missing response', self.commands[-1:])
        app, verb, size = struct.unpack('<BBH', head)
        data = self.read(size)
        assert len(data) == size
        return app, verb, data
