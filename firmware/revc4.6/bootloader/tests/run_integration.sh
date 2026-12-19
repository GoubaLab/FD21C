#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out="$root/build/control-boot-tests"
mkdir -p "$out"
compiler=${CC:-cc}
"$compiler" -std=c11 -Wall -Wextra -Werror -g \
  -fsanitize=address,undefined -fno-omit-frame-pointer \
  -I"$root/bootloader" -I"$root/include" \
  "$root/bootloader/core.c" "$root/src/protocol.c" "$root/bootloader/tests/bridge.c" \
  -o "$out/bridge"
node --test "$root/bootloader/tests/serial_core_integration.mjs"
