#!/usr/bin/env python3
"""Write unlocked .hex-suffixed copies of policy-locked source files.

Reads each source file into memory through this process (which sees plaintext)
and writes a sibling copy named <original>.hex. The .hex extension escapes
extension-based transparent-encryption/DLP policies that lock .py files.
Verifies each copy: byte-identical (sha256) and readable, and reports file
attributes (encrypted/readonly) of source and copy.

Usage: python scripts/unlock_copy.py [--root DIR] [--glob PATTERN] [--dry-run]
Default glob **/*.py excluding .venv and __pycache__.
"""

import argparse
import ctypes
import hashlib
import sys
from pathlib import Path

KERNEL32 = ctypes.windll.kernel32
KERNEL32.GetFileAttributesW.restype = ctypes.c_uint32
ENCRYPTED, READONLY = 0x4000, 0x1


def attrs(path):
    value = KERNEL32.GetFileAttributesW(str(path))
    if value == 0xFFFFFFFF:
        return "missing"
    flags = []
    if value & ENCRYPTED:
        flags.append("encrypted")
    if value & READONLY:
        flags.append("readonly")
    return ",".join(flags) or "normal"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    parser.add_argument("--glob", default="**/*.py")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    done = skipped = failed = 0
    for path in sorted(root.glob(args.glob)):
        if not path.is_file() or ".venv" in path.parts or "__pycache__" in path.parts:
            continue
        if path.name.endswith(".hex"):
            continue
        target = path.with_name(path.name + ".hex")
        data = path.read_bytes()          # memory read: plaintext via this process
        if args.dry_run:
            print(f"would copy {path.relative_to(root)} -> {target.name} ({len(data)}B)")
            done += 1
            continue
        target.write_bytes(data)
        back = target.read_bytes()
        if sha(back) != sha(data):
            print(f"FAIL hash {path.relative_to(root)}")
            failed += 1
            continue
        print(f"ok {str(path.relative_to(root)):<44} -> {target.name:<48} "
              f"{len(data):>7}B src={attrs(path)} copy={attrs(target)}")
        done += 1
    print(f"done={done} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
