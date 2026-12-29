#!/bin/sh
# Run a Windows x86-64 program under the Wine prepared by platform/fetch_wine.sh; the exit status is the program's.
#   sh platform/wine_run.sh PROGRAM.exe [args...]        (tools directory: YUMI_PLATFORM_TOOLS or ~/.cache/yumiscript-platform-tools)
# Wine gets a clean environment (the sandbox's long environment makes the unpacked loader abort with "free(): invalid pointer") and a private prefix under DIR/wine/prefix.
dir=${YUMI_PLATFORM_TOOLS:-$HOME/.cache/yumiscript-platform-tools}
w="${YUMI_WINE_DIR:-$dir/wine}"                      # YUMI_WINE_DIR: a Wine directory made by fetch_wine.sh somewhere else (the directory that holds root/ and layout)
root="$w/root/usr"
# defaults = the Ubuntu 24.04 layout; fetch_wine.sh writes $w/layout with the paths it FOUND (other releases move the files)
WINE_LOADER="$root/lib/wine/wine64"; WINE_LIBPATH="$root/lib/x86_64-linux-gnu"; WINE_DLLPATH="$root/lib/x86_64-linux-gnu/wine"
[ -f "$w/layout" ] && . "$w/layout"
[ -x "$WINE_LOADER" ] || { echo "wine is not prepared: sh platform/fetch_wine.sh" >&2; exit 127; }
# Wine 10 (Ubuntu 26.04) reads its NLS tables from the compiled-in directory /usr/share/wine only.  When the system has none, the unpacked one is shown there in a PRIVATE
# mount namespace (a read-only overlay over /usr/share, visible to this process tree only; nothing is installed and nothing outside changes).
run='exec "$@"'
if [ ! -d /usr/share/wine/nls ] && [ -d "$root/share/wine/nls" ]; then
    run='mount -t overlay overlay -o "lowerdir=$WINE_SHARE:/usr/share" /usr/share || { echo "wine_run: cannot mount the private view of /usr/share" >&2; exit 126; }; unset WINE_SHARE; exec "$@"'
    ns="unshare -m"; [ "$(id -u)" = 0 ] || ns="unshare -Urm"
fi
# cmd.exe needs user32.dll and that needs zlib1.dll, which is no part of Wine's own files: put it into the prefix (the first run of a new prefix creates system32)
prefix="${YUMI_WINE_PREFIX:-$w/prefix}"
z=$(find "$root/x86_64-w64-mingw32" -name zlib1.dll 2>/dev/null | head -1)
if [ -n "$z" ]; then mkdir -p "$prefix/drive_c/windows/system32"; [ -f "$prefix/drive_c/windows/system32/zlib1.dll" ] || cp "$z" "$prefix/drive_c/windows/system32/"; fi
# winebus.sys is switched off: this driver of Wine (game pads) sometimes dies in its own process while Wine starts or ends, in IoCreateDevice or IoCompleteRequest of Wine's
# ntoskrnl.exe, and "wine: Unhandled page fault" then stands in the output of a program that has nothing to do with it.
exec env -i HOME="$w" PATH="$w/bin:/usr/bin:/bin" WINEPREFIX="$prefix" WINEDEBUG="${WINEDEBUG:--all}" WINEARCH=win64 LC_ALL="${YUMI_WINE_LOCALE:-C.UTF-8}" WINE_SHARE="$root/share" WINEDLLOVERRIDES="${WINEDLLOVERRIDES:-winebus.sys,mscoree,mshtml,winex11.drv,winewayland.drv,winedbg.exe=}" \
    LD_LIBRARY_PATH="$WINE_LIBPATH" WINEDLLPATH="$WINE_DLLPATH" ${ns:-} sh -c "$run" sh "$WINE_LOADER" "$@"
