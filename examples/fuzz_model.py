#!/usr/bin/env python3
"""Field-level USB descriptor mutation model for the FD21C fuzzer.

Capability-aligned with umap2's kitty-based fuzz (umap2/fuzz/templates): named
fields per descriptor, size/count/attribute semantics, per-field mutation
strategies, and stage-driven case selection from a recorded enumeration trace.
kitty itself is not available offline, so the mutation engine here is a local
equivalent: deterministic, seeded, and index-addressable for replay.

Differences from umap2, stated plainly:
- umap2 repeats a stage N times before mutating (graph pseudotemplates); here
  the recorded stage count orders cases (most-requested descriptor first) and
  is reported per case instead of repeating trials.
- umap2 detects victim death via a heartbeat file from its stack; here a
  known-good baseline re-enumeration probe stands in for that liveness signal.
"""

import json
import random
import struct
from dataclasses import dataclass
from pathlib import Path

from facedancer.types import USBDirection


UINT8_VALUES = (0x00, 0x01, 0x7F, 0x80, 0xFE, 0xFF)
LE16_VALUES = (0x0000, 0x0001, 0x7FFF, 0x8000, 0xFFFE, 0xFFFF)
SEMANTIC_VALUES = {
    "mps": (0, 8, 16, 32, 64, 1024, 0xFFFF),
    "address": (0x00, 0x80, 0x81, 0x0F, 0xFF),
    "interval": (0, 1, 10, 255),
    "count": (0, 1, 2, 0xFF),
    "stridx": (0, 1, 0xEE, 0xFF),
    "total_length": (0, 9, 0xFFFF),
}


@dataclass
class Field:
    name: str
    offset: int
    width: int
    tag: str = "uint"
    fuzzable: bool = True


DEVICE_FIELDS = [
    Field("bLength", 0, 1, "length", False),
    Field("bDescriptorType", 1, 1, "uint", False),
    Field("bcdUSB", 2, 2),
    Field("bDeviceClass", 4, 1),
    Field("bDeviceSubClass", 5, 1),
    Field("bDeviceProtocol", 6, 1),
    Field("bMaxPacketSize0", 7, 1, "mps"),
    Field("idVendor", 8, 2),
    Field("idProduct", 10, 2),
    Field("bcdDevice", 12, 2),
    Field("iManufacturer", 14, 1, "stridx"),
    Field("iProduct", 15, 1, "stridx"),
    Field("iSerialNumber", 16, 1, "stridx"),
    Field("bNumConfigurations", 17, 1, "count"),
]

CONFIG_FIELDS = [
    Field("bLength", 0, 1, "length", False),
    Field("bDescriptorType", 1, 1, "uint", False),
    Field("wTotalLength", 2, 2, "total_length"),
    Field("bNumInterfaces", 4, 1, "count"),
    Field("bConfigurationValue", 5, 1),
    Field("iConfiguration", 6, 1, "stridx"),
    Field("bmAttributes", 7, 1, "bitfield"),
    Field("bMaxPower", 8, 1),
]

INTERFACE_FIELDS = [
    Field("bLength", 0, 1, "length", False),
    Field("bDescriptorType", 1, 1, "uint", False),
    Field("bInterfaceNumber", 2, 1),
    Field("bAlternateSetting", 3, 1),
    Field("bNumEndpoints", 4, 1, "count"),
    Field("bInterfaceClass", 5, 1),
    Field("bInterfaceSubClass", 6, 1),
    Field("bInterfaceProtocol", 7, 1),
    Field("iInterface", 8, 1, "stridx"),
]

ENDPOINT_FIELDS = [
    Field("bLength", 0, 1, "length", False),
    Field("bDescriptorType", 1, 1, "uint", False),
    Field("bEndpointAddress", 2, 1, "address"),
    Field("bmAttributes", 3, 1, "bitfield"),
    Field("wMaxPacketSize", 4, 2, "mps"),
    Field("bInterval", 6, 1, "interval"),
]

HID_DESC_FIELDS = [
    Field("bcdHID", 2, 2),
    Field("bCountryCode", 4, 1),
    Field("bNumDescriptors", 5, 1, "count"),
    Field("bClassDescriptorType", 6, 1),
    Field("wDescriptorLength", 7, 2, "total_length"),
]

CDC_FUNC_FIELDS = [
    Field("bDescriptorSubtype", 2, 1),
    Field("bmCapabilities_or_Param0", 3, 1),
]


def walk_descriptors(blob):
    """(offset, type) pairs walked by bLength, never by byte pattern."""

    out = []
    index = 0
    while index + 1 < len(blob):
        length = blob[index]
        if length < 2 or index + length > len(blob):
            break
        out.append((index, blob[index + 1]))
        index += length
    return out


def config_subfields(config_bytes):
    """Interface, endpoint, HID (0x21), and CDC functional (0x24) fields inside config."""

    fields = []
    for offset, kind in walk_descriptors(config_bytes):
        seg_len = config_bytes[offset]
        template = {0x04: INTERFACE_FIELDS, 0x05: ENDPOINT_FIELDS, 0x21: HID_DESC_FIELDS, 0x24: CDC_FUNC_FIELDS}.get(kind)
        if template:
            fields += [Field(f.name, offset + f.offset, f.width, f.tag, f.fuzzable)
                       for f in template if f.offset + f.width <= seg_len]
    return fields


def field_values(field, rng, current_bytes):
    if field.tag == "bytes":
        size = len(current_bytes)
        return [
            ("truncate", current_bytes[:max(0, size - 1)]),
            ("truncate", current_bytes[:size // 2]),
            ("extend", current_bytes + b"\x00"),
            ("extend", current_bytes + b"\x00" * 4),
            ("zero", bytes(size)),
            ("ff", b"\xff" * size),
            ("random", rng.randbytes(size)),
        ]
    if field.tag in SEMANTIC_VALUES:
        base = SEMANTIC_VALUES[field.tag]
    elif field.width == 2:
        base = LE16_VALUES
    else:
        base = UINT8_VALUES
    values = [("interesting", v) for v in base]
    values += [("bitflip", bit) for bit in range(field.width * 8)]
    values += [("random", rng.getrandbits(field.width * 8)) for _ in range(2)]
    return values


MSC_OP_STAGE = {
    0x00: "scsi_test_unit_ready", 0x03: "scsi_request_sense", 0x12: "scsi_inquiry",
    0x1A: "scsi_mode_sense_6", 0x5A: "scsi_mode_sense_10", 0x25: "scsi_read_capacity",
    0x9E: "scsi_read_capacity_16", 0x28: "scsi_read_10", 0x88: "scsi_read_16",
}


def base_device(kind):
    if kind == "hid":
        import hid_common

        return hid_common.prepare_keyboard()
    if kind == "cdc":
        from cdc_acm import FDCdcAcm

        return FDCdcAcm()
    if kind == "uas":
        import fuzz_uas
        return fuzz_uas.make_uas_fuzz_device()
    if kind == "msc":
        import atexit
        import os
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        from make_disk_image import build_image
        from umass import RawDiskImage, USBMassStorageDevice

        directory = Path(__file__).resolve().parents[1] / "base-images"
        directory.mkdir(exist_ok=True)
        shared = directory / "msc-base.img"
        if not shared.exists():
            shared.write_bytes(build_image(1, "FD21C")[0])
        seed = shared.read_bytes()
        # Private image per process, like the fs branch: opening the shared
        # git-tracked msc-base.img r+b (mmap) lets a WRITE(10) dirty a tracked
        # file, and Windows refuses to rewrite a file still mapped by another
        # handle. A pid-named copy avoids both; fall back to a unique tempfile.
        try:
            image = directory / f"msc-base-{os.getpid()}.img"
            image.write_bytes(seed)
        except OSError:
            import tempfile
            fd, name = tempfile.mkstemp(suffix=".img", prefix="msc-base-", dir=str(directory))
            with os.fdopen(fd, "wb") as handle:
                handle.write(seed)
            image = Path(name)
        device = USBMassStorageDevice(RawDiskImage(str(image), 512, verbose=0))
        device.msc_image_path = image

        def _cleanup_msc_image(dev=device, path=image):
            try:
                dev.disk_image.close()
            except Exception:
                pass
            try:
                path.unlink()
            except OSError:
                pass
        atexit.register(_cleanup_msc_image)
        return device
    if kind == "fs":
        import os
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        from fat_mutate import build_seed_image
        from umass import RawDiskImage, USBMassStorageDevice

        fs_type = os.environ.get("FD21C_FUZZ_FS", "fat16")
        size_mib = int(os.environ.get("FD21C_FUZZ_FS_MIB", "16"))
        use_mbr = os.environ.get("FD21C_FUZZ_FS_MBR", "1") != "0"
        seed, geom, layout = build_seed_image(size_mib, "FD21C", fs_type, use_mbr)
        directory = Path(__file__).resolve().parents[1] / "base-images"
        directory.mkdir(exist_ok=True)
        # Private image per process: Windows refuses to rewrite a file that is
        # still memory-mapped by any handle, so a shared fs-base.img raises
        # OSError 22 the moment another process (or an earlier device) holds it.
        # A pid-named file avoids the collision; fall back to a unique tempfile.
        try:
            image = directory / f"fs-base-{os.getpid()}.img"
            image.write_bytes(seed)
        except OSError:
            import tempfile
            fd, name = tempfile.mkstemp(suffix=".img", prefix="fs-base-", dir=str(directory))
            with os.fdopen(fd, "wb") as handle:
                handle.write(seed)
            image = Path(name)
        device = USBMassStorageDevice(RawDiskImage(str(image), 512, verbose=0))
        device.fs_geom, device.fs_layout, device.fs_seed = geom, layout, seed
        device.fs_image_path = image

        def _cleanup_fs_image(dev=device, path=image):
            try:
                dev.disk_image.close()
            except Exception:
                pass
            try:
                path.unlink()
            except OSError:
                pass
        import atexit
        atexit.register(_cleanup_fs_image)
        return device
    import fuzz_descriptors

    return fuzz_descriptors.FuzzBase()


def msc_representative_responses(device):
    """One valid response per BOT stage, for building stage mutations offline."""

    from umass.umass import ScsiCommandHandler, CommandBlockWrapper

    class Stub:
        def send(self, *args, **kwargs):
            pass

    handler = ScsiCommandHandler(Stub(), device.disk_image, verbose=0, vendor=device.vendor)
    out = {}
    for op, stage in MSC_OP_STAGE.items():
        cb = bytearray(16)
        cb[0] = op
        if op in (0x28, 0x88):
            struct.pack_into(">I", cb, 2, 0)
            struct.pack_into(">H", cb, 7, 1)
        if op == 0x12:
            cb[4] = 36
        if op == 0x1A:
            cb[4] = 64
        if op == 0x5A:
            struct.pack_into(">H", cb, 7, 64)
        cbw = CommandBlockWrapper(struct.pack("<4sIIBBB", b"USBC", 1, 64, 0x80, 0, 16) + bytes(cb))
        try:
            _, response = handler.handle_scsi_command(cbw)
        except Exception:
            response = None
        if response is None and op in (0x28, 0x88):
            response = device.disk_image.get_sector_data(0)
        if response:
            out[stage] = bytes(response)
    return out


def base_descriptors(device):
    configuration = device.configurations[1]
    blobs = {"device": device.get_descriptor(), "config": configuration.get_descriptor(),
             "string0": device.get_string_descriptor(0)}
    for idx in (1, 2, 3):
        try:
            desc = device.get_string_descriptor(idx)
            raw = desc() if callable(desc) else bytes(desc)
            if raw:
                blobs[f"string{idx}"] = raw
        except Exception:
            pass
    report = None
    for interface in configuration.get_interfaces():
        candidates = list(interface.attached_descriptors)
        candidates += list(interface.requestable_descriptors.values())
        for descriptor in candidates:
            if descriptor.type_number == 0x22:
                report = descriptor
    if report is not None:
        blobs["hid_report"] = report()
    return blobs, report


def stage_counts(trace_path):
    """Descriptor types the host actually asked for, with request counts."""

    counts = {}
    with open(trace_path, encoding="utf-8") as handle:
        for line in handle:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("event") != "usb.setup":
                continue
            raw = (record.get("data") or {}).get("hex", "")
            if raw[:4] != "8006" and raw[:2] != "81":
                continue
            if len(raw) < 8:
                continue
            value = struct.unpack_from("<H", bytes.fromhex(raw), 2)[0]
            name = {1: "device", 2: "config", 3: "string0", 0x22: "hid_report"}.get(value >> 8)
            if name:
                counts[name] = counts.get(name, 0) + 1
    return counts


def _fs_cases(layers, fs_type, use_mbr):
    """Filesystem fuzz cases, from the stdlib-only fat_mutate module (lazy import)."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from fat_mutate import fs_cases
    return fs_cases(layers, fs_type, use_mbr)


def build_cases(base="vendor", strategies=("interesting", "bitflip", "random"), seed=0,
                stages=None, max_cases=400, fs_layers=None, fs_type="fat16", fs_use_mbr=True):
    """Deterministic case specs: target descriptor, field, offset, mutation."""

    rng = random.Random(seed)
    device = base_device(base)
    blobs, report = base_descriptors(device)
    fields_by_target = {
        "device": DEVICE_FIELDS,
        "config": CONFIG_FIELDS + config_subfields(blobs["config"]),
        "string0": [Field("lang_id", 2, 2)],
    }
    if "hid_report" in blobs:
        fields_by_target["hid_report"] = [Field("bReport", 0, len(blobs["hid_report"]), "bytes")]

    targets = {name: blobs[name] for name in fields_by_target}
    if stages:
        targets = {name: blob for name, blob in targets.items() if stages.get(name)}
        order = sorted(targets, key=lambda name: -stages.get(name, 0))
    else:
        order = list(targets)

    cases = []
    if base == "uas":
        import fuzz_uas
        cases.extend(fuzz_uas.uas_fuzz_cases())
    if base == "fs":
        # Prepend (like uas) so the filesystem cases run first rather than being
        # pushed past max_cases by the descriptor-mutation cases.
        cases.extend(_fs_cases(fs_layers, fs_type, fs_use_mbr))
    for name in order:
        blob = targets[name]
        for field in fields_by_target[name]:
            if not field.fuzzable:
                continue
            current = blob[field.offset:field.offset + field.width]
            current_int = int.from_bytes(current, "little")
            for strategy, value in field_values(field, rng, current):
                if strategy == "bitflip":
                    value = current_int ^ (1 << value)
                if field.tag != "bytes" and value == current_int:
                    continue
                case = {"target": name, "field": field.name, "offset": field.offset,
                        "width": field.width, "strategy": strategy,
                        "stage_count": (stages or {}).get(name)}
                if field.tag == "bytes":
                    case["payload_hex"] = value.hex()
                    case["mode"] = "stale"
                    if strategy in ("truncate", "extend"):
                        twin = dict(case, mode="consistent")
                        cases.append(twin)
                else:
                    case["value"] = value & ((1 << (field.width * 8)) - 1)
                cases.append(case)
                if len(cases) >= max_cases:
                    return cases
    extra = (
        structural_cases(device.configurations[1])
        + string_cases(device)
        + bos_and_qualifier_cases(device)
        + (hid_report_grammar_cases() if "hid_report" in blobs else [])
        + (msc_protocol_cases() if base == "msc" else [])
        + (msc_write_cases() if base == "msc" else [])
    )
    for case in extra:
        if stages and case["target"] in ("device", "config", "string0", "hid_report") and not stages.get(case["target"]):
            continue
        cases.append(case)
        if len(cases) >= max_cases:
            break
    return cases


def apply_case(device, configuration, report, case):
    """Patch the live descriptor / class-protocol sources for one trial; returns a restore fn."""

    name = case["target"]
    if name in ("bos", "device_qualifier"):
        return _apply_extra_device_descriptor(device, case)
    if name in ("msc_csw", "msc_scsi", "msc_get_max_lun", "msc_write"):
        return _apply_msc_protocol_case(device, case)
    if name in ("fs_mbr", "fs_bpb", "fs_fat", "fs_dir", "fs_lfn", "fs_chain", "fs_content"):
        return _apply_fs_case(device, case)
    if name == "uas_scsi":
        original = device.case
        device.case = case.get("mode", "cdl-wrap-6-55")
        return lambda: setattr(device, "case", original)
    if name == "config" and case.get("strategy") == "structural":
        return _apply_structural(configuration, case)
    if "payload_hex" in case:
        payload = bytes.fromhex(case["payload_hex"])
        if name == "config":
            original = configuration.get_descriptor
            configuration.get_descriptor = (lambda b: (lambda: b))(payload)
            return lambda: setattr(configuration, "get_descriptor", original)
        if name.startswith("string"):
            index = int(name[len("string"):])
            original = device.get_string_descriptor
            device.get_string_descriptor = lambda i: payload if i == index else original(i)
            return lambda: setattr(device, "get_string_descriptor", original)
        if name == "hid_report":
            original_raw = report.raw
            report.raw = payload
            hid = None
            if case.get("mode") == "consistent":
                for interface in configuration.get_interfaces():
                    for descriptor in interface.attached_descriptors:
                        if descriptor.type_number == 0x21:
                            hid = descriptor
                if hid is not None:
                    original_hid = hid.raw
                    patched = bytearray(hid.raw or bytes.fromhex("09 21 10 01 00 01 22 00 00"))
                    patched[7:9] = len(payload).to_bytes(2, "little")
                    hid.raw = bytes(patched)

            def restore():
                report.raw = original_raw
                if hid is not None:
                    hid.raw = original_hid
            return restore
        raise ValueError(f"unsupported payload target {name}")

    if name == "hid_report":
        original = report.raw
        report.raw = bytes.fromhex(case["payload_hex"])
        return lambda: setattr(report, "raw", original)

    if name == "string0":
        original = device.get_string_descriptor
        patched = bytearray(original(0))
        struct.pack_into("<H", patched, case["offset"], case["value"])
        device.get_string_descriptor = lambda index: bytes(patched) if index == 0 else original(index)
        return lambda: setattr(device, "get_string_descriptor", original)

    source = device if name == "device" else configuration
    original = source.get_descriptor
    patched = bytearray(original())
    struct.pack_into("<H" if case["width"] == 2 else "<B", patched, case["offset"], case["value"])
    source.get_descriptor = (lambda b: (lambda: bytes(b)))(patched)
    return lambda: setattr(source, "get_descriptor", original)


def case_name(case):
    if case.get("strategy") == "structural" or case.get("mode"):
        return f"{case['target']}.{case['field']}({case.get('mode', 'stale')})"
    if case.get("occ") is not None:
        shown = case.get("payload_hex", f"{case.get('value', 0):#x}")
        return f"{case['target']}#{case['occ']}.{case['field']}={shown}({case['strategy']})"
    shown = case.get("payload_hex", f"{case.get('value', 0):#x}")
    return f"{case['target']}.{case['field']}={shown}({case['strategy']})"


# --- umap2-style per-occurrence stage mutation -------------------------------
# umap2 wraps each request handler with @mutable(stage): every host request logs
# the stage and asks the fuzzer for a mutation of THAT occurrence; other
# occurrences get the valid response. We mirror that with occurrence counters.

def stage_of(record):
    rt, req = record.get("bmRequestType"), record.get("bRequest")
    value = record.get("wValue", 0)
    if rt == 0x80 and req == 6:
        kind = value >> 8
        return {1: "device_descriptor", 2: "configuration_descriptor",
                3: "string_descriptor", 6: "device_qualifier_descriptor"}.get(kind)
    if rt == 0x81 and req == 6 and (value >> 8) == 0x22:
        return "hid_report_descriptor"
    if rt == 0x00 and req == 5:
        return "set_address"
    if rt == 0x00 and req == 9:
        return "set_configuration"
    return None


def stages_from_trace(path):
    """Ordered stage occurrences from a .jsonl trace or a user-edited .json stage plan."""

    p = Path(path)
    if p.suffix.lower() == ".json":
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        entries = raw.get("stages", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        out = []
        for item in entries:
            if not isinstance(item, dict) or not item.get("stage"):
                continue
            if item.get("enabled", True) is False:
                continue
            entry = {"stage": str(item["stage"]), "occ": int(item.get("occ", 1))}
            if isinstance(item.get("fields"), list) and item["fields"]:
                entry["fields"] = [str(f) for f in item["fields"]]
            out.append(entry)
        return out

    out = []
    counts = {}
    for line in p.open(encoding="utf-8"):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("event") == "usb.out":
            raw = (record.get("data") or {}).get("hex", "")
            if len(raw) >= 32 and raw[:8] == "55534243":
                stage = MSC_OP_STAGE.get(int(raw[30:32], 16))
                if stage:
                    counts[stage] = counts.get(stage, 0) + 1
                    out.append({"stage": stage, "occ": counts[stage]})
            continue
        if record.get("event") != "usb.setup":
            continue
        stage = stage_of(record)
        if not stage:
            continue
        counts[stage] = counts.get(stage, 0) + 1
        entry = {"stage": stage, "occ": counts[stage]}
        if isinstance(record.get("wLength"), int):
            entry["wLength"] = record["wLength"]
        out.append(entry)
    return out


def _interleave_buckets(buckets, limit):
    """Round-robin across (target, field) buckets so short runs cover all descriptors/stages."""
    out = []
    idx = 0
    while len(out) < limit:
        added = False
        for bucket in buckets:
            if idx < len(bucket):
                out.append(bucket[idx])
                added = True
                if len(out) >= limit:
                    return out
        if not added:
            break
        idx += 1
    return out


def build_stage_cases(trace_path, base="vendor", seed=0, count_cap=2, max_cases=200):
    """Mutate individual stage occurrences, umap2 --count semantics, balanced across stages."""

    rng = random.Random(seed)
    device = base_device(base)
    blobs, report = base_descriptors(device)
    fields_for = {
        "device_descriptor": DEVICE_FIELDS,
        "configuration_descriptor": CONFIG_FIELDS + config_subfields(blobs["config"]),
        "string_descriptor": [Field("bString", 2, 0, "bytes")],
        "string_descriptor_zero": [Field("lang_id", 2, 2)],
        "hid_report_descriptor": [Field("bReport", 0, len(blobs.get("hid_report", b"")), "bytes")],
    }
    if base == "msc":
        reps = msc_representative_responses(device)
        for stage, blob in reps.items():
            fields_for[stage] = [Field("response", 0, len(blob), "bytes")]
        blobs.update(reps)
    seen = {}
    stage_buckets = {}
    for entry in stages_from_trace(trace_path):
        stage = entry["stage"]
        if stage not in fields_for:
            continue
        seen[stage] = seen.get(stage, 0) + 1
        if seen[stage] > count_cap:
            continue
        wlen = entry.get("wLength")
        allowed_fields = set(entry.get("fields") or [])
        blob = blobs.get({"device_descriptor": "device", "configuration_descriptor": "config",
                          "string_descriptor": "string2", "hid_report_descriptor": "hid_report",
                          "string_descriptor_zero": "string0"}.get(stage, stage), b"")
        for field in fields_for[stage]:
            if not field.fuzzable:
                continue
            if allowed_fields and field.name not in allowed_fields:
                continue
            # Skip fields beyond the host's requested wLength (e.g. initial 8B device probe).
            if isinstance(wlen, int) and wlen > 0 and field.width > 0 and field.offset + field.width > wlen:
                continue
            current = blob[field.offset:field.offset + field.width] if field.width else blob
            current_int = int.from_bytes(current, "little") if field.width else 0
            field_bucket = []
            for strategy, value in field_values(field, rng, current):
                if strategy == "bitflip":
                    value = current_int ^ (1 << value)
                if field.width and value == current_int:
                    continue
                case = {"target": stage, "occ": entry["occ"], "field": field.name,
                        "offset": field.offset, "width": field.width, "strategy": strategy}
                if field.tag == "bytes":
                    case["payload_hex"] = value.hex()
                else:
                    case["value"] = value & ((1 << (field.width * 8)) - 1)
                field_bucket.append(case)
            if field_bucket:
                stage_buckets.setdefault(stage, []).append(field_bucket)
    stage_streams = [_interleave_buckets(b_list, max_cases) for b_list in stage_buckets.values()]
    return _interleave_buckets(stage_streams, max_cases)


def apply_stage_case(device, configuration, report, case):
    """Mutate only the Nth occurrence of a stage; restore afterwards."""

    stage, occ = case["target"], case["occ"]
    mutated = bytes.fromhex(case["payload_hex"]) if "payload_hex" in case else None
    if mutated is None:
        source = {"device_descriptor": lambda: device.get_descriptor(),
                  "configuration_descriptor": lambda: configuration.get_descriptor()}[stage]()
        patched = bytearray(source)
        struct.pack_into("<H" if case["width"] == 2 else "<B", patched, case["offset"], case["value"])
        mutated = bytes(patched)

    def counted(original):
        state = {"n": 0}

        def wrapper(*args):
            state["n"] += 1
            return mutated if state["n"] == occ else original(*args)
        return wrapper

    if stage in MSC_OP_STAGE.values():
        import umass.umass as U

        state = {"occ": 0, "packet": 0, "op": None}
        original_dispatch = U.ScsiCommandHandler.handle_scsi_command

        def dispatch(self, cbw):
            state["op"] = cbw.cb[0]
            if MSC_OP_STAGE.get(cbw.cb[0]) == stage:
                state["occ"] += 1
                state["packet"] = 0
            return original_dispatch(self, cbw)

        original_send = U.USBMassStorageDevice.send

        def send(self, endpoint_number, data, *, blocking=False):
            data = bytes(data)
            if (MSC_OP_STAGE.get(state["op"]) == stage and state["occ"] == occ
                    and state["packet"] == 0 and data[:4] != b"USBS"):
                if "payload_hex" in case:
                    data = bytes.fromhex(case["payload_hex"])
                else:
                    patched = bytearray(data)
                    struct.pack_into("<H" if case["width"] == 2 else "<B",
                                     patched, case["offset"], case["value"])
                    data = bytes(patched)
            state["packet"] += 1
            return original_send(self, endpoint_number, data, blocking=blocking)

        U.ScsiCommandHandler.handle_scsi_command = dispatch
        U.USBMassStorageDevice.send = send

        def restore_msc():
            U.ScsiCommandHandler.handle_scsi_command = original_dispatch
            U.USBMassStorageDevice.send = original_send
        return restore_msc

    restores = []
    if stage == "device_descriptor":
        original = device.get_descriptor
        device.get_descriptor = counted(original)
        restores.append(lambda: setattr(device, "get_descriptor", original))
    elif stage == "configuration_descriptor":
        original = configuration.get_descriptor
        configuration.get_descriptor = counted(original)
        restores.append(lambda: setattr(configuration, "get_descriptor", original))
    elif stage in ("string_descriptor", "string_descriptor_zero"):
        original = device.get_string_descriptor
        device.get_string_descriptor = counted(original)
        restores.append(lambda: setattr(device, "get_string_descriptor", original))
    elif stage == "hid_report_descriptor":
        for interface in configuration.get_interfaces():
            key = (0x22, 0)
            if key in interface.requestable_descriptors:
                original = interface.requestable_descriptors[key]
                interface.requestable_descriptors[key] = counted(original)
                restores.append(lambda i=interface, k=key, o=original:
                                i.requestable_descriptors.__setitem__(k, o))

    def restore():
        for fn in restores:
            fn()
    return restore


# --- structural mutations via the facedancer object tree --------------------
# Derived lengths (bLength/wTotalLength/bNumInterfaces/bNumEndpoints) come from
# upstream's renderer when we mutate endpoint/interface objects; "stale" mode
# splices the original declared lengths back over the re-rendered bytes.

def structural_cases(configuration):
    interfaces = list(configuration.get_interfaces())
    with_eps = [i for i in interfaces if i.endpoints]
    ops = []
    if with_eps:
        ops += ["drop-last-endpoint", "duplicate-first-endpoint"]
    if len(interfaces) > 1:
        ops.append("drop-last-interface")
    return [{"target": "config", "field": op, "offset": 0, "width": 0,
             "strategy": "structural", "mode": mode}
            for op in ops for mode in ("consistent", "stale")]


def _stale_lengths(new, original):
    """Overwrite re-rendered declared lengths with the original declarations."""

    orig_segs = [original[o:o + original[o]] for o, _ in walk_descriptors(original)]
    out = bytearray(new)
    for index, (off, kind) in enumerate(walk_descriptors(new)):
        if index >= len(orig_segs) or orig_segs[index][1] != kind:
            continue
        out[off] = orig_segs[index][0]
        if kind == 0x02:
            out[off + 2:off + 4] = orig_segs[0][2:4]
            out[off + 4] = orig_segs[0][4]
        elif kind == 0x04:
            out[off + 4] = orig_segs[index][4]
    return bytes(out)


def _apply_structural(configuration, case):
    from facedancer import USBEndpoint

    original = configuration.get_descriptor()
    interfaces = list(configuration.get_interfaces())
    op = case["field"]
    if op == "drop-last-endpoint":
        iface = [i for i in interfaces if i.endpoints][-1]
        order = list(iface.endpoints.items())
        addr = sorted(iface.endpoints)[-1]
        endpoint = iface.endpoints.pop(addr)

        def undo():
            iface.endpoints.clear()
            iface.endpoints.update(order)
    elif op == "duplicate-first-endpoint":
        iface = [i for i in interfaces if i.endpoints][0]
        source = iface.endpoints[sorted(iface.endpoints)[0]]
        number = max(e.number for i in interfaces for e in i.endpoints.values()) + 1
        address = number | (0x80 if source.direction == USBDirection.IN else 0)
        iface.endpoints[address] = USBEndpoint(
            number=number, direction=source.direction, transfer_type=source.transfer_type,
            max_packet_size=source.max_packet_size, interval=source.interval)

        def undo():
            iface.endpoints.pop(address, None)
    elif op == "drop-last-interface":
        order = list(configuration.interfaces.items())
        key = sorted(configuration.interfaces)[-1]
        iface = configuration.interfaces.pop(key)

        def undo():
            configuration.interfaces.clear()
            configuration.interfaces.update(order)
    else:
        raise ValueError(f"unknown structural op {op}")

    if case.get("mode") == "stale":
        patched = _stale_lengths(configuration.get_descriptor(), original)
        original_get = configuration.get_descriptor
        configuration.get_descriptor = (lambda b: (lambda: b))(patched)

        def restore():
            undo()
            configuration.get_descriptor = original_get
        return restore
    return undo


def string_cases(device):
    """Resize string content & inject UTF-16LE length/surrogate edge cases."""

    cases = []
    for index in (1, 2, 3):
        desc = device.get_string_descriptor(index)
        original = desc() if callable(desc) else bytes(desc)
        if len(original) < 4:
            continue
        chars = original[2:].decode("utf-16-le", "replace")
        for op, text in (("extend", chars + "AAAA"), ("truncate", chars[:1])):
            payload = text.encode("utf-16-le")
            for mode in ("consistent", "stale"):
                length = len(payload) + 2 if mode == "consistent" else original[0]
                cases.append({"target": f"string{index}", "field": op, "offset": 0, "width": 0,
                              "strategy": "structural", "mode": mode,
                              "payload_hex": (bytes([length, 0x03]) + payload).hex()})
    cases += [
        {"target": "string2", "field": "odd-blength", "offset": 0, "width": 0, "strategy": "grammar", "mode": "odd-len", "payload_hex": "0503410042"},
        {"target": "string2", "field": "zero-blength", "offset": 0, "width": 0, "strategy": "grammar", "mode": "zero-len", "payload_hex": "0003"},
        {"target": "string2", "field": "empty-string", "offset": 0, "width": 0, "strategy": "grammar", "mode": "empty", "payload_hex": "0203"},
        {"target": "string2", "field": "unpaired-surrogate", "offset": 0, "width": 0, "strategy": "grammar", "mode": "surrogate", "payload_hex": "060300d84100"},
    ]
    return cases


def hid_report_grammar_cases():
    """Semantic HID Report Descriptor grammar mutations (stack/bit-offset/range)."""
    grammars = [
        ("nested-collection-unclosed", (b"\x05\x01\x09\x06" + b"\xa1\x01" * 20 + b"\x81\x02")),
        ("unbalanced-push-pop", bytes.fromhex("05010906a101a4a4b4b4b4c0")),
        ("extreme-report-size-count", bytes.fromhex("05010906a10175ff95ff8102c0")),
        ("zero-report-size", bytes.fromhex("05010906a101750095088102c0")),
        ("inverted-logical-minmax", bytes.fromhex("05010906a101157f2580750895018102c0")),
        ("report-id-zero-vendor-page", bytes.fromhex("06ffff0901a1018500750895088102c0")),
    ]
    return [
        {"target": "hid_report", "field": name, "offset": 0, "width": 0,
         "strategy": "grammar", "mode": "consistent", "payload_hex": blob.hex()}
        for name, blob in grammars
    ]


def bos_and_qualifier_cases(device):
    """USB 2.1 BOS (0x0F) and Device Qualifier (0x06) descriptor mutations."""
    return [
        {"target": "bos", "field": "wTotalLength-overflow", "offset": 0, "width": 0, "strategy": "grammar", "mode": "bos-overflow", "payload_hex": "050fffff01"},
        {"target": "bos", "field": "bNumDeviceCaps-ff", "offset": 0, "width": 0, "strategy": "grammar", "mode": "bos-caps", "payload_hex": "050f0c00ff07100202000000"},
        {"target": "bos", "field": "truncated-cap", "offset": 0, "width": 0, "strategy": "grammar", "mode": "bos-trunc", "payload_hex": "050f0800010310"},
        {"target": "device_qualifier", "field": "mps0-zero", "offset": 0, "width": 0, "strategy": "grammar", "mode": "dq-mps0", "payload_hex": "0a060002000000000100"},
        {"target": "device_qualifier", "field": "num-cfg-ff", "offset": 0, "width": 0, "strategy": "grammar", "mode": "dq-cfgff", "payload_hex": "0a06000200000040ff00"},
    ]


def msc_protocol_cases():
    """USB Mass Storage BOT CSW, SCSI semantic, and GET_MAX_LUN mutations."""
    return [
        {"target": "msc_csw", "field": "bad-signature", "offset": 0, "width": 0, "strategy": "protocol", "mode": "csw-sig"},
        {"target": "msc_csw", "field": "tag-mismatch", "offset": 0, "width": 0, "strategy": "protocol", "mode": "csw-tag"},
        {"target": "msc_csw", "field": "residue-underflow", "offset": 0, "width": 0, "strategy": "protocol", "mode": "csw-residue"},
        {"target": "msc_csw", "field": "phase-error-status", "offset": 0, "width": 0, "strategy": "protocol", "mode": "csw-phase"},
        {"target": "msc_csw", "field": "truncated-csw", "offset": 0, "width": 0, "strategy": "protocol", "mode": "csw-trunc"},
        {"target": "msc_scsi", "field": "readcap-blksize-zero", "offset": 0, "width": 0, "strategy": "protocol", "mode": "rcap-zero"},
        {"target": "msc_scsi", "field": "readcap-blksize-513", "offset": 0, "width": 0, "strategy": "protocol", "mode": "rcap-513"},
        {"target": "msc_scsi", "field": "readcap-max-lba", "offset": 0, "width": 0, "strategy": "protocol", "mode": "rcap-max"},
        {"target": "msc_scsi", "field": "inquiry-addlen-ff", "offset": 0, "width": 0, "strategy": "protocol", "mode": "inq-addlen"},
        {"target": "msc_scsi", "field": "modesense-overread", "offset": 0, "width": 0, "strategy": "protocol", "mode": "ms-overread"},
        {"target": "msc_get_max_lun", "field": "max-lun-15", "offset": 0, "width": 0, "strategy": "protocol", "mode": "lun-15", "payload_hex": "0f"},
        {"target": "msc_get_max_lun", "field": "max-lun-255", "offset": 0, "width": 0, "strategy": "protocol", "mode": "lun-ff", "payload_hex": "ff"},
    ]


def msc_write_cases():
    """Device-side anomalies injected into the host's WRITE(10)/(16) transaction.

    The existing msc_* cases stress the read/enumeration path; these target the
    write path a USB host exercises when it writes data to a flash drive (e.g.
    an embedded appliance writing logs/print data). The device still accepts the
    write, but the terminal CSW or the data-out phase is perturbed to probe how
    the host handles a storage device that misbehaves mid/after write.
    """
    return [
        {"target": "msc_write", "field": "write-reject-cbw", "offset": 0, "width": 0, "strategy": "protocol", "mode": "write-reject"},
        {"target": "msc_write", "field": "write-command-failed", "offset": 0, "width": 0, "strategy": "protocol", "mode": "write-fail"},
        {"target": "msc_write", "field": "write-phase-error", "offset": 0, "width": 0, "strategy": "protocol", "mode": "write-phase"},
        {"target": "msc_write", "field": "write-residue-overclaim", "offset": 0, "width": 0, "strategy": "protocol", "mode": "write-residue"},
        {"target": "msc_write", "field": "write-early-csw", "offset": 0, "width": 0, "strategy": "protocol", "mode": "write-early-csw"},
        {"target": "msc_write", "field": "write-dataout-stall", "offset": 0, "width": 0, "strategy": "protocol", "mode": "write-stall"},
    ]


def _apply_extra_device_descriptor(device, case):
    payload = bytes.fromhex(case["payload_hex"])
    orig_get_desc = device.get_descriptor
    orig_req = getattr(device, "handle_get_descriptor_request", None)
    want_type = 0x0F if case["target"] == "bos" else 0x06

    if want_type == 0x0F:
        patched_dev = bytearray(orig_get_desc())
        struct.pack_into("<H", patched_dev, 2, 0x0201)
        device.get_descriptor = (lambda b: (lambda: b))(bytes(patched_dev))

    if orig_req is not None:
        def wrapped_req(request):
            if (request.value >> 8) == want_type:
                request.reply(payload[:request.length])
                return
            return orig_req(request)
        device.handle_get_descriptor_request = wrapped_req

    def restore():
        device.get_descriptor = orig_get_desc
        if orig_req is not None:
            device.handle_get_descriptor_request = orig_req
    return restore


def _apply_fs_case(device, case):
    """Mutate the mounted FAT image bytes in place (fixed size); return a restore fn.

    Writing into the RawDiskImage mmap is exactly how the host later reads the
    corrupted structure: get_sector_data() slices this same mmap.
    """
    import random
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from fat_mutate import FS_MUTATORS

    di = device.disk_image
    original = bytes(di.image[:])
    buf = bytearray(original)
    FS_MUTATORS[case["mode"]](buf, device.fs_geom, device.fs_layout, random.Random(case.get("seed", 0)))
    assert len(buf) == len(original), "fs mutator must preserve image size"
    di.image[:] = bytes(buf)
    try:
        di.image.flush()
    except (ValueError, OSError):
        pass

    def restore():
        di.image[:] = original
        try:
            di.image.flush()
        except (ValueError, OSError):
            pass
    return restore


def _apply_msc_protocol_case(device, case):
    import umass.umass as U

    target, mode = case["target"], case.get("mode")
    if target == "msc_get_max_lun":
        payload = bytes.fromhex(case["payload_hex"])
        orig = U.USBMassStorageDevice.handle_get_max_lun_request
        U.USBMassStorageDevice.handle_get_max_lun_request = lambda self, req: req.reply(payload)
        return lambda: setattr(U.USBMassStorageDevice, "handle_get_max_lun_request", orig)

    if target == "msc_csw":
        orig_send = U.USBMassStorageDevice.send

        def mut_csw(self, ep, data, *, blocking=False):
            b = bytes(data)
            if len(b) == 13 and b[:4] == b"USBS":
                m = bytearray(b)
                if mode == "csw-sig":
                    m[0:4] = b"XXXX"
                elif mode == "csw-tag":
                    m[4] ^= 0xFF
                elif mode == "csw-residue":
                    struct.pack_into("<I", m, 8, 0xFFFFFFFF)
                elif mode == "csw-phase":
                    m[12] = 0x02
                elif mode == "csw-trunc":
                    m = m[:8]
                b = bytes(m)
            return orig_send(self, ep, b, blocking=blocking)

        U.USBMassStorageDevice.send = mut_csw
        return lambda: setattr(U.USBMassStorageDevice, "send", orig_send)

    if target == "msc_write":
        H = U.ScsiCommandHandler
        orig_dispatch = H.handle_scsi_command
        orig_continue = H.continue_write

        def reject_dispatch(self, cbw):
            # Fail the WRITE at the command phase, before any data-out. Wrap the
            # live dispatcher (not handle_write, which commands[] binds at init).
            if cbw.cb[0] in (0x2a, 0x8a):
                self.data_residue = getattr(cbw, "data_transfer_length", 0)
                return (self.STATUS_FAILURE, None)
            return orig_dispatch(self, cbw)

        def wrapped_continue(self, cbw, data):
            want = self.write_length
            if mode == "write-stall":
                # Halt the bulk-OUT endpoint mid data-out; the host must clear the
                # halt and/or run BOT reset recovery. Needs a live backend.
                try:
                    self.device.backend.stall_endpoint(U.ENDPOINT_OUT, USBDirection.OUT)
                except Exception:
                    pass
                self.is_write_in_progress = False
                self.write_data = b""
                return (self.STATUS_INCOMPLETE, None)
            if mode == "write-early-csw":
                # Send the CSW before consuming all data-out (short data phase).
                self.is_write_in_progress = False
                self.write_data = b""
                return (self.STATUS_OKAY, None)
            status, response = orig_continue(self, cbw, data)
            if status == self.STATUS_INCOMPLETE:
                return status, response  # still streaming data-out
            if mode == "write-fail":
                return (self.STATUS_FAILURE, None)       # CSW: Command Failed
            if mode == "write-phase":
                return (0x02, None)                      # CSW: Phase Error
            if mode == "write-residue":
                self.data_residue = want or 512          # claim the write was not consumed
                return (self.STATUS_OKAY, None)
            return status, response

        if mode == "write-reject":
            H.handle_scsi_command = reject_dispatch
        else:
            H.continue_write = wrapped_continue

        def restore_write():
            H.handle_scsi_command = orig_dispatch
            H.continue_write = orig_continue
        return restore_write

    orig_rcap = U.ScsiCommandHandler.handle_get_read_capacity
    orig_inq = U.ScsiCommandHandler.handle_inquiry
    orig_ms6 = U.ScsiCommandHandler.handle_mode_sense_6

    if mode == "rcap-zero":
        U.ScsiCommandHandler.handle_get_read_capacity = lambda self, cbw: (self.STATUS_OKAY, bytes.fromhex("000007ff00000000"))
    elif mode == "rcap-513":
        U.ScsiCommandHandler.handle_get_read_capacity = lambda self, cbw: (self.STATUS_OKAY, bytes.fromhex("000007ff00000201"))
    elif mode == "rcap-max":
        U.ScsiCommandHandler.handle_get_read_capacity = lambda self, cbw: (self.STATUS_OKAY, bytes.fromhex("ffffffff00000200"))
    elif mode == "inq-addlen":
        def mut_inq(self, cbw):
            st, resp = orig_inq(self, cbw)
            b = bytearray(resp)
            b[4] = 0xFF
            return st, bytes(b)
        U.ScsiCommandHandler.handle_inquiry = mut_inq
    elif mode == "ms-overread":
        U.ScsiCommandHandler.handle_mode_sense_6 = lambda self, cbw: (self.STATUS_OKAY, b"\xff\x00\x00\x00")

    def restore():
        U.ScsiCommandHandler.handle_get_read_capacity = orig_rcap
        U.ScsiCommandHandler.handle_inquiry = orig_inq
        U.ScsiCommandHandler.handle_mode_sense_6 = orig_ms6
    return restore
