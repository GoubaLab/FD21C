"""Explicit-device full-speed USBProxy launcher and instance-owned libusb I/O."""
import argparse
from contextlib import ExitStack
import json
import logging
from pathlib import Path
import signal
import sys
import time

import usb1
from .client import SESSION_BAUDS
from .telemetry import JsonlTrace, NullTrace, trace_session, validate_max_bytes, DEFAULT_MAX_BYTES

from .proxy_device import DeviceSnapshot, FD21CProxyDevice, ProxyDescriptorError, DeliveryUncertain, inspect_snapshot, MAX_DESCRIPTOR

log = logging.getLogger(__name__)


def _read_serial(handle, descriptor):
    index = descriptor[16]
    if not index:
        return None
    languages = bytes(handle.controlRead(0x80, 6, 0x0300, 0, 255, timeout=100))
    if len(languages) < 4 or languages[1] != 3:
        raise ProxyDescriptorError('Malformed USB language descriptor')
    language = int.from_bytes(languages[2:4], 'little')
    raw = bytes(handle.controlRead(0x80, 6, 0x0300 | index, language, 255, timeout=100))
    if len(raw) < 2 or raw[1] != 3 or raw[0] != len(raw) or len(raw) & 1:
        raise ProxyDescriptorError('Malformed USB serial string descriptor')
    return raw[2:].decode('utf-16-le', errors='strict')


def read_snapshot(device, handle, *, read_serial=False):
    if device.getDeviceSpeed() != usb1.SPEED_FULL:
        raise ProxyDescriptorError('Only a full-speed source device can be proxied')
    descriptor = bytes(handle.controlRead(0x80, 6, 0x0100, 0, 18, timeout=100))
    if len(descriptor) != 18 or not 1 <= descriptor[17] <= 8:
        raise ProxyDescriptorError('Expected a full 18-byte device descriptor and 1..8 configurations')
    configurations = []
    for index in range(descriptor[17]):
        header = bytes(handle.controlRead(0x80, 6, 0x0200 | index, 0, 9, timeout=100))
        if len(header) != 9 or header[:2] != b'\x09\x02':
            raise ProxyDescriptorError('Malformed configuration header')
        total = int.from_bytes(header[2:4], 'little')
        if not 9 <= total <= MAX_DESCRIPTOR:
            raise ProxyDescriptorError('Configuration descriptor exceeds the bounded 4096-byte limit')
        configurations.append(bytes(handle.controlRead(0x80, 6, 0x0200 | index, 0, total, timeout=100)))
    identity = {'vid': device.getVendorID(), 'pid': device.getProductID(),
                'bus': device.getBusNumber(), 'address': device.getDeviceAddress(),
                'serial': _read_serial(handle, descriptor) if read_serial else None}
    snapshot = DeviceSnapshot(descriptor, tuple(configurations), device.getDeviceSpeed(), identity)
    inspect_snapshot(snapshot)
    return snapshot


class RealUSBDevice:
    """Owns one source handle and restores only interfaces it detached itself."""
    def __init__(self, device, handle, snapshot, context=None):
        self.device, self.handle, self.snapshot, self.context = device, handle, snapshot, context
        self.configurations, _, self.topology = inspect_snapshot(snapshot)
        self.original_configuration = handle.getConfiguration()
        self.configuration = self.original_configuration
        self.claimed = set()
        self.detached = set()
        self.closed = False
        self._handover_started = False

    def _release(self):
        for number in sorted(self.claimed, reverse=True):
            try:
                self.handle.releaseInterface(number)
            except usb1.USBError:
                log.exception('Could not release source interface %s', number)
            self.claimed.discard(number)

    def _detach_current(self):
        config = self.configurations.get(self.configuration)
        if not config:
            return
        for number in config.active_interfaces:
            if number in self.detached:
                continue
            try:
                if self.handle.kernelDriverActive(number):
                    self.handle.detachKernelDriver(number)
                    self.detached.add(number)
            except usb1.USBErrorNotSupported:
                # Platform may require an appropriate user-space driver or elevated
                # USB access; claimInterface is still authoritative and may fail.
                pass

    def configure(self, value):
        try:
            self._configure(value)
        except usb1.USBError as exc:
            self._release()
            raise DeliveryUncertain('Source configuration/claim failed after handover began; restart proxy') from exc

    def _configure(self, value):
        if value not in (0, *self.configurations):
            raise ValueError('Unknown source configuration')
        self._handover_started = True
        self._detach_current()
        self._release()
        # libusb owns host-side configuration state; bypassing this with raw
        # SET_CONFIGURATION would leave interface claiming inconsistent.
        self.handle.setConfiguration(value)
        self.configuration = value
        config = self.configurations.get(value)
        if not config:
            return
        try:
            for number in config.active_interfaces:
                try:
                    if self.handle.kernelDriverActive(number):
                        self.handle.detachKernelDriver(number)
                        self.detached.add(number)
                except usb1.USBErrorNotSupported:
                    pass
                self.handle.claimInterface(number)
                self.claimed.add(number)
            # Reconfiguration of the target must not inherit stale source halt,
            # boot-protocol or idle state left by its former host/session.
            for endpoint in self.topology[value]:
                self.handle.clearHalt(endpoint)
            for number, interface in config.active_interfaces.items():
                if interface.class_number != 3:
                    continue
                if interface.subclass_number == 1:
                    self.control_write(0x21, 0x0B, 1, number, b'', 100)  # report protocol
                try:
                    self.control_write(0x21, 0x0A, 0, number, b'', 100)  # idle indefinite
                except usb1.USBErrorPipe:
                    log.info('Source HID interface %s does not implement SET_IDLE', number)
        except BaseException:
            self._release()
            raise

    def check_present(self):
        # Bounded non-mutating standard request also detects idle disconnection.
        self.handle.controlRead(0x80, 0, 0, 0, 2, timeout=10)

    def control_read(self, bm, number, value, index, length, timeout_ms):
        return self.handle.controlRead(bm, number, value, index, length, timeout=timeout_ms)

    def control_write(self, bm, number, value, index, data, timeout_ms):
        return self.handle.controlWrite(bm, number, value, index, data, timeout=timeout_ms)

    def _endpoint(self, address):
        endpoint = self.topology.get(self.configuration, {}).get(address)
        if endpoint is None or endpoint.interface not in self.claimed:
            raise ValueError('Source endpoint has not been claimed/configured')
        return endpoint

    def read(self, address, length, timeout_ms):
        endpoint = self._endpoint(address)
        method = self.handle.interruptRead if endpoint.transfer_type == 3 else self.handle.bulkRead
        return method(address, length, timeout=timeout_ms)

    def write(self, address, data, timeout_ms):
        endpoint = self._endpoint(address)
        method = self.handle.interruptWrite if endpoint.transfer_type == 3 else self.handle.bulkWrite
        return method(address, data, timeout=timeout_ms)

    def clear_halt(self, address):
        self._endpoint(address)
        self.handle.clearHalt(address)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self._release()
            if self._handover_started:
                try:
                    if self.handle.getConfiguration() != self.original_configuration:
                        self.handle.setConfiguration(self.original_configuration)
                except usb1.USBError:
                    log.warning('Could not restore original source configuration', exc_info=True)
            for number in sorted(self.detached):
                try:
                    self.handle.attachKernelDriver(number)
                except usb1.USBError:
                    log.warning('Could not reattach original kernel driver for interface %s', number, exc_info=True)
        finally:
            try:
                self.handle.close()
            finally:
                if self.context:
                    self.context.close()


def open_selected(*, vid, pid, serial=None, bus=None, address=None, context_factory=None):
    """Never pick the first arbitrary matching device; ambiguous selection fails."""
    if (bus is None) != (address is None):
        raise ValueError('--bus and --address must be specified together')
    context = (context_factory or usb1.USBContext)()
    selected = []
    try:
        context.open()
        candidates = [device for device in context.getDeviceList(skip_on_error=False)
                      if (device.getVendorID(), device.getProductID()) == (vid, pid)
                      and (bus is None or (device.getBusNumber(), device.getDeviceAddress()) == (bus, address))]
        if serial is None and len(candidates) != 1:
            raise ValueError(f'Expected exactly one {vid:04x}:{pid:04x}, found {len(candidates)}; use --serial or --bus/--address')
        for device in candidates:
            handle = device.open()
            try:
                matched_serial = None
                if serial is not None:
                    # Identity selection precedes capability admission. Another
                    # same-VID/PID device may be high-speed or have an unsupported
                    # topology and must not block the explicitly selected serial.
                    descriptor = bytes(handle.controlRead(0x80, 6, 0x0100, 0, 18, timeout=100))
                    if len(descriptor) != 18 or descriptor[:2] != b'\x12\x01':
                        raise ProxyDescriptorError('Malformed device descriptor while selecting USB serial')
                    matched_serial = _read_serial(handle, descriptor)
                    if matched_serial != serial:
                        handle.close()
                        continue
                snapshot = read_snapshot(device, handle)
                snapshot.identity['serial'] = matched_serial
                selected.append((device, handle, snapshot))
            except BaseException:
                handle.close()
                raise
        if len(selected) != 1:
            raise ValueError(f'Selection matched {len(selected)} source devices; require a unique device')
        device, handle, snapshot = selected[0]
        instance = RealUSBDevice(device, handle, snapshot, context)
        selected.clear()  # ownership passed to instance
        return instance
    except BaseException:
        for _, handle, _ in selected:
            handle.close()
        context.close()
        raise


def usb_id(text):
    try:
        value = int(text, 16)
    except ValueError as exc:
        raise argparse.ArgumentTypeError('USB IDs must be hexadecimal, e.g. 0x1234') from exc
    if not 0 <= value <= 0xFFFF:
        raise argparse.ArgumentTypeError('USB ID is outside 0000..ffff')
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description='Full-speed transfer-level USBProxy for FD21C RevC4.6')
    parser.add_argument('--port', help='Explicit CONTROL serial port; not needed for --dry-run')
    parser.add_argument('--baud', type=int, choices=SESSION_BAUDS, default=921600)
    parser.add_argument('--vid', type=usb_id, required=True)
    parser.add_argument('--pid', type=usb_id, required=True)
    parser.add_argument('--serial', help='Exact source USB serial string')
    parser.add_argument('--bus', type=int)
    parser.add_argument('--address', type=int)
    parser.add_argument('--dry-run', action='store_true', help='Read only selected USB descriptors; no claim/detach/serial connection')
    parser.add_argument('--log', type=Path, help='Append transfer-level JSONL events, including payload bytes')
    parser.add_argument('--request-log', type=Path, help='New bounded generic USB request JSONL log')
    parser.add_argument('--request-log-max-bytes', type=int, default=DEFAULT_MAX_BYTES)
    parser.add_argument('-v', '--verbose', action='store_true')
    args = parser.parse_args(argv)
    if not args.dry_run and not args.port:
        parser.error('--port is required unless --dry-run')
    if (args.bus is None) != (args.address is None):
        parser.error('--bus and --address are a pair')
    try:
        validate_max_bytes(args.request_log_max_bytes)
        if args.log and args.request_log and args.log.resolve() == args.request_log.resolve():
            raise ValueError('--log and --request-log must be different files')
    except ValueError as exc:
        parser.error(str(exc))
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format='%(levelname)s: %(message)s')
    source = proxy = backend = log_file = None
    old_signals = {}
    code = 0
    trace = NullTrace()
    trace_scope = ExitStack()
    try:
        if args.request_log:
            trace = trace_scope.enter_context(JsonlTrace(args.request_log, max_bytes=args.request_log_max_bytes))
        trace_scope.enter_context(trace_session(trace))
        trace.emit('proxy_start', port=args.port, requested_baud=args.baud,
                   vid=args.vid, pid=args.pid, dry_run=args.dry_run)
        # Signals unwind the same finally block that restores source ownership.
        def stopped(signum, frame):
            raise KeyboardInterrupt
        for name in ('SIGTERM', 'SIGBREAK'):
            number = getattr(signal, name, None)
            if number is not None:
                old_signals[number] = signal.signal(number, stopped)
        source = open_selected(vid=args.vid, pid=args.pid, serial=args.serial, bus=args.bus, address=args.address)
        if args.log:
            log_file = args.log.open('a', encoding='utf-8')
        def record(event):
            if log_file:
                log_file.write(json.dumps({'time_monotonic': time.monotonic(), **event}, ensure_ascii=False) + '\n')
                log_file.flush()
        proxy = FD21CProxyDevice(source, logger=record)
        print(json.dumps(proxy.summary(), indent=2, ensure_ascii=False), flush=True)
        if not args.dry_run:
            from .backend import FD21CBackend
            backend = FD21CBackend(port=args.port, baud=args.baud)
            proxy.backend = backend
            proxy.connect()
            log.info('Proxy active. Source on CONTROL computer; FD21C TARGET to target host. Ctrl+C stops.')
            while True:
                backend.service_irqs()
                time.sleep(0.001)
    except KeyboardInterrupt:
        trace.emit('proxy_interrupted')
        code = 130
    except Exception as exc:
        trace.emit('proxy_error', error_type=type(exc).__name__, message=str(exc))
        log.error('%s: %s', type(exc).__name__, exc)
        if args.verbose:
            log.exception('Proxy failed')
        code = 1
    finally:
        for obj in (proxy, backend, source):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    log.exception('Proxy cleanup failed')
                    code = 1
        try:
            if log_file:
                log_file.close()
        finally:
            try:
                for number, previous in old_signals.items():
                    signal.signal(number, previous)
            finally:
                trace.emit('proxy_end', exit_code=code)
                trace_scope.close()
    return code


if __name__ == '__main__':
    raise SystemExit(main())
