#!/usr/bin/env python3
"""Compile the current USB HAL against register stubs; never accesses hardware."""
from pathlib import Path
import argparse
import os
import shlex
import subprocess
import sys


def main():
    firmware = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=os.environ.get("CC", "/usr/bin/clang" if sys.platform == "darwin" else "cc"))
    parser.add_argument("--sanitize", default="address,undefined", help="Use 'none' to disable native sanitizers")
    parser.add_argument("--output", type=Path, default=firmware / "build" / "host-hal")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    vendor = firmware / "vendor" / "wch" / "Peripheral" / "inc"
    upstream = (vendor / "ch32v30x.h").read_text()
    register_struct = upstream.split("/* USBOTG_FS Registers */", 1)[1].split("}USBFSD_TypeDef;", 1)[0] + "}USBFSD_TypeDef;"
    # Reuse the exact pinned struct; SDK offsetof assertions also execute here.
    (out / "ch32v30x.h").write_text(
        '#ifndef FD21C_GENERATED_REGISTER_MOCK_H\n#define FD21C_GENERATED_REGISTER_MOCK_H\n'
        '#include <stdint.h>\n#define __IO volatile\n' + register_struct +
        '\n#include "mock_device.h"\n#endif\n'
    )
    source = (firmware / "src" / "usb_hw_ch32.c").read_text()
    attribute = '__attribute__((interrupt("WCH-Interrupt-fast")))'
    if source.count(attribute) != 1:
        raise RuntimeError("Expected one WCH IRQ attribute; review native test adaptation")
    # Only the target-specific attribute differs; IRQ body and all DMA code
    # are read from the current application source, never a frozen test copy.
    (out / "usb_hw_test_impl.c").write_text(source.replace(attribute, ""))
    (out / "usb_core_test_impl.c").write_text((firmware / "src" / "usb_core.c").read_text())
    command = shlex.split(args.cc) + ["-std=gnu11", "-Wall", "-Wextra", "-Werror", "-g"]
    if args.sanitize != "none":
        command += [f"-fsanitize={args.sanitize}"]
    for path in (out, firmware / "tests" / "hal", firmware / "include", vendor):
        command += ["-I", str(path)]
    results = []
    for name in ("test_usb_hw", "test_usb_stack"):
        binary = out / name
        invocation = command + [str(firmware / "tests" / "hal" / f"{name}.c"), "-o", str(binary)]
        (out / f"{name}-command.txt").write_text(shlex.join(invocation) + "\n")
        subprocess.run(invocation, check=True, timeout=60)
        run = subprocess.run([str(binary)], check=True, timeout=30, text=True, capture_output=True)
        results.append(run.stdout + run.stderr)
        print(run.stdout, end="")
    (out / "result.txt").write_text("".join(results))



if __name__ == "__main__":
    main()
