#!/usr/bin/env python3
"""Filesystem-layer fuzz mutators for the FD21C "USB storage / filesystem" target.

Pure standard library (no facedancer, no pyserial) so the offline mutator/geometry
tests run in the base self-check. The device side (fuzz_model/umass) imports this
lazily and writes the mutated bytes straight into the RawDiskImage mmap, so the host
that mounts the emulated U-disk parses the corrupted FAT structures.

build_seed_image() produces a deterministic, *valid* FAT12/FAT16 image that already
contains:
  - README.TXT      a short-name file (1 cluster, fixed content pattern)
  - "A Long File Name.log"  a long-name file (LFN entries + short entry)
so every layer (MBR / BPB / FAT / dir / LFN / chain / content) has a real target.

Each mutator has the signature  fn(buf: bytearray, geom, layout, rng) -> None,
edits in place, and MUST preserve len(buf) (the device mmap is fixed-size).
"""

import struct

import make_disk_image as mdi

SECTOR_SIZE = mdi.SECTOR_SIZE

# -- FAT entry helpers (12/16-bit), operating on the whole image buffer ---------

EOC = {"fat12": 0xFFF, "fat16": 0xFFFF}
BAD = {"fat12": 0xFF7, "fat16": 0xFFF7}


def set_fat_entry(buf, fat_off, index, value, fs_type):
    """Write one 12-bit or 16-bit FAT entry at image offset fat_off."""
    if fs_type == "fat16":
        struct.pack_into("<H", buf, fat_off + index * 2, value & 0xFFFF)
        return
    o = fat_off + index * 3 // 2
    if index & 1:
        buf[o] = (buf[o] & 0x0F) | ((value << 4) & 0xF0)
        buf[o + 1] = (value >> 4) & 0xFF
    else:
        buf[o] = value & 0xFF
        buf[o + 1] = (buf[o + 1] & 0xF0) | ((value >> 8) & 0x0F)


def _set_fat_both(buf, layout, index, value, fs_type):
    for fat_off in layout["fat_offs"]:
        set_fat_entry(buf, fat_off, index, value, fs_type)


def short_checksum(name11):
    """FAT LFN short-name checksum (name11 is the 11-byte 8.3 field)."""
    s = 0
    for c in name11:
        s = (((s & 1) << 7) + (s >> 1) + c) & 0xFF
    return s


def _lfn_entry(seq, chars13, checksum):
    """Render a 32-byte LFN entry. chars13: list of 13 UTF-16 code units."""
    e = bytearray(32)
    e[0] = seq
    e[11] = 0x0F          # LFN attribute
    e[12] = 0x00
    e[13] = checksum & 0xFF
    e[26:28] = b"\x00\x00"
    slots = [(1, 5), (14, 11), (28, 13)]  # (byte offset, count start index)
    # positions: chars[0:5] at 1, chars[5:11] at 14, chars[11:13] at 28
    for i, ch in enumerate(chars13):
        if i < 5:
            off = 1 + i * 2
        elif i < 11:
            off = 14 + (i - 5) * 2
        else:
            off = 28 + (i - 11) * 2
        struct.pack_into("<H", e, off, ch)
    return bytes(e)


def _dir_entry(name11, attr, first_cluster, size):
    """Render a 32-byte 8.3 directory entry."""
    e = bytearray(32)
    e[0:11] = name11
    e[11] = attr
    struct.pack_into("<H", e, 16, mdi.DOS_DATE)   # creation date
    struct.pack_into("<H", e, 18, mdi.DOS_DATE)   # last access
    struct.pack_into("<H", e, 24, mdi.DOS_DATE)   # last write date
    struct.pack_into("<H", e, 20, (first_cluster >> 16) & 0xFFFF)
    struct.pack_into("<H", e, 26, first_cluster & 0xFFFF)
    struct.pack_into("<I", e, 28, size)
    return bytes(e)


README_CONTENT = b"FD21C-FS-FUZZ seed file. " * 4  # ~100 bytes, recognizable pattern
LONG_NAME = "A Long File Name.log"
LONG_SHORT = b"ALONGF~1LOG"


def build_seed_image(size_mib, label, fs_type, use_mbr):
    """Return (image_bytes, geom, layout) for a valid FAT12/16 image with planted
    objects, plus a layout dict giving every mutator an exact byte offset."""
    img, geom, _label = mdi.build_image(size_mib, label, fs_type, use_mbr)
    buf = bytearray(img)
    fs = geom["fs_type"]
    vol = geom["part_start"] * SECTOR_SIZE
    fat_offs = [vol + (geom["fat_start"] + c * geom["fat_sectors"]) * SECTOR_SIZE
                for c in range(mdi.NUM_FATS)]
    root_off = vol + geom["root_start"] * SECTOR_SIZE
    data_off = vol + geom["data_start"] * SECTOR_SIZE
    cl_bytes = geom["sectors_per_cluster"] * SECTOR_SIZE

    def cluster_off(n):
        return data_off + (n - 2) * cl_bytes

    layout = {
        "mbr_off": 0 if geom["use_mbr"] else None,
        "boot_off": vol,
        "fat_offs": fat_offs,
        "fat_bytes": geom["fat_sectors"] * SECTOR_SIZE,
        "root_off": root_off,
        "root_bytes": geom["root_dir_sectors"] * SECTOR_SIZE,
        "data_off": data_off,
        "cluster_bytes": cl_bytes,
        "cluster_count": geom["cluster_count"],
    }

    # --- plant README.TXT at root entry slot 1 (slot 0 is the volume label), cluster 2
    f_clu = 2
    f_entry_off = root_off + 32
    buf[f_entry_off:f_entry_off + 32] = _dir_entry(b"README  TXT", 0x20, f_clu, len(README_CONTENT))
    _set_fat_both(buf, {"fat_offs": fat_offs}, f_clu, EOC[fs], fs)
    f_data = cluster_off(f_clu)
    buf[f_data:f_data + len(README_CONTENT)] = README_CONTENT
    layout["file"] = {
        "dir_entry_off": f_entry_off, "first_cluster": f_clu, "chain": [f_clu],
        "data_off": f_data, "data_len": len(README_CONTENT), "size": len(README_CONTENT),
    }

    # --- plant the long-name file: 2 LFN entries + short entry (slots 2,3,4), cluster 3
    l_clu = 3
    cksum = short_checksum(LONG_SHORT)
    units = [ord(c) for c in LONG_NAME]            # 20 code units
    # piece 1 = units[0:13]; piece 2 = units[13:] + NUL + 0xFFFF padding
    p1 = units[0:13]
    p2 = units[13:] + [0x0000]
    p2 += [0xFFFF] * (13 - len(p2))
    lfn2_off = root_off + 64
    lfn1_off = root_off + 96
    short_off = root_off + 128
    buf[lfn2_off:lfn2_off + 32] = _lfn_entry(0x40 | 2, p2, cksum)   # last piece, physically first
    buf[lfn1_off:lfn1_off + 32] = _lfn_entry(1, p1, cksum)
    buf[short_off:short_off + 32] = _dir_entry(LONG_SHORT, 0x20, l_clu, 32)
    _set_fat_both(buf, {"fat_offs": fat_offs}, l_clu, EOC[fs], fs)
    l_data = cluster_off(l_clu)
    buf[l_data:l_data + 32] = b"long-name payload" + b"\x00" * 15
    layout["lfnfile"] = {
        "lfn_entry_offs": [lfn2_off, lfn1_off], "short_entry_off": short_off,
        "checksum": cksum, "first_cluster": l_clu, "data_off": l_data, "size": 32,
    }

    return bytes(buf), geom, layout


# =====================================================================
#  Per-layer mutators
# =====================================================================

def _fs(geom):
    return geom["fs_type"]


# ---- Layer 1: MBR / partition table (use_mbr only) ----
def m_mbr_sig_bad(buf, geom, layout, rng):
    buf[510] = 0x00; buf[511] = 0x00


def m_mbr_parttype(buf, geom, layout, rng):
    buf[446 + 4] = 0xEE  # GPT-protective, conflicts with the declared FAT


def m_mbr_start_oob(buf, geom, layout, rng):
    struct.pack_into("<I", buf, 446 + 8, 0xFFFFFFFF)


def m_mbr_sectors_huge(buf, geom, layout, rng):
    struct.pack_into("<I", buf, 446 + 12, 0xFFFFFFFF)


def m_mbr_bootflag(buf, geom, layout, rng):
    buf[446 + 0] = 0x7F  # neither 0x00 nor 0x80


# ---- Layer 2: BPB / boot sector ----
def _b(layout, off):
    return layout["boot_off"] + off


def m_bpb_bps(buf, geom, layout, rng):
    struct.pack_into("<H", buf, _b(layout, 11), 0)


def m_bpb_spc(buf, geom, layout, rng):
    buf[_b(layout, 13)] = 3  # not a power of two


def m_bpb_reserved0(buf, geom, layout, rng):
    struct.pack_into("<H", buf, _b(layout, 14), 0)


def m_bpb_numfats(buf, geom, layout, rng):
    buf[_b(layout, 16)] = 0


def m_bpb_fatsz0(buf, geom, layout, rng):
    struct.pack_into("<H", buf, _b(layout, 22), 0)


def m_bpb_media(buf, geom, layout, rng):
    buf[_b(layout, 21)] = 0x00


def m_bpb_sig_bad(buf, geom, layout, rng):
    buf[_b(layout, 510)] = 0x00; buf[_b(layout, 511)] = 0x00


def m_bpb_fstype_lie(buf, geom, layout, rng):
    buf[_b(layout, 54):_b(layout, 54) + 8] = b"FAT32   "


# ---- Layer 3: FAT table ----
def m_fat_media_mismatch(buf, geom, layout, rng):
    _set_fat_both(buf, layout, 0, 0x0F00, _fs(geom))  # entry0 low byte != media


def m_fat_eoc_bad(buf, geom, layout, rng):
    _set_fat_both(buf, layout, 1, 0x0000, _fs(geom))  # reserved EOC -> non-EOC


def m_fat_copies_divergent(buf, geom, layout, rng):
    # Only corrupt the 2nd FAT copy so the two tables disagree.
    set_fat_entry(buf, layout["fat_offs"][1], 2, 0x0005, _fs(geom))


def m_fat_badcluster(buf, geom, layout, rng):
    free = layout["cluster_count"]  # a cluster index near the end, still in range
    idx = max(4, layout["cluster_count"] - 1)
    _set_fat_both(buf, layout, idx, BAD[_fs(geom)], _fs(geom))


def m_fat_oob_next(buf, geom, layout, rng):
    _set_fat_both(buf, layout, layout["file"]["first_cluster"],
                  layout["cluster_count"] + 50, _fs(geom))


# ---- Layer 4: directory entries ----
def _de(layout):
    return layout["file"]["dir_entry_off"]


def m_dir_attr_bad(buf, geom, layout, rng):
    buf[_de(layout) + 11] = 0x0F  # looks like an LFN slot for a data file


def m_dir_cluster_oob(buf, geom, layout, rng):
    struct.pack_into("<H", buf, _de(layout) + 26, (layout["cluster_count"] + 99) & 0xFFFF)


def m_dir_size_mismatch(buf, geom, layout, rng):
    struct.pack_into("<I", buf, _de(layout) + 28, 0x7FFFFFFF)  # far bigger than the chain/volume


def m_dir_name_ctrl(buf, geom, layout, rng):
    buf[_de(layout) + 2] = 0x00  # embedded NUL in the 8.3 name


# ---- Layer 5: LFN entries ----
def m_lfn_checksum(buf, geom, layout, rng):
    for off in layout["lfnfile"]["lfn_entry_offs"]:
        buf[off + 13] = (layout["lfnfile"]["checksum"] ^ 0xFF) & 0xFF


def m_lfn_orphan(buf, geom, layout, rng):
    # Blank the short entry but keep the LFN entries -> orphaned LFN run.
    off = layout["lfnfile"]["short_entry_off"]
    buf[off] = 0xE5


def m_lfn_seq_bad(buf, geom, layout, rng):
    # Drop the 0x40 "last" flag from the terminal LFN entry.
    off = layout["lfnfile"]["lfn_entry_offs"][0]
    buf[off] = buf[off] & ~0x40


# ---- Layer 6: cluster chain (planted file's allocation) ----
def m_chain_reserved(buf, geom, layout, rng):
    _set_fat_both(buf, layout, layout["file"]["first_cluster"], 1, _fs(geom))  # -> reserved cluster 1


def m_chain_selfloop(buf, geom, layout, rng):
    c = layout["file"]["first_cluster"]
    _set_fat_both(buf, layout, c, c, _fs(geom))  # self-referential loop


def m_chain_truncate(buf, geom, layout, rng):
    # Make the file claim size > 1 cluster but terminate at the first (already EOC):
    struct.pack_into("<I", buf, _de(layout) + 28, layout["cluster_bytes"] * 4)


# ---- Layer 7: file content (metadata untouched) ----
def _fd(layout):
    f = layout["file"]
    return f["data_off"], f["data_len"]


def m_content_zero(buf, geom, layout, rng):
    o, n = _fd(layout); buf[o:o + n] = b"\x00" * n


def m_content_ff(buf, geom, layout, rng):
    o, n = _fd(layout); buf[o:o + n] = b"\xff" * n


def m_content_random(buf, geom, layout, rng):
    o, n = _fd(layout); buf[o:o + n] = bytes(rng.randrange(256) for _ in range(n))


def m_content_bitflip(buf, geom, layout, rng):
    o, n = _fd(layout)
    for _ in range(max(1, n // 8)):
        i = o + rng.randrange(n)
        buf[i] ^= 1 << rng.randrange(8)


def m_content_overrun(buf, geom, layout, rng):
    # Fill the rest of the allocated cluster past the declared size.
    o, n = _fd(layout)
    end = o + (layout["cluster_bytes"] - (n % layout["cluster_bytes"] or layout["cluster_bytes"]))
    for i in range(o + n, min(o + layout["cluster_bytes"], len(buf))):
        buf[i] = 0x41


FS_MUTATORS = {
    # mbr
    "mbr-sig-bad": m_mbr_sig_bad, "mbr-parttype": m_mbr_parttype, "mbr-start-oob": m_mbr_start_oob,
    "mbr-sectors-huge": m_mbr_sectors_huge, "mbr-bootflag": m_mbr_bootflag,
    # bpb
    "bpb-bps": m_bpb_bps, "bpb-spc": m_bpb_spc, "bpb-reserved0": m_bpb_reserved0,
    "bpb-numfats": m_bpb_numfats, "bpb-fatsz0": m_bpb_fatsz0, "bpb-media": m_bpb_media,
    "bpb-sig-bad": m_bpb_sig_bad, "bpb-fstype-lie": m_bpb_fstype_lie,
    # fat
    "fat-media-mismatch": m_fat_media_mismatch, "fat-eoc-bad": m_fat_eoc_bad,
    "fat-copies-divergent": m_fat_copies_divergent, "fat-badcluster": m_fat_badcluster,
    "fat-oob-next": m_fat_oob_next,
    # dir
    "dir-attr-bad": m_dir_attr_bad, "dir-cluster-oob": m_dir_cluster_oob,
    "dir-size-mismatch": m_dir_size_mismatch, "dir-name-ctrl": m_dir_name_ctrl,
    # lfn
    "lfn-checksum": m_lfn_checksum, "lfn-orphan": m_lfn_orphan, "lfn-seq-bad": m_lfn_seq_bad,
    # chain
    "chain-reserved": m_chain_reserved, "chain-selfloop": m_chain_selfloop, "chain-truncate": m_chain_truncate,
    # content
    "content-zero": m_content_zero, "content-ff": m_content_ff, "content-random": m_content_random,
    "content-bitflip": m_content_bitflip, "content-overrun": m_content_overrun,
}

LAYER_OF = {
    "mbr": ["mbr-sig-bad", "mbr-parttype", "mbr-start-oob", "mbr-sectors-huge", "mbr-bootflag"],
    "bpb": ["bpb-bps", "bpb-spc", "bpb-reserved0", "bpb-numfats", "bpb-fatsz0", "bpb-media", "bpb-sig-bad", "bpb-fstype-lie"],
    "fat": ["fat-media-mismatch", "fat-eoc-bad", "fat-copies-divergent", "fat-badcluster", "fat-oob-next"],
    "dir": ["dir-attr-bad", "dir-cluster-oob", "dir-size-mismatch", "dir-name-ctrl"],
    "lfn": ["lfn-checksum", "lfn-orphan", "lfn-seq-bad"],
    "chain": ["chain-reserved", "chain-selfloop", "chain-truncate"],
    "content": ["content-zero", "content-ff", "content-random", "content-bitflip", "content-overrun"],
}
TARGET_OF = {"mbr": "fs_mbr", "bpb": "fs_bpb", "fat": "fs_fat", "dir": "fs_dir",
             "lfn": "fs_lfn", "chain": "fs_chain", "content": "fs_content"}


def fs_cases(layers=None, fs_type="fat16", use_mbr=True):
    """Build the fuzz case list for the filesystem target, filtered by layer and format."""
    layers = layers or list(LAYER_OF)
    cases = []
    for layer in layers:
        if layer not in LAYER_OF:
            continue
        if layer == "mbr" and not use_mbr:
            continue  # superfloppy has no MBR
        for i, mode in enumerate(LAYER_OF[layer]):
            cases.append({
                "target": TARGET_OF[layer], "field": mode, "offset": 0, "width": 0,
                "strategy": "fs", "mode": mode, "layer": layer, "seed": i + 1,
            })
    return cases
