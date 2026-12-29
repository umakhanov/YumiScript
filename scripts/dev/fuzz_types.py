#!/usr/bin/env python3
"""fuzz_types.py [SEED [PROGRAMS]]: random functions and classes whose places say float, int, float?, float | str, list[float] ..., given whole numbers, floats, huge numbers, truths, texts and
lists (docs/yep/YEP-0027-whole-number-for-a-float.md).  The same output from the Python reference, the VM in YumiScript, the VM in Rust, a native build, one with the collector at every third
allocation, one without the optimizer, one that makes every check that the compiler leaves out (--check-elided) and ARM64 under qemu.  Prints the first program that differs and ends with 1.

YUMI_VM, YUMI_RUST, YUMI_QEMU_AARCH64: the programs of the two machines and qemu; one that is not given is left out and said so."""
import os
import random
import sys
import tempfile
from pathlib import Path

from fuzz_forms import functions
from fuzz_loops import ROOT, SEED, run

TYPES = ["float"] * 6 + ["float?", "float?", "float | str", "int", "int | float", "int?", "any", "str", "bool", "list[float]", "list[float]", "list[float?]", "list[float] | null", "list[int]", "map[str, float]", "map[str, float]", "map[str, float?]", "map[str, float] | null", "map[str, list[float]]", "list[map[str, float]]", "list[list[float]]"]
PLAIN = ["0", "1", "3", "-7", "2.5", "0.5", "-1.5", "4.0"]
OTHER = ["2 ** 53", "2 ** 53 + 1", "2 ** 60", "2 ** 62", "2 ** 70", "2 ** 70 + 1", "-(2 ** 64)", "true", "null", "\"s\"", "whole", "real", "ints", "reals", "[1, 2]", "[1.5, 2]", "[]", "[whole, 1]", "[real]", "[2 ** 53 + 1]",
         "tally", "[ints, [1]]", "[reals, [1, 2.5]]", "{\"a\": ints}", "{\"a\": [2 ** 53 + 1], \"b\": ints}", "[[2 ** 53 + 1], ints]", "{1: 2}", "[{\"a\": 1}, tally]", "{\"a\": 1, \"b\": \"s\"}", "{\"a\": 1, \"a\": 2 ** 53 + 1}",
         "[1, null]", "[1, \"a\"]", "{\"a\": 1}", "{\"a\": 1.5}", "(1, 2)"]


class Maker:
    def __init__(self, rng):
        self.rng = rng

    def type(self):
        return self.rng.choice(TYPES)

    def fitting(self, kind):
        """a value that the place should take, most of the time"""
        r = self.rng
        if r.random() < 0.2:
            return r.choice(OTHER + PLAIN)
        if kind.startswith(("list[list", "list[map", "map[str, list")):
            inner = kind[kind.index("[") + 1 if kind.startswith("list") else kind.index(" ") + 1:-1]
            items = [self.fitting(inner) for _ in range(r.randint(0, 3))]
            if kind.startswith("list"):
                return "[%s]" % ", ".join(items)
            return "{%s}" % ", ".join("%s: %s" % (r.choice(["\"a\"", "\"b\"", "\"c\"", "str(whole)"]) if r.random() < 0.1 else "\"k%d\"" % i, x) for i, x in enumerate(items))
        if kind.startswith("list"):
            return r.choice(["[1, 2]", "[1.5, 2]", "[whole, 1]", "[real]", "[]", "reals", "ints", "[half(1), 2]", "[1, 2, 3].map(float)"])
        if kind.startswith("map"):
            return r.choice(["{\"a\": 1.5}", "{}", "{\"a\": 1}", "{\"a\": whole, \"b\": 1}", "{\"a\": real, \"b\": 2}", "{\"a\": half(1), \"b\": -whole}", "{\"a\": 1, \"a\": 2}"])
        if kind == "str":
            return "\"s\""
        if kind == "bool":
            return r.choice(["true", "false"])
        return r.choice(PLAIN + ["whole", "real", "half(3)", "whole + 1", "real * 2", "-whole"])

    def number(self, names, depth=0):
        """an expression over names that hold numbers when all goes well"""
        r = self.rng
        if depth > 1 or r.random() < 0.35:
            return r.choice(names + PLAIN[1:])
        return "(%s %s %s)" % (self.number(names, depth + 1), r.choice(["+", "-", "*", "*"]), self.number(names, depth + 1))

    def params(self, names):
        r = self.rng
        out, late = [], False
        for name in names:
            kind = self.type() if r.random() < 0.9 else None
            late = late or r.random() < 0.25
            out.append((name, kind, self.fitting(kind or "float") if late else None))
        return out

    def written(self, params):
        return ", ".join(n + (": " + k if k else "") + (" = " + d if d else "") for n, k, d in params)

    def body(self, params, indent, inside=()):
        r = self.rng
        numbers = [n for n, k, _ in params if k in (None, "float", "int", "float?", "int | float", "float | str", "any")] or ["1.5"]
        numbers += list(inside)
        lines = []
        for i in range(r.randint(0, 3)):
            kind = r.choice(["float", "float", "float?", "list[float]", "int | float", "int"])
            name = "v%d" % i
            value = self.number(numbers) if not kind.startswith("list") else r.choice(["[%s, 1]" % self.number(numbers), "[%s]" % self.number(numbers)])
            lines.append("%s %s: %s = %s" % (r.choice(["let", "var", "var"]), name, kind, value))
            if kind.startswith("list"):
                lines.append("print(%s, sum(%s))" % (name, name))
                continue
            numbers.append(name)
            if lines[-1].startswith("var"):
                choice = r.random()
                if choice < 0.3:
                    lines.append("for k in range(3) { %s = %s }" % (name, self.number([name, "k", *numbers])))
                elif choice < 0.5:
                    lines.append("%s %s= %s" % (name, r.choice("+-*"), self.number(numbers)))
                elif choice < 0.65:
                    lines.append("let put%d = fn(x) { %s = x }" % (i, name))
                    lines.append("put%d(%s)" % (i, self.number(numbers)))
        lines.append("print(%s)" % ", ".join([n for n, _, _ in params] + ["v%d" % i for i in range(3) if any(" v%d:" % i in x for x in lines)]))
        lines.append("return " + self.number(numbers))
        return "\n".join(indent + line for line in lines)

    def arguments(self, params):
        r = self.rng
        given = [self.fitting(k or "float") for _, k, _ in params]
        least = sum(1 for p in params if p[2] is None)
        given = given[:r.randint(least, len(params))]
        cut = r.randint(0, len(given)) if r.random() < 0.3 else len(given)
        named = ["%s = %s" % (params[i][0], given[i]) for i in range(cut, len(given))]
        return ", ".join(given[:cut] + named), ", ".join(given)

    def program(self):
        r = self.rng
        out = ["fn half(n: float) -> float { return n * 0.5 }", "fn said(f) { try { print(f()) } catch e { print(e.kind, e.message.replace(\"float \", \"\")) } }",
               "let whole = 3", "let real = 2.5", "let ints = [1, 2]", "let tally = {\"a\": 1}", "let reals = [1.0, 2.5]"]
        calls = []
        for k in range(3):
            params = self.params(["a", "b", "c"][:r.randint(1, 3)])
            result = r.choice(["", "", " -> float", " -> float", " -> float?", " -> int", " -> any"])
            out.append("fn f%d(%s)%s {\n%s\n}" % (k, self.written(params), result, self.body(params, "    ")))
            for _ in range(4):
                full, plain = self.arguments(params)
                calls.append("f%d(%s)" % (k, full))
                calls.append("[f%d][0](%s)" % (k, plain))
        for k in range(2):
            fields = self.params(["x", "y", "z"][:r.randint(1, 3)])
            own = [("o%d" % i, r.choice(["float", "float", "float?", "list[float]", "int"])) for i in range(r.randint(0, 2))]
            lines = ["%s C%d(%s) {" % (r.choice(["class", "class", "struct"]), k, self.written(fields))]
            for name, kind in own if lines[0].startswith("class") else []:
                lines.append("    %s %s: %s = %s" % (r.choice(["let", "var", "var"]), name, kind, "[%s, 1]" % r.choice(["x", "2", "0.5"]) if kind.startswith("list") else r.choice(["x", "1", "2", "0.5"])))
            params = self.params(["a", "b"][:r.randint(1, 2)])
            lines.append("    fn m%d(%s)%s {\n%s\n    }" % (k, self.written(params), r.choice(["", " -> float", " -> float?"]), self.body(params, "        ", ["self." + n for n, t, _ in fields if t in (None, "float", "int")])))
            lines.append("}")
            out.append("\n".join(lines))
            shown = ", ".join("o.%s" % n for n in [f[0] for f in fields] + ([n for n, _ in own] if lines[0].startswith("class") else []))
            for _ in range(4):
                full, plain = self.arguments(fields)
                given, _ = self.arguments(params)
                changes = ""
                if lines[0].startswith("class"):
                    for name, kind in [(f[0], f[1] or "any") for f in fields] + own:
                        if r.random() < 0.5:
                            changes += "try { o.%s = %s } catch e { print(e.kind, e.message.replace(\"float \", \"\")) }; " % (name, self.fitting(kind))
                calls.append("(fn() { let o = %s(%s); %sprint(%s); return o.m%d(%s) })()" % ("C%d" % k if r.random() < 0.7 else "[C%d][0]" % k, plain, changes, shown, k, given))
                if all(f[2] is not None for f in fields[1:]):
                    calls.append("[%s].map(C%d).map(fn(o) => o.x)" % (self.fitting(fields[0][1] or "float"), k))
        r.shuffle(calls)
        return "\n".join(out + ["said(fn() => %s)" % c for c in calls]) + "\n"


def main():
    first = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    vm, rust, qemu = (os.environ.get(n) for n in ("YUMI_VM", "YUMI_RUST", "YUMI_QEMU_AARCH64"))
    for name, path in (("the VM in YumiScript", vm), ("the VM in Rust", rust), ("ARM64", qemu)):
        if not path:
            print("left out: " + name)
    fitted = refused = 0
    with tempfile.TemporaryDirectory() as folder:
        source, exe, plain, looked, arm, code = (Path(folder) / n for n in ("p.yus", "p", "q", "l", "a", "p.ybc"))
        for seed in range(first, first + count):
            source.write_text(Maker(random.Random(seed)).program() + functions(random.Random(seed)))
            want = run([sys.executable, ROOT / "yumiscript.py", "run", source])
            if "MemoryError" in want[2]:
                continue
            if want[1] != 0:
                print("seed %d: the reference refuses it: %s" % (seed, want[2]))
                return 1
            fitted += want[0].count("\n")
            refused += want[0].count(" expects ") + want[0].count("does not fit exactly")
            builds = [(exe, []), (plain, ["--no-opt"]), (looked, ["--check-elided"])] + ([(arm, ["--target=aarch64-linux"])] if qemu else [])
            for target, options in builds:
                built = run([SEED, "build", source, "-o", target, "--profile=v3", *options])
                if built[1] != 0:
                    print("seed %d does not build: %s" % (seed, built[0] + built[2]))
                    return 1
            jobs = [("native", [exe], {}), ("collector", [exe], {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}), ("--no-opt", [plain], {}), ("--check-elided", [looked], {})]
            if qemu:
                jobs.append(("ARM64", [qemu, arm], {}))
            if rust:
                jobs.append(("the VM in Rust", [rust, "run", source], {}))
            if vm:
                built = run([SEED, "compile", source, "-o", code])
                if built[1] != 0:
                    print("seed %d: no bytecode: %s" % (seed, built[0] + built[2]))
                    return 1
                jobs.append(("the VM in YumiScript", [vm, code], {}))
            for name, command, env in jobs:
                got = run(command, **env)
                if got[:2] != want[:2]:
                    print("seed %d differs: %s" % (seed, name))
                    a, b = want[0].splitlines(), got[0].splitlines()
                    for i in range(max(len(a), len(b))):
                        if a[i:i + 1] != b[i:i + 1]:
                            print("line %d\n  want %s\n  got  %s" % (i + 1, a[i:i + 1], b[i:i + 1]))
                            break
                    print(want[2], got[2])
                    return 1
    print("%d programs from seed %d: the same everywhere (%d lines, %d refusals of a place)" % (count, first, fitted, refused))
    return 0


if __name__ == "__main__":
    sys.exit(main())
