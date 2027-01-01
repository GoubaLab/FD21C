"""Single outstanding UART transaction; no automatic write retries."""

from collections import deque
import logging
import os
import sys
import threading
import time

from .protocol import Frame, FrameParser, ProtocolError, CommandTimeout, RemoteError

log = logging.getLogger(__name__)

try:
    from serial import SerialTimeoutException as _SerialTimeoutException
except Exception:  # pyserial is resolved lazily; a real write raises its own type
    class _SerialTimeoutException(Exception):
        """Placeholder when pyserial is unavailable at import time."""


def _linux_hold_lines_low(port):
    """Return an extra fd that keeps DTR/RTS deasserted across pyserial's open.

    On Linux the ch341 kernel driver asserts DTR/RTS on the 0->1 open of the
    tty. This board wires DTR to reset-into-IAP, so a plain open() reboots the
    MCU into the bootloader and every following app command (INFO/STATE) times
    out. macOS and Windows drivers do not assert on open, which is exactly why
    only Linux fails. Holding a prior fd open — with HUPCL cleared and the lines
    already low — makes pyserial's open() a 1->2 transition that toggles
    nothing, so the board is never reset. Best effort: on any error the caller
    falls back to a plain open.
    """
    import fcntl
    import struct
    import termios
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        attrs[2] &= ~termios.HUPCL  # cflag: do not drop DTR when this fd closes
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        dtr = getattr(termios, "TIOCM_DTR", 0x002)
        rts = getattr(termios, "TIOCM_RTS", 0x004)
        fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("I", dtr | rts))
    except Exception:
        os.close(fd)
        raise
    return fd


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
                                     dsrdtr=False, xonxoff=False, exclusive=True)
        holder = None
        try:
            self.serial.dtr = False
            self.serial.rts = False
            self.serial.port = port
            # Linux asserts DTR on open and this board resets-into-IAP on that
            # edge; hold the lines low through the open so the MCU is not reset.
            if sys.platform.startswith("linux"):
                try:
                    holder = _linux_hold_lines_low(port)
                except Exception as exc:
                    # Diagnostic only: lets a later CONTROL timeout be read as
                    # "mitigation never ran" rather than "ran but board reset".
                    holder = None  # fall back to a plain open
                    log.warning("Linux DTR-low holder failed (%s); a plain open "
                                "may reset the board into IAP", exc)
            self.serial.open()
            self.serial.dtr = False
            self.serial.rts = False
        except BaseException:
            try:
                self.serial.close()
            except Exception:
                pass  # Preserve the original setup/open failure.
            raise
        finally:
            if holder is not None:
                try:
                    os.close(holder)  # pyserial's fd now holds the port open
                except Exception:
                    pass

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
                    try:
                        n = self.serial.write(encoded[sent:])
                    except _SerialTimeoutException as exc:
                        # pyserial raises on a write_timeout instead of returning
                        # 0; convert so the caller's `except CommandTimeout` fires.
                        raise CommandTimeout(f"Write timeout for command 0x{command:02x}") from exc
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
