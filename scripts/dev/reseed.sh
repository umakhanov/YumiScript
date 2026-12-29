#!/bin/sh
# reseed.sh: after a change of the compiler or its runtime: names of the library, runtime bundle, new seed at its fixed point, installed as bootstrap/yumic-seed
R=$(cd "$(dirname "$0")/../.." && pwd); cd "$R" || exit 1
O=${YUMI_SCRATCH:-${TMPDIR:-/tmp}/yumiscript-dev}; mkdir -p "$O"
S=bootstrap/yumic-seed
rm -rf "$O/seedX"
$S build selfhost/build/gen_std_names.yus -o "$O/gsn" --profile=v3 && "$O/gsn" || exit 1
$S build selfhost/build/gen_rt_bundle.yus -o "$O/grb" --profile=v3 && "$O/grb" || exit 2
sh devengine/seed_refresh.sh "$O/seedX" || exit 3
cp "$O/seedX/s2" bootstrap/.seed_new && mv -f bootstrap/.seed_new $S || exit 4
sha256sum $S | cut -c1-16
echo RESEED_OK
