#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out="$root/build/control-boot-tests"
mkdir -p "$out"
compiler=${CC:-cc}
"$compiler" -std=c11 -Wall -Wextra -Werror -Wno-misleading-indentation \
  -g -fsanitize=address,undefined -fno-omit-frame-pointer \
  -I"$root/bootloader" -I"$root/include" \
  "$root/bootloader/core.c" "$root/src/protocol.c" "$root/bootloader/tests/test_core.c" \
  -o "$out/test_core"
"$out/test_core"
