#!/usr/bin/env python3
"""USB GPS receiver emulation (CDC-ACM + NMEA 0183) for FD21C RevC4.6.

Run: fd21c-run --port PORT examples/gps_nmea.py

Presents as a CDC-ACM serial port streaming $GPRMC/$GPGGA at a configurable
rate, with configurable position and an optional constant-velocity trajectory.

Scope truth: a USB serial GPS is NOT a system location source on Android or
Windows. It feeds NMEA to whatever application opens the port; it cannot spoof
the OS location provider (that needs mock-location privileges / a GNSS HAL).
"""

import asyncio
import math
import os
import random
import struct
import time

from facedancer import (USBDevice, USBConfiguration, USBInterface, USBEndpoint,
                        USBDescriptor, USBDirection, USBTransferType, DeviceSpeed,
                        class_request_handler, to_this_interface,
                        use_inner_classes_automatically, main)


NOTIFY_EP_IN = 1
DATA_EP_IN = 2
DATA_EP_OUT = 2


def nmea(body):
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return f"${body}*{checksum:02X}\r\n".encode("ascii")


def dm(value, is_lat):
    hemisphere = ("N" if value >= 0 else "S") if is_lat else ("E" if value >= 0 else "W")
    value = abs(value)
    degrees = int(value)
    minutes = (value - degrees) * 60
    width = 2 if is_lat else 3
    return f"{degrees:0{width}d}{minutes:07.4f}{hemisphere}"


def sentences(lat, lon, alt, speed_kn, course, now=None):
    now = now or time.gmtime()
    stamp = time.strftime("%H%M%S.00", now)
    date = time.strftime("%d%m%y", now)
    rmc = (f"GPRMC,{stamp},A,{dm(lat, True)},{dm(lon, False)},{speed_kn:05.1f},"
           f"{course:05.1f},{date},,,A")
    gga = (f"GPGGA,{stamp},{dm(lat, True)},{dm(lon, False)},1,08,1.0,{alt:.1f},M,"
           f"0.0,M,,")
    return [nmea(rmc), nmea(gga)]


def fuzz_corpus(seed=0):
    """Malformed/edge NMEA for host-parser testing (gpsd, locationd, GNSS HAL,
    serial terminal apps). Deterministic per seed so a crash is replayable."""

    rng = random.Random(seed)
    good = sentences(31.2304, 121.4737, 10, 5.5, 90)[0]
    body, cs = good[1:-2].split(b"*")
    out = [
        b"$" + body + b"*00\r\n",                      # wrong checksum
        good[:20] + b"\r\n",                           # truncated mid-field
        good.replace(b"3113.8240N", b"9999.9999N"),    # latitude out of range
        good.replace(b"12128.4220E", b"19999.9999E"),  # longitude out of range
        good.replace(b",A,", b",,,,,,,,,A,"),          # field count inflation
        b"$GPRMC\r\n",                                 # empty body
        b"$\r\n",                                      # bare delimiter
        good[:-2] + b"\r\n$GPGGA,inject\r\n",          # CRLF / sentence injection
        good.replace(b"GPRMC", b"GPXXX"),              # unknown sentence id
        b"$GPRMC," + b"9" * 120 + b"*00\r\n",          # beyond 82-char NMEA limit
        bytes([0xFF, 0xFE]) + good[2:],                # invalid UTF-8/ASCII
        good * 64,                                     # burst: parser buffering
    ]
    out.append(bytes(rng.randbytes(48)))               # random garbage
    return out


@use_inner_classes_automatically
class FDGps(USBDevice):
    vendor_id = 0x1209
    product_id = 0x0004
    manufacturer_string = "FD21C laboratory"
    product_string = "FD21C RevC4.6 GPS (NMEA)"
    serial_number_string = "FD21C-C46-GPS"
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

            line_coding = struct.pack("<IBBB", 9600, 0, 0, 8)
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
                    # A real receiver would accept configuration commands here.
                    pass


def attach_nmea_pump(device):
    def pump():
        backend = device.backend
        if (device.configuration is None or backend is None or backend.suspended
                or (0x80 | DATA_EP_IN) not in backend.configured_endpoints
                or backend.endpoint_busy(DATA_EP_IN)
                or backend.endpoint_halted(0x80 | DATA_EP_IN)
                or not device.nmea_queue):
            return
        device.send(DATA_EP_IN, device.nmea_queue.pop(0), blocking=False)

    device.service_proxy = pump
    device.handle_data_requested = lambda endpoint: pump()


async def gps_behaviour(device):
    lat = float(os.environ.get("FD21C_GPS_LAT", "31.2304"))
    lon = float(os.environ.get("FD21C_GPS_LON", "121.4737"))
    alt = float(os.environ.get("FD21C_GPS_ALT", "10"))
    speed = float(os.environ.get("FD21C_GPS_SPEED_KN", "0"))
    course = float(os.environ.get("FD21C_GPS_COURSE", "0"))
    rate = float(os.environ.get("FD21C_GPS_RATE_HZ", "1"))
    trajectory = os.environ.get("FD21C_GPS_TRAJECTORY", "0") == "1"
    mode = os.environ.get("FD21C_GPS_MODE", "clean")
    if mode == "fuzz":
        corpus = fuzz_corpus(int(os.environ.get("FD21C_GPS_SEED", "0")))
    device.nmea_queue = []

    while getattr(device, "configuration", None) is None:
        await asyncio.sleep(0.1)
    print(f"[GPS] CDC-ACM 已枚举，开始以 {rate:.1f}Hz 发送 NMEA (lat={lat:.4f}, lon={lon:.4f}, mode={mode})", flush=True)

    period = 1.0 / max(0.1, rate)
    index = 0
    while True:
        if mode == "fuzz":
            device.nmea_queue.append(corpus[index % len(corpus)])
            index += 1
        else:
            if trajectory and speed > 0:
                metres = speed * 0.514444 * period
                lat += metres * math.cos(math.radians(course)) / 111320.0
                lon += metres * math.sin(math.radians(course)) / (111320.0 * math.cos(math.radians(lat)))
            for sentence in sentences(lat, lon, alt, speed, course):
                device.nmea_queue.append(sentence)
        del device.nmea_queue[:-16]  # never backlog more than 8 fixes
        if callable(getattr(device, "service_proxy", None)):
            device.service_proxy()
        await asyncio.sleep(period)


if __name__ == "__main__":
    emulated = FDGps()
    attach_nmea_pump(emulated)
    main(emulated, gps_behaviour(emulated))
