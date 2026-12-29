#!/bin/sh
# Run a command in a private user+mount namespace in which arm64 Mach-O executables start under tests/platform/programs/machorun.c (a model of libSystem on Linux
# AArch64, itself run by qemu-aarch64): a program written by `yumic build --target=aarch64-macos` can then be started like any other file, also by test suites
# and by other programs.  THIS IS NOT macOS: it checks the generated code against a model of Darwin's ABI (docs/PLATFORMS.md).
#   MACHORUN=/path/to/machorun sh platform/with_macho_model.sh COMMAND [ARGS...]
# Needs an unprivileged user namespace with binfmt_misc support (kernel 6.7+); nothing outside the namespace is written.
set -eu
qemu=${YUMI_PLATFORM_TOOLS:-$HOME/.cache/yumiscript-platform-tools}/bin/qemu-aarch64-static
[ -x "$qemu" ] || { echo "qemu-aarch64-static not found: sh platform/fetch_test_tools.sh" >&2; exit 127; }
[ -x "${MACHORUN:-}" ] || { echo "MACHORUN does not name the built machorun" >&2; exit 127; }
if [ -z "${YUMI_MODEL_INNER:-}" ]; then
    export YUMI_MODEL_INNER=1
    exec unshare -Urm "$0" "$@"
fi
mount -t binfmt_misc none /proc/sys/fs/binfmt_misc
printf ':model-qemu:M::\\x7fELF\\x02\\x01\\x01\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x02\\x00\\xb7\\x00:\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\x00\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xfe\\xff\\xff\\xff:%s:PF' "$qemu" > /proc/sys/fs/binfmt_misc/register
printf ':model-macho:M::\\xcf\\xfa\\xed\\xfe\\x0c\\x00\\x00\\x01::%s:P' "$MACHORUN" > /proc/sys/fs/binfmt_misc/register
# macOS has no /proc: with YUMI_MODEL_NO_PROC=1 an empty directory stands in its place, so a program that leans on it fails here too
[ "${YUMI_MODEL_NO_PROC:-}" != 1 ] || mount -t tmpfs none /proc
exec "$@"
