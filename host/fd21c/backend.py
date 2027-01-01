"""Facedancer adapter for the FD21C RevC4.6 full-speed USB device controller.

Importing this module registers a subclass, without modifying Facedancer itself.
"""

from collections import defaultdict, deque
from dataclasses import dataclass
import logging
import os
import struct
import time
import uuid
import weakref

from facedancer import DeviceSpeed, USBDirection
from facedancer.backends.base import FacedancerBackend
from facedancer.core import FacedancerApp

from .client import Client
from .protocol import EventType, ProtocolError, RemoteError, Status
from .telemetry import active_trace

log = logging.getLogger(__name__)
_instances = weakref.WeakSet()


def install_usb_find_guard():
    """Stop usb.core.NoBackendError from aborting Facedancer autodetect.

    Facedancer's autodetect (facedancer/core.py) probes every registered
    backend by calling appropriate_for_environment(); the hydradancer backend's
    version runs ``usb.core.find(idVendor=0x16c0, idProduct=0x27d8)`` *before*
    it checks the requested backend name. On a host whose PyUSB has no libusb
    backend (e.g. the bundled Windows venv) that call raises NoBackendError and
    autodetect dies before it ever reaches the serial FD21C backend. The FD21C
    device backend never touches libusb, so make find() report "nothing found"
    instead of raising; autodetect then falls through to us (BACKEND=fd21c).

    Called only from the emulation runner. The USBProxy path (proxy.py) does
    *not* install this, so a genuinely missing libusb is still reported there.
    Idempotent: re-wrapping reuses the original find().
    """
    try:
        import usb.core as usb_core
    except Exception:
        return
    original = getattr(usb_core.find, "_fd21c_original", usb_core.find)

    def guarded_find(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except usb_core.NoBackendError:
            # find_all is the first positional arg of usb.core.find; a caller
            # using find(True) must still get an (empty) iterable, not None.
            find_all = kwargs.get("find_all", args[0] if args else False)
            return iter(()) if find_all else None

    guarded_find._fd21c_original = original
    usb_core.find = guarded_find


class TransferCancelled(Exception):
    """The USB host reset/disconnected or superseded a control request."""


@dataclass
class _Transfer:
    endpoint: int
    packets: deque
    control_id: int = 0
    final_control: bool = False
    pending: bool = False
    done: bool = False
    cancelled: bool = False
    generation: int = 0


class FD21CBackend(FacedancerApp, FacedancerBackend):
    app_name = "FD21C RevC4.6"
    SUPPORTED_ENDPOINTS = 8
    MAX_QUEUED_BYTES = 1024 * 1024
    MAX_QUEUED_PACKETS = 16384

    def __init__(self, device=None, verbose=0, quirks=None, *, port=None, client=None,
                 baud=None, transfer_timeout=2.0, prefill_in=None, trace=None):
        self.verbose = verbose
        self.quirks = list(quirks or ())
        if self.quirks:
            raise ValueError(f"FD21C does not implement backend quirks: {self.quirks}")
        self.client = client or Client.open(port or os.environ.get("FD21C_PORT"),
                                            baud=baud or int(os.environ.get("FD21C_BAUD", "921600")))
        self._owns_client = client is None
        try:
            self.info = self.client.info()
        except BaseException:
            if self._owns_client:
                try:
                    self.client.close()
                except Exception:
                    # Opening failed before a usable backend existed. Cleanup
                    # must not replace the INFO/transport failure seen by caller.
                    pass
            raise
        self.device = self.client
        self.connected_device = None
        self.configuration = None
        self.configured_endpoints = {}
        self.max_packet_size_ep0 = 64
        self.pending_control_request = None
        self._active_request = None
        self._request_context = None
        self._control_reply = None
        self._control_id = None
        self._tx = defaultdict(deque)
        self._rx = defaultdict(deque)
        self._queued_bytes = 0
        self._queued_packets = 0
        self._deferred = deque()
        self._callback_depth = 0
        self._handling_bus_reset = False
        self._stalled = set()
        self.transfer_timeout = transfer_timeout
        self.prefill_in = (os.environ.get("FD21C_PREFILL_IN") == "1") if prefill_in is None else prefill_in
        self.suspended = False
        self._closed = False
        self._failed = False
        self._trace_sink = trace if trace is not None else active_trace()
        self._backend_id = uuid.uuid4().hex
        self._trace_failed = False
        self._generation = 0
        self._control_generation = 0
        self._request_generation = None
        self._unhandled_signatures = set()
        self._unhandled_order = deque()
        if self.prefill_in and not self.info.features & 0x20:
            log.warning("FD21C prefill-in enabled: data-request callbacks are proactive, NOT observed IN-NAKs")
        _instances.add(self)

    def _trace(self, kind, **fields):
        # Diagnostics must not change packet delivery, even for a custom sink.
        if self._trace_failed:
            return
        fields.setdefault("generation", self._generation)
        # A script can reopen several backends within one recorder session.
        fields.setdefault("backend_id", self._backend_id)
        try:
            self._trace_sink.emit(kind, **fields)
        except Exception:
            self._trace_failed = True
            try:
                log.warning("FD21C request log failed; USB session continues without logging", exc_info=True)
            except Exception:
                # A custom logging.Handler can fail alongside the trace sink.
                # Neither diagnostic destination participates in USB delivery.
                pass

    def _fail(self, exc, where):
        """Fail closed once, preserving the original error and never replaying I/O."""
        if self._failed:
            return
        self._failed = True
        self._trace("session.failure", where=where, error_type=type(exc).__name__, error=str(exc),
                    control_id=self._request_context[1] if self._request_context else self._control_id,
                    generation=self._request_generation if self._request_generation is not None else self._generation)
        detached = False
        try:
            if not getattr(getattr(self.client, "transport", None), "poisoned", False):
                self.client.disconnect()
                detached = True
        except Exception as cleanup_error:
            self._trace("session.detach_failed", error_type=type(cleanup_error).__name__, error=str(cleanup_error))
            log.warning("FD21C TARGET detach failed; closing the link/watchdog must finish recovery: %s", cleanup_error)
        finally:
            self._clear_state()
            if self.connected_device:
                for name, value in (("configuration", None), ("address", 0)):
                    try:
                        setattr(self.connected_device, name, value)
                    except Exception as cleanup_error:
                        # User device classes can implement property setters.
                        # A cleanup setter must not replace the callback error.
                        log.warning("FD21C failed to clear device %s: %s", name, cleanup_error)
            self.connected_device = None
            self._trace("session.failed_closed", target_detached=detached, reopen_required=True)

    def _require_live(self):
        if self._closed or self._failed:
            raise ProtocolError("FD21C backend is closed or failed; create a new session to reconnect")

    @classmethod
    def appropriate_for_environment(cls, backend_name=None):
        # Explicit selection only. Never open unrelated CH341/serial ports.
        return backend_name == "fd21c" and bool(os.environ.get("FD21C_PORT"))

    def get_version(self):
        return self.info.firmware

    def connect(self, usb_device, max_packet_size_ep0=64, device_speed=DeviceSpeed.FULL):
        self._require_live()
        if device_speed != DeviceSpeed.FULL:
            raise ValueError("FD21C RevC4.6 supports full-speed USB device mode only")
        if (self.info.sysclk_hz, self.info.usbclk_hz) != (144_000_000, 48_000_000):
            raise ProtocolError("Clock not ready: require SYSCLK=144 MHz and USB=48 MHz; inspect INFO/STATE")
        if self.info.features & 0x1F != 0x1F:
            raise ProtocolError("Firmware is missing required FD21C capabilities")
        if not self.info.features & 0x40:
            raise ProtocolError("Firmware lacks guarded configuration (feature bit6); update firmware before Facedancer use")
        for configuration in getattr(usb_device, "configurations", {}).values():
            self.validate_configuration(configuration)
        self.client.disconnect()
        self._clear_state()
        self.max_packet_size_ep0 = max_packet_size_ep0
        self.connected_device = usb_device
        usb_device.backend = self
        self.client.connect(max_packet_size_ep0)
        self._generation += 1
        self._unhandled_signatures.clear()
        self._unhandled_order.clear()
        self._trace("session.connect", speed="full", ep0_mps=max_packet_size_ep0,
                    capture_scope="firmware_events_and_backend_actions")

    def disconnect(self):
        try:
            if not self._closed and not self._failed:
                self.client.disconnect()
        finally:
            self._clear_state()
            if self.connected_device:
                self.connected_device.configuration = None
                self.connected_device.address = 0
            self.connected_device = None
            self._trace("session.disconnect")

    def close(self):
        if self._closed:
            return
        try:
            self.disconnect()
        finally:
            self._closed = True
            if self._owns_client:
                self.client.close()

    def reset(self):
        self._require_live()
        # The MCU already processed a hardware reset before publishing its
        # event. Repeating RESET_STATE here could discard a newer SETUP which
        # arrived while that event was travelling over UART.
        if not self._handling_bus_reset:
            self.client.reset()
            self._generation += 1
            self._trace("usb.reset", source="backend_command")
        self._clear_state()

    def _clear_state(self):
        for endpoint in list(self._tx):
            self._cancel_endpoint(endpoint)
        self._rx.clear()
        self._deferred.clear()
        self.configuration = None
        self.configured_endpoints = {}
        self._control_id = None
        self.pending_control_request = None
        self._active_request = None
        self._control_reply = None
        self._stalled.clear()
        self.suspended = False

    def set_address(self, address, defer=False):
        self._require_live()
        self.client.set_address(address, defer)

    def validate_configuration(self, configuration):
        FacedancerBackend.validate_configuration(self, configuration)
        if configuration is None:
            return
        for interface in configuration.get_interfaces():
            for endpoint in interface.get_endpoints():
                if not 1 <= endpoint.number <= 7:
                    raise ValueError("FD21C supports endpoint numbers 1..7")
                if int(endpoint.transfer_type) not in (2, 3):
                    raise ValueError("FD21C supports bulk/interrupt, not isochronous endpoints")
                if not 1 <= endpoint.max_packet_size <= 64:
                    raise ValueError("Full-speed endpoint MPS must be 1..64")
                if int(endpoint.transfer_type) == 2 and endpoint.max_packet_size not in (8, 16, 32, 64):
                    raise ValueError("Full-speed bulk MPS must be 8, 16, 32 or 64")

    def configured(self, configuration):
        self._require_live()
        self.validate_configuration(configuration)
        endpoints = []
        if configuration is not None:
            endpoints = [(ep.get_address(), int(ep.transfer_type), ep.max_packet_size)
                         for iface in configuration.get_interfaces() for ep in iface.get_endpoints()]
        control_id = None
        if self._request_context:
            request, request_id = self._request_context
            if request.request_type == 0 and request.number == 9:
                control_id = request_id
                transfer = self._control_reply
                if transfer is None or transfer.control_id != control_id:
                    raise TransferCancelled("SET_CONFIGURATION did not acknowledge its status stage")
                self._wait_transfer(transfer)
        try:
            self.client.configure(configuration.number if configuration else 0, endpoints, control_id=control_id)
        except RemoteError as exc:
            if control_id is not None and exc.status == Status.STATE:
                raise TransferCancelled("SET_CONFIGURATION was superseded/reset before endpoint activation") from exc
            raise
        for ep in range(1, 8):
            self._cancel_endpoint(ep)
        self._rx.clear()
        self.configuration = configuration
        self.configured_endpoints = {addr: (kind, mps) for addr, kind, mps in endpoints}
        self._stalled = {addr for addr in self._stalled if addr & 15 == 0}
        # Facedancer specifies one buffer-empty notification for a newly empty buffer.
        for address in self.configured_endpoints:
            if address & 0x80:
                self._deferred.append(("empty", address & 15))

    def read_from_endpoint(self, endpoint_number):
        if self._rx[endpoint_number]:
            return self._rx[endpoint_number].popleft()
        return b""

    def endpoint_busy(self, endpoint_number):
        """Whether software/hardware still owns an IN transfer on this endpoint."""
        return bool(self._tx.get(endpoint_number))

    def endpoint_halted(self, address):
        """Target-side halt state, including stalls generated by a proxy filter."""
        return address in self._stalled

    def _queue(self, endpoint, data, *, control_id=0, final=False, zlp=False, blocking=False):
        self._require_live()
        data = bytes(data)
        mps = self.max_packet_size_ep0 if endpoint == 0 else self.configured_endpoints[endpoint | 0x80][1]
        packets = deque(data[i:i + mps] for i in range(0, len(data), mps))
        if not packets or zlp:
            packets.append(b"")
        if (self._queued_bytes + len(data) > self.MAX_QUEUED_BYTES or
                self._queued_packets + len(packets) > self.MAX_QUEUED_PACKETS):
            raise BufferError("FD21C transmit queue full; wait for buffer-empty before submitting more")
        transfer = _Transfer(endpoint, packets, control_id, final)
        transfer.generation = (self._request_generation if endpoint == 0 and self._request_generation is not None
                               else self._control_generation if endpoint == 0 else self._generation)
        self._queued_bytes += len(data)
        self._queued_packets += len(packets)
        self._tx[endpoint].append(transfer)
        self._start(endpoint)
        if transfer.cancelled:
            raise TransferCancelled("New SETUP/reset superseded the control reply")
        if blocking:
            self._wait_transfer(transfer)
        return transfer

    def _wait_transfer(self, transfer):
        deadline = time.monotonic() + self.transfer_timeout
        while not transfer.done:
            if transfer.cancelled:
                raise TransferCancelled("USB transfer superseded/reset")
            if time.monotonic() >= deadline:
                # Do not resend the packet. Disconnect to make recovery explicit.
                exc = TimeoutError(f"EP{transfer.endpoint} USB ACK timeout; TARGET disconnected")
                self._fail(exc, "usb_ack_timeout")
                raise exc
            self._poll_one()

    def _start(self, endpoint):
        self._require_live()
        if not self._tx[endpoint] or self.suspended:
            return
        transfer = self._tx[endpoint][0]
        if transfer.pending:
            return
        try:
            self.client.write_endpoint(endpoint, transfer.packets[0],
                                       control_id=transfer.control_id,
                                       final=transfer.final_control and len(transfer.packets) == 1)
        except RemoteError as exc:
            if exc.status == Status.BUSY:
                # Explicit rejection: nothing was enqueued. Resume/next event poll
                # can submit it; this is never used for an uncertain UART timeout.
                return
            if endpoint == 0 and exc.status == Status.STATE:
                self._cancel_endpoint(0)
                # A new SETUP can arrive between GET_EVENT(IN_COMPLETE) and this
                # next packet. Its event will arrive on a later poll; do not kill
                # the entire backend because an obsolete EP0 packet was rejected.
                return
            self._fail(exc, "write_endpoint")
            raise
        except Exception as exc:
            self._fail(exc, "write_endpoint")
            raise
        transfer.pending = True
        self._trace("usb.in_submit", endpoint=endpoint, control_id=transfer.control_id if endpoint == 0 else None,
                    generation=transfer.generation, data=transfer.packets[0],
                    final_control=bool(transfer.final_control and len(transfer.packets) == 1),
                    delivery="accepted_by_firmware_not_yet_usb_acked")

    def _cancel_endpoint(self, endpoint):
        for transfer in self._tx[endpoint]:
            self._queued_bytes -= sum(len(packet) for packet in transfer.packets)
            self._queued_packets -= len(transfer.packets)
            transfer.cancelled = True
        self._tx[endpoint].clear()

    def send_on_control_endpoint(self, endpoint_number, in_request, data, blocking=True):
        self._require_live()
        if endpoint_number != 0 or self._control_id is None or in_request is not self._active_request:
            raise TransferCancelled("Control response does not belong to the current SETUP")
        is_in = in_request.direction == USBDirection.IN
        data = bytes(data)[:in_request.length] if is_in else b""
        zlp = bool(data) and len(data) < in_request.length and len(data) % self.max_packet_size_ep0 == 0
        transfer = self._queue(0, data, control_id=self._control_id, final=True, zlp=zlp, blocking=False)
        self._control_reply = transfer
        if blocking:
            self._wait_transfer(transfer)
        return transfer

    def send_on_endpoint(self, endpoint_number, data, blocking=True):
        self._require_live()
        if endpoint_number == 0:
            if self._active_request is None:
                raise TransferCancelled("No active control request")
            return self.send_on_control_endpoint(0, self._active_request, data, blocking)
        if endpoint_number | 0x80 not in self.configured_endpoints:
            raise ValueError(f"IN endpoint {endpoint_number} not configured")
        if endpoint_number | 0x80 in self._stalled:
            raise ValueError("Cannot send on halted endpoint")
        return self._queue(endpoint_number, data, blocking=blocking)

    def ack_status_stage(self, direction=USBDirection.OUT, endpoint_number=0, blocking=False):
        self._require_live()
        if endpoint_number != 0:
            raise ValueError("Status stages are only valid on EP0")
        if direction == USBDirection.OUT:
            return self.send_on_control_endpoint(0, self._active_request, b"", blocking)
        # Final control-IN packet automatically arms the firmware's OUT status stage.

    def stall_endpoint(self, endpoint_number, direction=USBDirection.OUT):
        self._require_live()
        if not 0 <= endpoint_number <= 7:
            raise ValueError("Invalid endpoint number")
        address = endpoint_number | (0x80 if direction else 0)
        cid = self._control_id if endpoint_number == 0 else 0
        if cid is None:
            raise TransferCancelled("No active SETUP to stall")
        self.client.stall(address, cid)
        self._trace("usb.stall", endpoint=endpoint_number, address=address,
                    control_id=cid if endpoint_number == 0 else None,
                    generation=self._control_generation if endpoint_number == 0 else self._generation)
        self._stalled.add(address)
        if endpoint_number == 0 or direction:
            self._cancel_endpoint(endpoint_number)
        if endpoint_number == 0:
            self.pending_control_request = None

    def clear_halt(self, endpoint_number, direction=USBDirection.OUT):
        self._require_live()
        if not 1 <= endpoint_number <= 7:
            raise ValueError("CLEAR_HALT is for EP1..7")
        address = endpoint_number | (0x80 if direction else 0)
        self.client.clear_halt(address)
        self._trace("usb.clear_halt", address=address)
        self._stalled.discard(address)

    def _invoke(self, callback, *args):
        self._callback_depth += 1
        try:
            return callback(*args)
        except TransferCancelled:
            log.debug("Discarded a superseded USB control callback")
        except Exception as exc:
            self._fail(exc, getattr(callback, "__qualname__", type(callback).__name__))
            raise
        finally:
            self._callback_depth -= 1

    def _buffer_empty(self, endpoint):
        if (not self.connected_device or endpoint | 0x80 not in self.configured_endpoints
                or self._tx[endpoint] or endpoint | 0x80 in self._stalled):
            return
        self._invoke(self.connected_device.handle_buffer_available, endpoint)
        if self.prefill_in and not self.info.features & 0x20 and not self._tx[endpoint]:
            self._invoke(self.connected_device.handle_nak, endpoint)

    def _deliver_request(self, request):
        control_id, generation = self._control_id, self._control_generation
        self._request_context = (request, control_id)
        self._request_generation = generation
        try:
            handled = self._invoke(self.connected_device.handle_request, request)
            # Pinned upstream returns False only when dispatch found no handler.
            # A deliberate request.stall(), or a custom handler returning None,
            # is not evidence of an unhandled request.
            if handled is False:
                fields = dict(bmRequestType=int(request.request_type), bRequest=int(request.number),
                              wValue=int(request.value), wIndex=int(request.index), wLength=int(request.length))
                self._trace("request.unhandled", control_id=control_id, generation=generation, **fields)
                signature = tuple(fields.values())
                if signature not in self._unhandled_signatures:
                    if len(self._unhandled_order) >= 128:
                        self._unhandled_signatures.discard(self._unhandled_order.popleft())
                    self._unhandled_order.append(signature)
                    self._unhandled_signatures.add(signature)
                    log.warning("FD21C unhandled SETUP bmRequestType=0x%02x bRequest=0x%02x "
                                "wValue=0x%04x wIndex=0x%04x wLength=%d; add a Facedancer request handler "
                                "(upstream --suggest can generate a skeleton)", *signature)
        finally:
            self._request_context = None
            self._request_generation = None

    def _trace_event(self, event):
        if event.type == EventType.BUS_RESET or (event.type == EventType.VBUS_CHANGE and event.data == b"\0"):
            self._generation += 1
        names = {EventType.SETUP: "usb.setup", EventType.OUT_PACKET: "usb.out",
                 EventType.IN_COMPLETE: "usb.in_complete", EventType.IN_NAK: "usb.in_nak",
                 EventType.BUS_RESET: "usb.reset", EventType.VBUS_CHANGE: "usb.vbus",
                 EventType.SUSPEND: "usb.suspend", EventType.RESUME: "usb.resume", EventType.ERROR: "usb.error"}
        fields = dict(source="firmware_event", endpoint=event.endpoint,
                      control_id=event.control_id if event.endpoint == 0 else None, data=event.data)
        if event.type == EventType.SETUP and len(event.data) == 8:
            values = struct.unpack("<BBHHH", event.data)
            fields.update(zip(("bmRequestType", "bRequest", "wValue", "wIndex", "wLength"), values))
            fields.update(direction="in" if values[0] & 0x80 else "out",
                          request_type=(values[0] >> 5) & 3, recipient=values[0] & 31)
        if event.type == EventType.VBUS_CHANGE:
            fields["present"] = event.data != b"\0"
        self._trace(names.get(event.type, "usb.unknown_event"), **fields)
        return self._generation

    def _poll_one(self):
        try:
            event = self.client.event()
            if event.type != EventType.NONE:
                generation = self._trace_event(event)
                self._handle_event(event, generation)
                return True
            return False
        except Exception as exc:
            self._fail(exc, "event_dispatch")
            raise

    def service_irqs(self):
        # Existing proxy loops can drain once more after catching their fatal
        # error. A failed session is inert: do not poll or submit any command.
        if self._failed or self._closed:
            return
        try:
            self._service_irqs()
        except Exception as exc:
            self._fail(exc, "service_irqs")
            raise

    def _service_irqs(self):
        for _ in range(32):
            if self._deferred and not self._callback_depth:
                kind, item = self._deferred.popleft()
                if kind == "empty":
                    self._buffer_empty(item)
                else:
                    self._handle_event(*item)
            elif not self._poll_one():
                break
        for endpoint in list(self._tx):
            self._start(endpoint)
        # Proxies must retry a real-device IN read after a timeout even though
        # the MCU intentionally reports an idle endpoint's first NAK only.
        # Never run this callback recursively inside a blocking control reply.
        if self.connected_device and not self._callback_depth:
            service = getattr(self.connected_device, "service_proxy", None)
            if service is not None:
                self._invoke(service)

    def _handle_event(self, event, generation=None):
        generation = self._generation if generation is None else generation
        kind, ep, cid, data = event.type, event.endpoint, event.control_id, event.data
        if kind == EventType.IN_COMPLETE:
            if not self._tx[ep]:
                return
            transfer = self._tx[ep][0]
            if not transfer.pending or (ep == 0 and cid != transfer.control_id):
                return
            self._queued_bytes -= len(transfer.packets.popleft())
            self._queued_packets -= 1
            transfer.pending = False
            if not transfer.packets:
                transfer.done = True
                self._tx[ep].popleft()
            self._start(ep)
            if ep and not self._tx[ep]:
                self._deferred.append(("empty", ep))
            return
        if self._callback_depth:
            if kind == EventType.SETUP:
                self._cancel_endpoint(0)
            elif kind in (EventType.BUS_RESET, EventType.ERROR) or (kind == EventType.VBUS_CHANGE and data == b"\0"):
                for endpoint in list(self._tx):
                    self._cancel_endpoint(endpoint)
                self._deferred.clear()
            self._deferred.append(("event", (event, generation)))
            return
        if kind == EventType.ERROR:
            self._clear_state()
            raise ProtocolError(f"Firmware USB fault 0x{data[0]:02x}; reconnect required")
        if kind == EventType.SUSPEND:
            self.suspended = True
        elif kind == EventType.RESUME:
            self.suspended = False
            for endpoint in list(self._tx):
                self._start(endpoint)
        elif kind == EventType.VBUS_CHANGE:
            if data == b"\0":
                self._clear_state()
                if self.connected_device:
                    self.connected_device.configuration = None
                    self.connected_device.address = 0
            if self.connected_device:
                callback = getattr(self.connected_device, "handle_vbus_change", None)
                if callback is not None:
                    self._invoke(callback, data != b"\0")
        elif kind == EventType.BUS_RESET:
            self._clear_state()
            if self.connected_device:
                self._handling_bus_reset = True
                try:
                    self._invoke(self.connected_device.handle_bus_reset)
                finally:
                    self._handling_bus_reset = False
        elif not self.connected_device:
            return
        elif kind == EventType.IN_NAK:
            if not self.info.features & 0x20:
                raise ProtocolError("Firmware sent IN_NAK without advertising that capability")
            if (ep | 0x80 in self.configured_endpoints and not self._tx[ep]
                    and ep | 0x80 not in self._stalled):
                self._invoke(self.connected_device.handle_nak, ep)
        elif kind == EventType.SETUP:
            self._cancel_endpoint(0)
            self._control_id = cid
            self._control_generation = generation
            self._stalled.discard(0)
            self._stalled.discard(0x80)
            request = self.connected_device.create_request(bytearray(data))
            self._active_request = request
            self._control_reply = None
            self.pending_control_request = None
            # Pinned upstream's default endpoint CLEAR_FEATURE handler only ACKs.
            # Reset the hardware halt/toggle before exposing that status ACK.
            if (not getattr(self.connected_device, "manages_endpoint_halt", False) and
                    request.request_type == 0x02 and request.number == 1 and
                    request.value == 0 and request.length == 0):
                if request.index not in self.configured_endpoints:
                    self.stall_endpoint(0, USBDirection.IN)
                    return
                self.clear_halt(request.index & 15, USBDirection.IN if request.index & 0x80 else USBDirection.OUT)
            if request.direction == USBDirection.OUT and request.length:
                self.pending_control_request = request
            else:
                self._deliver_request(request)
        elif kind == EventType.OUT_PACKET:
            if ep == 0:
                request = self.pending_control_request
                if cid != self._control_id or request is None:
                    return
                if len(data) + len(request.data) > request.length:
                    self.stall_endpoint(0)
                    return
                request.data.extend(data)
                if len(request.data) == request.length or len(data) < self.max_packet_size_ep0:
                    self.pending_control_request = None
                    self._deliver_request(request)
            else:
                # Retain the current packet only during its callback (legacy read API).
                self._rx[ep].append(data)
                self._invoke(self.connected_device.handle_data_available, ep, data)
                self._rx[ep].clear()


def close_all():
    """Runner cleanup, including examples which omit their own disconnect."""
    for instance in list(_instances):
        try:
            instance.close()
        except Exception:
            log.exception("FD21C cleanup failed; firmware link watchdog will detach TARGET")
