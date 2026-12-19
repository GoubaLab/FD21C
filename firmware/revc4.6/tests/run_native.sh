#!/bin/sh
set -eu
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
output_dir="$project_dir/build/native"
mkdir -p "$output_dir"
if [ -z "${CC:-}" ]; then
    if [ "$(uname -s)" = Darwin ]; then CC=/usr/bin/clang; else CC=cc; fi
fi
"$CC" -std=c11 -DFD21C_TEST_UID=1 -Wall -Wextra -Werror -g -fsanitize=address,undefined \
    -I"$project_dir/include" -I"$project_dir/tests" \
    "$project_dir/src/protocol.c" "$project_dir/src/usb_core.c" "$project_dir/src/app.c" \
    "$project_dir/tests/mock_hardware.c" "$project_dir/tests/test_native.c" \
    "$project_dir/tests/test_core_review.c" "$project_dir/tests/test_proxy_core_review.c" \
    "$project_dir/tests/test_legacy_core_review.c" -o "$output_dir/test_native"
"$output_dir/test_native"
