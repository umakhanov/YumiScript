#!/usr/bin/env python3
"""Which std names each executor has: the Python reference, the native profile v3 (yumic), the YumiScript VM (yumiscript-vm) and the Rust VM.

    python3 scripts/std_coverage.py --write     regenerate docs/RUST_VM_COVERAGE.md
    python3 scripts/std_coverage.py --check     exit 1 when the committed table differs from what the executors say now (tests/test_std_coverage.py)

The universe is every `std.MODULE.NAME` that the reference (yumiscript_core.stdlib.MODULES), the native library table (SYS_LIBRARY in
selfhost/native/ir3.yus) or the YumiScript VM (STD_FUNCTIONS in selfhost/vm/yumiscript_vm.yus) has.  Each name is asked of the executors:
  reference   its own table (MODULES)
  YumiScript VM   its own table (STD_FUNCTIONS: the VM refuses every other name)
  native      a compile of `if false { std.M.F() }` by a compiler built from this tree: only "unsupported: std.M.F" means missing (a wrong number
              of arguments is an answer from a compiler that knows the name); a constant (math.pi) is compiled as a value
  Rust VM     `native_runtime/target/release/yumiscript run` of `import std.M as m; let f = m.F` (unknown module / unknown public module member = missing)
The Rust VM is the stage-0 and oracle tool; it is not extended.  Modules of the application layers (web, ui, game, ai, telegram) are not listed.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "RUST_VM_COVERAGE.md"
RUST = ROOT / "native_runtime" / "target" / "release" / "yumiscript"
SEED = ROOT / "bootstrap" / "yumic-seed"


def reference_names():
    from yumiscript_core import stdlib
    return {m: {n: callable(v) for n, v in members.items()} for m, members in stdlib.MODULES.items()}


def native_names():
    text = (ROOT / "selfhost" / "native" / "ir3.yus").read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if l.startswith("let SYS_LIBRARY = "))
    table = json.loads(line[len("let SYS_LIBRARY = "):])
    # modules whose name starts with an underscore are hidden primitives of the std modules written in YumiScript (std._dec), not part of the library
    return {m: sorted(members) for m, members in table.items() if not m.startswith("_")}


def vm_names():
    text = (ROOT / "selfhost" / "vm" / "yumiscript_vm.yus").read_text(encoding="utf-8")
    body = text[text.index("let STD_FUNCTIONS = ["):]
    body = body[:body.index("\n]\n") + 2]
    out = {}
    for module, members in re.findall(r'\["(\w+)", \[([^\]]*)\]\]', body):
        out[module] = re.findall(r'"(\w+)"', members)
    return out


def universe():
    ref = reference_names()
    names = {m: dict(members) for m, members in ref.items()}
    for source in (native_names(), vm_names()):
        for module, members in source.items():
            for name in members:
                names.setdefault(module, {}).setdefault(name, True)
    return {m: dict(sorted(members.items())) for m, members in sorted(names.items())}


def build_compiler(directory):
    out = Path(directory) / "yumic"
    r = subprocess.run([str(SEED), "build", "selfhost/yumic.yus", "-o", str(out), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise SystemExit("building the compiler failed:\n" + r.stdout + r.stderr)
    return out


def probe_native(compiler, directory, module, name, callable_):
    source = Path(directory) / "probe.yus"
    use = "%s.%s()" % (module, name) if callable_ else "let v = %s.%s" % (module, name)
    source.write_text("import std.%s as %s\nif false {\n    %s\n}\n" % (module, module, use), encoding="utf-8")
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(Path(directory) / "probe"), "--profile=v3"], capture_output=True, text=True)
    text = r.stdout + r.stderr
    if ("unsupported: std.%s.%s" % (module, name)) in text:
        return False
    # a std module written in YumiScript (selfhost/std, carried by the bundle) that lacks the name: the program calls an unknown function of an imported module
    if ("unsupported: call of unknown function %s of an imported module" % name) in text:
        return False
    if r.returncode and "unsupported" not in text and " expects " not in text and "missing argument" not in text:         # a call without the arguments that it needs: the name is there
        raise SystemExit("native probe of std.%s.%s: %s" % (module, name, text.strip()))
    return True


def probe_rust(directory, module, name):
    source = Path(directory) / "probe_rust.yus"
    source.write_text("import std.%s as m\nlet f = m.%s\n" % (module, name), encoding="utf-8")
    r = subprocess.run([str(RUST), "run", str(source)], capture_output=True, text=True, timeout=60)
    text = r.stdout + r.stderr
    if r.returncode == 0:
        return True
    if "unknown public module member" in text or "unknown standard module" in text or "not ported to the Rust runtime yet" in text:
        return False
    raise SystemExit("Rust VM probe of std.%s.%s: %s" % (module, name, text.strip()))


def collect(compiler=None):
    names = universe()
    ref = reference_names()
    native_table = native_names()
    vm = vm_names()
    rows = []
    with tempfile.TemporaryDirectory(prefix="stdcov-") as directory:
        compiler = compiler or build_compiler(directory)
        for module, members in names.items():
            for name, is_callable in members.items():
                rows.append({
                    "module": module, "name": name,
                    "reference": name in ref.get(module, {}),
                    "native": probe_native(compiler, directory, module, name, is_callable),
                    "yumiscript_vm": name in vm.get(module, []),
                    "rust_vm": probe_rust(directory, module, name),
                    "native_table": name in native_table.get(module, []),
                })
    return rows


def render(rows):
    mark = lambda v: "yes" if v else "-"
    total = len(rows)
    lines = ["# Which std names the Rust VM lacks", "",
             "Generated by `python3 scripts/std_coverage.py --write`; `tests/test_std_coverage.py` regenerates it and fails when this file differs, so it cannot drift.",
             "The Rust VM (`native_runtime/`) is the stage-0 and oracle tool: it is not extended, and a program that needs a name marked `-` in its column runs on",
             "the other executors only.  Method and the executors asked: the header of `scripts/std_coverage.py`.", "",
             "Columns: **reference** (`python3 yumiscript.py`), **native** (`yumic build`, profile v3), **YumiScript VM** (`yumiscript run` / `yumiscript-vm`), **Rust VM** (`native_runtime`).", "",
             "| executor | std names (of %d) |" % total, "|---|---|"]
    for key, label in (("reference", "reference"), ("native", "native"), ("yumiscript_vm", "YumiScript VM"), ("rust_vm", "Rust VM")):
        lines.append("| %s | %d |" % (label, sum(1 for r in rows if r[key])))
    lines += ["", "## Names the Rust VM lacks that another executor has", "", "| name | reference | native | YumiScript VM |", "|---|---|---|---|"]
    for r in rows:
        if not r["rust_vm"] and (r["reference"] or r["native"] or r["yumiscript_vm"]):
            lines.append("| `std.%s.%s` | %s | %s | %s |" % (r["module"], r["name"], mark(r["reference"]), mark(r["native"]), mark(r["yumiscript_vm"])))
    lines += ["", "## Names the YumiScript VM lacks that the reference or the native profile has", "", "| name | reference | native | Rust VM |", "|---|---|---|---|"]
    for r in rows:
        if not r["yumiscript_vm"] and (r["reference"] or r["native"]):
            lines.append("| `std.%s.%s` | %s | %s | %s |" % (r["module"], r["name"], mark(r["reference"]), mark(r["native"]), mark(r["rust_vm"])))
    lines += ["", "## Every name", "", "| name | reference | native | YumiScript VM | Rust VM |", "|---|---|---|---|---|"]
    for r in rows:
        lines.append("| `std.%s.%s` | %s | %s | %s | %s |" % (r["module"], r["name"], mark(r["reference"]), mark(r["native"]), mark(r["yumiscript_vm"]), mark(r["rust_vm"])))
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--compiler", help="a compiler built from this tree (default: built here with the seed)")
    args = ap.parse_args()
    if not RUST.exists():
        raise SystemExit("the Rust tool is not built: %s" % RUST)
    text = render(collect(Path(args.compiler) if args.compiler else None))
    if args.write:
        OUT.write_text(text, encoding="utf-8")
        print("wrote", OUT.relative_to(ROOT))
        return 0
    if args.check:
        if OUT.read_text(encoding="utf-8") != text:
            print("docs/RUST_VM_COVERAGE.md is out of date: run python3 scripts/std_coverage.py --write")
            return 1
        print("docs/RUST_VM_COVERAGE.md is up to date")
        return 0
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
