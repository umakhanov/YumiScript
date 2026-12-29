#!/bin/bash
# run_modules.sh LIST LOGS [JOBS]: the test modules of LIST (lines "DIR MODULE", scripts/dev/language_modules.txt) from a copy of the tree, so that work can go on;
# one log for each module in LOGS, one line for each in LOGS/SUM, DONE at the end.  YUMI_WINE_DIR, YUMI_RUST_SOURCE, YUMI_NATIVE_VM, YUMI_QEMU_AARCH64 as in TESTING.md.
LIST=$(realpath "$1"); mkdir -p "$2"; export L=$(realpath "$2"); J=${3:-4}
R=$(cd "$(dirname "$0")/../.." && pwd); cd "$R" || exit 1
O=${YUMI_SCRATCH:-${TMPDIR:-/tmp}/yumiscript-dev}; mkdir -p "$O"
export C=$O/snap; mkdir -p "$C" "$O/tmp"; rm -f "$L"/*.log; : > "$L/SUM"
rsync -a --delete --exclude .git --exclude native_runtime/target "$R/" "$C/"
export PYTHONPATH=$C:$C/tests:$PYTHONPATH YUMIC=$C/bootstrap/yumic-seed PYTHONDONTWRITEBYTECODE=1 TMPDIR=$O/tmp
one() { cd "$C/$1" && timeout 1800 nice -n 10 python3 -m unittest "$2" > "$L/$2.log" 2>&1; echo "$2 $(grep -E '^(Ran|OK|FAILED)' "$L/$2.log" | tr '\n' ' ')" >> "$L/SUM"; }
export -f one
xargs -P "$J" -L 1 bash -c 'one $0 $1' < "$LIST"; echo DONE >> "$L/SUM"
