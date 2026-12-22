#!/usr/bin/env python3
"""Offline generator for FAT12 / FAT16 disk images (for examples/mass_storage.py).

Usage:
    python scripts/make_disk_image.py out.img [--size-mib N] [--fs auto|fat12|fat16] [--mbr|--no-mbr] [--label LABEL]

Modes:
    - Default (1 MiB, --fs auto): FAT12 superfloppy (no MBR) for fast smoke tests.
    - 16 MiB+ (--size-mib 16) or --fs fat16: FAT16 with an MBR partition table
      (partition 1 at LBA 2048, type 0x06), compatible with Android vold, macOS,
      Linux, and Windows USB mass storage mounting.

After writing, the file is read back and re-parsed: the MBR (if present), BPB
geometry, both FAT copies, and the root directory must agree with what was
generated, otherwise the script exits non-zero. Never touches any hardware.
"""

import argparse
import struct
import sys
from pathlib import Path


SECTOR_SIZE        = 512
RESERVED_SECTORS   = 1      # the boot sector itself
NUM_FATS           = 2
FAT12_ROOT_ENTRIES = 224    # 14 sectors of 32-byte directory entries
FAT16_ROOT_ENTRIES = 512    # 32 sectors of 32-byte directory entries (standard FAT16)
MEDIA              = 0xF8   # fixed disk
SECTORS_PER_TRACK  = 63
NUM_HEADS          = 255
FAT12_MAX_CLUSTERS = 4084   # <= 4084 clusters is FAT12
FAT16_MIN_CLUSTERS = 4085   # 4085..65524 clusters is FAT16
FAT16_MAX_CLUSTERS = 65524
MBR_PART_START_LBA = 2048   # 1 MiB alignment
MBR_PART_TYPE_FAT12 = 0x01
MBR_PART_TYPE_FAT16 = 0x06  # FAT16B (universally accepted by Android/Linux/macOS/Windows)
DEFAULT_SIZE_MIB   = 1
DEFAULT_LABEL      = "FD21C"

# Characters legal in an 11-byte FAT volume label (already upper-cased).
LABEL_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 !#$%&'()-@^_`{}~")

# Fixed DOS date (2024-01-01) so directory timestamps are well-formed.
DOS_DATE = ((2024 - 1980) << 9) | (1 << 5) | 1


def normalize_label(label):
    """Validates a volume label and returns its 11-byte FAT representation."""

    label = label.upper()
    if len(label) > 11:
        raise ValueError(f"volume label {label!r} is longer than 11 characters")
    if not label.strip():
        raise ValueError("volume label must contain at least one non-space character")
    bad = sorted(set(label) - LABEL_CHARS)
    if bad:
        raise ValueError(f"volume label contains illegal FAT characters: {bad}")
    return label.ljust(11).encode("ascii")


def lba_to_chs(lba):
    """Encodes an LBA into 3-byte MBR CHS format (capped at 1023/254/63)."""

    cyl = lba // (NUM_HEADS * SECTORS_PER_TRACK)
    rem = lba % (NUM_HEADS * SECTORS_PER_TRACK)
    head = rem // SECTORS_PER_TRACK
    sec = (rem % SECTORS_PER_TRACK) + 1
    if cyl > 1023:
        return bytes((0xFE, 0xFF, 0xFF))
    return bytes((head & 0xFF, ((cyl >> 2) & 0xC0) | (sec & 0x3F), cyl & 0xFF))


def fat_table_sectors(cluster_count, fs_type):
    """Sectors needed for cluster_count + 2 entries."""

    if fs_type == "fat12":
        fat_bytes = ((cluster_count + 2) * 3 + 1) // 2
    else:
        fat_bytes = (cluster_count + 2) * 2
    return (fat_bytes + SECTOR_SIZE - 1) // SECTOR_SIZE


def resolve_format(size_mib, fs_arg, mbr_arg):
    """Resolves effective (fs_type, use_mbr) from CLI flags."""

    if fs_arg == "auto":
        fs_type = "fat16" if size_mib >= 16 else "fat12"
    else:
        fs_type = fs_arg

    if mbr_arg is None:
        use_mbr = (fs_type == "fat16")
    else:
        use_mbr = mbr_arg

    return fs_type, use_mbr


def compute_geometry(total_sectors, fs_type, use_mbr):
    """Picks sectors/cluster and FAT size so the volume stays a valid FAT12/FAT16."""

    part_start = MBR_PART_START_LBA if use_mbr else 0
    if total_sectors <= part_start + 64:
        raise ValueError(
            f"image too small ({total_sectors} sectors) for "
            f"{'MBR + ' if use_mbr else ''}{fs_type.upper()}"
        )

    part_sectors = total_sectors - part_start
    root_entries = FAT16_ROOT_ENTRIES if fs_type == "fat16" else FAT12_ROOT_ENTRIES
    root_dir_sectors = (root_entries * 32 + SECTOR_SIZE - 1) // SECTOR_SIZE
    min_clusters = FAT16_MIN_CLUSTERS if fs_type == "fat16" else 1
    max_clusters = FAT16_MAX_CLUSTERS if fs_type == "fat16" else FAT12_MAX_CLUSTERS

    for sectors_per_cluster in (1, 2, 4, 8, 16, 32, 64):
        fat_sectors = 1
        while True:
            data_sectors = (
                part_sectors - RESERVED_SECTORS
                - NUM_FATS * fat_sectors - root_dir_sectors
            )
            if data_sectors <= 0:
                break
            cluster_count = data_sectors // sectors_per_cluster
            needed = fat_table_sectors(cluster_count, fs_type)
            if needed > fat_sectors:
                fat_sectors = needed
                continue
            if min_clusters <= cluster_count <= max_clusters:
                fat_start  = RESERVED_SECTORS
                root_start = fat_start + NUM_FATS * fat_sectors
                data_start = root_start + root_dir_sectors
                return {
                    "fs_type":             fs_type,
                    "use_mbr":             use_mbr,
                    "part_start":          part_start,
                    "part_sectors":        part_sectors,
                    "part_type":           MBR_PART_TYPE_FAT16 if fs_type == "fat16" else MBR_PART_TYPE_FAT12,
                    "total_sectors":       total_sectors,
                    "root_entries":        root_entries,
                    "sectors_per_cluster": sectors_per_cluster,
                    "fat_sectors":         fat_sectors,
                    "root_dir_sectors":    root_dir_sectors,
                    "cluster_count":       cluster_count,
                    "fat_start":           fat_start,
                    "root_start":          root_start,
                    "data_start":          data_start,
                }
            break

    raise ValueError(
        f"cannot build a {fs_type.upper()} volume of {part_sectors} partition sectors "
        f"({total_sectors * SECTOR_SIZE} bytes total); adjust --size-mib or --fs"
    )


def build_mbr(geom, serial):
    """Renders LBA 0 MBR with one primary partition entry and 0x55AA signature."""

    mbr = bytearray(SECTOR_SIZE)
    struct.pack_into("<I", mbr, 440, serial)  # Windows/Linux disk signature

    start_lba = geom["part_start"]
    part_sectors = geom["part_sectors"]
    end_lba = start_lba + part_sectors - 1

    entry = bytearray(16)
    entry[0] = 0x00  # non-bootable data partition
    entry[1:4] = lba_to_chs(start_lba)
    entry[4] = geom["part_type"]
    entry[5:8] = lba_to_chs(end_lba)
    struct.pack_into("<II", entry, 8, start_lba, part_sectors)

    mbr[446:462] = entry
    mbr[510:512] = b"\x55\xAA"
    return bytes(mbr)


def build_boot_sector(geom, label_bytes, serial):
    """Renders the VBR (partition sector 0): jump, OEM name, BPB, ext BPB, 0x55AA."""

    part_sectors = geom["part_sectors"]
    total16 = part_sectors if part_sectors <= 0xFFFF else 0
    total32 = 0 if total16 else part_sectors
    fs_label = b"FAT16   " if geom["fs_type"] == "fat16" else b"FAT12   "

    sector  = b"\xEB\x3C\x90"      # jump over the BPB to the (empty) boot code
    sector += b"MSWIN4.1"          # OEM name; broadly compatible with hosts
    sector += struct.pack(
        "<HBHBHHBHHHII",
        SECTOR_SIZE,
        geom["sectors_per_cluster"],
        RESERVED_SECTORS,
        NUM_FATS,
        geom["root_entries"],
        total16,
        MEDIA,
        geom["fat_sectors"],
        SECTORS_PER_TRACK,
        NUM_HEADS,
        geom["part_start"],        # hidden sectors = partition start LBA
        total32,
    )
    sector += struct.pack("<BBB", 0x80, 0x00, 0x29)  # drive number, reserved, ext boot sig
    sector += struct.pack("<I", serial)              # volume serial number
    sector += label_bytes                            # volume label (11 bytes)
    sector += fs_label                               # filesystem type (8 bytes)
    sector += b"\x00" * (SECTOR_SIZE - 2 - len(sector))
    sector += b"\x55\xAA"
    return sector


def build_fat(geom):
    """Renders one FAT: media/EOC markers in entries 0/1, all clusters free."""

    fat = bytearray(geom["fat_sectors"] * SECTOR_SIZE)
    if geom["fs_type"] == "fat16":
        struct.pack_into("<HH", fat, 0, 0xFF00 | MEDIA, 0xFFFF)
    else:
        # Entry 0 = 0xF00 | media, entry 1 = 0xFFF; packed as F8 FF FF for media 0xF8.
        fat[0] = MEDIA
        fat[1] = 0xFF
        fat[2] = 0xFF
    return bytes(fat)


def build_root_directory(geom, label_bytes):
    """Renders the root directory area: a single volume-label entry."""

    entry  = label_bytes                  # 0..10  name (the label itself)
    entry += b"\x08"                      # 11     attribute: volume label
    entry += b"\x00"                      # 12     reserved (NT case flags)
    entry += b"\x00"                      # 13     creation time, 10ms units
    entry += struct.pack("<H", 0)         # 14..15 creation time
    entry += struct.pack("<H", DOS_DATE)  # 16..17 creation date
    entry += struct.pack("<H", DOS_DATE)  # 18..19 last access date
    entry += struct.pack("<H", 0)         # 20..21 high word of first cluster
    entry += struct.pack("<H", 0)         # 22..23 last write time
    entry += struct.pack("<H", DOS_DATE)  # 24..25 last write date
    entry += struct.pack("<H", 0)         # 26..27 first cluster (0 for a label)
    entry += struct.pack("<I", 0)         # 28..31 file size (0 for a label)

    area = bytearray(geom["root_dir_sectors"] * SECTOR_SIZE)
    area[:len(entry)] = entry
    return bytes(area)


def build_image(size_mib, label, fs_arg="auto", mbr_arg=None):
    """Builds the whole image; returns (image_bytes, geometry, label_bytes)."""

    if size_mib < 1:
        raise ValueError("--size-mib must be at least 1")

    fs_type, use_mbr = resolve_format(size_mib, fs_arg, mbr_arg)
    label_bytes   = normalize_label(label)
    total_sectors = size_mib * 1024 * 1024 // SECTOR_SIZE
    geom          = compute_geometry(total_sectors, fs_type, use_mbr)
    serial        = ((0x21C4 << 16) | (total_sectors & 0xFFFF)) & 0xFFFFFFFF

    image = bytearray(total_sectors * SECTOR_SIZE)
    if use_mbr:
        image[0:SECTOR_SIZE] = build_mbr(geom, serial)

    vol_offset = geom["part_start"] * SECTOR_SIZE
    boot  = build_boot_sector(geom, label_bytes, serial)
    fat   = build_fat(geom)
    root  = build_root_directory(geom, label_bytes)

    image[vol_offset:vol_offset + SECTOR_SIZE] = boot
    for copy in range(NUM_FATS):
        start = vol_offset + (geom["fat_start"] + copy * geom["fat_sectors"]) * SECTOR_SIZE
        image[start:start + len(fat)] = fat
    root_start = vol_offset + geom["root_start"] * SECTOR_SIZE
    image[root_start:root_start + len(root)] = root

    return bytes(image), geom, label_bytes


def fat_entry(fat, index, fs_type):
    """Decodes one 12-bit or 16-bit FAT entry."""

    if fs_type == "fat16":
        return struct.unpack_from("<H", fat, index * 2)[0]
    offset = index * 3 // 2
    if index & 1:
        return (fat[offset] >> 4) | (fat[offset + 1] << 4)
    return fat[offset] | ((fat[offset + 1] & 0x0F) << 8)


def verify_image(path, image, geom, label_bytes):
    """Re-reads the written file and re-parses MBR / BPB / FATs / root directory.

    Returns a list of problems; an empty list means the image is consistent.
    """

    problems = []
    fs_type = geom["fs_type"]
    use_mbr = geom["use_mbr"]

    def check(condition, message):
        if not condition:
            problems.append(message)

    data = Path(path).read_bytes()
    check(len(data) == len(image), f"file size {len(data)} != generated {len(image)} bytes")
    check(data == image, "file bytes differ from the generated image")
    if len(data) < SECTOR_SIZE:
        return problems

    vol_lba = 0
    expected_vol_sectors = len(data) // SECTOR_SIZE

    if use_mbr:
        mbr = data[:SECTOR_SIZE]
        check(mbr[510:512] == b"\x55\xAA", "MBR missing 0x55AA signature")
        p1 = mbr[446:462]
        p_type = p1[4]
        p_start, p_count = struct.unpack_from("<II", p1, 8)
        check(p_type == geom["part_type"],
              f"MBR partition 1 type 0x{p_type:02x} != 0x{geom['part_type']:02x}")
        check(p_start == geom["part_start"],
              f"MBR partition 1 start LBA {p_start} != {geom['part_start']}")
        check(p_count == geom["part_sectors"],
              f"MBR partition 1 sectors {p_count} != {geom['part_sectors']}")
        check(mbr[462:510] == b"\x00" * 48, "MBR partitions 2..4 are not empty")
        vol_lba = p_start
        expected_vol_sectors = p_count
        print(f"  MBR: partition 1 type 0x{p_type:02x}, start LBA {p_start}, "
              f"{p_count} sectors ({p_count * SECTOR_SIZE // (1024 * 1024)} MiB)")

    vol_offset = vol_lba * SECTOR_SIZE
    vol = data[vol_offset:vol_offset + expected_vol_sectors * SECTOR_SIZE]
    if len(vol) < SECTOR_SIZE:
        problems.append("volume region is truncated")
        return problems

    expected_fs_label = b"FAT16   " if fs_type == "fat16" else b"FAT12   "
    boot = vol[:SECTOR_SIZE]
    check(boot[510:512] == b"\x55\xAA", "missing 0x55AA boot signature")
    check(boot[0:3] == b"\xEB\x3C\x90", "unexpected jump instruction")
    check(boot[3:11] == b"MSWIN4.1", "unexpected OEM name")
    check(boot[54:62] == expected_fs_label,
          f"filesystem type field {boot[54:62]!r} != {expected_fs_label!r}")
    check(boot[38] == 0x29, "missing extended boot signature (0x29)")
    check(boot[43:54] == label_bytes,
          f"BPB volume label {boot[43:54]!r} != requested {label_bytes!r}")

    (bytes_per_sector, sectors_per_cluster, reserved_sectors, num_fats, root_entries,
     total16, media, fat_sectors, sectors_per_track, num_heads, hidden_sectors,
     total32) = struct.unpack_from("<HBHBHHBHHHII", boot, 11)

    check(bytes_per_sector == SECTOR_SIZE, f"BPB bytes/sector {bytes_per_sector} != {SECTOR_SIZE}")
    check(reserved_sectors == RESERVED_SECTORS, "BPB reserved sector count mismatch")
    check(num_fats == NUM_FATS, f"BPB declares {num_fats} FATs, expected {NUM_FATS}")
    check(root_entries == geom["root_entries"], "BPB root entry count mismatch")
    check(media == MEDIA, f"BPB media byte 0x{media:02x} != 0x{MEDIA:02x}")
    check(hidden_sectors == vol_lba,
          f"BPB hidden_sectors {hidden_sectors} != partition start {vol_lba}")
    check((sectors_per_track, num_heads) == (SECTORS_PER_TRACK, NUM_HEADS),
          "BPB CHS geometry mismatch")

    # Re-derive the layout from the parsed BPB alone, then compare with the generator.
    part_sectors     = total16 if total16 else total32
    root_dir_sectors = (root_entries * 32 + bytes_per_sector - 1) // bytes_per_sector
    fat_start        = reserved_sectors
    root_start       = fat_start + num_fats * fat_sectors
    data_start       = root_start + root_dir_sectors
    cluster_count    = (part_sectors - data_start) // sectors_per_cluster

    expected = {
        "part_sectors": part_sectors, "sectors_per_cluster": sectors_per_cluster,
        "fat_sectors": fat_sectors, "root_dir_sectors": root_dir_sectors,
        "cluster_count": cluster_count, "fat_start": fat_start,
        "root_start": root_start, "data_start": data_start,
    }
    for key, value in expected.items():
        check(geom[key] == value, f"parsed BPB {key}={value} != generated {geom[key]}")

    if fs_type == "fat16":
        check(FAT16_MIN_CLUSTERS <= cluster_count <= FAT16_MAX_CLUSTERS,
              f"cluster count {cluster_count} is outside FAT16 range {FAT16_MIN_CLUSTERS}..{FAT16_MAX_CLUSTERS}")
        check(fat_sectors * bytes_per_sector >= (cluster_count + 2) * 2,
              "FAT16 table is too small to hold every cluster entry")
    else:
        check(1 <= cluster_count <= FAT12_MAX_CLUSTERS,
              f"cluster count {cluster_count} is outside FAT12 range 1..{FAT12_MAX_CLUSTERS}")
        check(fat_sectors * bytes_per_sector >= ((cluster_count + 2) * 3 + 1) // 2,
              "FAT12 table is too small to hold every cluster entry")

    check(data_start + cluster_count * sectors_per_cluster <= part_sectors,
          "data area runs past the end of the volume")

    print(f"  BPB: {bytes_per_sector} B/sector, {sectors_per_cluster} sector(s)/cluster, "
          f"{reserved_sectors} reserved, {num_fats} FATs x {fat_sectors} sectors, "
          f"{root_entries} root entries, {part_sectors} volume sectors, hidden {hidden_sectors}, media 0x{media:02x}")
    print(f"  layout: FAT@{fat_start}, root dir@{root_start} ({root_dir_sectors} sectors), "
          f"data@{data_start}, {cluster_count} clusters ({fs_type.upper()})")

    # Both FAT copies must be present, identical, and correctly initialised.
    fat_size = fat_sectors * bytes_per_sector
    fats = [vol[(fat_start + i * fat_sectors) * bytes_per_sector:][:fat_size]
            for i in range(num_fats)]
    check(all(len(f) == fat_size for f in fats), "FAT copy is truncated")
    check(all(f == fats[0] for f in fats), "FAT copies are not identical")
    if fats and len(fats[0]) == fat_size:
        fat = fats[0]
        exp0 = (0xFF00 | media) if fs_type == "fat16" else (0xF00 | media)
        exp1 = 0xFFFF if fs_type == "fat16" else 0xFFF
        e0 = fat_entry(fat, 0, fs_type)
        e1 = fat_entry(fat, 1, fs_type)
        check(e0 == exp0, f"FAT entry 0 = 0x{e0:x}, expected 0x{exp0:x}")
        check(e1 == exp1, f"FAT entry 1 = 0x{e1:x}, expected 0x{exp1:x}")
        busy = [n for n in range(2, cluster_count + 2) if fat_entry(fat, n, fs_type) != 0]
        check(not busy, f"FAT marks clusters as in use on a fresh volume: {busy[:8]}")
        print(f"  FAT: {num_fats} identical copies of {fat_size} bytes; entry0=0x{e0:x}, "
              f"entry1=0x{e1:x}, {cluster_count} free clusters")

    # Root directory: one volume label entry, everything else empty.
    root_size = root_dir_sectors * bytes_per_sector
    root = vol[root_start * bytes_per_sector:][:root_size]
    check(len(root) == root_size, "root directory area is truncated")
    if len(root) == root_size:
        entry = root[:32]
        check(entry[0:11] == label_bytes,
              f"root volume label {entry[0:11]!r} != requested {label_bytes!r}")
        check(entry[11] == 0x08, f"root entry attribute 0x{entry[11]:02x} != 0x08 (volume label)")
        check(struct.unpack_from("<H", entry, 26)[0] == 0, "volume label entry has a first cluster")
        check(struct.unpack_from("<I", entry, 28)[0] == 0, "volume label entry has a non-zero size")
        check(root[32:] == b"\x00" * (root_size - 32), "root directory has stray entries")
        print(f"  root dir: {root_size} bytes, entry0 = volume label {entry[0:11].decode('ascii')!r}, "
              f"attr 0x{entry[11]:02x}, cluster 0, size 0; remaining entries empty")

    check(vol[data_start * bytes_per_sector:] == b"\x00" * (len(vol) - data_start * bytes_per_sector),
          "data area is not zero-filled")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate a FAT12 or FAT16 (optionally MBR-partitioned) disk image for mass_storage (offline)."
    )
    parser.add_argument("output", type=Path, help="image file to write, e.g. disk.img")
    parser.add_argument(
        "--size-mib", type=int, default=DEFAULT_SIZE_MIB,
        help=f"image size in MiB (default {DEFAULT_SIZE_MIB}; >=16 auto-selects FAT16 + MBR)"
    )
    parser.add_argument(
        "--fs", choices=("auto", "fat12", "fat16"), default="auto",
        help="filesystem type: auto (FAT12 <16MiB, FAT16 >=16MiB), fat12, or fat16"
    )
    mbr_group = parser.add_mutually_exclusive_group()
    mbr_group.add_argument(
        "--mbr", dest="mbr", action="store_true", default=None,
        help="include an MBR partition table (default for FAT16; recommended for Android)"
    )
    mbr_group.add_argument(
        "--no-mbr", dest="mbr", action="store_false",
        help="omit MBR partition table (superfloppy; default for FAT12)"
    )
    parser.add_argument(
        "--label", default=DEFAULT_LABEL,
        help=f"volume label, up to 11 characters (default {DEFAULT_LABEL!r})"
    )
    args = parser.parse_args(argv)

    try:
        image, geom, label_bytes = build_image(args.size_mib, args.label, args.fs, args.mbr)
    except ValueError as exc:
        parser.error(str(exc))

    args.output.write_bytes(image)
    layout_tag = f"{geom['fs_type'].upper()}+MBR" if geom["use_mbr"] else f"{geom['fs_type'].upper()} superfloppy"
    print(f"Wrote {args.output}: {len(image)} bytes "
          f"({geom['total_sectors']} sectors x {SECTOR_SIZE} B), {layout_tag}, "
          f"label {label_bytes.decode('ascii').rstrip()!r}")

    print("Read-back self-check:")
    problems = verify_image(args.output, image, geom, label_bytes)
    if problems:
        for problem in problems:
            print(f"  FAIL: {problem}", file=sys.stderr)
        print("SELF-CHECK FAILED", file=sys.stderr)
        return 1

    print("SELF-CHECK OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
