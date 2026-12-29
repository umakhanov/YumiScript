#!/bin/sh
# Run a command in a private user+mount namespace in which AArch64 ELF files run under qemu-aarch64-static (binfmt_misc, flags P and F), so that programs started by
# an emulated AArch64 program (helper processes, `std.process.spawn`) work: qemu-user does not translate execve of a foreign-architecture file by itself.
#   sh platform/with_binfmt.sh COMMAND [ARGS...]        qemu: YUMI_PLATFORM_TOOLS/bin/qemu-aarch64-static (default ~/.cache/yumiscript-platform-tools)
# Needs an unprivileged user namespace with binfmt_misc support (kernel 6.7+) or root.  Nothing outside the namespace is written (as root without user namespaces: the host's
# binfmt handler is registered in a private mount namespace only).
set -eu
qemu=${YUMI_PLATFORM_TOOLS:-$HOME/.cache/yumiscript-platform-tools}/bin/qemu-aarch64-static
[ -x "$qemu" ] || { echo "qemu-aarch64-static not found: sh platform/fetch_test_tools.sh" >&2; exit 127; }
if [ -z "${YUMI_BINFMT_INNER:-}" ]; then
    export YUMI_BINFMT_INNER=1
    if unshare -Urm true 2>/dev/null; then exec unshare -Urm "$0" "$@"; fi
    if [ "$(id -u)" = 0 ]; then exec unshare -m "$0" "$@"; fi
    echo "needs an unprivileged user namespace or root" >&2; exit 126
fi
if [ ! -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ]; then
    mountpoint -q /proc/sys/fs/binfmt_misc 2>/dev/null || mount -t binfmt_misc none /proc/sys/fs/binfmt_misc
    printf ':qemu-aarch64:M::\\x7fELF\\x02\\x01\\x01\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x02\\x00\\xb7\\x00:\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\x00\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xfe\\xff\\xff\\xff:%s:PF' "$qemu" > /proc/sys/fs/binfmt_misc/register
fi
exec "$@"
