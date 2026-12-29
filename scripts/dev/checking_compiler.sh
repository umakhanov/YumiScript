#!/bin/sh
# checking_compiler.sh OUT: a compiler whose builds all have --check-elided: every check that the compiler leaves out is made all the same.  For the test suites: YUMIC=OUT ...
set -e
R=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
cp -r "$R/selfhost" "$T/selfhost"
sed -i 's/^let CHECK_ELIDED = false$/let CHECK_ELIDED = true/' "$T/selfhost/native/driver.yus"
grep -q '^let CHECK_ELIDED = true$' "$T/selfhost/native/driver.yus"
"$R/bootstrap/yumic-seed" build "$T/selfhost/yumic.yus" -o "$1" --profile=v3
