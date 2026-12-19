"""Typed, checked protocol commands shared by the CLI and Facedancer backend."""

from dataclasses import asdict, dataclass
import secrets
import logging
import struct
import threading
import time

from .protocol import Command, CommandTimeout, EventType, ProtocolError
from .transport import SerialTransport

INFO_STRUCT = struct.Struct("<4sBBBBIIHHBBHI8s")
STATE_STRUCT = struct.Struct("<IIIIHHBBBB")
STATE_FLAGS = ("target_present", "usb_attached", "control_configured", "control_sleep",
               "usb_suspend", "clock_ok", "desired_attach", "fault")
UNIFIED_LINK_FEATURE = 0x80
FAST_UART_FEATURE = 0x100
SESSION_BAUDS = (115200, 921600, 1500000, 2000000)
LINK_SETTLE_SECONDS = 0.05
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Info:
    protocol: int
    firmware: str
    sysclk_hz: int
    usbclk_hz: int
    flash_kib: int
    ram_kib: int
    max_endpoint: int
    max_packet: int
    max_payload: int
    features: int
    pcb: str


@dataclass(frozen=True)
class State:
    flags: int
    uptime_ms: int
    rx_errors: int
    event_overflows: int
    tx_busy_mask: int
    out_ready_mask: int
    configuration: int
    address: int
    event_count: int
    reserved: int

    def as_dict(self):
        result = asdict(self)
        result["active_flags"] = [name for bit, name in enumerate(STATE_FLAGS) if self.flags & (1 << bit)]
        return result


@dataclass(frozen=True)
class Event:
    type: EventType
    endpoint: int
    control_id: int
    data: bytes


class Client:
    def __init__(self, transport):
        self.transport = transport
        self._release_nonce = None
        self._closed = False
        self._lifecycle_lock = threading.RLock()

    @classmethod
    def open(cls, port, **kwargs):
        preferred_baud = kwargs.pop("baud", 921600)
        if preferred_baud not in SESSION_BAUDS:
            raise ValueError(f"FD21C supports baud rates {SESSION_BAUDS}")
        client = cls(SerialTransport(port, baud=115200, **kwargs))
        try:
            # Recovery can also find a still-open fast session, but only when
            # that rate was explicitly selected. Do not scan unrelated ports.
            probes = (115200, 921600) if preferred_baud <= 921600 else (115200, preferred_baud, 921600)
            info = client.transport._identify(client.info, bauds=probes)
            fast_capabilities = UNIFIED_LINK_FEATURE | FAST_UART_FEATURE
            if preferred_baud > 921600 and info.features & fast_capabilities != fast_capabilities:
                raise ProtocolError("Fast UART requires firmware feature bit8; select 921600 or update firmware")
            if info.features & UNIFIED_LINK_FEATURE:
                # HSI fallback deliberately remains usable at its diagnostic baud.
                baud = preferred_baud if info.usbclk_hz == 48_000_000 else 115200
                if baud != preferred_baud:
                    log.warning("Clock not ready: requested %s baud, using %s for diagnostics; TARGET disabled",
                                preferred_baud, baud)
                client._open_link(baud)
        except BaseException:
            # A failed handshake must not send another state-changing request.
            try:
                client.transport.close()
            except Exception:
                pass  # A cleanup error must not hide the handshake failure.
            raise
        return client

    def _open_link(self, baud):
        nonce = struct.pack("<I", secrets.randbits(32) or 1)
        request = nonce + struct.pack("<I", baud)
        try:
            try:
                response = self.command(Command.LINK_OPEN, request)
            except CommandTimeout:
                # OPEN might have taken effect. Never repeat it. Only a valid INFO
                # at the requested baud allows one attempt to confirm this nonce.
                self.transport._handshake_baud(baud, settle=LINK_SETTLE_SECONDS)
                info = self.info()
                if not info.features & UNIFIED_LINK_FEATURE:
                    raise ProtocolError("Unified link capability disappeared during handshake")
            else:
                if response != request:
                    raise ProtocolError("Invalid LINK_OPEN acknowledgement")
                self.transport._handshake_baud(baud, settle=LINK_SETTLE_SECONDS)
            if self.command(Command.LINK_CONFIRM, nonce) != nonce:
                raise ProtocolError("Invalid LINK_CONFIRM acknowledgement")
        except BaseException as exc:
            self.transport.poisoned = True
            if isinstance(exc, ProtocolError):
                raise ProtocolError("FD21C link handshake failed; no command was retried. "
                                    "Close other clients, wait at least 5 seconds and reopen.") from exc
            raise
        self._release_nonce = nonce

    def close(self):
        with self._lifecycle_lock:
            if self._closed:
                return
            self._closed = True
            try:
                if self._release_nonce is not None and not self.transport.poisoned:
                    # RELEASE atomically detaches TARGET and returns the firmware
                    # to discovery at 115200 after this ACK drains. Holding this
                    # lock excludes new application commands during that guard.
                    response = self.transport.request(Command.LINK_RELEASE, self._release_nonce)
                    if response != self._release_nonce:
                        self.transport.poisoned = True
                        raise ProtocolError("Invalid LINK_RELEASE acknowledgement")
                    time.sleep(LINK_SETTLE_SECONDS)
            except BaseException:
                try:
                    self.transport.close()
                except Exception:
                    pass  # Preserve RELEASE's original delivery/ACK error.
                raise
            else:
                self.transport.close()

    def command(self, command, payload=b""):
        with self._lifecycle_lock:
            if self._closed:
                raise ProtocolError("Client is closed")
            return self.transport.request(command, payload)

    def empty(self, command, payload=b""):
        if self.command(command, payload):
            raise ProtocolError(f"Unexpected payload for command {command}")

    def uid(self):
        """Return the chip's factory 96-bit unique ID (12 bytes, read-only).

        The value comes from the MCU's ESIG area, not from the host and not
        from Flash, so a device serial derived from it cannot be changed
        without replacing the chip.
        """

        raw = bytes(self.command(Command.UID))
        if len(raw) != 12:
            raise ProtocolError("Unexpected UID length from firmware")
        if raw in (b"\x00" * 12, b"\xff" * 12):
            raise ProtocolError("Firmware reported an unprogrammed UID")
        return raw

    def info(self):
        raw = self.command(Command.INFO)
        if len(raw) != INFO_STRUCT.size:
            raise ProtocolError("Not an FD21C v1 INFO response")
        magic, proto, major, minor, patch, sysclk, usbclk, flash, ram, ep, packet, payload, features, pcb = INFO_STRUCT.unpack(raw)
        if magic != b"FD21" or proto != 1 or pcb.rstrip(b"\0") != b"RevC4.6":
            raise ProtocolError("Selected port is not a compatible FD21C RevC4.6")
        if ep != 7 or packet != 64 or payload != 256:
            raise ProtocolError("Unsupported FD21C protocol capabilities")
        return Info(proto, f"{major}.{minor}.{patch}", sysclk, usbclk, flash, ram,
                    ep, packet, payload, features, pcb.rstrip(b"\0").decode("ascii"))

    def state(self):
        raw = self.command(Command.STATE)
        if len(raw) != STATE_STRUCT.size:
            raise ProtocolError("Invalid STATE length")
        return State(*STATE_STRUCT.unpack(raw))

    def ping(self, data=b"FD21C"):
        data = bytes(data)
        if self.command(Command.PING, data) != data:
            raise ProtocolError("PING echo mismatch")
        return data

    def event(self):
        raw = self.command(Command.GET_EVENT)
        if len(raw) < 4:
            raise ProtocolError("Truncated event")
        kind, ep, cid = struct.unpack_from("<BBH", raw)
        try:
            kind = EventType(kind)
        except ValueError as exc:
            raise ProtocolError(f"Unknown event {kind}") from exc
        data = raw[4:]
        if ep > 7 or len(data) > 64:
            raise ProtocolError("Invalid event endpoint or packet length")
        required = {EventType.NONE: 0, EventType.BUS_RESET: 0, EventType.SETUP: 8,
                    EventType.IN_COMPLETE: 0, EventType.SUSPEND: 0,
                    EventType.RESUME: 0, EventType.VBUS_CHANGE: 1, EventType.ERROR: 1,
                    EventType.IN_NAK: 0}
        if kind in required and len(data) != required[kind]:
            raise ProtocolError("Invalid event data length")
        if kind == EventType.NONE and raw != b"\0\0\0\0":
            raise ProtocolError("Invalid empty event")
        if kind == EventType.SETUP and ep != 0:
            raise ProtocolError("SETUP on non-control endpoint")
        if kind == EventType.IN_NAK and ep == 0:
            raise ProtocolError("IN-NAK events are for non-control endpoints")
        if ep and cid:
            raise ProtocolError("Unexpected control ID on non-control endpoint")
        return Event(kind, ep, cid, data)

    def connect(self, ep0_mps=64):
        if ep0_mps not in (8, 16, 32, 64):
            raise ValueError("Invalid full-speed EP0 MPS")
        self.empty(Command.CONNECT, bytes((ep0_mps, 1)))

    def disconnect(self):
        self.empty(Command.DISCONNECT)

    def reset(self):
        self.empty(Command.RESET_STATE)

    def configure(self, number, endpoints, *, control_id=None):
        """Configure endpoints; raw/no-ID form is only for explicit diagnostics.

        Facedancer always passes the completed SET_CONFIGURATION control ID.
        """
        endpoints = list(endpoints)
        if not 0 <= number <= 255 or len(endpoints) > 14 or (not number and endpoints):
            raise ValueError("Invalid configuration")
        data = bytearray((number, len(endpoints)))
        if control_id is not None:
            data.extend(struct.pack("<H", control_id))
        seen = set()
        for address, transfer_type, mps in endpoints:
            if address & 0x70 or not 1 <= (address & 15) <= 7 or address in seen:
                raise ValueError("Endpoint must have a unique EP1..7 address")
            if transfer_type not in (2, 3) or not 1 <= mps <= 64:
                raise ValueError("Only full-speed bulk/interrupt endpoints (MPS <= 64)")
            if transfer_type == 2 and mps not in (8, 16, 32, 64):
                raise ValueError("Full-speed bulk MPS must be 8, 16, 32 or 64")
            seen.add(address)
            data.extend(struct.pack("<BBH", address, transfer_type, mps))
        self.empty(Command.CONFIGURE, data)

    def set_address(self, address, defer=False):
        if not 0 <= address <= 127:
            raise ValueError("USB address must be 0..127")
        self.empty(Command.SET_ADDRESS, bytes((address, bool(defer))))

    def write_endpoint(self, endpoint, data, *, control_id=0, final=False):
        if not 0 <= endpoint <= 7 or len(data) > 64 or (endpoint and (control_id or final)):
            raise ValueError("Invalid endpoint packet")
        self.empty(Command.EP_WRITE, struct.pack("<BBH", endpoint, bool(final), control_id) + bytes(data))

    def stall(self, address, control_id=0):
        self.empty(Command.STALL, struct.pack("<BH", address, control_id))

    def clear_halt(self, address):
        self.empty(Command.CLEAR_HALT, bytes((address,)))

    def leds(self, mask):
        if mask not in range(4):
            raise ValueError("LED mask must be 0..3")
        self.empty(Command.LEDS, bytes((mask,)))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            self.close()
        except Exception:
            if exc_type is None:
                raise
