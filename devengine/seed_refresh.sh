#!/bin/sh
# seed_refresh.sh OUT_DIR — the fast seed refresh for intermediate integration (DevEngine; not part of building or shipping YumiScript).
#
# The current seed builds selfhost/yumic.yus (s1); s1 builds it again (s2); s2 builds it again (s3).  The new seed is s2 when
# s2 == s3 byte for byte (the fixed point: the compiler built by itself reproduces itself).  About 10 s instead of the ~25 min of
# `python3 scripts/native_bootstrap.py --quick`, which ALSO rebuilds s0 on the Rust VM, compares 48 builds with the VM-hosted compiler,
# runs the chroot and strace checks and measures.  Rule: intermediate seeds may come from this script; the release candidate's seed
# must pass the full native_bootstrap.py (ALL CHECKS PASSED, s0 == s1 == s2 == s3) — the final clean self-compilation is never skipped.
# It also checks that the generated files (rtbundle.yus, analyzer std names) are up to date, since a stale bundle makes a wrong seed.
set -e
out=${1:?usage: seed_refresh.sh OUT_DIR}
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
mkdir -p "$out"
seed=bootstrap/yumic-seed
t0=$(date +%s)
"$seed" build selfhost/build/gen_rt_bundle.yus -o "$out/gen_rt_bundle" --profile=v3
"$out/gen_rt_bundle" --check
# s1 comes from the committed seed, which may predate --reproducible: built without it (s1 is only a stage; s2 and s3 are what count)
"$seed" build selfhost/yumic.yus -o "$out/s1" --profile=v3
"$out/s1" build selfhost/yumic.yus -o "$out/s2" --profile=v3 --reproducible
"$out/s2" build selfhost/yumic.yus -o "$out/s3" --profile=v3 --reproducible
if ! cmp -s "$out/s2" "$out/s3"; then echo "FAIL: s2 != s3 (no fixed point)"; exit 1; fi
"$out/s2" build selfhost/build/gen_std_names.yus -o "$out/gen_std_names" --profile=v3 --reproducible 2>/dev/null && "$out/gen_std_names" --check || { echo "FAIL: analyzer std names are stale (run gen_std_names)"; exit 1; }
# smoke: the new compiler builds and runs a program
printf 'import std.collections as c\nlet b = c.list_builder()\nb.reserve(3)\nb.push(1)\nprint("ok " + str(b.to_list()))\n' > "$out/smoke.yus"
"$out/s2" build "$out/smoke.yus" -o "$out/smoke" --profile=v3
test "$("$out/smoke")" = "ok [1]" || { echo "FAIL: smoke program"; exit 1; }
echo "fixed point: s2 == s3 sha256 $(sha256sum "$out/s2" | cut -c1-16); seed candidate $out/s2; $(( $(date +%s) - t0 )) s"
echo "s1 == s2: $(cmp -s "$out/s1" "$out/s2" && echo yes || echo 'no (expected when the compiler or runtime changed)')"
