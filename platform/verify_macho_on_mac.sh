#!/bin/sh
# Run this ON AN APPLE SILICON MAC, from the repository root:   sh platform/verify_macho_on_mac.sh 2>&1 | tee ~/Desktop/yumiscript_mac_result.txt
# It generates the three Mach-O arm64 demo executables of selfhost/native/targets/macho/ with the Python reference implementation (python3 yumiscript.py;
# no Linux machine needed), checks the ad-hoc signature with Apple's codesign, runs the programs and prints one PASS/FAIL line per check.
# Needs: python3 (3.11 or newer), the Xcode command line tools (codesign, otool).  Changes nothing outside a temporary directory.
# Expected last line on success:   RESULT: PASS (9 of 9 checks)   - and then, and only then, "the Mach-O arm64 writer produces executables macOS accepts"
# is true for this macOS version; nothing else about macOS support follows from it (docs/PLATFORMS.md).
#
# Round 10: the first run (macOS 27.2, source f816fa8) was RESULT: FAIL (4 of 9): all three executables died with "Killed: 9" although codesign accepted
# the signature.  The writer now produces the format ld64 and lld write (dyld + libSystem + LC_MAIN + MH_PIE; see selfhost/native/targets/macho/macho.yus).
# Besides the 9 checks the script runs a DIAGNOSTIC section that is NOT counted: the old static format and the old format plus MH_PIE, one program each,
# so that this output alone says which property the kernel needs; and when something is killed it appends what the system logged about it
# (otool -l, codesign -dvvv, `log show`, crash reports).  Nothing in it disables or works around any macOS protection (no codesign --force, no xattr, no
# spctl, no SIP or AMFI settings): the executables are run exactly as a user would run them.
# On failure: send the WHOLE output (it already contains the diagnostics).
set -u
if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    echo "RESULT: NOT RUN (this is not an Apple Silicon Mac: uname says $(uname -s) $(uname -m))"
    exit 2
fi
here=$(cd "$(dirname "$0")/.." && pwd)
out=$(mktemp -d "${TMPDIR:-/tmp}/yumiscript-macho.XXXXXX")
pass=0; total=0
check() {   # name, command...
    name=$1; shift
    total=$((total + 1))
    if "$@" >"$out/log.$total" 2>&1; then pass=$((pass + 1)); echo "PASS  $name"; else echo "FAIL  $name"; sed 's/^/        /' "$out/log.$total"; fi
}
sw_vers
check "generate the executables with yumiscript.py" sh -c "cd '$here' && python3 yumiscript.py run selfhost/native/targets/macho/macho_main.yus -- '$out'"
[ -x "$out/hello" ] || { echo "RESULT: FAIL ($pass of $total checks; no executables)"; exit 1; }
check "codesign accepts the ad-hoc signature of exit42" codesign --verify --strict --verbose=2 "$out/exit42"
check "codesign reports an ad-hoc signature of hello" sh -c "codesign -dvv '$out/hello' 2>&1 | grep -q 'Signature=adhoc'"
"$out/exit42"; code=$?
check "exit42 exits with status 42 (BSD exit, x16 = 1)" test "$code" -eq 42
"$out/hello" >"$out/hello.out" 2>&1; code=$?
check "hello prints its message (BSD write, x16 = 4)" test "$(cat "$out/hello.out")" = "Hello from YumiScript on macOS arm64"
check "hello exits with status 0" test "$code" -eq 0
check "codesign accepts the ad-hoc signature of sysdemo" codesign --verify --strict --verbose=2 "$out/sysdemo"
# sysdemo (round 4) runs the Darwin system-call layer of selfhost/native/targets/macho/darwin_layer.yus: every line is a check made by the program itself.  A
# line "FAIL NAME" names the translation that is wrong (the layer has never been executed before this run: that is what this is for).
"$out/sysdemo" >"$out/sysdemo.out" 2>&1; code=$?
cat >"$out/sysdemo.expected" <<'EOF2'
ok write
ok getrandom
ok clock_gettime result
ok clock_gettime seconds
ok clock_gettime nanoseconds
ok mmap anonymous
ok open /dev/null
ok O_CLOEXEC kept
ok errno ENOENT
ok pipe2
ok errno EAGAIN to -11
ok fork and wait4
ok nanosleep
EOF2
check "sysdemo: all 13 layer checks print ok (see $out/sysdemo.out)" diff "$out/sysdemo.expected" "$out/sysdemo.out"
check "sysdemo exits with status 0" test "$code" -eq 0
killed=0
for x in exit42 hello sysdemo; do
    ( "$out/$x" >/dev/null 2>&1 ) 2>/dev/null
    c=$?
    [ "$c" -ge 128 ] && killed=1
done
echo "files are in $out (otool -l $out/hello shows the load commands)"
echo
echo "---- DIAGNOSTICS (not counted in the checks above)"
diag_one() {   # style
    d="$out/diag-$1"; mkdir -p "$d"
    if ! (cd "$here" && python3 yumiscript.py run selfhost/native/targets/macho/macho_main.yus -- "$d" "$1") >"$d/gen.log" 2>&1; then echo "DIAG $1: could not generate (see $d/gen.log)"; return; fi
    codesign --verify --strict "$d/exit42" >/dev/null 2>&1 && sig=accepted || sig=rejected
    { "$d/exit42" >/dev/null 2>"$d/exit42.err"; } 2>/dev/null
    c=$?
    echo "DIAG $1: codesign $sig, exit42 exit status $c (42 = runs, 137 = killed by the kernel)"
}
diag_one dyld
diag_one static_pie
diag_one static
echo "DIAG default executable exit statuses: exit42=$( { "$out/exit42" >/dev/null 2>&1; } 2>/dev/null; echo $? ) hello=$( { "$out/hello" >/dev/null 2>&1; } 2>/dev/null; echo $? ) sysdemo=$( { "$out/sysdemo" >/dev/null 2>&1; } 2>/dev/null; echo $? )"
if [ "$pass" -ne "$total" ] || [ "$killed" -eq 1 ]; then
    echo
    echo "---- DETAILS FOR THE REPORT (what the system says about the failed executables)"
    echo "## otool -l hello"; otool -l "$out/hello" 2>&1
    echo "## codesign -dvvv hello"; codesign -dvvv "$out/hello" 2>&1
    echo "## codesign --verify --strict --verbose=4 hello"; codesign --verify --strict --verbose=4 "$out/hello" 2>&1
    echo "## dyld environment of the run (stderr of hello)"; cat "$out/hello.out" 2>&1 | head -20
    echo "## log show, last 3 minutes, kernel / AMFI / code signing / dyld lines (first 60)"
    log show --last 3m --style compact --predicate 'process == "kernel" OR sender == "AppleMobileFileIntegrity" OR subsystem == "com.apple.securityd" OR eventMessage CONTAINS[c] "yumiscript-macho" OR eventMessage CONTAINS[c] "amfi" OR eventMessage CONTAINS[c] "cs_invalid"' 2>&1 | grep -i "yumiscript\|amfi\|signature\|killed\|cs_\|csr\|code sign" | head -60
    echo "## crash reports"
    ls -t "$HOME/Library/Logs/DiagnosticReports" 2>/dev/null | head -5
fi
if [ "$pass" -eq "$total" ]; then echo "RESULT: PASS ($pass of $total checks)"; exit 0; fi
echo "RESULT: FAIL ($pass of $total checks)"; exit 1
