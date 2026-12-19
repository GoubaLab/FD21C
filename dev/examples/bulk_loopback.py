#!/usr/bin/env python3
"""Safe lab device: EP1 OUT -> EP1 IN echo; no keyboard or storage emulation.

VID/PID are the same prototype identifiers used by upstream's minimal example.
They are laboratory identifiers here, not an assigned production USB identity.
Run: fd21c-run --port PORT bulk_loopback.py
"""

from facedancer import (USBDevice, USBConfiguration, USBInterface, USBEndpoint,
                        USBDirection, USBTransferType, DeviceSpeed,
                        use_inner_classes_automatically, vendor_request_handler,
                        to_device, main)


@use_inner_classes_automatically
class FD21CLoopback(USBDevice):
    vendor_id = 0x1209
    product_id = 0x0001
    manufacturer_string = "FD21C laboratory"
    product_string = "FD21C RevC4.6 bulk loopback"
    serial_number_string = "FD21C-C46-LOOPBACK"
    device_speed = DeviceSpeed.FULL

    class Configuration(USBConfiguration):
        self_powered = True
        supports_remote_wakeup = False
        max_power = 2  # TARGET VBUS detector only; 2 mA budget awaits board measurement.

        class Interface(USBInterface):
            class_number = 0xFF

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
                    self.get_device().send(1, bytes(data))

    @vendor_request_handler(number=0x40, direction=USBDirection.IN)
    @to_device
    def identify(self, request):
        request.reply(b"FD21C RevC4.6 / Facedancer / full-speed")

    @vendor_request_handler(number=0x41, direction=USBDirection.OUT)
    @to_device
    def save_control_data(self, request):
        self.last_control_data = bytes(request.data)
        request.ack()

    @vendor_request_handler(number=0x42, direction=USBDirection.IN)
    @to_device
    def read_control_data(self, request):
        request.reply(getattr(self, "last_control_data", b""))


if __name__ == "__main__":
    main(FD21CLoopback)
