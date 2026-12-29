#!/bin/sh
# Reproducible release archive of a helper directory written by build.sh (yhp-sqlite, yhp-tls, SHA256SUMS, MANIFEST):
#   pack.sh HELPER_DIR OUT.tar.gz        ->  OUT.tar.gz holding helpers/{MANIFEST,SHA256SUMS,yhp-sqlite,yhp-tls}  (fixed order, owner, mode, mtime 0, no gzip name/time)
# Unpack next to a program (or into the directory `yumiscript dist --helpers` reads) and run `sha256sum -c SHA256SUMS` inside helpers/.
# Needs GNU tar and gzip.  Same input directory -> identical archive bytes (tests/apps/test_helper_build.py).
set -eu
[ $# -eq 2 ] || { echo "usage: pack.sh HELPER_DIR OUT.tar.gz" >&2; exit 2; }
dir=$1
out=$2
for f in yhp-sqlite yhp-tls SHA256SUMS MANIFEST; do
    [ -f "$dir/$f" ] || { echo "pack.sh: $dir/$f is missing (run build.sh first)" >&2; exit 1; }
done
work=$(mktemp -d "${TMPDIR:-/tmp}/yhp-pack.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
mkdir "$work/helpers"
for f in MANIFEST SHA256SUMS; do cp "$dir/$f" "$work/helpers/$f"; chmod 644 "$work/helpers/$f"; done
for f in yhp-sqlite yhp-tls; do cp "$dir/$f" "$work/helpers/$f"; chmod 755 "$work/helpers/$f"; done
(cd "$work" && tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner --format=gnu -cf - helpers) | gzip -n -9 > "$out"
echo "wrote $out"
