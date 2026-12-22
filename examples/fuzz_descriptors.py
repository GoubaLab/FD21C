#!/usr/bin/env python3
"""Device-side USB descriptor fuzzer for FD21C RevC4.6.

Run: fd21c-run --port PORT --log fuzz.jsonl examples/fuzz_descriptors.py

Scope note: the original Facedancer21 could also fuzz *devices* by acting as
a USB host through the MAX3421E. RevC4.6 removed that chip and wires TARGET
straight to the MCU's OTG_FS as a device-only port (no VBUS sourcing, PA9/PA10
unconnected), so host-mode fuzzing is not possible on this board. What this
script does is the other direction: present mutated device/configuration
descriptors to whatever host sits on TARGET and record how far the host gets.

The host is expected to re-enumerate after every connect(), so each mutation
is one independent trial. Outcome is reported as JSON lines on stdout.
"""

import asyncio
import json
import os
import struct
import time

from facedancer import (USBDevice, USBConfiguration, USBInterface, USBEndpoint,
                        USBDirection, USBTransferType, DeviceSpeed,
                        use_inner_classes_automatically, main)
from facedancer.errors import EndEmulation

SETTLE_SECONDS = 2.0
GAP_SECONDS = 0.8


class TolerantConfigurations(dict):
    """Serve the same configuration for any requested index.

    A fuzzed device descriptor may advertise more configurations than exist;
    the framework then indexes past the real mapping and would raise KeyError
    inside its event loop, killing the whole run. Returning the base object
    keeps the trial observable instead.
    """

    def __init__(self, base, fallback):
        super().__init__(base)
        self._fallback = fallback

    def __missing__(self, key):
        return self._fallback


@use_inner_classes_automatically
class FuzzBase(USBDevice):
    vendor_id = 0x1209
    product_id = 0x0001
    manufacturer_string = "FD21C fuzz"
    product_string = "FD21C RevC4.6 descriptor fuzz"
    serial_number_string = "FD21C-C46-FUZZ"
    device_speed = DeviceSpeed.FULL

    class Configuration(USBConfiguration):
        number = 1
        self_powered = True
        supports_remote_wakeup = False
        max_power = 2

        class Interface(USBInterface):
            number = 0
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


def patch_device_descriptor(raw, field_offset, value):
    data = bytearray(raw)
    data[field_offset] = value & 0xFF
    return bytes(data)


def patch_word(raw, offset, value):
    data = bytearray(raw)
    struct.pack_into("<H", data, offset, value & 0xFFFF)
    return bytes(data)


def endpoint_offsets(config_desc):
    """Offsets of endpoint descriptors, walked by bLength.

    Pattern-matching bytes cannot tell an endpoint descriptor from payload that
    happens to contain 07 05, and the previous reversed scan never matched at
    all, silently retargeting every endpoint mutation at the OUT endpoint.
    """

    offsets = []
    index = 0
    while index + 1 < len(config_desc):
        length = config_desc[index]
        if length < 2 or index + length > len(config_desc):
            break
        if config_desc[index + 1] == 0x05:
            offsets.append(index)
        index += length
    return offsets


def build_mutations(device_desc, config_desc):
    """Each entry is (name, device-descriptor or None, config-descriptor or None)."""

    total = struct.unpack_from("<H", config_desc, 2)[0]
    offsets = endpoint_offsets(config_desc)
    # The host reads the IN endpoint; mutating OUT would never be exercised.
    first_endpoint = next((o for o in offsets if config_desc[o + 2] & 0x80),
                          offsets[0] if offsets else len(config_desc) - 7)

    return [
        ("baseline", device_desc, config_desc),
        ("device.bLength-1", patch_device_descriptor(device_desc, 0, len(device_desc) - 1), config_desc),
        ("device.bDescriptorType=0", patch_device_descriptor(device_desc, 1, 0x00), config_desc),
        ("device.bMaxPacketSize0=8", patch_device_descriptor(device_desc, 7, 8), config_desc),
        ("device.bMaxPacketSize0=0", patch_device_descriptor(device_desc, 7, 0), config_desc),
        ("device.bNumConfigurations=0", patch_device_descriptor(device_desc, 17, 0), config_desc),
        ("device.bNumConfigurations=2", patch_device_descriptor(device_desc, 17, 2), config_desc),
        ("device.iProduct=0xFE", patch_device_descriptor(device_desc, 15, 0xFE), config_desc),
        ("config.wTotalLength+4", device_desc, patch_word(config_desc, 2, total + 4)),
        ("config.wTotalLength-4", device_desc, patch_word(config_desc, 2, total - 4)),
        ("config.bNumInterfaces=0", device_desc, patch_device_descriptor(config_desc, 4, 0)),
        ("config.bConfigurationValue=0", device_desc, patch_device_descriptor(config_desc, 5, 0)),
        ("endpoint.wMaxPacketSize=0", device_desc, patch_word(config_desc, first_endpoint + 4, 0)),
        ("endpoint.wMaxPacketSize=1024", device_desc, patch_word(config_desc, first_endpoint + 4, 1024)),
        ("endpoint.bEndpointAddress=0", device_desc, patch_device_descriptor(config_desc, first_endpoint + 2, 0)),
    ]


async def run_trial(device, name, apply):
    restore = apply()
    started = time.monotonic()
    device.connect()
    await asyncio.sleep(SETTLE_SECONDS)

    configured = device.configuration is not None
    result = {
        "mutation": name,
        "configured": configured,
        "settle_ms": int((time.monotonic() - started) * 1000),
    }
    print(json.dumps(result, ensure_ascii=False), flush=True)

    device.disconnect()
    await asyncio.sleep(GAP_SECONDS)
    restore()


async def run_fuzz(device):
    import fuzz_model

    configuration = device.configurations[1]
    _, report = fuzz_model.base_descriptors(device)

    spec = os.environ.get("FD21C_FUZZ_SPEC")
    stage_spec = os.environ.get("FD21C_FUZZ_STAGE_SPEC")
    if stage_spec:
        case = json.loads(stage_spec)
        trials = [(fuzz_model.case_name(case),
                   lambda: fuzz_model.apply_stage_case(device, configuration, report, case))]
    elif spec:
        case = json.loads(spec)
        trials = [(fuzz_model.case_name(case),
                   lambda: fuzz_model.apply_case(device, configuration, report, case))]
    else:
        mutations = build_mutations(device.get_descriptor(), configuration.get_descriptor())
        selected = os.environ.get("FD21C_FUZZ_CASE")
        if selected is not None:
            index = int(selected)
            if not 0 <= index < len(mutations):
                raise SystemExit(f"FD21C_FUZZ_CASE {index} out of range 0..{len(mutations) - 1}")
            mutations = [mutations[index]]
        trials = []
        for name, device_bytes, config_bytes in mutations:
            def apply(d=device_bytes, c=config_bytes):
                old_d, old_c = device.get_descriptor, configuration.get_descriptor
                device.get_descriptor = (lambda b: (lambda: b))(d)
                configuration.get_descriptor = (lambda b: (lambda: b))(c)

                def restore():
                    device.get_descriptor, configuration.get_descriptor = old_d, old_c
                return restore
            trials.append((name, apply))

    device.configurations = TolerantConfigurations(device.configurations, configuration)
    device.disconnect()
    await asyncio.sleep(GAP_SECONDS)

    for name, apply in trials:
        await run_trial(device, name, apply)
    # emulate() keeps servicing IRQs forever; without this the trial would run
    # until the harness timeout instead of exiting when its work is done.
    raise EndEmulation("fuzz trials complete")


if __name__ == "__main__":
    import fuzz_model
    base_kind = os.environ.get("FD21C_FUZZ_BASE", "vendor")
    emulated = fuzz_model.base_device(base_kind)
    main(emulated, run_fuzz(emulated))
