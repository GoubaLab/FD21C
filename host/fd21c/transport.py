"""Single outstanding UART transaction; no automatic write retries."""

from collections import deque
import threading
import time

from .protocol import Frame, FrameParser, ProtocolError, CommandTimeout, RemoteError


class SerialTransport:
    def __init__(self, port: str, *, timeout=0.5, baud=921600, serial_factory=None):
        if not port:
            raise ValueError("Choose an explicit CONTROL serial port")
        if serial_factory is None:
            import serial
            serial_factory = serial.Serial
        self.timeout = timeout
        self.parser = FrameParser()
        self._frames = deque()
        self._sequence = 0
        self._lock = threading.Lock()
        self.poisoned = False
        self.discarded_frames = 0
        self.baud = baud
        self._closed = False
        # Set modem lines BEFORE opening. rtscts is not the PCB's RDY#/TEN# pair.
        self.serial = serial_factory(port=None, baudrate=baud, bytesize=8,
                                     parity="N", stopbits=1, timeout=0.005,
                                     write_timeout=timeout, rtscts=False,
                                     dsrdtr=False, xonxoff=False)
        try:
            self.serial.dtr = False
            self.serial.rts = False
            self.serial.port = port
            self.serial.open()
        except BaseException:
            try:
                self.serial.close()
            except Exception:
                pass  # Preserve the original setup/open failure.
            raise

    def close(self):
        if not self._closed:
            self._closed = True
            self.serial.close()

    def _handshake_baud(self, baud, *, settle=0):
        """Bootstrap only: discard probe/handshake traffic, never recover an application command."""
        if settle:
            time.sleep(settle)
        self.serial.baudrate = baud
        self.baud = baud
        self.serial.reset_input_buffer()
        self.parser = FrameParser()
        self._frames.clear()
        self.poisoned = False

    def _identify(self, read_info, *, bauds=(115200, 921600)):
        """Only INFO may be retried while discovering this explicitly selected port."""
        for index, baud in enumerate(bauds):
            self._handshake_baud(baud)
            try:
                return read_info()
            except CommandTimeout:
                if index == len(bauds) - 1:
                    raise

    def request(self, command: int, payload: bytes = b"") -> bytes:
        with self._lock:
            if self._closed:
                raise ProtocolError("Transport is closed")
            if self.poisoned:
                raise ProtocolError("Transport state uncertain; close/reopen and re-enumerate")
            self._sequence = (self._sequence + 1) & 0xFFFF
            sequence = self._sequence
            encoded = Frame(0, sequence, command, payload=bytes(payload)).encode()
            deadline = time.monotonic() + self.timeout
            try:
                sent = 0
                while sent < len(encoded):
                    n = self.serial.write(encoded[sent:])
                    if not n or time.monotonic() >= deadline:
                        raise CommandTimeout(f"Write timeout for command 0x{command:02x}")
                    sent += n
                while time.monotonic() < deadline:
                    while self._frames:
                        response = self._frames.popleft()
                        if (response.kind, response.sequence, response.command) != (1, sequence, command):
                            self.discarded_frames += 1
                            continue
                        if response.status:
                            raise RemoteError(command, response.status)
                        return response.payload
                    n = min(max(int(self.serial.in_waiting), 1), 512)
                    self._frames.extend(self.parser.feed(self.serial.read(n)))
                raise CommandTimeout(f"Response timeout for command 0x{command:02x}; delivery unknown")
            except RemoteError:
                raise
            except BaseException:
                # Even a user interrupt can arrive after the command took effect.
                self.poisoned = True
                raise

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            self.close()
        except Exception:
            if exc_type is None:
                raise
