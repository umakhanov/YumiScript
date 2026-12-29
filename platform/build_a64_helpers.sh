#!/bin/sh
# Cross-build the AArch64 version of the SQLite helper `yhp-sqlite` (experiments/syslib/helpers/sqlite_helper.c + libsqlite3.a of an Alpine aarch64 sysroot, static, musl) with clang/lld,
# so that native programs built with `--target=aarch64-linux` can use std.sqlite under qemu (or on an AArch64 machine) with a helper of their own architecture.
#   sh platform/build_a64_helpers.sh [OUTDIR]       OUTDIR defaults to ${YUMI_PLATFORM_TOOLS:-$HOME/.cache/yumiscript-platform-tools}/a64-helpers
# Needs: clang and lld (llvm toolchain with the AArch64 backend), platform/fetch_test_tools.sh already run (apk.static), network to the Alpine package archive the first time (about 175 MB
# for the sysroot: musl-dev, sqlite-static, gcc for crt files and libgcc.a; created in DIR/a64-sysroot, nothing outside DIR is written).
# This is NOT the pinned reproducible release build of experiments/syslib/helpers/build.sh; it only gives a helper of the right architecture for tests.
# The Go helper yhp-tls cross-builds with `GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build` (tests/platform/test_aarch64.py, GoHelperForAarch64) and needs no sysroot.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
tools=${YUMI_PLATFORM_TOOLS:-$HOME/.cache/yumiscript-platform-tools}
out=${1:-$tools/a64-helpers}
root="$tools/a64-sysroot"
CDN=https://dl-cdn.alpinelinux.org/alpine/v3.25
[ -x "$tools/bin/apk.static" ] || { echo "run platform/fetch_test_tools.sh first (apk.static)" >&2; exit 1; }
command -v clang >/dev/null && command -v ld.lld >/dev/null || { echo "clang and lld are needed" >&2; exit 1; }
if [ ! -e "$root/usr/lib/libsqlite3.a" ]; then
    mkdir -p "$root"
    "$tools/bin/apk.static" --root "$root" --arch aarch64 --initdb --no-scripts --no-cache --allow-untrusted -X "$CDN/main" -X "$CDN/community" add musl-dev sqlite-dev sqlite-static gcc >/dev/null
fi
gcc_dir=$(ls -d "$root"/usr/lib/gcc/aarch64-alpine-linux-musl/* | head -1)
mkdir -p "$out"
clang --target=aarch64-alpine-linux-musl --sysroot="$root" -B"$gcc_dir" -L"$gcc_dir" -fuse-ld=lld -static -O2 -o "$out/yhp-sqlite" "$here/experiments/syslib/helpers/sqlite_helper.c" -lsqlite3 -lm
echo "built $out/yhp-sqlite ($(wc -c < "$out/yhp-sqlite") bytes, AArch64 static)"
