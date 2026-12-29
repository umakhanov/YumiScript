#!/bin/sh
# Build the browser example of the WebAssembly target into DIR: index.html, yumiscript_host.js, page_demo.wasm.
#   sh platform/build_wasm_page.sh DIR          (needs bootstrap/yumic-seed on Linux x86-64; the compiler for the wasm target is built from main_wasm.yus first)
# Serve it over HTTP (a page cannot fetch() a .wasm from file://):   python3 -m http.server --directory DIR 8000   and open http://localhost:8000/
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
out=${1:?usage: build_wasm_page.sh DIR}
mkdir -p "$out"
seed=${YUMIC:-$here/bootstrap/yumic-seed}
t=$here/selfhost/native/targets/wasm
"$seed" build "$t/main_wasm.yus" -o "$out/.yumic-wasm" --profile=v3
"$out/.yumic-wasm" build "$t/browser/page_demo.yus" -o "$out/page_demo.wasm"
cp "$t/browser/index.html" "$t/host/yumiscript_host.js" "$out/"
rm -f "$out/.yumic-wasm"
echo "built $out (index.html, yumiscript_host.js, page_demo.wasm)"
