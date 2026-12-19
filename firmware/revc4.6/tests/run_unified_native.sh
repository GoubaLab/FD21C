#!/bin/sh
set -eu
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
output_dir="$project_dir/build/unified-native"
mkdir -p "$output_dir"
if [ -z "${CC:-}" ]; then
    if [ "$(uname -s)" = Darwin ]; then CC=/usr/bin/clang; else CC=cc; fi
fi
"$CC" -std=c11 -DFD21C_TEST_UID=1 -Wall -Wextra -Werror -g -fsanitize=address,undefined \
    -fno-omit-frame-pointer -DFD_UNIFIED_RUNTIME=1 -DBOARD_UART_BAUD=115200 \
    -I"$project_dir/include" -I"$project_dir/tests" \
    "$project_dir/src/protocol.c" "$project_dir/src/app.c" \
    "$project_dir/src/usb_core.c" "$project_dir/src/legacy_maxusb.c" \
    "$project_dir/src/legacy_transport.c" "$project_dir/src/unified_runtime.c" \
    "$project_dir/tests/unified_native_bridge.c" "$project_dir/tests/test_unified_runtime.c" \
    -o "$output_dir/test_unified_runtime"
"$output_dir/test_unified_runtime"
