#!/bin/sh
# Download the emulator and root filesystems used by tests/platform/ into DIR (default: $HOME/.cache/yumiscript-platform-tools).
# Linux on Debian/Ubuntu only (needs apt-get, dpkg-deb, python3, curl); changes nothing outside DIR (apt uses a private state directory).
#   qemu-user-static, busybox-static   Ubuntu archive packages, unpacked (not installed)
#   alpine-minirootfs x86_64, aarch64  Alpine release tarballs, SHA-256 pinned below (from the official latest-releases.yaml, v3.25.0)
#   apk-tools-static                   Alpine package (x86_64), used to install python3 into the two root filesystems
# Network: package archives only.  Set YUMI_PLATFORM_NO_PYTHON=1 to skip the (about 50 MiB each) python3 installation.
set -eu
dir=${1:-${YUMI_PLATFORM_TOOLS:-$HOME/.cache/yumiscript-platform-tools}}
mkdir -p "$dir/bin" "$dir/dl"
dir=$(cd "$dir" && pwd)
ALPINE=3.25.0
SUM_X86_64=2ca566adec81d9e0002c2a50366c3a139236bfc9b5763165fd02809613bab568
SUM_AARCH64=d5b86450b26f7c28fd3a9384615e5b7054d1fb16addcabd8444478598dfb7672
CDN=https://dl-cdn.alpinelinux.org/alpine/v${ALPINE%.*}

if [ ! -x "$dir/bin/qemu-aarch64-static" ] || [ ! -x "$dir/bin/busybox" ]; then
    st="$dir/apt"; mkdir -p "$st/state/lists/partial" "$st/cache/archives/partial"
    o="-o Dir::State=$st/state -o Dir::Cache=$st/cache -o Dir::State::status=/var/lib/dpkg/status -o Debug::NoLocking=1 -o APT::Sandbox::User=root"
    apt-get $o update -qq
    (cd "$dir/dl" && apt-get $o download qemu-user-static busybox-static >/dev/null)
    for d in "$dir"/dl/qemu-user-static_*.deb "$dir"/dl/busybox-static_*.deb; do dpkg-deb -x "$d" "$dir/deb"; done
    cp "$dir/deb/usr/bin/qemu-aarch64-static" "$dir/deb/usr/bin/qemu-x86_64-static" "$dir/bin/"
    cp "$dir/deb/usr/bin/busybox" "$dir/bin/busybox" 2>/dev/null || cp "$dir/deb/bin/busybox" "$dir/bin/busybox"
fi

fetch_rootfs() {   # arch sum
    arch=$1; sum=$2; name=alpine-minirootfs-$ALPINE-$arch.tar.gz
    [ -d "$dir/alpine-$arch" ] && return 0
    curl -fsSL -o "$dir/dl/$name" "$CDN/releases/$arch/$name"
    echo "$sum  $dir/dl/$name" | sha256sum -c - >/dev/null
    mkdir "$dir/alpine-$arch"
    # Python's tarfile: GNU tar in some sandboxes turns symbolic links into files
    python3 -I -c 'import sys,tarfile; tarfile.open(sys.argv[1]).extractall(sys.argv[2], filter="tar")' "$dir/dl/$name" "$dir/alpine-$arch"
}
fetch_rootfs x86_64 $SUM_X86_64
fetch_rootfs aarch64 $SUM_AARCH64

if [ -z "${YUMI_PLATFORM_NO_PYTHON:-}" ]; then
    if [ ! -x "$dir/bin/apk.static" ]; then
        pkg=$(curl -fsSL "$CDN/main/x86_64/" | grep -o 'apk-tools-static-[0-9a-z.-]*\.apk' | head -1)
        curl -fsSL -o "$dir/dl/$pkg" "$CDN/main/x86_64/$pkg"
        mkdir -p "$dir/apk" && python3 -I -c 'import sys,tarfile; tarfile.open(sys.argv[1]).extractall(sys.argv[2], filter="tar")' "$dir/dl/$pkg" "$dir/apk" 2>/dev/null
        cp "$dir/apk/sbin/apk.static" "$dir/bin/apk.static"
    fi
    for arch in x86_64 aarch64; do
        [ -x "$dir/alpine-$arch/usr/bin/python3" ] || "$dir/bin/apk.static" --root "$dir/alpine-$arch" --arch "$arch" --no-scripts --no-cache -U add python3 >/dev/null
    done
fi
cp "$dir/bin/qemu-aarch64-static" "$dir/alpine-aarch64/qemu-aarch64-static"
echo "tools ready in $dir"
