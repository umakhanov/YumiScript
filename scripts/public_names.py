"""The open names of YumiScript with their arguments: docs/PUBLIC_NAMES.txt, the list that 1.x promises to keep (docs/COMPATIBILITY_1_0.md).

  python3 scripts/public_names.py            compare the list with this tree; exit 1 when a promise is broken
  python3 scripts/public_names.py --write    write the list again: while its first line says DRAFT, or with --new to add what is new (nothing in it is changed or taken away)

One line for each name:  kind name(argument, argument = default)   `= ?`: may be left out, its value is written nowhere.
A `runtime` function takes its arguments by place only, so the names of them are there for the reader and no promise.
Kept are: the name, the arguments with their order and names, and that an argument may be left out.  New are allowed: names, and arguments at the end that may be left out.
Where the names come from: the modules in YumiScript (selfhost/std), the functions of the runtime (LIBRARY of selfhost/native/ir3.yus, their arguments from the reference in Python), the actions of
texts, lists and maps and the built-in functions (selfhost/checker_library.yus), the commands (selfhost/cli/yumiscript.yus), the codes of `yumiscript check` (YEP-0020).
A name with `_` in front, an import and a variable of a module are not open; CONSTANTS says which values are."""
import inspect
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
LIST = ROOT / "docs" / "PUBLIC_NAMES.txt"
STD = ROOT / "selfhost" / "std"
NOT_PROMISED = ["coro", "net", "signal"]      # what std.tasks, std.web and std.api stand on; STANDARD_LIBRARY.md does not name them
CONSTANTS = {"math": ["pi", "e"], "decimal": ["modes"], "grpc": ["CODES"]}
HEAD = "# DRAFT: taken again at the freeze of 1.0\n"
NOTE = "# The open names of YumiScript and their arguments (scripts/public_names.py). 1.x keeps every line; it may add lines, and arguments at the end that may be left out.\n"


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def closing(text, at):
    """the place of the bracket that closes the one at `at`; texts are skipped"""
    depth, i = 0, at
    while i < len(text):
        c = text[i]
        if c == '"':
            i += 1
            while text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("a bracket is not closed")


def arguments(inside):
    """[(name, default or None)]; the kind of an argument is a promise of its own: `name: kind`"""
    out, start, i = [], 0, 0
    inside += ","
    while i < len(inside):
        if inside[i] in "([{":
            i = closing(inside, i)
        elif inside[i] == '"':
            i += 1
            while inside[i] != '"':
                i += 2 if inside[i] == "\\" else 1
        elif inside[i] == ",":
            one = " ".join(inside[start:i].split())
            if one:
                name, _, default = one.partition("=")
                out.append((name.strip(), default.strip() or None))
            start = i + 1
        i += 1
    return out


def shown(args):
    return "(" + ", ".join(name if default is None else f"{name} = {default}" for name, default in args) + ")"


def of_module(module, text, only=None):
    """the open functions, classes with their methods, and enums of a file in YumiScript"""
    out = {}
    text = re.sub(r"(?m)^([^\"\n]*?)//.*$", r"\1", text)
    for m in re.finditer(r"(?m)^(fn|class|struct|enum|interface)\s+([A-Za-z]\w*)", text):
        kind, name = m.groups()
        if only and name not in only:
            continue
        at = m.end()
        full = f"std.{module}.{name}"
        if kind in ("enum", "interface"):
            out[full] = kind + " " + full
            continue
        end = at
        args = []
        if text[at:at + 1] == "(":
            end = closing(text, at)
            args = arguments(text[at + 1:end])
        if kind == "fn":
            out[full] = "function " + full + shown(args)
            continue
        out[full] = "class " + full
        body = text.find("{", end)
        if body < 0 or "\n" in text[end:body]:
            continue
        inside = text[body:closing(text, body) + 1]
        for f in re.finditer(r"(?m)(?:^\s+|\{\s*)fn\s+([A-Za-z]\w*)\(", inside):
            stop = closing(inside, f.end() - 1)
            out[f"{full}.{f.group(1)}"] = f"method {full}.{f.group(1)}" + shown(arguments(inside[f.end():stop]))
    return out


def reference_arguments(function):
    out = []
    for p in inspect.signature(function).parameters.values():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            out.append(("..." + p.name, "?"))
        else:
            out.append((p.name, None if p.default is p.empty else "?"))
    return out


def tables():
    import gen_std_names
    from yumiscript_core import stdlib
    known = json.loads(re.search(r"^let STD_MEMBERS = (.*)$", read("selfhost/analyzer_std.yus"), re.M).group(1))
    compiler = read("selfhost/native/ir3.yus")
    runtime = {}                    # module -> name -> (fewest arguments, most arguments)
    for table, most in (("LIBRARY", 1), ("SYS_LIBRARY", 2)):
        for module, rows in json.loads(re.search(rf"^let {table} = (.*)$", compiler, re.M).group(1)).items():
            for name, row in rows.items():
                runtime.setdefault(module, {})[name] = (row[1], row[most])
    bundled = re.search(r"^STD_MODULES = \[(.*)\]$", read("scripts/gen_rt_bundle.py"), re.M).group(1)
    return known, runtime, json.loads("[" + bundled + "]"), gen_std_names, stdlib


def now():
    """{name: line} of this tree"""
    known, runtime, bundled, _, stdlib = tables()
    # two that the compiler makes in a place of their own
    out = {"std.collections.get": "runtime std.collections.get(map, key, default = ?)", "std.io.write_line": "runtime std.io.write_line(text)"}
    for module in sorted(known):
        if module.startswith("_") or module in NOT_PROMISED:
            continue
        found = {}
        if module in bundled:
            found = of_module(module, (STD / (module + ".yus")).read_text(encoding="utf-8"))
        more = STD / ("_more_" + module + ".yus")
        if more.exists():
            found = {**of_module(module, more.read_text(encoding="utf-8")), **found}
        try:
            reference = stdlib.get_module(module)
        except Exception:  # noqa: BLE001 (a module that only the native tools have)
            reference = {}
        for name, row in sorted(runtime.get(module, {}).items()):
            full = f"std.{module}.{name}"
            if full in found or name.startswith("_") or name in CONSTANTS.get(module, []):
                continue
            args = [(f"value{i + 1}" if row[1] > 1 else "value", None if i < row[0] else "?") for i in range(row[1])]
            if callable(reference.get(name)):
                try:
                    args = reference_arguments(reference[name])
                except (TypeError, ValueError):
                    pass
            args = [("value" if arg in ("self", "p", "s") and i == 0 else arg, default) for i, (arg, default) in enumerate(args)]
            found[full] = "runtime " + full + shown(args)
        for name in CONSTANTS.get(module, []):
            found[f"std.{module}.{name}"] = f"value std.{module}.{name}"
        out.update(found)
    library = read("selfhost/checker_library.yus")
    # the fewest arguments as the checker knows them: a function that counts its arguments itself has no default value to read
    for full, row in json.loads(re.search(r"^let FUNCTIONS = (\{.*?^\})$", library, re.M | re.S).group(1)).items():
        line = out.get("std." + full)
        if line and line.endswith(")"):
            kind, name, args = parsed(line)
            out[name] = kind + " " + name + shown([(arg, "?" if default is None and i >= row[0] else default) for i, (arg, default) in enumerate(args)])
    methods = json.loads(re.search(r"^let METHODS = (\{.*?^\})$", library, re.M | re.S).group(1))
    for kind, rows in methods.items():
        for name, row in rows.items():
            out[f"{kind}.{name}"] = f"action {kind}.{name}" + shown([(p.lstrip("?"), "?" if p[0] == "?" else None) for p in row["params"]])
    for name in json.loads(re.search(r"^let BUILTINS = (.*)$", library, re.M).group(1)):
        if not name.startswith("native_"):
            out[name] = "built-in " + name
    for name in re.findall(r'^    \{"name": "([\w-]+)", "group"', read("selfhost/cli/help.yus"), re.M):
        out["yumiscript " + name] = "command yumiscript " + name
    for code in sorted(set(re.findall(r"^\| ([EW]\d{3}) ", read("docs/yep/YEP-0020-checked-before-the-start.md"), re.M))):
        out[code] = "code " + code
    return out


def parsed(line):
    """(kind, name, [(argument, default)] or None)"""
    kind, _, rest = line.partition(" ")
    name, bracket, inside = rest.partition("(")
    return kind, name, arguments(inside[:-1]) if bracket else None


def broken(promised, there):
    """what the lines `promised` say and `there` ({name: line}) does not keep"""
    out = []
    for line in promised:
        kind, name, args = parsed(line)
        if name not in there:
            out.append(f"{name} is gone")
            continue
        kind_now, _, args_now = parsed(there[name])
        if kind_now != kind and (kind, kind_now) != ("runtime", "function"):       # what takes its arguments by place may take them by name too
            out.append(f"{name} was a {kind}, now it is a {kind_now}")
        if args is None or args_now is None:
            continue
        for i, (arg, default) in enumerate(args):
            if i >= len(args_now):
                out.append(f"{name} no longer takes {arg}")
            elif args_now[i][0] != arg and kind != "runtime":
                out.append(f"{name}: argument {i + 1} was {arg}, now it is {args_now[i][0]}")
            elif default is not None and args_now[i][1] is None:
                out.append(f"{name}: {arg} could be left out")
            elif default not in (None, "?") and args_now[i][1] not in ("?", default):
                out.append(f"{name}: {arg} was {default} when it was left out, now it is {args_now[i][1]}")
        for arg, default in args_now[len(args):]:
            if default is None:
                out.append(f"{name} needs {arg} now")
    return out


def asked_of(there):
    """the table ASKED of selfhost/checker_library.yus: what every public function of the library that is written in YumiScript asks for, one line per module"""
    modules = {}
    for full, line in sorted(there.items()):
        kind, name, args = parsed(line)
        if kind == "function" and name.startswith("std.") and args is not None and not any(arg.startswith("...") for arg, _ in args):
            _, module, function = name.split(".", 2)
            modules.setdefault(module, []).append(" ".join([function] + [("?" if default is not None else "") + arg.partition(":")[0] for arg, default in args]))
    return "let ASKED = {\n" + ",\n".join(f'    "{module}": "{"; ".join(rows)}"' for module, rows in sorted(modules.items())) + "\n}\n"


def write_asked(there):
    path = ROOT / "selfhost/checker_library.yus"
    text = path.read_text(encoding="utf-8")
    path.write_text(re.sub(r"^let ASKED = \{.*?^\}\n", lambda m: asked_of(there), text, flags=re.M | re.S), encoding="utf-8")


def signatures_of(there):
    """selfhost/signatures.yus: how every public function of the library is called, for the advice that follows an error (selfhost/hints_general.yus)"""
    modules = {}
    for full, line in sorted(there.items()):
        kind, name, args = parsed(line)
        if kind in ("function", "runtime") and name.startswith("std.") and name.count(".") == 2 and args is not None:
            _, module, function = name.split(".", 2)
            shown = ", ".join(arg.partition(":")[0] + ("" if default is None or default == "?" else " = " + default) for arg, default in args)
            modules.setdefault(module, []).append(f"{function}({shown})")
    quoted = {module: "; ".join(rows).replace("\\", "\\\\").replace('"', '\\"') for module, rows in sorted(modules.items())}
    return ("// How the functions of the library are called.  Made by scripts/public_names.py --write; do not change it by hand\nlet CALLS = {\n"
            + ",\n".join(f'    "{module}": "{rows}"' for module, rows in quoted.items()) + "\n}\n")


def lines_of(text):
    return [line for line in text.split("\n") if line and not line.startswith("#")]


def main(words):
    there = now()
    text = LIST.read_text(encoding="utf-8") if LIST.exists() else HEAD
    if "--write" in words:
        write_asked(there)
        (ROOT / "selfhost/signatures.yus").write_text(signatures_of(there), encoding="utf-8")
        if text.startswith(HEAD):
            LIST.write_text(HEAD + NOTE + "\n".join(sorted(there.values(), key=lambda line: parsed(line)[1])) + "\n", encoding="utf-8")
        elif "--new" in words:
            old = lines_of(text)
            names = {parsed(line)[1] for line in old}
            all_lines = sorted(old + [line for name, line in there.items() if name not in names], key=lambda line: parsed(line)[1])
            LIST.write_text(NOTE + "\n".join(all_lines) + "\n", encoding="utf-8")
        else:
            print("the list is frozen: --write --new only adds what is new")
            return 2
        print("wrote", LIST.relative_to(ROOT), len(lines_of(LIST.read_text(encoding="utf-8"))), "names")
        return 0
    found = broken(lines_of(text), there)
    for line in found:
        print(line)
    print(len(lines_of(text)), "names,", len(found), "broken")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
