"""Bounded full-speed USBProxy adapter for FD21C.

Uses Facedancer's USBProxyDevice/filter API, but replaces the upstream singleton
USB handle, transfer dispatch and configuration ordering for this controller.
The log describes transfers, not raw bus tokens or physical timing.
"""
from collections import OrderedDict
from dataclasses import dataclass, field
import logging
import time

import usb1
from facedancer import DeviceSpeed, USBConfiguration, USBInterface, USBEndpoint, USBDirection
from facedancer.device import USBBaseDevice
from facedancer.proxy import USBProxyDevice

log = logging.getLogger(__name__)
MAX_DESCRIPTOR = 4096
MAX_CONTROL = 4096


class ProxyDescriptorError(ValueError):
    pass


class ProxyDisconnected(RuntimeError):
    pass


class DeliveryUncertain(RuntimeError):
    pass


@dataclass(frozen=True)
class EndpointInfo:
    address: int
    transfer_type: int
    max_packet_size: int
    interval: int
    interface: int


@dataclass(frozen=True)
class DeviceSnapshot:
    device_descriptor: bytes
    configurations: tuple[bytes, ...]
    speed: int = 2
    identity: dict = field(default_factory=dict)


def inspect_snapshot(snapshot):
    """Validate raw descriptor lengths before calling upstream parsers.

    Only alternate zero is accepted. Raw HID/class descriptors are preserved in
    enumeration replies; typed objects contain the endpoint topology used by the
    FD21C backend. Configuration power fields explicitly describe the proxy.
    """
    if int(snapshot.speed) != int(DeviceSpeed.FULL):
        raise ProxyDescriptorError('Proxy requires a FULL-speed (12 Mbit/s) source; low/high/super speed unsupported')
    raw = bytes(snapshot.device_descriptor)
    if len(raw) != 18 or raw[:2] != b'\x12\x01' or raw[7] not in (8, 16, 32, 64):
        raise ProxyDescriptorError('Invalid full-speed device descriptor/EP0 packet size')
    if raw[4] == 9:
        raise ProxyDescriptorError('USB hubs are not supported')
    if not snapshot.configurations or len(snapshot.configurations) != raw[17]:
        raise ProxyDescriptorError('Configuration count does not match device descriptor')
    configurations, blobs, topology = {}, [], {}
    for blob in snapshot.configurations:
        blob = bytes(blob)
        if not 9 <= len(blob) <= MAX_DESCRIPTOR or blob[:2] != b'\x09\x02':
            raise ProxyDescriptorError('Invalid configuration descriptor')
        if int.from_bytes(blob[2:4], 'little') != len(blob) or not blob[5] or blob[5] in configurations:
            raise ProxyDescriptorError('Invalid configuration length/value')
        config = USBConfiguration(number=blob[5], self_powered=True, supports_remote_wakeup=False, max_power=2)
        endpoints, interfaces = {}, {}
        current = None
        expected_endpoints = {}
        cursor = 9
        while cursor < len(blob):
            if cursor + 2 > len(blob):
                raise ProxyDescriptorError('Truncated descriptor header')
            length, kind = blob[cursor:cursor + 2]
            if length < 2 or cursor + length > len(blob):
                raise ProxyDescriptorError('Zero-length/truncated subordinate descriptor')
            item = blob[cursor:cursor + length]
            if kind == 4:
                if length != 9 or item[3] != 0:
                    raise ProxyDescriptorError('Only alternate setting zero is supported')
                if item[2] in interfaces or item[5] == 9:
                    raise ProxyDescriptorError('Duplicate interface or hub interface')
                current = USBInterface(number=item[2], alternate=0, class_number=item[5],
                                       subclass_number=item[6], protocol_number=item[7])
                config.add_interface(current)
                interfaces[item[2]] = current
                expected_endpoints[item[2]] = item[4]
            elif kind == 5:
                if length != 7 or current is None:
                    raise ProxyDescriptorError('Endpoint outside interface or invalid endpoint descriptor')
                address, transfer_type = item[2], item[3] & 3
                mps = int.from_bytes(item[4:6], 'little')
                if address & 0x70 or not 1 <= address & 15 <= 7 or address in endpoints:
                    raise ProxyDescriptorError('Endpoint address must be unique and numbered 1..7')
                if transfer_type not in (2, 3) or item[3] & 0xFC:
                    raise ProxyDescriptorError('Only bulk/interrupt endpoint types are supported')
                if not 1 <= mps <= 64 or (transfer_type == 2 and mps not in (8, 16, 32, 64)):
                    raise ProxyDescriptorError('Unsupported full-speed maximum packet size')
                if transfer_type == 3 and not item[6]:
                    raise ProxyDescriptorError('Interrupt interval must be nonzero')
                ep = USBEndpoint(number=address & 15, direction=USBDirection.IN if address & 128 else USBDirection.OUT,
                                 transfer_type=transfer_type, max_packet_size=mps, interval=item[6])
                current.add_endpoint(ep)
                endpoints[address] = EndpointInfo(address, transfer_type, mps, item[6], current.number)
            cursor += length
        if len(interfaces) != blob[4] or not interfaces:
            raise ProxyDescriptorError('Interface count mismatch/empty configuration')
        for number, iface in interfaces.items():
            if len(iface.endpoints) != expected_endpoints[number]:
                raise ProxyDescriptorError('Endpoint count mismatch')
        config.active_interfaces = dict(interfaces)
        configurations[config.number] = config
        topology[config.number] = endpoints
        normalized = bytearray(blob)
        normalized[7], normalized[8] = 0xC0, 1
        blobs.append(bytes(normalized))
    return configurations, tuple(blobs), topology


class FD21CProxyDevice(USBProxyDevice):
    """Instance-isolated, full-speed USBProxy with explicit source ownership."""
    manages_endpoint_halt = True

    def __init__(self, real_device, *, filters=(), read_timeout_ms=2, io_timeout_ms=100,
                 poll_interval_ms=5, logger=None):
        # Bypass USBProxyDevice.__init__: upstream uses process-global libusb handles.
        USBBaseDevice.__init__(self)
        self.real_device = real_device
        self.proxied_device = real_device
        self.snapshot = real_device.snapshot
        self.configurations, self.config_blobs, self.topology = inspect_snapshot(self.snapshot)
        for config in self.configurations.values():
            config.parent = self
        self.device_speed = DeviceSpeed.FULL
        self.max_packet_size_ep0 = self.snapshot.device_descriptor[7]
        self.vendor_id = int.from_bytes(self.snapshot.device_descriptor[8:10], 'little')
        self.product_id = int.from_bytes(self.snapshot.device_descriptor[10:12], 'little')
        self.filter_list = list(filters)
        from facedancer.filters import USBProxySetupFilters
        if any(isinstance(f, USBProxySetupFilters) for f in self.filter_list):
            raise ValueError('FD21C manages enumeration itself; do not add USBProxySetupFilters')
        if not 1 <= read_timeout_ms <= 10 or not 1 <= io_timeout_ms <= 200 or not 1 <= poll_interval_ms <= 1000:
            raise ValueError('Use bounded read/control/OUT timeouts and a positive polling interval')
        self.read_timeout_ms = read_timeout_ms
        self.io_timeout_ms = io_timeout_ms
        self.poll_interval = poll_interval_ms / 1000
        self._demand = OrderedDict()
        self._next_poll = 0.0
        self._next_presence = 0.0
        self._presence_timeouts = 0
        self._closed = False
        self._logger = logger
        self._configured_value = 0

    def _record(self, kind, **fields):
        event = {'event': kind, **fields}
        if self._logger:
            self._logger(event)
        log.debug('%s', event)

    def add_filter(self, filter_object, head=False):
        from facedancer.filters import USBProxySetupFilters
        if isinstance(filter_object, USBProxySetupFilters):
            raise ValueError('FD21C manages enumeration itself; do not add USBProxySetupFilters')
        super().add_filter(filter_object, head=head)

    def summary(self):
        return {**self.snapshot.identity, 'speed': 'full', 'ep0_mps': self.max_packet_size_ep0,
                'configurations': {str(value): [{'address': ep.address, 'type': ep.transfer_type,
                    'mps': ep.max_packet_size, 'interval': ep.interval} for ep in eps.values()]
                    for value, eps in self.topology.items()},
                'descriptor_adjustments': ['self_powered=True', 'remote_wakeup=False', 'max_power=2mA'],
                'limitations': ['alternate setting zero only; SET_INTERFACE stalls', 'no isochronous/high-speed/hub',
                                'transfer-level forwarding; original bus timing is not preserved']}

    def connect(self):
        if self._closed:
            raise ProxyDisconnected('Proxy is closed')
        USBBaseDevice.connect(self, device_speed=DeviceSpeed.FULL)

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._demand.clear()
        try:
            if self.backend:
                self.backend.disconnect()
        finally:
            self.real_device.close()

    def _fatal(self, error):
        self._demand.clear()
        if self.backend:
            try:
                self.backend.disconnect()
            except Exception as cleanup_error:
                # Keep the original delivery-uncertain/source failure. Losing
                # that information could encourage retrying a side effect.
                log.warning('Proxy TARGET detach failed while handling %s: %s',
                            type(error).__name__, cleanup_error)
        raise error

    def _transfer_error(self, exc, label, *, side_effect=False):
        if isinstance(exc, usb1.USBErrorNoDevice):
            self._fatal(ProxyDisconnected('Source USB device unplugged; TARGET disconnected'))
        if isinstance(exc, usb1.USBErrorTimeout) and side_effect:
            self._fatal(DeliveryUncertain(f'{label} timed out; delivery uncertain, not retried; TARGET disconnected'))
        self._fatal(ProxyDisconnected(f'{label} failed ({exc}); TARGET disconnected'))

    def _ep(self, address):
        return self.topology.get(self._configured_value, {}).get(address)

    def handle_bus_reset(self):
        self._demand.clear()
        self._configured_value = 0
        self.configuration = None
        self.address = 0
        self.backend.reset()
        try:
            self.real_device.configure(0)
        except DeliveryUncertain as exc:
            self._fatal(exc)
        except usb1.USBError as exc:
            self._transfer_error(exc, 'source unconfigure on reset', side_effect=True)
        self._record('bus_reset')

    def handle_vbus_change(self, present):
        if present:
            return
        self._demand.clear()
        self._configured_value = 0
        self.configuration = None
        self.address = 0
        try:
            self.real_device.configure(0)
        except DeliveryUncertain as exc:
            self._fatal(exc)
        except usb1.USBError as exc:
            self._transfer_error(exc, 'source unconfigure on TARGET VBUS loss', side_effect=True)
        self._record('target_vbus_lost')

    def handle_buffer_available(self, ep_num):
        # A free buffer alone is not evidence of a host IN request.
        pass

    def handle_nak(self, ep_num):
        if self._ep(ep_num | 128):
            self._demand[ep_num] = None

    def service_proxy(self):
        if self._closed:
            return
        now = time.monotonic()
        if now >= self._next_presence:
            self._next_presence = now + 0.25
            check = getattr(self.real_device, 'check_present', None)
            if check:
                try:
                    check()
                    self._presence_timeouts = 0
                except usb1.USBErrorTimeout:
                    self._presence_timeouts += 1
                    if self._presence_timeouts >= 3:
                        self._fatal(ProxyDisconnected('Source presence timed out three times; TARGET disconnected'))
                except usb1.USBError as exc:
                    self._transfer_error(exc, 'source presence check')
        if not self.configuration or not self._demand or self.backend.suspended:
            return
        now = time.monotonic()
        if now < self._next_poll:
            return
        self._next_poll = now + self.poll_interval
        ep, _ = self._demand.popitem(last=False)
        self._demand[ep] = None
        if self.backend.endpoint_busy(ep) or self.backend.endpoint_halted(ep | 128):
            return
        target_ep = ep
        for filt in self.filter_list:
            target_ep = filt.filter_in_token(target_ep)
            if target_ep is None:
                return
        info = self._ep(target_ep | 128)
        if info is None:
            self._fatal(ProxyDescriptorError('Filter selected an unconfigured IN endpoint'))
        try:
            data = bytes(self.real_device.read(info.address, info.max_packet_size, self.read_timeout_ms))
        except usb1.USBErrorTimeout:
            # Keep the demand: HAL only reports the first NAK until a packet is sent.
            return
        except usb1.USBErrorPipe:
            self.backend.stall_endpoint(ep, USBDirection.IN)
            self._demand.pop(ep, None)
            self._record('stall', endpoint=ep | 128)
            return
        except usb1.USBError as exc:
            self._transfer_error(exc, 'IN read')
        out_ep = ep
        for filt in self.filter_list:
            out_ep, data = filt.filter_in(out_ep, data)
        if data is None or out_ep is None:
            return
        target = self._ep(out_ep | 128)
        if target is None or len(data) > target.max_packet_size:
            self._fatal(ProxyDescriptorError('Filtered IN packet exceeds a configured endpoint packet size'))
        if self.backend.endpoint_busy(out_ep):
            self._fatal(ProxyDescriptorError('Filter redirected data to a busy endpoint'))
        self.backend.send_on_endpoint(out_ep, bytes(data), blocking=False)
        # Redirecting a packet does not satisfy the original endpoint's host
        # poll. Its HAL NAK latch remains set until that endpoint sends data.
        if out_ep == ep:
            self._demand.pop(ep, None)
        self._record('in', endpoint=out_ep | 128, length=len(data), data=bytes(data).hex())

    def handle_data_available(self, ep_num, data):
        original_ep = ep_num
        info = self._ep(ep_num)
        if info is None:
            self._fatal(ProxyDescriptorError('OUT event for an unconfigured endpoint'))
        data = bytes(data)
        for filt in self.filter_list:
            ep_num, data = filt.filter_out(ep_num, data)
        if ep_num is None or data is None:
            return
        info = self._ep(ep_num)
        if info is None or len(data) > info.max_packet_size:
            self._fatal(ProxyDescriptorError('Filtered OUT packet exceeds a configured endpoint packet size'))
        try:
            count = self.real_device.write(ep_num, bytes(data), self.io_timeout_ms)
            if count != len(data):
                self._fatal(DeliveryUncertain('Partial OUT write; not retried; TARGET disconnected'))
        except usb1.USBErrorPipe:
            stalled = True
            for filt in self.filter_list:
                ep_num, data, stalled = filt.handle_out_stall(ep_num, data, stalled)
            if stalled:
                self.backend.stall_endpoint(original_ep, USBDirection.OUT)
            return
        except usb1.USBError as exc:
            self._transfer_error(exc, 'OUT write', side_effect=True)
        self._record('out', endpoint=original_ep, length=len(data), data=bytes(data).hex())

    def _configured(self, request):
        value = request.value
        if request.index or request.length or value not in (0, *self.configurations):
            request.stall(); return
        try:
            self.real_device.configure(value)
        except DeliveryUncertain as exc:
            self._fatal(exc)
        except usb1.USBError as exc:
            self._transfer_error(exc, 'SET_CONFIGURATION', side_effect=True)
        self._demand.clear()
        config = self.configurations.get(value)
        # Real-side configuration already changed. A newer target SETUP/reset can
        # cancel its status/guard; fail closed rather than keep mismatched sides.
        from .backend import TransferCancelled
        try:
            request.acknowledge()
            self.backend.configured(config)
        except TransferCancelled as exc:
            self._fatal(ProxyDisconnected('Target cancelled configuration after source changed; restart proxy'))
        self._configured_value = value
        self.configuration = config
        self._record('configuration', value=value)

    def handle_request(self, request):
        self._record('setup', request_type=request.request_type, number=request.number,
                     value=request.value, index=request.index, length=request.length)
        if request.length > MAX_CONTROL:
            request.stall(); return
        bm, number = request.request_type, request.number
        if bm == 0 and number == 5:  # SET_ADDRESS belongs to TARGET, not the source USB host.
            if request.value > 127 or request.index or request.length:
                request.stall(); return
            request.acknowledge(blocking=True)
            self.set_address(request.value)
            return
        if bm == 0 and number == 9:
            self._configured(request); return
        if bm == 0x80 and number == 8:
            if request.value or request.index or request.length != 1:
                request.stall(); return
            request.reply(bytes([self._configured_value])); return
        if bm == 0x81 and number == 10:
            if request.value or request.length != 1 or not self.configuration or request.index not in self.configuration.active_interfaces:
                request.stall(); return
            request.reply(b'\0'); return
        if bm == 1 and number == 11:
            # A device with a single alternate is permitted to STALL SET_INTERFACE.
            request.stall(); return
        if number == 0 and bm in (0x80, 0x81, 0x82):
            if request.value or request.length != 2:
                request.stall(); return
            if bm == 0x80 and request.index == 0:
                request.reply(b'\x01\0'); return
            if bm == 0x81 and self.configuration and request.index in self.configuration.active_interfaces:
                request.reply(b'\0\0'); return
            if bm == 0x82 and (request.index in (0, 128) or self._ep(request.index)):
                request.reply(bytes([int(self.backend.endpoint_halted(request.index)), 0])); return
            request.stall(); return
        if bm == 0 and number in (1, 3):  # no remote wake or TEST_MODE
            if number == 1 and request.value == 1 and not request.index and not request.length:
                request.acknowledge(); return
            request.stall(); return
        if bm == 2 and number in (1, 3):
            address = request.index
            if request.value or request.length or self._ep(address) is None:
                request.stall(); return
            try:
                if number == 1:
                    self.real_device.clear_halt(address)
                    self.backend.clear_halt(address & 15, USBDirection.IN if address & 128 else USBDirection.OUT)
                else:
                    self.real_device.control_write(bm, number, 0, address, b'', self.io_timeout_ms)
                    self.backend.stall_endpoint(address & 15, USBDirection.IN if address & 128 else USBDirection.OUT)
                if address & 128:
                    self._demand.pop(address & 15, None)
            except usb1.USBErrorPipe:
                request.stall(); return
            except usb1.USBError as exc:
                self._transfer_error(exc, 'endpoint feature', side_effect=True)
            request.acknowledge(); return
        if bm == 0x80 and number == 6:
            kind, index = request.value >> 8, request.value & 255
            if kind == 1 and index == 0 and request.index == 0:
                request.reply(self.snapshot.device_descriptor[:request.length]); return
            if kind == 2 and index < len(self.config_blobs) and request.index == 0:
                request.reply(self.config_blobs[index][:request.length]); return
            if kind in (1, 2, 6, 7):  # qualifiers/other-speed are not meaningful on this full-speed-only proxy.
                request.stall(); return
        if request.type == 0 and number in (5, 9, 11):
            request.stall(); return
        self._forward_control(request)

    def _forward_control(self, original):
        request = original
        if request.direction == USBDirection.IN:
            stalled = False
            for filt in self.filter_list:
                request, stalled = filt.filter_control_in_setup(request, stalled)
            if stalled:
                original.stall(); return
            if request is None:
                return
            try:
                data = bytes(self.real_device.control_read(request.request_type, request.number,
                    request.value, request.index, min(request.length, MAX_CONTROL), self.io_timeout_ms))
            except usb1.USBErrorPipe:
                data, stalled = b'', True
            except usb1.USBErrorTimeout:
                original.stall(); return
            except usb1.USBError as exc:
                self._transfer_error(exc, 'control IN')
            for filt in self.filter_list:
                request, data, stalled = filt.filter_control_in(request, data, stalled)
            if stalled:
                original.stall()
            elif data is not None:
                original.reply(bytes(data)[:original.length])
        else:
            data = bytes(request.data)
            for filt in self.filter_list:
                request, data = filt.filter_control_out(request, data)
            if request is None or data is None:
                # Upstream filter contract: the filter absorbed this request;
                # it may already have acknowledged/stalled it itself.
                return
            try:
                count = self.real_device.control_write(request.request_type, request.number,
                    request.value, request.index, bytes(data), self.io_timeout_ms)
                if count != len(data):
                    self._fatal(DeliveryUncertain('Partial control OUT write; not retried'))
            except usb1.USBErrorPipe:
                stalled = True
                for filt in self.filter_list:
                    request, data, stalled = filt.handle_out_request_stall(request, data, stalled)
                if stalled:
                    original.stall(); return
            except usb1.USBError as exc:
                self._transfer_error(exc, 'control OUT', side_effect=True)
            original.acknowledge()
