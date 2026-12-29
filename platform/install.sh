#!/bin/sh
# Install a YumiScript release ZIP (YumiScript-X.Y.Z.zip from scripts/release.py / GitHub Releases) for one user on macOS or Linux, offline.
#
#   platform/install.sh [--prefix DIR] [--bin DIR] [--sums FILE | --no-verify] [--force] YumiScript-X.Y.Z.zip
#
# What it does, in this order, and stops at the first failure without leaving a half installation:
#   1. verifies the ZIP against the SHA256SUMS file (default: SHA256SUMS next to the ZIP); no sums file and no --no-verify is an error;
#   2. lists the ZIP and refuses entries outside `yumiscript/` (absolute paths, `..`);
#   3. extracts into PREFIX/yumiscript-VERSION (default PREFIX = ~/.local/share); an existing directory is never overwritten;
#   4. writes the launcher BIN/yumiscript (default BIN = ~/.local/bin) that runs the Python reference with a Python >= 3.10;
#   5. on Linux x86-64 only: links BIN/yumic to the bundled static native compiler (bootstrap/yumic-seed). On every other OS and CPU
#      the compiler is NOT installed: it is a Linux x86-64 ELF and cannot run there (see docs/PLATFORMS.md);
#   6. runs `yumiscript version` and `yumiscript run examples/hello.yus` and compares the output.
# Hash tool: sha256sum, shasum -a 256, openssl or python3, in that order; YUMI_INSTALL_HASHER=sha256sum|shasum|openssl|python forces one.
# Needs: sh, awk, unzip or python3, python3 >= 3.10.  Windows: use scripts/install_user.py (not covered here).
set -eu

fail() { echo "install.sh: $2" >&2; exit "$1"; }
prefix="$HOME/.local/share"; bindir="$HOME/.local/bin"; sums=""; verify=1; force=0; zip=""
while [ $# -gt 0 ]; do
    case "$1" in
        --prefix) [ $# -ge 2 ] || fail 2 "--prefix needs a value"; prefix=$2; shift 2 ;;
        --bin) [ $# -ge 2 ] || fail 2 "--bin needs a value"; bindir=$2; shift 2 ;;
        --sums) [ $# -ge 2 ] || fail 2 "--sums needs a value"; sums=$2; shift 2 ;;
        --no-verify) verify=0; shift ;;
        --force) force=1; shift ;;
        -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
        -*) fail 2 "unknown option $1" ;;
        *) [ -z "$zip" ] || fail 2 "more than one ZIP given"; zip=$1; shift ;;
    esac
done
[ -n "$zip" ] || fail 2 "usage: install.sh [--prefix DIR] [--bin DIR] [--sums FILE | --no-verify] [--force] RELEASE.zip"
[ -f "$zip" ] || fail 2 "no such file: $zip"
case "$prefix$bindir" in *\'*) fail 2 "single quotes in --prefix/--bin are not supported" ;; esac

# ------------------------------------------------------------------ Python >= 3.10
python=""
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
        python=$(command -v "$candidate"); break
    fi
done
[ -n "$python" ] || fail 5 "Python 3.10 or newer is required (python3 not found or too old)"

# ------------------------------------------------------------------ 1. checksum
hash_file() {   # prints the lowercase SHA-256 of $1
    case "${YUMI_INSTALL_HASHER:-auto}" in
        auto)
            if command -v sha256sum >/dev/null 2>&1; then YUMI_INSTALL_HASHER=sha256sum
            elif command -v shasum >/dev/null 2>&1; then YUMI_INSTALL_HASHER=shasum
            elif command -v openssl >/dev/null 2>&1; then YUMI_INSTALL_HASHER=openssl
            else YUMI_INSTALL_HASHER=python; fi
            hash_file "$1"; return ;;
        sha256sum) sha256sum "$1" | awk '{print tolower($1)}' ;;
        shasum) shasum -a 256 "$1" | awk '{print tolower($1)}' ;;
        openssl) openssl dgst -sha256 -r "$1" | awk '{print tolower($1)}' ;;
        python) "$python" -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1" ;;
        *) fail 2 "unknown YUMI_INSTALL_HASHER" ;;
    esac
}
name=$(basename "$zip")
if [ "$verify" = 1 ]; then
    [ -n "$sums" ] || sums="$(dirname "$zip")/SHA256SUMS"
    [ -f "$sums" ] || fail 3 "no SHA256SUMS file at $sums (give --sums FILE, or --no-verify to skip the check on your own responsibility)"
    # lines look like "<64 hex>  <name>" or "<64 hex> *<name>"
    wanted=$(awk -v n="$name" '{ f=$2; sub(/^\*/, "", f); if (f == n) { print tolower($1); exit } }' "$sums")
    [ -n "$wanted" ] || fail 3 "$name is not listed in $sums"
    actual=$(hash_file "$zip")
    [ "$wanted" = "$actual" ] || fail 3 "SHA-256 mismatch for $name: expected $wanted, got $actual. Nothing was installed."
    echo "sha256 ok: $name ($actual)"
else
    echo "warning: checksum verification skipped (--no-verify)" >&2
fi

# ------------------------------------------------------------------ 2. ZIP listing
list=$("$python" - "$zip" <<'PY'
import sys, zipfile
try:
    entries = zipfile.ZipFile(sys.argv[1]).infolist()
    names = [e.filename for e in entries]
except Exception as exc:
    sys.exit("not a readable ZIP: %s" % exc)
bad = [n for n in names if not n.startswith("yumiscript/") or ".." in n.split("/") or n.startswith("/") or "\\" in n]
links = [e.filename for e in entries if (e.external_attr >> 16) & 0o170000 == 0o120000]
if links:
    sys.exit("the ZIP holds a link, a release has none: %s" % links[:3])
if bad or "yumiscript/yumiscript.py" not in names or "yumiscript/yumiscript_core/version.py" not in names:
    sys.exit("unexpected ZIP layout (entry outside yumiscript/ or required file missing): %s" % (bad[:3] or "yumiscript/yumiscript.py"))
PY
) || fail 4 "$list"

# ------------------------------------------------------------------ 3. extract
mkdir -p "$prefix" "$bindir"
stage=$(mktemp -d "$prefix/.yumiscript-install.XXXXXX")
trap 'rm -rf "$stage"' EXIT INT TERM
if command -v unzip >/dev/null 2>&1; then
    unzip -q "$zip" -d "$stage"
else
    "$python" -m zipfile -e "$zip" "$stage"
    [ -f "$stage/yumiscript/bootstrap/yumic-seed" ] && chmod 755 "$stage/yumiscript/bootstrap/yumic-seed"
fi
version=$("$python" -c 'import re,sys; print(re.search(r"VERSION\s*=\s*\"([^\"]+)\"", open(sys.argv[1]).read()).group(1))' "$stage/yumiscript/yumiscript_core/version.py") || fail 4 "cannot read the version"
case "$version" in ""|*[!0-9A-Za-z.+-]*) fail 4 "the ZIP names a version that is none" ;; esac
target="$prefix/yumiscript-$version"
[ ! -e "$target" ] || fail 4 "$target already exists; choose another --prefix (nothing was changed)"
mv "$stage/yumiscript" "$target"

# ------------------------------------------------------------------ 4./5. launchers
launcher="$bindir/yumiscript"
if [ -e "$launcher" ] || [ -L "$launcher" ]; then
    [ "$force" = 1 ] || { rm -rf "$target"; fail 4 "$launcher already exists (use --force to replace it); the new files were removed"; }
    rm -f "$launcher"
fi
{ echo '#!/bin/sh'; echo "exec '$python' '$target/yumiscript.py' \"\$@\""; } > "$launcher"
chmod 755 "$launcher"
os=$(uname -s); cpu=$(uname -m)
if [ "$os" = Linux ] && { [ "$cpu" = x86_64 ] || [ "$cpu" = amd64 ]; } && [ -f "$target/bootstrap/yumic-seed" ]; then
    chmod 755 "$target/bootstrap/yumic-seed"
    rm -f "$bindir/yumic"
    ln -s "$target/bootstrap/yumic-seed" "$bindir/yumic"
    echo "native compiler: $bindir/yumic (static Linux x86-64 ELF)"
else
    echo "native compiler: not installed ($os-$cpu): it is a Linux x86-64 ELF; use 'yumiscript' (Python reference) here"
fi

# ------------------------------------------------------------------ 6. smoke test
"$launcher" version
out=$(cd "$target" && "$launcher" run examples/hello.yus | awk "NR==1")
[ "$out" = "Hello, YumiScript!" ] || fail 6 "smoke test failed: got '$out'"
echo "installed YumiScript $version in $target"
case ":$PATH:" in *":$bindir:"*) ;; *) echo "add to PATH: export PATH=\"$bindir:\$PATH\"" ;; esac
