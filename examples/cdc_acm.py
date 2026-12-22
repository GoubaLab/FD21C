#!/usr/bin/env python3
"""Standard USB CDC-ACM virtual serial loopback device for FD21C RevC4.6.

Run: fd21c-run --port PORT examples/cdc_acm.py

Enumerates as a standard CDC-ACM serial port (VID 1209 / PID 0005), handles
standard ACM class requests (SET/GET_LINE_CODING, SET_CONTROL_LINE_STATE,
SEND_BREAK), and echoes any bytes written by the host back on Bulk IN.
Also serves as the clean CDC base device for Fuzz Workbench and host_scan.
"""

import struct

from facedancer import (USBDevice, USBConfiguration, USBInterface, USBEndpoint,
                        USBDescriptor, USBDirection, USBTransferType, DeviceSpeed,
                        class_request_handler, to_this_interface,
                        use_inner_classes_automatically, main)


NOTIFY_EP_IN = 1
DATA_EP_IN = 2
DATA_EP_OUT = 2


@use_inner_classes_automatically
class FDCdcAcm(USBDevice):
    vendor_id = 0x1209
    product_id = 0x0005
    manufacturer_string = "FD21C laboratory"
    product_string = "FD21C RevC4.6 CDC-ACM Serial"
    serial_number_string = "FD21C-C46-CDC"
    device_speed = DeviceSpeed.FULL
    device_class = 0x02

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True
        supports_remote_wakeup = False
        max_power = 2

        class ControlInterface(USBInterface):
            number = 0
            class_number = 0x02
            subclass_number = 0x02  # ACM
            protocol_number = 0x01  # AT commands (v25ter)

            class Header(USBDescriptor):
                type_number = 0x24
                number = 0
                include_in_config = True
                raw = bytes.fromhex("05 24 00 10 01")

            class CallManagement(USBDescriptor):
                type_number = 0x24
                number = 1
                include_in_config = True
                raw = bytes.fromhex("05 24 01 00 01")

            class ACM(USBDescriptor):
                type_number = 0x24
                number = 2
                include_in_config = True
                raw = bytes.fromhex("04 24 02 02")

            class Union(USBDescriptor):
                type_number = 0x24
                number = 3
                include_in_config = True
                raw = bytes.fromhex("05 24 06 00 01")

            line_coding = struct.pack("<IBBB", 115200, 0, 0, 8)
            control_line_state = 0

            @class_request_handler(number=0x20, direction=USBDirection.OUT)
            @to_this_interface
            def handle_set_line_coding(self, request):
                if len(request.data) == 7:
                    self.line_coding = bytes(request.data)
                request.acknowledge()

            @class_request_handler(number=0x21, direction=USBDirection.IN)
            @to_this_interface
            def handle_get_line_coding(self, request):
                request.reply(self.line_coding[:request.length])

            @class_request_handler(number=0x22, direction=USBDirection.OUT)
            @to_this_interface
            def handle_set_control_line_state(self, request):
                self.control_line_state = request.value
                request.acknowledge()

            @class_request_handler(number=0x23, direction=USBDirection.OUT)
            @to_this_interface
            def handle_send_break(self, request):
                request.acknowledge()

            class NotifyEndpoint(USBEndpoint):
                number = NOTIFY_EP_IN
                direction = USBDirection.IN
                transfer_type = USBTransferType.INTERRUPT
                max_packet_size = 8
                interval = 16

        class DataInterface(USBInterface):
            number = 1
            class_number = 0x0A
            subclass_number = 0
            protocol_number = 0

            class InEndpoint(USBEndpoint):
                number = DATA_EP_IN
                direction = USBDirection.IN
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

            class OutEndpoint(USBEndpoint):
                number = DATA_EP_OUT
                direction = USBDirection.OUT
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

                def handle_data_received(self, data):
                    device = self.get_device()
                    queue = getattr(device, "tx_queue", None)
                    if queue is not None and data:
                        queue.append(bytes(data))
                        del queue[:-32]
                        if callable(getattr(device, "service_proxy", None)):
                            device.service_proxy()


def attach_loopback_pump(device):
    device.tx_queue = []

    def pump():
        backend = device.backend
        if (device.configuration is None or backend is None or backend.suspended
                or (0x80 | DATA_EP_IN) not in backend.configured_endpoints
                or backend.endpoint_busy(DATA_EP_IN)
                or backend.endpoint_halted(0x80 | DATA_EP_IN)
                or not device.tx_queue):
            return
        device.send(DATA_EP_IN, device.tx_queue.pop(0), blocking=False)

    device.service_proxy = pump
    device.handle_data_requested = lambda endpoint: pump()


if __name__ == "__main__":
    emulated = FDCdcAcm()
    attach_loopback_pump(emulated)
    main(emulated)
