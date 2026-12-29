#!/bin/bash
# a64_against_x86.sh PROGRAM...: the compiler of the tree, then every program for AArch64 under qemu against its x86-64 build
# KEEP=1: the compiler of the last run; QUIET=1: only what differs; OPT=--no-opt; T=SECONDS for each; STRESS="YUMI_GC_STRESS=3 YUMI_HEAP_CHECK=1"
R=$(cd "$(dirname "$0")/../.." && pwd); cd "$R" || exit 1
O=${YUMI_SCRATCH:-${TMPDIR:-/tmp}/yumiscript-dev}; mkdir -p "$O"; Q=${YUMI_QEMU_AARCH64:-qemu-aarch64-static}
[ -n "$KEEP" ] || nice bootstrap/yumic-seed build selfhost/yumic.yus -o $O/n1 --profile=v3 || exit 1
one() { n=$(basename $1 .yus)_$$_$RANDOM; $O/n1 build $1 -o $O/ar_$n --profile=v3 --target=aarch64-linux $OPT && $O/n1 build $1 -o $O/xr_$n --profile=v3 $OPT || { echo "BUILD $1"; rm -f $O/?r_$n; return; }
(timeout ${T:-60} env $STRESS $Q $O/ar_$n > $O/ar_$n.txt 2>&1 < /dev/null; echo rc $? >> $O/ar_$n.txt); (timeout 60 $O/xr_$n > $O/xr_$n.txt 2>&1 < /dev/null; echo rc $? >> $O/xr_$n.txt)
sed -i "s/_r_$n//g" $O/ar_$n.txt; if cmp -s $O/ar_$n.txt $O/xr_$n.txt; then [ -n "$QUIET" ] || echo "ok $1"; rm -f $O/?r_$n $O/?r_$n.txt; else echo "DIFFERS $1"; diff $O/ar_$n.txt $O/xr_$n.txt | cut -c1-300 | head -6; fi; }
export -f one; export O Q T QUIET OPT
printf '%s\n' "$@" | xargs -P 4 -I{} bash -c 'one {}'
