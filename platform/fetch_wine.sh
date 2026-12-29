#!/bin/sh
# Prepare Wine (the distribution's packages: 9.0 on Ubuntu 24.04, unpacked, NOT installed) in DIR/wine so that tests/platform/test_pe.py can RUN the Windows x86-64 demo executables.
#   sh platform/fetch_wine.sh [DIR]      DIR defaults to ${YUMI_PLATFORM_TOOLS:-$HOME/.cache/yumiscript-platform-tools}
# Debian/Ubuntu with apt-get and dpkg-deb; network to the package archives only (about 110 MB); changes nothing outside DIR (apt uses a private state directory).
# The unpacked tree needs three fixes because it is not installed under /usr: `wineserver` must be the real server instead of a wrapper script with an absolute path,
# zlib1.dll (package libz-mingw-w64) must sit next to user32.dll, and wine must be started with a clean environment (see platform/wine_run.sh).
# Wine is a reimplementation of the Windows API: running there is evidence about the file format and about kernel32 behaviour as Wine implements it, not about Windows.
set -eu
dir=${1:-${YUMI_PLATFORM_TOOLS:-$HOME/.cache/yumiscript-platform-tools}}
mkdir -p "$dir/wine/dl"
dir=$(cd "$dir" && pwd)
root="$dir/wine/root"
if [ ! -x "$root/usr/lib/wine/wine64" ]; then
    st="$dir/wine/apt"; mkdir -p "$st/state/lists/partial" "$st/cache/archives/partial"
    o="-o Dir::State=$st/state -o Dir::Cache=$st/cache -o Dir::State::status=/var/lib/dpkg/status -o Debug::NoLocking=1 -o APT::Sandbox::User=root"
    apt-get $o update -qq
    names=$(apt-get $o install --print-uris -y --no-install-recommends wine64 | grep "^'" | awk '{print $2}' | sed 's/_.*//')
    (cd "$dir/wine/dl" && apt-get $o download $names >/dev/null)
    for d in "$dir"/wine/dl/*.deb; do dpkg-deb -x "$d" "$root"; done
fi
# The package layout differs between Ubuntu releases (24.04: /usr/lib/wine/wine64 + wineserver wrapper + wineserver64; newer releases moved files), so the pieces are FOUND, not assumed,
# and the result is written to DIR/wine/layout, which platform/wine_run.sh reads (without that file wine_run.sh uses the 24.04 paths).
isx() { [ -f "$1" ] && [ "$(head -c 4 "$1" | od -An -c | tr -d ' ')" = '177ELF' ]; }
loader=""
for n in wine64 wine; do
    for c in $(find "$root" -name $n \( -type f -o -type l \) 2>/dev/null | sort); do
        if [ -z "$loader" ] && isx "$c"; then loader=$c; fi
    done
done
server=""
for n in wineserver64 wineserver; do
    for c in $(find "$root" -name $n -type f 2>/dev/null | sort); do
        if [ -z "$server" ] && isx "$c"; then server=$c; fi
    done
done
[ -n "$loader" ] || { echo "fetch_wine: no wine loader (wine64 / wine) in the unpacked packages under $root" >&2; exit 1; }
[ -n "$server" ] || { echo "fetch_wine: no wineserver executable in the unpacked packages under $root" >&2; exit 1; }
ntdll=$(find "$root" -name ntdll.so -type f 2>/dev/null | sort | head -1)
[ -n "$ntdll" ] || { echo "fetch_wine: ntdll.so not found" >&2; exit 1; }
dlls=$(dirname "$(dirname "$ntdll")")                  # WINEDLLPATH: the directory holding x86_64-unix and x86_64-windows
# a wineserver that is a wrapper script with an absolute path is replaced by the real server (24.04 layout)
wsdir=$(dirname "$server")
if [ -f "$wsdir/wineserver" ] && ! isx "$wsdir/wineserver" && [ ! -L "$wsdir/wineserver" ]; then
    mv "$wsdir/wineserver" "$wsdir/wineserver.wrapper"; ln -s "$(basename "$server")" "$wsdir/wineserver"
fi
mkdir -p "$dir/wine/bin"; ln -sf "$server" "$dir/wine/bin/wineserver"
user32=$(find "$root" -path '*x86_64-windows*' -name user32.dll -type f 2>/dev/null | sort | head -1)
zlib=$(find "$root" -path '*x86_64-w64-mingw32/*' -name zlib1.dll -type f 2>/dev/null | sort | head -1)
if [ -n "$user32" ] && [ -n "$zlib" ]; then cp -n "$zlib" "$(dirname "$user32")/" 2>/dev/null || true; fi
libs=""
for d in $(find "$root" -name 'libwine.so*' 2>/dev/null | sort); do libs="$libs:$(dirname "$d")"; done
{
    echo "WINE_LOADER='$loader'"
    echo "WINE_DLLPATH='$dlls'"
    echo "WINE_LIBPATH='$root/usr/lib/x86_64-linux-gnu$libs'"
} > "$dir/wine/layout"
echo "wine ready in $dir/wine (loader $loader; run programs with: sh platform/wine_run.sh PROGRAM.exe)"
