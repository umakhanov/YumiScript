#!/usr/bin/env python3
"""Generate selfhost/analyzer_std.yus: the member names of the standard library modules, for the unknown-member check (E104) of both analyzers.

    python3 scripts/gen_std_names.py          write the table
    python3 scripts/gen_std_names.py --check  exit 1 when the committed table is not what the sources say now (tests/test_analyzer_names.py)

A name is a member of std.MODULE when ANY executor has it: the Python reference (yumiscript_core.stdlib.MODULES), the native library table (SYS_LIBRARY in
selfhost/native/ir3.yus), the YumiScript VM (STD_FUNCTIONS in selfhost/vm/yumiscript_vm.yus) or a public declaration of the module written in YumiScript
(selfhost/std/MODULE.yus): the check must never call a name unknown that one of them runs.  The application layers (web, ui, game, ai, telegram) are in the table
with the names of their reference bindings (yumiscript_core.apps.get_module) and of selfhost/std/NAME.yus (KL-48, 2026-12-07); `python` is not: its members are not checked.
Second line, STD_MODULES: every name `import std.NAME` accepts (E107 for any other).  The Python analysis reads both from the same file (yumiscript_core.tooling.std_members, std_modules)."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "selfhost" / "analyzer_std.yus"
STD = ROOT / "selfhost" / "std"
PREFIX = "let STD_MEMBERS = "
MODULES_PREFIX = "let STD_MODULES = "
MORE_PREFIX = "let STD_MORE = "
APPLICATIONS = ("web", "ui", "game", "ai", "telegram")
ONE_ARGUMENT = ("sorted",)  # functions of _more_NAME.yus whose call with one argument every executor has
WIDER = {"json": ("encode", "parse"), "files": ("read_text",)}  # json.encode(value, indent) is a wider form of a function that every executor has: it is not native only
NATIVE_ONLY = ("api", "archive", "chart", "draw", "email", "grpc", "html", "image", "parallel", "qr", "video", "accounts", "clib", "secrets", "site")  # modules in YumiScript that no reference has


# hidden native modules (leading underscore: not in the coverage tables) that bundled std files import: module -> members
HIDDEN = {"_bits": ["between", "two"], "_clib": ["buffer", "call", "copy", "have", "open", "read", "symbol", "write"], "_cls": ["missing", "of", "row"], "_dbg": ["frames", "global", "mark", "mode", "object", "value"], "_dec": ["is", "make", "minor", "parts", "read"], "_bytes": ["find", "move", "receive", "save"], "_draw": ["pack"], "_ec": ["check", "open", "public", "reduce", "seal", "shared", "sign"], "_fn": ["missing", "params"], "_image": ["do", "room", "write"], "_lines": ["piece"], "_par": ["collect", "cores", "deep", "exit", "fork", "next", "raise", "send", "stop"], "_re": ["all", "ask", "replace"], "_run": ["close", "folder", "hold", "memory"], "_sort": ["by", "form", "texts"]}


def yumiscript_names(module):
    path = STD / (module + ".yus")
    if not path.exists():
        return set()
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"(?:fn|let|var|class|struct|enum|interface)\s+([A-Za-z]\w*)", line) or re.match(r'import\s+.*\sas\s+([A-Za-z]\w*)\s*$', line)
        if m:
            names.add(m.group(1))
    return names


def table():
    import std_coverage
    universe = std_coverage.universe()
    out = {module: sorted(set(members) | yumiscript_names(module) | yumiscript_names("_more_" + module)) for module, members in sorted(universe.items())}
    from yumiscript_core.apps import get_module
    for name in APPLICATIONS:
        out[name] = sorted(set(out.get(name, [])) | set(get_module(name)) | yumiscript_names(name))
    for name in NATIVE_ONLY:
        out[name] = sorted(yumiscript_names(name))
    out.update(HIDDEN)
    return dict(sorted(out.items()))


def modules():
    """every module name `import std.NAME` accepts"""
    names = set(table()) | {"python"} | set(APPLICATIONS) | set(HIDDEN)
    names |= {p.stem for p in STD.glob("*.yus") if not p.stem.startswith("_")}
    bundle = (ROOT / "scripts" / "gen_rt_bundle.py").read_text(encoding="utf-8")
    found = re.search(r"^STD_MODULES = \[(.*)\]$", bundle, re.M)
    names |= set(re.findall(r'"([a-z0-9_]+)"', found.group(1)))
    return sorted(names)


def more():
    """the functions that only a native build has although `yumiscript run` knows their module: those of selfhost/std/_more_NAME.yus, and std._fn; and the modules that only a native build has.
    A name with * at the end: the virtual machine has its call with one argument"""
    out = {"_fn": HIDDEN["_fn"]}
    for path in STD.glob("_more_*.yus"):
        out[path.stem[len("_more_"):]] = [name + "*" if name in ONE_ARGUMENT else name for name in sorted(yumiscript_names(path.stem) - {"full", *WIDER.get(path.stem[len("_more_"):], ())})]
    for name in NATIVE_ONLY:
        out[name] = sorted(yumiscript_names(name))
    return dict(sorted(out.items()))


def render():
    header = ("// GENERATED by scripts/gen_std_names.py - do not edit; `python3 scripts/gen_std_names.py --check` verifies it.\n"
              "// Member names of the standard library modules (any executor having a name makes it a member), for the unknown-member check E104\n"
              "// of selfhost/analyzer.yus and yumiscript_core/tooling.py.\n")
    return header + PREFIX + json.dumps(table(), separators=(",", ":")) + "\n" + MODULES_PREFIX + json.dumps(modules(), separators=(",", ":")) + "\n" + MORE_PREFIX + json.dumps(more(), separators=(",", ":")) + "\n"


def main(argv):
    text = render()
    if "--check" in argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("selfhost/analyzer_std.yus is out of date: run python3 scripts/gen_std_names.py")
            return 1
        print("analyzer_std.yus is up to date")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print("wrote", OUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
