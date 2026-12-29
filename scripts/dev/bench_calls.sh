#!/bin/bash
# bench_calls.sh [COMPILER [FILE...]]: instructions (and cycles) that benchmarks/calls090 execute in user space, in millions.  Instructions do not depend on what else the machine does.
R=$(cd "$(dirname "$0")/../.." && pwd); cd "$R" || exit 1
O=${YUMI_SCRATCH:-${TMPDIR:-/tmp}/yumiscript-dev}; mkdir -p "$O"
c=${1:-bootstrap/yumic-seed}; shift
for f in ${@:-benchmarks/calls090/*.yus}; do
    "$c" build "$f" -o "$O/call" --profile=v3 || exit 1
    perf stat -x, -e instructions:u,cycles:u "$O/call" 2>&1 >/dev/null | cut -d, -f1 | awk '{printf "%8.1f ", $1/1e6}'; echo "$(basename "$f" .yus)"
done
