#!/bin/bash
# all_executors.sh NAME...: tests/fixtures/NAME.yus on every executor against the Python reference: bytecode, the VM in YumiScript, the VM in Rust (YUMI_RUST=FILE, left out
# without it), native, native with the collector at every third allocation, native without the optimizer.  NEWVM=1 builds the VM in YumiScript again.
R=$(cd "$(dirname "$0")/../.." && pwd); cd "$R" || exit 1
O=${YUMI_SCRATCH:-${TMPDIR:-/tmp}/yumiscript-dev}; mkdir -p "$O"
N="timeout 100 nice -n 10"; S=bootstrap/yumic-seed; RUST=${YUMI_RUST:-}
[ -n "$NEWVM" ] || [ ! -x "$O/vm" ] && $N $S build selfhost/vm/yumiscript_vm.yus -o $O/vm --profile=v3
[ -n "$NEWVM" ] && $N $S build selfhost/vm/yumiscript_vm.yus -o $O/vm --profile=v3
for n in "$@"; do F=tests/fixtures/$n.yus; $N python3 yumiscript.py run $F > $O/$n.ref 2>&1; $N $S compile $F -o $O/$n.ybc
say() { diff $O/$n.ref $O/x.txt > $O/x.diff && echo -n "$1 ok; " || { echo; echo "$1 DIFFERS"; head -8 $O/x.diff; }; }
echo -n "$n: "
# (bytecode finds the files that it imports from the directory where it is started)
(cd tests/fixtures; $N python3 "$R/yumiscript.py" run $O/$n.ybc) > $O/x.txt 2>&1; say bytecode
(cd tests/fixtures; $N $O/vm $O/$n.ybc) > $O/x.txt 2>&1; say vm
[ -n "$RUST" ] && $N "$RUST" run $F > $O/x.txt 2>&1; [ -n "$RUST" ] && say rust
$N $S build $F -o $O/$n --profile=v3 && $N $O/$n > $O/x.txt 2>&1; say native
YUMI_GC_STRESS=3 YUMI_HEAP_CHECK=1 $N $O/$n > $O/x.txt 2>&1; say gc
$N $S build $F -o $O/$n.no --profile=v3 --no-opt && $N $O/$n.no > $O/x.txt 2>&1; say no-opt
echo; done
