#!/bin/sh
# Download a whole ARM64 computer for tests/platform/test_a64_high.py: the emulator qemu-system-aarch64 and the kernel of Alpine Linux, into DIR (default: arm-system beside the other tools).
# The emulator of fetch_test_tools.sh (qemu-user) borrows the addresses of the host and never gives a program one above 2 ** 47; a kernel for ARM64 does, as on a real machine.
# Debian/Ubuntu on x86-64 only (needs apt-get, dpkg-deb, curl); nothing is installed and nothing outside DIR changes.
#   qemu-system-arm and the libraries this system lacks   the archive of the distribution, unpacked
#   vmlinuz-virt                                          Alpine 3.25.1 netboot, SHA-256 pinned below
set -eu
dir=${1:-${YUMI_ARM_SYSTEM:-${YUMI_PLATFORM_TOOLS:-$HOME/.cache/yumiscript-platform-tools}/arm-system}}
SUM=76c75d9e2f489ff3616ab70108891d4a5966e5dd96065a4bd17f0738c213e85a
URL=https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/aarch64/netboot-3.25.1/vmlinuz-virt
mkdir -p "$dir"
dir=$(cd "$dir" && pwd)
if [ ! -x "$dir/root/usr/bin/qemu-system-aarch64" ]; then
    st="$dir/apt"; mkdir -p "$st/state/lists/partial" "$st/cache/archives/partial"
    o="-o Dir::State=$st/state -o Dir::Cache=$st/cache -o Dir::State::status=/var/lib/dpkg/status -o Debug::NoLocking=1 -o APT::Sandbox::User=root"
    apt-get $o update -qq
    apt-get $o install -y -qq --download-only --no-install-recommends qemu-system-arm >/dev/null
    for d in "$st"/cache/archives/*.deb; do dpkg-deb -x "$d" "$dir/root"; done
fi
if [ ! -f "$dir/vmlinuz-virt" ]; then
    curl -fsSL -o "$dir/vmlinuz.part" "$URL"
    echo "$SUM  $dir/vmlinuz.part" | sha256sum -c - >/dev/null
    mv "$dir/vmlinuz.part" "$dir/vmlinuz-virt"
fi
LD_LIBRARY_PATH="$dir/root/usr/lib/x86_64-linux-gnu" "$dir/root/usr/bin/qemu-system-aarch64" --version | head -1
echo "ready in $dir"
