#!/bin/bash
# rerecord_tree.sh [HOME] — record AGAIN every recording whose answer is a function of the tree or of the seed, then replay them with the current tools
# (DevEngine; not part of building or shipping YumiScript).  Run it on the FROZEN final commit, after the last seed and the last source change, from any directory.
#
#   HOME     a directory with the tools built by the CURRENT seed (yumiscript, yumic, testrun, yumiscript-vm, yumiscript-ypm, yumiscript-edit, yumiscript-sim, yhp-*: the builds below).
#            Without it the tools are built here with bootstrap/yumic-seed into $TMPDIR/rerecord-home.
#   JOBS     parallel recordings and replays (default 4).   ONLY="frontend selfhost tools progruns cliruns snippets reference native cli_oracle zones replay check": a subset.
#   Needs:   the Python reference environment (python3 with the test dependencies, cargo for the --rust-native batches: the Rust reference is built once by
#            tests/nativebuild.py), TMPDIR set to a private directory.  About 35 minutes with JOBS=4 (measured: recordings 18 min, the --rust-native
#            batches the longest; replay 14 min, test_replay_all the longest).  cli_oracle and the replay of test_g2_ports use the FIXED directory
#            /tmp/yumiscript-cli-parity: no other cli_parity / test_g2_ports may run at the same time (a concurrent one made `cli_parity --write` fail once).
#
# What is recorded again (the Python tests are NOT changed; a recorder keeps only a test that PASSES, so the Python test's own assertions still hold):
#   frontend    tests/manifests/oracle_methods/frontend.json      devtools/record_frontend_oracle.py --methods frontend   (every project source by path and sha-256)
#   selfhost    tests/manifests/selfhost_oracle.json               devtools/record_selfhost_oracle.py                      (project sources tokenized / parsed)
#   tools       sessions of tests/manifests/tools/*.json           devtools/rerecord_tools.py MANIFEST TEST...             (a copy of tree files, compiler sizes, the seed,
#                                                                                                                         executables of the tree's code generator)
#   progruns    methods of tests/manifests/progruns/*              devtools/rerecord_programs.py DIR [--rust-native] M...   (a listing, lint, disassembly or bundle of tree
#                                                                                                                         files, the seed's sums, examples compiled by the tree)
#   cliruns     methods of tests/manifests/cliruns/*               devtools/rerecord_programs.py --family cli DIR M...      (templates read by the Python CLI)
#   snippets    tests/manifests/snippets/{delivery,platform,source_extension}   devtools/record_snippets.py SUITE...       (examples / templates)
#   reference   runs of tests/manifests/reference_runs*.json       devtools/record_reference.py --again MANIFEST ID...     (programs that import the compiler's own files)
#   native      sessions of tests/manifests/native/*.json          devtools/rerecord_native.py MANIFEST TEST...           (the same, and the wheel of the tree)
#   cli_oracle  tests/manifests/cli_oracle.json, then docs/CLI_PARITY.md     devtools/record_cli_oracle.py --tools HOME; cli_parity --write
#   zones       docs/TOOLCHAIN_BOUNDARY.md (the number and zones of the tracked files)   zones --write
# The list of sessions and methods comes from devtools/tree_recordings.py (structural rules + a fixed list of hash-only dependencies; see its header).
# Then (replay) every replay program of those recordings runs with HOME's testrun and tools: PASS only by exit status, a skip is NOT a pass, and
# devtools/equiv_audit.py --ran-only checks that every counted case (tests/manifests/equiv.json) of those programs is `ok`.  Finally (check)
# devtools/tree_recordings.py --check looks for a recording that holds the hash of a tree file and is not in the list.
# Exit status: 0 when every recording was taken and every replay program passed; 1 otherwise (the logs are in $TMPDIR/rerecord-logs).  Nothing is committed:
# review `git status` / `git diff --stat`, then commit.  docs/TEST_REMAINING*.md and equiv.json are not changed (the method ids stay the same).
set -u
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
: "${TMPDIR:?set TMPDIR to a private directory}"
JOBS=${JOBS:-4}
ONLY=${ONLY:-"frontend selfhost build_tools tools progruns cliruns snippets reference native cli_oracle zones replay check"}
logs=$TMPDIR/rerecord-logs
mkdir -p "$logs"
seed=$root/bootstrap/yumic-seed
want() { case " $ONLY " in *" $1 "*) return 0;; esac; return 1; }
failed=0
note() { echo "[$(date +%H:%M:%S)] $*"; }

home=${1:-}
if [ -z "$home" ]; then
  home=$TMPDIR/rerecord-home
  mkdir -p "$home"
  note "building the tools with the seed into $home"
  for t in yumic:selfhost/yumic.yus yumiscript:selfhost/cli/yumiscript.yus yumiscript-vm:selfhost/vm/yumiscript_vm.yus yumiscript-ypm:selfhost/ypm/main.yus \
           testrun:selfhost/build/testrun.yus yumiscript-edit:selfhost/cli/edit.yus yumiscript-sim:selfhost/cli/sim.yus yhp-sqlite:selfhost/helpers/yhp_sqlite.yus yhp-sqlite-lib:selfhost/helpers/yhp_sqlite_lib.yus \
           yhp-tls:selfhost/helpers/yhp_tls.yus yhp-tlsd:selfhost/helpers/yhp_tlsd.yus; do
    "$seed" build "${t#*:}" -o "$home/${t%%:*}" --profile=v3 || { echo "FAIL: building ${t%%:*}"; exit 1; }
  done
fi
for t in yumiscript yumic testrun; do [ -x "$home/$t" ] || { echo "FAIL: $home/$t is missing"; exit 1; }; done
export YUMI_ROOT=$root YUMI_SEED=$seed

# ---- recordings: one job per line, at most JOBS at a time (the Rust reference that the --rust-native batches share is built once before them)
jobs_file=$logs/jobs.txt
: > "$jobs_file"
want frontend && echo "frontend python3 devtools/record_frontend_oracle.py --methods frontend" >> "$jobs_file"
want selfhost && echo "selfhost python3 devtools/record_selfhost_oracle.py" >> "$jobs_file"
# the verdict and fixed-point hash of the Python harness (tests/manifests/snippets/build_tools.json "bootstrap"): the hash is the seed's, so it changes with every seed
want build_tools && echo "build_tools python3 scripts/native_bootstrap.py --quick --keep $logs/build_tools-keep --out $logs/build_tools-report.md && python3 devtools/record_build_tools.py --python-report $logs/build_tools-report.md" >> "$jobs_file"
if want tools || want progruns || want cliruns || want snippets || want reference || want native || want replay; then
  python3 devtools/tree_recordings.py > "$logs/list.txt" || { echo "FAIL: devtools/tree_recordings.py"; exit 1; }
  n=0
  while read -r kind rest; do
    n=$((n + 1))
    case "$kind" in
      tools) want tools && echo "tools$n python3 devtools/rerecord_tools.py $rest" >> "$jobs_file" ;;
      progruns) want progruns && echo "progruns$n python3 devtools/rerecord_programs.py $rest" >> "$jobs_file" ;;
      cliruns) want cliruns && echo "cliruns$n python3 devtools/rerecord_programs.py --family cli $rest" >> "$jobs_file" ;;
      native) want native && echo "native$n python3 devtools/rerecord_native.py $rest" >> "$jobs_file" ;;
      reference) want reference && echo "reference$n python3 devtools/record_reference.py --again $rest" >> "$jobs_file" ;;
      snippets) want snippets && echo "snippets python3 devtools/record_snippets.py $rest" >> "$jobs_file" ;;
    esac
  done < "$logs/list.txt"
fi
want cli_oracle && echo "cli_oracle python3 devtools/record_cli_oracle.py --tools $home" >> "$jobs_file"

# the longest jobs (the --rust-native batches) first
{ grep -e '--rust-native' "$jobs_file"; grep -v -e '--rust-native' "$jobs_file"; } > "$jobs_file.sorted"; mv "$jobs_file.sorted" "$jobs_file"
# the Rust reference (tests/nativebuild.py) is built once before the jobs: the --rust-native batches and the tests that skip without it share it
if want progruns && command -v cargo > /dev/null; then
  note "building the Rust reference once (tests/nativebuild.py)"
  # also as native_runtime/target/release/{yumiscript,yumiscript-rt} (ignored by git): tests such as test_native_backend_v2.HostAgreementTests look there and SKIP without it
  python3 -c "
import shutil, sys
sys.path[:0] = ['tests', '.']
import nativebuild
from pathlib import Path
rt, cli = nativebuild.binaries()
dest = Path('native_runtime/target/release')
dest.mkdir(parents=True, exist_ok=True)
for b in (rt, cli):
    if not (dest / b.name).exists():
        shutil.copy2(b, dest / b.name)
" > "$logs/nativebuild.log" 2>&1 || { note "FAIL: the Rust reference does not build ($logs/nativebuild.log)"; failed=1; }
fi
# the Python tests run the native backend driver on the Rust VM when YUMI_NATIVE_VM is set, as the reference regression does (run_full313b.sh); on the
# Python host a 70-branch `else if` chain exceeds Python's recursion limit (test_bootstrap_tools.LongElseIfTests fails there, also on older commits)
if [ -z "${YUMI_NATIVE_VM:-}" ] && [ -x "$root/native_runtime/target/release/yumiscript" ]; then export YUMI_NATIVE_VM=$root/native_runtime/target/release/yumiscript; fi
running=0
pids=()
names=()
while read -r name cmd; do
  note "record: $name"
  ( bash -c "$cmd" < /dev/null > "$logs/$name.log" 2>&1; echo "rc=$?" >> "$logs/$name.log" ) &
  pids+=($!); names+=("$name")
  running=$((running + 1))
  if [ "$running" -ge "$JOBS" ]; then wait -n; running=$((running - 1)); fi
done < "$jobs_file"
wait
while read -r name cmd; do
  rc=$(tail -1 "$logs/$name.log")
  if [ "$rc" = "rc=0" ]; then note "recorded: $name"; else note "FAIL: $name ($rc; $logs/$name.log)"; tail -5 "$logs/$name.log"; failed=1; fi
done < "$jobs_file"

# ---- generated pages that the recordings or the file list feed
build_tool() { "$seed" build "selfhost/build/$1.yus" -o "$logs/$1" --profile=v3 > "$logs/$1.build.log" 2>&1; }
if want cli_oracle; then
  if build_tool cli_parity && "$logs/cli_parity" --tools="$home" --write > "$logs/cli_parity.log" 2>&1; then note "docs/CLI_PARITY.md written"; else note "FAIL: cli_parity --write"; failed=1; fi
fi
if want zones; then
  if build_tool zones && "$logs/zones" --write > "$logs/zones.log" 2>&1 && "$logs/zones" --check >> "$logs/zones.log" 2>&1; then note "docs/TOOLCHAIN_BOUNDARY.md written"; else note "FAIL: zones --write"; failed=1; fi
fi

# ---- replay: every program that reads these recordings, with the current tools
if want replay; then
  set --
  for f in tests/g2_programs/test_oracle_frontend*.yus tests/g2_programs/test_selfhost_oracle.yus tests/g2_programs/test_replay_all.yus \
           tests/g2_programs/test_g2_ports.yus tests/g2_programs/test_zones.yus tests/g2_programs/test_release_clean.yus tests/g2_programs/test_net4_build_tools_ports.yus; do set -- "$@" --yus "$f"; done
  for d in $(awk '$1 == "progruns" || $1 == "cliruns" { print $2 }' "$logs/list.txt" 2>/dev/null | sort -u); do
    fam=$(basename "$(dirname "$d")"); name=$(basename "$d")
    for f in tests/g2_programs/test_${fam}_${name}_*.yus; do [ -f "$f" ] && set -- "$@" --yus "$f"; done
  done
  for s in $(awk '$1 == "snippets" { $1 = ""; print }' "$logs/list.txt" 2>/dev/null); do set -- "$@" --yus "tests/g2_programs/test_snippets_$s.yus"; done
  note "replay: $(( $# / 2 )) programs with $home/testrun"
  rm -rf "$logs/replay"
  if "$home/testrun" --jobs "$JOBS" --timeout 3600 --yumiscript "$home/yumiscript" "$@" --out "$logs/replay" > "$logs/replay.log" 2>&1 \
     && grep -q "^TOTAL .* 0 failed, 0 timed out, 0 skipped (not passed), 0 not run" "$logs/replay.log" \
     && ! grep -E "^INNER" "$logs/replay.log" | grep -vq " 0 of them skipped"; then
    note "replay: PASSED ($(grep '^TOTAL' "$logs/replay.log"))"
  else
    note "FAIL: replay ($logs/replay.log)"; grep -E "^(FAIL|TIMEOUT|SKIP)|^TOTAL|^INNER" "$logs/replay.log"; failed=1
  fi
  # every method that tests/manifests/equiv.json counts through a program of this replay must have all its cases `ok` in it
  if python3 devtools/equiv_audit.py --ran-only "$logs/replay" > "$logs/equiv_audit.log" 2>&1; then note "equiv_audit: $(head -1 "$logs/equiv_audit.log")"
  else note "FAIL: equiv_audit (a counted case of the replayed programs is not ok)"; cat "$logs/equiv_audit.log"; failed=1; fi
fi

if want check; then
  if python3 devtools/tree_recordings.py --check > /dev/null 2> "$logs/check.log"; then note "check: every recording that holds a tree hash is listed"
  else note "FAIL: recordings with tree hashes that are not listed (add them to devtools/tree_recordings.py):"; cat "$logs/check.log"; failed=1; fi
fi
[ "$failed" = 0 ] && note "rerecord_tree: OK" || note "rerecord_tree: FAILED"
exit $failed
