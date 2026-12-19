#!/bin/sh
set -eu
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
output_dir="$project_dir/build/legacy-native"
mkdir -p "$output_dir"
if [ -z "${CC:-}" ]; then
    if [ "$(uname -s)" = Darwin ]; then CC=/usr/bin/clang; else CC=cc; fi
fi
for legacy_test in transport runtime maxusb; do
    # Each source path is added below without relying on workspace whitespace.
    set --
    case "$legacy_test" in
        transport) set -- "$project_dir/src/legacy_transport.c" ;;
        runtime) set -- "$project_dir/src/legacy_transport.c" "$project_dir/src/legacy_runtime.c" ;;
        maxusb) set -- "$project_dir/src/legacy_maxusb.c" "$project_dir/src/usb_core.c" "$project_dir/tests/mock_hardware.c" ;;
    esac
    "$CC" -std=c11 -Wall -Wextra -Werror -g -fsanitize=address,undefined \
        -fno-omit-frame-pointer -I"$project_dir/include" -I"$project_dir/tests" \
        "$@" "$project_dir/tests/test_legacy_$legacy_test.c" -o "$output_dir/test_$legacy_test"
    "$output_dir/test_$legacy_test"
done
