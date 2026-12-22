#!/usr/bin/env python3
"""Full-speed composite bulk + vendor-defined HID loopback, for FD21C.

Run: fd21c-run --port PORT examples/composite_hid_bulk.py
The HID usage page is vendor-defined: this does not generate keyboard/mouse
input. Prototype VID/PID are lab identifiers, not a production allocation.
"""
import time

from facedancer import (
    USBDevice, USBConfiguration, USBInterface, USBEndpoint, USBDescriptor,
    USBDirection, USBTransferType, DeviceSpeed, use_inner_classes_automatically,
    class_request_handler, standard_request_handler, to_this_interface, to_any_endpoint, to_device, main,
)

REPORT_BYTES = 64
# One 64-byte Input and one 64-byte Output; no Report ID and no Feature report.
HID_REPORT_DESCRIPTOR = bytes.fromhex(
    "06 00 ff 09 01 a1 01 15 00 26 ff 00 75 08 95 40 "
    "09 01 81 02 09 02 91 02 c0"
)
HID_DESCRIPTOR = bytes.fromhex("09 21 11 01 00 01 22") + len(HID_REPORT_DESCRIPTOR).to_bytes(2, "little")


@use_inner_classes_automatically
class FD21CComposite(USBDevice):
    vendor_id = 0x1209
    product_id = 0x0001
    manufacturer_string = "FD21C laboratory"
    product_string = "FD21C bulk and vendor HID loopback"
    serial_number_string = "FD21C-C46-COMPOSITE"
    device_speed = DeviceSpeed.FULL
    device_class = 0
    manages_endpoint_halt = True

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True
        supports_remote_wakeup = False
        max_power = 2

        class BulkInterface(USBInterface):
            number = 0
            class_number = 0xFF
            interface_string = "Bulk loopback"

            class In(USBEndpoint):
                number = 1
                direction = USBDirection.IN
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

            class Out(USBEndpoint):
                number = 1
                direction = USBDirection.OUT
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

                def handle_data_received(self, data):
                    device = self.get_device()
                    if device.backend.endpoint_halted(0x81):
                        # No echo can be delivered while IN is halted. Stop this
                        # OUT endpoint too; the HID interface remains usable.
                        device.backend.stall_endpoint(1, USBDirection.OUT)
                    else:
                        device.send(1, bytes(data), blocking=False)

        class HIDInterface(USBInterface):
            number = 1
            class_number = 3
            subclass_number = 0  # Non-boot HID: GET/SET_PROTOCOL intentionally STALL.
            protocol_number = 0
            interface_string = "Vendor HID loopback"

            class Descriptor(USBDescriptor):
                type_number = 0x21
                number = 0
                include_in_config = True
                raw = HID_DESCRIPTOR

            class In(USBEndpoint):
                number = 2
                direction = USBDirection.IN
                transfer_type = USBTransferType.INTERRUPT
                max_packet_size = REPORT_BYTES
                interval = 1

            class Out(USBEndpoint):
                number = 2
                direction = USBDirection.OUT
                transfer_type = USBTransferType.INTERRUPT
                max_packet_size = REPORT_BYTES
                interval = 1

                def handle_data_received(self, data):
                    device = self.get_device()
                    if len(data) != REPORT_BYTES:
                        device.backend.stall_endpoint(2, USBDirection.OUT)
                        return
                    device.accept_report(bytes(data))

            def valid_interface(self, request):
                return request.index == 1 and self.get_device().configuration is not None

            @standard_request_handler(number=6, direction=USBDirection.IN)
            @to_this_interface
            def handle_get_descriptor_request(self, request):
                # HID descriptors can be queried before SET_CONFIGURATION.
                descriptors = {0x2100: HID_DESCRIPTOR, 0x2200: HID_REPORT_DESCRIPTOR}
                if request.index != 1 or not request.length or request.value not in descriptors:
                    request.stall()
                else:
                    request.reply(descriptors[request.value])

            @class_request_handler(number=1, direction=USBDirection.IN)
            @to_this_interface
            def get_report(self, request):
                device = self.get_device()
                if not self.valid_interface(request) or not request.length or request.value not in (0x0100, 0x0200):
                    request.stall()
                else:
                    request.reply(device.input_report if request.value == 0x0100 else device.output_report)

            @class_request_handler(number=9, direction=USBDirection.OUT)
            @to_this_interface
            def set_report(self, request):
                if (not self.valid_interface(request) or request.value != 0x0200 or
                        request.length != REPORT_BYTES or len(request.data) != REPORT_BYTES):
                    request.stall()
                else:
                    self.get_device().accept_report(bytes(request.data))
                    request.ack()

            @class_request_handler(number=2, direction=USBDirection.IN)
            @to_this_interface
            def get_idle(self, request):
                if not self.valid_interface(request) or request.value or request.length != 1:
                    request.stall()
                else:
                    request.reply(bytes([self.get_device().idle_rate]))

            @class_request_handler(number=10, direction=USBDirection.OUT)
            @to_this_interface
            def set_idle(self, request):
                if not self.valid_interface(request) or request.value & 0xFF or request.length:
                    request.stall()
                else:
                    device = self.get_device()
                    device.idle_rate = request.value >> 8  # Units of 4ms, zero=change only.
                    device.idle_deadline = time.monotonic() + device.idle_rate * 0.004
                    request.ack()

    @standard_request_handler(number=9, direction=USBDirection.OUT)
    @to_device
    def handle_set_configuration_request(self, request):
        if request.index or request.length or request.value not in (0, 1):
            request.stall()
            return
        self.reset_reports()
        self.configuration = self.configurations[1] if request.value else None
        if self.configuration:
            self.configuration.active_interfaces = {
                interface.number: interface for interface in self.configuration.get_interfaces()
                if interface.alternate == 0
            }
        request.ack()
        self.backend.configured(self.configuration)

    @standard_request_handler(number=0, direction=USBDirection.IN)
    @to_any_endpoint
    def endpoint_status(self, request):
        allowed = {0, 0x80, *self.backend.configured_endpoints}
        if request.value or request.length != 2 or request.index not in allowed:
            request.stall()
        else:
            request.reply(bytes([int(self.backend.endpoint_halted(request.index)), 0]))

    def endpoint_feature_valid(self, request):
        return (self.configuration is not None and request.index in self.backend.configured_endpoints
                and request.value == 0 and request.length == 0)

    @standard_request_handler(number=3, direction=USBDirection.OUT)
    @to_any_endpoint
    def set_endpoint_halt(self, request):
        if not self.endpoint_feature_valid(request):
            request.stall()
        else:
            direction = USBDirection.IN if request.index & 0x80 else USBDirection.OUT
            self.backend.stall_endpoint(request.index & 15, direction)
            request.ack()

    @standard_request_handler(number=1, direction=USBDirection.OUT)
    @to_any_endpoint
    def clear_endpoint_halt(self, request):
        if not self.endpoint_feature_valid(request):
            request.stall()
        else:
            direction = USBDirection.IN if request.index & 0x80 else USBDirection.OUT
            self.backend.clear_halt(request.index & 15, direction)
            request.ack()

    def __post_init__(self):
        super().__post_init__()
        self.reset_reports()

    def reset_reports(self):
        self.input_report = bytes(REPORT_BYTES)
        self.output_report = bytes(REPORT_BYTES)
        self.idle_rate = 0
        self.idle_deadline = 0.0
        self.report_pending = False

    def accept_report(self, report):
        self.output_report = self.input_report = report
        # A HID report describes current state. If the host stops consuming IN,
        # retain only the latest report instead of growing an unbounded backlog.
        self.report_pending = True
        self.service_proxy()

    def handle_bus_reset(self):
        self.reset_reports()
        super().handle_bus_reset()

    def handle_vbus_change(self, present):
        if not present:
            self.reset_reports()

    def handle_buffer_empty(self, endpoint):
        if endpoint.number == 2:
            # The backend delivers this after IN completion, not on queueing.
            self.idle_deadline = time.monotonic() + self.idle_rate * 0.004
        super().handle_buffer_empty(endpoint)

    def service_proxy(self):
        """FD21C's periodic service hook, also used by USBProxy.

        Report timing is host scheduled and best effort, not a real-time or
        1ms-latency guarantee. No timer packet may overtake queued echo data.
        """
        if (self.configuration is None or self.backend.suspended or
                self.backend.endpoint_busy(2) or self.backend.endpoint_halted(0x82)):
            return
        if self.report_pending or (self.idle_rate and time.monotonic() >= self.idle_deadline):
            self.report_pending = False
            self.idle_deadline = time.monotonic() + self.idle_rate * 0.004
            self.send(2, self.input_report, blocking=False)


if __name__ == "__main__":
    main(FD21CComposite)
