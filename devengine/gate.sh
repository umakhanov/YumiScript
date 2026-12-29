#!/bin/bash
# The fast quality gate of the repository (devengine; not shipped).  Run it from anywhere before every commit:
#
#   devengine/gate.sh [--strict] [--only STEP[,STEP...]]
#
# Steps (each prints PASS / FAIL / NOT MEASURED):
#   tools      the YumiScript tools the gate needs are built with the seed (bootstrap/yumic-seed); no Python, no cargo
#   classify   devtools/classify_remaining.py --check, devtools/classify_tests.py --check, and (when YUMI_TRACES names the trace directory)
#              devtools/audit_remaining.py --check against the trace commit YUMI_TRACE_COMMIT (default 93d1f1a); without the traces: NOT MEASURED
#   docs       python3 -m unittest tests.docs.test_doc_blocks
#   parity     cli_parity --check   (docs/CLI_PARITY.md; replays in a fixed directory under /tmp: guarded by a lock, never run two at once)
#   zones      zones --check        (docs/TOOLCHAIN_BOUNDARY.md and tests/manifests/toolchain_zones.json)
#   inventory  `release inventory` lists nothing under devengine/ (the directory is not shipped)
#   hygiene    cicheck --stage all --checks hygiene
#
# Exit status: 1 when a step FAILED; 0 otherwise.  NOT MEASURED is never a pass: it is printed in the summary, and with --strict it makes the exit status 1.
# Environment: TMPDIR (scratch; default /tmp), GATE_BIN (where the tools are built; default $TMPDIR/devengine-bin), YUMI_TRACES, YUMI_TRACE_COMMIT.
# Needs python3 only for the reference-side table checks (classify, docs); every other step is a YumiScript program.
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 2
STRICT=0
ONLY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --strict) STRICT=1 ;;
    --only) shift; ONLY="${1:-}" ;;
    *) echo "usage: devengine/gate.sh [--strict] [--only STEP[,STEP...]]" >&2; exit 2 ;;
  esac
  shift
done
TMP="${TMPDIR:-/tmp}"
BIN="${GATE_BIN:-$TMP/devengine-bin}"
SEED="$ROOT/bootstrap/yumic-seed"
FAILED=()
UNMEASURED=()
PASSED=()

want() { [ -z "$ONLY" ] && return 0; case ",$ONLY," in *",$1,"*) return 0 ;; esac; return 1; }
pass() { echo "PASS          $1"; PASSED+=("$1"); }
fail() { echo "FAIL          $1: $2"; FAILED+=("$1"); }
unmeasured() { echo "NOT MEASURED  $1: $2"; UNMEASURED+=("$1"); }
tail_of() { tail -n "${2:-8}" "$1" | sed 's/^/              | /'; }

build_tool() {  # NAME SOURCE [OUT]
  local out="${3:-$BIN/$1}"
  "$SEED" build "$2" -o "$out" --profile=v3 > "$BIN/build_$1.log" 2>&1
}

mkdir -p "$BIN/tools" || { echo "cannot create $BIN" >&2; exit 2; }
if [ ! -x "$SEED" ]; then echo "FAIL          tools: no seed compiler at bootstrap/yumic-seed" ; exit 1; fi

# ---- tools ----
NEED_TOOLS=0
for s in parity zones inventory hygiene; do want "$s" && NEED_TOOLS=1; done
if [ "$NEED_TOOLS" = 1 ]; then
  ok=1
  for p in zones:selfhost/build/zones.yus cicheck:selfhost/build/cicheck.yus cli_parity:selfhost/build/cli_parity.yus release:selfhost/build/release.yus; do
    build_tool "${p%%:*}" "${p#*:}" || { fail tools "build of ${p#*:} failed"; tail_of "$BIN/build_${p%%:*}.log"; ok=0; }
  done
  if want parity; then
    for p in yumic:selfhost/yumic.yus yumiscript-vm:selfhost/vm/yumiscript_vm.yus yumiscript-ypm:selfhost/ypm/main.yus yumiscript-edit:selfhost/cli/edit.yus yumiscript-sim:selfhost/cli/sim.yus yumiscript:selfhost/cli/yumiscript.yus; do
      build_tool "${p%%:*}" "${p#*:}" "$BIN/tools/${p%%:*}" || { fail tools "build of ${p#*:} failed"; tail_of "$BIN/build_${p%%:*}.log"; ok=0; }
    done
  fi
  [ "$ok" = 1 ] && pass tools
fi

# ---- classify ----
if want classify; then
  ok=1
  for cmd in "devtools/classify_remaining.py --check" "devtools/classify_tests.py --check"; do
    if ! python3 $cmd > "$BIN/classify.log" 2>&1; then fail classify "$cmd"; tail_of "$BIN/classify.log"; ok=0; fi
  done
  [ "$ok" = 1 ] && pass classify
  if [ -n "${YUMI_TRACES:-}" ] && [ -d "$YUMI_TRACES" ]; then
    if python3 devtools/audit_remaining.py --traces "$YUMI_TRACES" --trace-commit "${YUMI_TRACE_COMMIT:-93d1f1a}" --check > "$BIN/audit.log" 2>&1; then pass audit
    else fail audit "devtools/audit_remaining.py --check"; tail_of "$BIN/audit.log"; fi
  else
    unmeasured audit "YUMI_TRACES is not set to the directory with the traces of the Python tests"
  fi
fi

# ---- docs ----
if want docs; then
  if python3 -m unittest tests.docs.test_doc_blocks > "$BIN/docs.log" 2>&1; then pass docs
  else fail docs "tests.docs.test_doc_blocks"; tail_of "$BIN/docs.log" 12; fi
fi

# ---- parity (fixed scratch directory: serialize with a lock) ----
if want parity && [ -x "$BIN/cli_parity" ]; then
  run_parity() { "$BIN/cli_parity" --root="$ROOT" --tools="$BIN/tools" --check > "$BIN/parity.log" 2>&1; }
  if command -v flock > /dev/null 2>&1; then
    ( flock 9; run_parity ) 9> "$TMP/yumiscript-cli-parity.lock"; rc=$?
  else run_parity; rc=$?; fi
  if [ "$rc" = 0 ]; then pass parity; else fail parity "cli_parity --check (exit $rc)"; tail_of "$BIN/parity.log"; fi
fi

# ---- zones ----
if want zones && [ -x "$BIN/zones" ]; then
  if "$BIN/zones" --root="$ROOT" --check > "$BIN/zones.log" 2>&1; then pass zones
  else fail zones "zones --check (fix: zones --write, then add the file to a zone in tests/manifests/toolchain_zones.json)"; tail_of "$BIN/zones.log"; fi
fi

# ---- inventory: devengine/ is not shipped ----
if want inventory && [ -x "$BIN/release" ]; then
  if "$BIN/release" inventory --root "$ROOT" -o "$BIN/inventory.txt" > "$BIN/inventory.log" 2>&1; then
    n=$(grep -c '^devengine/' "$BIN/inventory.txt" || true)
    if [ "${n:-0}" = 0 ] && [ -s "$BIN/inventory.txt" ]; then pass inventory; else fail inventory "$n files of devengine/ are in the release inventory"; fi
  else fail inventory "release inventory"; tail_of "$BIN/inventory.log"; fi
fi

# ---- hygiene ----
if want hygiene && [ -x "$BIN/cicheck" ]; then
  if "$BIN/cicheck" --stage all --checks hygiene --root "$ROOT" > "$BIN/hygiene.log" 2>&1; then pass hygiene
  else fail hygiene "cicheck --checks hygiene"; tail_of "$BIN/hygiene.log" 12; fi
fi

echo "----"
echo "gate: ${#PASSED[@]} passed, ${#FAILED[@]} failed, ${#UNMEASURED[@]} not measured"
[ ${#FAILED[@]} -gt 0 ] && { echo "FAILED: ${FAILED[*]}"; exit 1; }
if [ ${#UNMEASURED[@]} -gt 0 ]; then
  echo "NOT MEASURED: ${UNMEASURED[*]} (not a pass)"
  [ "$STRICT" = 1 ] && exit 1
fi
exit 0
