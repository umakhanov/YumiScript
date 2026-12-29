#!/bin/bash
# The short check of the sources on Linux x86-64: run it in the root of the repository.  It writes only into a new temporary folder.
set -euo pipefail
W=$(mktemp -d); trap 'rm -r "$W"' EXIT
seed=bootstrap/yumic-seed
[ -x "$seed" ] || { cp "$seed" "$W/seed"; chmod +x "$W/seed"; seed="$W/seed"; }
echo "== the compiler builds itself"
"$seed" build selfhost/yumic.yus -o "$W/yumic" --profile=v3 --reproducible
cmp "$W/yumic" bootstrap/yumic-seed && echo "the same bytes"
for part in yumiscript:yumiscript edit:yumiscript-edit; do "$W/yumic" build "selfhost/cli/${part%:*}.yus" -o "$W/${part#*:}" --profile=v3 --reproducible; done
echo "== a program: check, run, test"
printf 'fn double(x: int) -> int { return x * 2 }\nfn test_double() { testing.equal(double(21), 42) }\nprint(f"${double(21)} Привет!")\n' > "$W/one.yus"
"$W/yumiscript" check "$W/one.yus"
[ "$("$W/yumiscript" run "$W/one.yus")" = "42 Привет!" ]
"$W/yumiscript" test "$W/one.yus"
echo "== programs for other systems"
for t in aarch64-linux aarch64-macos x86_64-windows; do "$W/yumic" build "$W/one.yus" -o "$W/one-$t" --target=$t --profile=v3; echo "$t: $(stat -c %s "$W/one-$t") bytes"; done
echo "all is right"
