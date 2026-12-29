#!/bin/bash
# lg.sh NAME...: time, instructions, cycles, cache misses of YumiScript / C++ / Python
# PY=1: Python too; CXX: the C++ compiler (g++); programs of benchmarks/large090, arrays100, calls090
R=$(cd "$(dirname "$0")/../.." && pwd); cd "$R" || exit 1
O=${YUMI_SCRATCH:-${TMPDIR:-/tmp}/yumiscript-dev}/large; mkdir -p "$O"; GX=${CXX:-g++}
m() { perf stat -x, -e instructions:u,cycles:u,cache-misses:u "${@:2}" 2>$O/p >$O/out.$1; t=$( { /usr/bin/env bash -c 'TIMEFORMAT="%U+%S"; time "$@" >/dev/null' x "${@:2}"; } 2>&1 | tail -1); awk -F, -v n="$1" -v t="$t" '{v[NR]=$1/1e6} END {split(t,a,"+"); printf "%-22s cpu %6.3f s  ins %9.1fM cyc %9.1fM miss %7.2fM", n, a[1]+a[2], v[1], v[2], v[3]}' $O/p; md5sum < $O/out.$1 | cut -c1-6 | sed 's/^/  /'; }
for n in "$@"; do D=benchmarks/large090; [ -f $D/$n.yus ] || D=benchmarks/arrays100; [ -f $D/$n.yus ] || D=benchmarks/calls090
bootstrap/yumic-seed build $D/$n.yus -o $O/$n --profile=v3 $OPT && m $n.yumiscript $O/$n
for c in $D/$n*.cpp; do [ -f $c ] && { b=$(basename $c .cpp); $GX -O2 -o $O/$b.x $c && m $b.cpp $O/$b.x; }; done
[ -n "$PY" ] && [ -f $D/$n.py ] && m $n.py python3 $D/$n.py; done
