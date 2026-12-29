#!/usr/bin/env python3
"""Record the names of the Python reference (and what the Rust VM says about each) as DATA, for the generators written in YumiScript.

    python3 devtools/record_std_names.py            write tests/manifests/std_reference.json
    python3 devtools/record_std_names.py --check    exit 1 when the committed snapshot is not what the reference and the Rust VM say now
    python3 devtools/record_std_names.py --no-rust  keep the committed "rust_vm" section (only the reference sections are re-recorded)

This is an OPTIONAL reference tool (it needs the Python reference and, for the "rust_vm" section, native_runtime/target/release/yumiscript); it is not part of
the release.  The YumiScript tools selfhost/build/gen_std_names.yus and selfhost/build/std_coverage.yus read the snapshot and the YumiScript sources and
produce selfhost/analyzer_std.yus and docs/RUST_VM_COVERAGE.md byte for byte as scripts/gen_std_names.py and scripts/std_coverage.py do.

Sections of the snapshot:
  reference     module -> {name: is-callable}            yumiscript_core.stdlib.MODULES (std_coverage.reference_names)
  applications  application -> [names]                   yumiscript_core.apps.get_module(NAME) for web, ui, game, ai, telegram (gen_std_names.APPLICATIONS)
  rust_vm       module -> {name: has-it}                 the answer of `native_runtime/target/release/yumiscript run` for every name of the universe
                                                         (reference, native library table and YumiScript VM table), as std_coverage.probe_rust asks it
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "tests" / "manifests" / "std_reference.json"


def record(keep_rust):
    import std_coverage
    from yumiscript_core.apps import get_module
    import gen_std_names
    reference = {m: dict(sorted(members.items())) for m, members in sorted(std_coverage.reference_names().items())}
    applications = {name: sorted(get_module(name)) for name in gen_std_names.APPLICATIONS}
    if keep_rust:
        rust = json.loads(OUT.read_text(encoding="utf-8"))["rust_vm"]
    else:
        if not std_coverage.RUST.exists():
            raise SystemExit("the Rust tool is not built: %s (use --no-rust to keep the recorded section)" % std_coverage.RUST)
        rust = {}
        with tempfile.TemporaryDirectory(prefix="stdnames-") as directory:
            for module, members in std_coverage.universe().items():
                rust[module] = {name: std_coverage.probe_rust(directory, module, name) for name in members}
    return {
        "note": "recorded by devtools/record_std_names.py from the Python reference and the Rust VM; read by selfhost/build/gen_std_names.yus and selfhost/build/std_coverage.yus",
        "reference": reference,
        "applications": applications,
        "rust_vm": rust,
    }


def render(data):
    return json.dumps(data, indent=1, sort_keys=True) + "\n"


def main(argv):
    text = render(record("--no-rust" in argv))
    if "--check" in argv:
        have = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if have != text:
            print("tests/manifests/std_reference.json is out of date: run python3 devtools/record_std_names.py")
            return 1
        print("std_reference.json is up to date")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print("wrote", OUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
