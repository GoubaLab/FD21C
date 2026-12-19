"""Wire protocol v1; see ../../dev/protocol.md for the shared contract."""

from dataclasses import dataclass
from enum import IntEnum
from binascii import crc_hqx
import struct
import time

SYNC = b"FD"
VERSION = 1
MAX_PAYLOAD = 256
HEADER = struct.Struct("<2sBBHBBH")


class Command(IntEnum):
    INFO = 0x01
    PING = 0x02
    STATE = 0x03
    CONNECT = 0x10
    DISCONNECT = 0x11
    SET_ADDRESS = 0x12
    CONFIGURE = 0x13
    EP_WRITE = 0x14
    STALL = 0x15
    CLEAR_HALT = 0x16
    RESET_STATE = 0x17
    UID = 0x18
    GET_EVENT = 0x20
    LEDS = 0x30
    LINK_OPEN = 0x31
    LINK_CONFIRM = 0x32
    LINK_RELEASE = 0x33


class Status(IntEnum):
    OK = 0
    INVALID = 1
    BUSY = 2
    UNSUPPORTED = 3
    STATE = 4
    OVERFLOW = 5
    CLOCK = 6


class EventType(IntEnum):
    NONE = 0
    BUS_RESET = 1
    SETUP = 2
    OUT_PACKET = 3
    IN_COMPLETE = 4
    SUSPEND = 5
    RESUME = 6
    VBUS_CHANGE = 7
    ERROR = 8
    IN_NAK = 9


class ProtocolError(Exception):
    """An incompatible or malformed response."""


class CommandTimeout(ProtocolError):
    """Delivery is uncertain; close/reopen and re-enumerate, never retry blindly."""


class RemoteError(ProtocolError):
    def __init__(self, command, status):
        self.command = command
        self.status = status
        try:
            name = Status(status).name
        except ValueError:
            name = str(status)
        super().__init__(f"FD21C command 0x{command:02x}: {name}")


def crc16(data: bytes) -> int:
    # Same CCITT-FALSE polynomial and initial value, using the stdlib C loop.
    return crc_hqx(data, 0xFFFF)


@dataclass(frozen=True)
class Frame:
    kind: int
    sequence: int
    command: int
    status: int = 0
    payload: bytes = b""

    def encode(self) -> bytes:
        if self.kind not in (0, 1) or len(self.payload) > MAX_PAYLOAD:
            raise ValueError("Invalid frame kind or payload size")
        header = HEADER.pack(SYNC, VERSION, self.kind, self.sequence,
                             self.command, self.status, len(self.payload))
        body = header + bytes(self.payload)
        return body + struct.pack("<H", crc16(body[2:]))


class FrameParser:
    """Incremental bounded parser; drops invalid prefixes until the next sync."""

    def __init__(self, partial_timeout=0.1):
        self.buffer = bytearray()
        self.partial_timeout = partial_timeout
        self.last_byte_at = None
        self.errors = 0

    def feed(self, data: bytes = b"", *, now=None) -> list[Frame]:
        now = time.monotonic() if now is None else now
        if self.buffer and self.last_byte_at is not None:
            if now - self.last_byte_at >= self.partial_timeout:
                del self.buffer[:1]
                self.errors += 1
        if data:
            self.buffer.extend(data)
            self.last_byte_at = now
        frames = []
        while self.buffer:
            offset = self.buffer.find(SYNC)
            if offset < 0:
                self.buffer[:] = b"F" if self.buffer[-1:] == b"F" else b""
                break
            if offset:
                del self.buffer[:offset]
            if len(self.buffer) < HEADER.size:
                break
            _, version, kind, seq, cmd, status, length = HEADER.unpack_from(self.buffer)
            if version != VERSION or kind not in (0, 1) or length > MAX_PAYLOAD:
                del self.buffer[:1]
                self.errors += 1
                continue
            total = HEADER.size + length + 2
            if len(self.buffer) < total:
                break
            actual_crc = struct.unpack_from("<H", self.buffer, total - 2)[0]
            if actual_crc != crc16(self.buffer[2:total - 2]):
                del self.buffer[:1]
                self.errors += 1
                continue
            frames.append(Frame(kind, seq, cmd, status, bytes(self.buffer[10:total - 2])))
            del self.buffer[:total]
        if not self.buffer:
            self.last_byte_at = None
        return frames
