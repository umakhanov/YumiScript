#!/bin/sh
# Reproducible build of the static helpers yhp-sqlite (C + SQLite amalgamation) and yhp-tls (Go + crypto/tls) from PINNED, VENDORED sources.
#
#   build.sh [--check] [OUTDIR]          (OUTDIR default /tmp/yhp-bin)
#
# Release-time tool: needs gcc + static glibc (libc.a), go, unzip, sha256sum.  Users of YumiScript programs never need any of them: they get the
# directory this script writes (the SHIPPING LAYOUT, docs/stages/h.md, "Round 8"):
#   OUTDIR/yhp-sqlite  OUTDIR/yhp-tls  OUTDIR/SHA256SUMS (sha256sum -c compatible)  OUTDIR/MANIFEST (versions, source hash, flags; no dates, no host paths)
# Pins: SOURCES.lock (SQLite zip + hash, Go version); source hash in MANIFEST covers the helper sources, go.mod, SOURCES.lock and this script.
# Reproducibility: fixed flags, no timestamps/build ids/host paths, sources copied to a scratch directory, empty module cache and GOPROXY=off.
# Two builds with the same toolchain give identical bytes (tests/apps/test_helper_build.py); the toolchain of the build is recorded in the
# MANIFEST and compared with EXPECTED (known-good hashes per toolchain): without an entry the build is reported "unpinned", never as verified.
#   --check            exit 1 when EXPECTED has an entry for this source hash + toolchain and the bytes differ
#   --print-expected   print the EXPECTED lines of this build (for the person who updates the pins), nothing else changes
set -eu
here=$(cd "$(dirname "$0")" && pwd)
check=0
print_expected=0
while [ $# -gt 0 ]; do
    case "$1" in
        --check) check=1; shift ;;
        --print-expected) print_expected=1; shift ;;
        --*) echo "build.sh: unknown option $1" >&2; exit 2 ;;
        *) break ;;
    esac
done
out=${1:-/tmp/yhp-bin}

lock() { awk -v k="$1" '$1 == k { sub(/^[^ ]+ +/, ""); print; exit }' "$here/SOURCES.lock"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "build.sh: $1 not found (needed to BUILD the helpers; running them needs nothing)" >&2; exit 1; }; }
for t in gcc go unzip sha256sum awk; do need "$t"; done

sqlite_version=$(lock sqlite.version)
sqlite_zip="$here/../$(lock sqlite.zip)"
sqlite_sha=$(lock sqlite.zip.sha256)
sqlite_sha3=$(lock sqlite.zip.sha3-256)
go_pinned=$(lock go.version)
[ -n "$sqlite_version" ] && [ -n "$sqlite_sha" ] && [ -n "$go_pinned" ] || { echo "build.sh: SOURCES.lock is incomplete" >&2; exit 1; }

got=$(sha256sum "$sqlite_zip" | awk '{print $1}')
[ "$got" = "$sqlite_sha" ] || { echo "build.sh: $sqlite_zip has sha256 $got, SOURCES.lock pins $sqlite_sha" >&2; exit 1; }

go_have=$(go env GOVERSION 2>/dev/null || true)
if [ "$go_have" != "$go_pinned" ] && [ "${YHP_ALLOW_TOOLCHAIN_MISMATCH:-0}" != 1 ]; then
    echo "build.sh: go is '$go_have', SOURCES.lock pins '$go_pinned' (set YHP_ALLOW_TOOLCHAIN_MISMATCH=1 to build anyway; the MANIFEST then records the real toolchain and the result is unpinned)" >&2
    exit 1
fi
gcc_have=$(gcc -dumpfullversion)
libc_have=$(getconf GNU_LIBC_VERSION 2>/dev/null | tr ' ' '-' || echo libc-unknown)
ld_have=$(ld --version 2>/dev/null | awk 'NR == 1 { print $NF }')
toolchain="gcc-$gcc_have+$libc_have+ld-$ld_have+$go_have"

work=$(mktemp -d "${TMPDIR:-/tmp}/yhp-build.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
mkdir "$work/sqlite" "$work/tls" "$work/o"
(cd "$work/sqlite" && unzip -q -o "$sqlite_zip")
amalgamation="$work/sqlite/sqlite-amalgamation-$(echo "$sqlite_version" | awk -F. '{ printf "%d%02d%02d00", $1, $2, $3 }')"
[ -f "$amalgamation/sqlite3.c" ] || { echo "build.sh: sqlite3.c not found in the zip" >&2; exit 1; }
cp "$here/sqlite_helper.c" "$work/sqlite_helper.c"
cp "$here/tls_pipe.go" "$here/go.mod" "$work/tls/"

# ---- C: SQLite amalgamation + the helper, static, single-threaded (no pthread), no dlopen (no extension loading)
cflags="-O2 -static -fno-ident -fno-asynchronous-unwind-tables -DSQLITE_THREADSAFE=0 -DSQLITE_OMIT_LOAD_EXTENSION -DSQLITE_OMIT_DEPRECATED"
ldflags="-Wl,--build-id=none -Wl,-z,noexecstack -s"
(cd "$work" && gcc $cflags -ffile-prefix-map="$work"=. -frandom-seed=yhp-sqlite -I "$amalgamation" -o "$work/o/yhp-sqlite" \
    "$amalgamation/sqlite3.c" sqlite_helper.c -lm $ldflags) >"$work/sqlite-build.log" 2>&1 || { cat "$work/sqlite-build.log" >&2; exit 1; }

# ---- Go: standard library only, no cgo, no VCS stamping, no build id, no paths
goflags_text="-trimpath -buildvcs=false -ldflags=-s -w -buildid="
(cd "$work/tls" && env CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-mod=readonly GOPROXY=off GOCACHE="$work/gocache" GOPATH="$work/gopath" GOOS=linux GOARCH=amd64 \
    go build -trimpath -buildvcs=false -ldflags="-s -w -buildid=" -o "$work/o/yhp-tls" .) >"$work/go-build.log" 2>&1 || { cat "$work/go-build.log" >&2; exit 1; }

# ---- shipping layout
source_sha=$(cd "$here" && sha256sum sqlite_helper.c tls_pipe.go go.mod SOURCES.lock build.sh | sha256sum | awk '{print $1}')
mkdir -p "$out"
rm -f "$out/yhp-sqlite" "$out/yhp-tls" "$out/SHA256SUMS" "$out/MANIFEST"
cp "$work/o/yhp-sqlite" "$work/o/yhp-tls" "$out/"
chmod 755 "$out/yhp-sqlite" "$out/yhp-tls"
(cd "$out" && sha256sum yhp-sqlite yhp-tls > SHA256SUMS)
{
    echo "yumiscript-helpers-manifest 1"
    echo "target linux-x86_64"
    echo "helper-source-sha256 $source_sha"
    echo "toolchain $toolchain"
    echo "yhp-sqlite.protocol YHP1-TSV"
    echo "yhp-sqlite.sqlite-version $sqlite_version"
    echo "yhp-sqlite.sqlite-zip-sha256 $sqlite_sha"
    echo "yhp-sqlite.sqlite-zip-sha3-256 $sqlite_sha3"
    echo "yhp-sqlite.build gcc $cflags $ldflags"
    echo "yhp-tls.protocol YHP1-TLS"
    echo "yhp-tls.go-version $go_have"
    echo "yhp-tls.build go build CGO_ENABLED=0 $goflags_text"
} > "$out/MANIFEST"

sqlite_out=$(awk '$2 == "yhp-sqlite" { print $1 }' "$out/SHA256SUMS")
tls_out=$(awk '$2 == "yhp-tls" { print $1 }' "$out/SHA256SUMS")
if [ "$print_expected" = 1 ]; then
    echo "$source_sha $toolchain yhp-sqlite $sqlite_out"
    echo "$source_sha $toolchain yhp-tls $tls_out"
    exit 0
fi
status=unpinned
if [ -f "$here/EXPECTED" ]; then
    want_sqlite=$(awk -v s="$source_sha" -v t="$toolchain" '$1 == s && $2 == t && $3 == "yhp-sqlite" { print $4 }' "$here/EXPECTED")
    want_tls=$(awk -v s="$source_sha" -v t="$toolchain" '$1 == s && $2 == t && $3 == "yhp-tls" { print $4 }' "$here/EXPECTED")
    if [ -n "$want_sqlite" ] && [ -n "$want_tls" ]; then
        if [ "$want_sqlite" = "$sqlite_out" ] && [ "$want_tls" = "$tls_out" ]; then status=matches-EXPECTED; else status=DIFFERS-FROM-EXPECTED; fi
    fi
fi
echo "toolchain: $toolchain"
echo "pinned hashes (EXPECTED): $status"
ls -l "$out"
if [ "$status" = DIFFERS-FROM-EXPECTED ] && [ "$check" = 1 ]; then
    echo "build.sh: the bytes differ from EXPECTED for this source hash and toolchain" >&2
    exit 1
fi
