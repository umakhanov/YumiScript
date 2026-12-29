#!/bin/sh
# Run a command inside a root filesystem directory with /proc and /dev bind-mounted from the host, in a private mount namespace.
#   rootfs_run.sh ROOTFS QEMU_STATIC_AARCH64|- COMMAND [ARGS...]
# With a qemu-user-static binary as 2nd argument the root filesystem may be AArch64: a binfmt_misc handler for it is registered
# (inside a private user namespace when the kernel allows unprivileged ones, 6.7+; otherwise in the host kernel, which needs root and
# is left registered; if the host already has a qemu-aarch64 handler it is used as it is).  Nothing is written outside the namespace
# except in that last case.  Used by tests/platform/ and .github/workflows/platform-matrix.yml.
set -eu
root=$1; qemu=$2; shift 2
if [ -z "${YUMI_ROOTFS_INNER:-}" ]; then
    export YUMI_ROOTFS_INNER=1
    if unshare -Urm true 2>/dev/null; then exec unshare -Urm "$0" "$root" "$qemu" "$@"; fi
    if [ "$(id -u)" = 0 ]; then exec unshare -m "$0" "$root" "$qemu" "$@"; fi
    exec sudo -n --preserve-env=YUMI_ROOTFS_INNER unshare -m "$0" "$root" "$qemu" "$@"
fi
if [ "$qemu" != "-" ] && [ ! -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ]; then
    mountpoint -q /proc/sys/fs/binfmt_misc 2>/dev/null || mount -t binfmt_misc none /proc/sys/fs/binfmt_misc
    printf ':qemu-aarch64:M::\\x7fELF\\x02\\x01\\x01\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x02\\x00\\xb7\\x00:\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\x00\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xfe\\xff\\xff\\xff:%s:F' "$qemu" > /proc/sys/fs/binfmt_misc/register
fi
mount --rbind /proc "$root/proc"
mount --rbind /dev "$root/dev"
exec chroot "$root" "$@"
