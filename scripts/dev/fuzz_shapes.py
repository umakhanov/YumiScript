#!/usr/bin/env python3
"""fuzz_shapes.py [SEED [PROGRAMS]]: random functions of every shape: no to eight parameters of mixed kinds, by place, by name and by default; a call, a sum of constants, a branch, a loop, a `try` or a
closure as the first thing; `return` from inside of try, catch and finally, with a promised type that is not always kept; parameters that are read late, in one branch or in a closure only, behind one to three calls; calls inside of arguments; methods.  The same output from the Python
reference, a native build, one with the collector at every third allocation, one without the optimizer and ARM64 under qemu (YUMI_QEMU_AARCH64; without it that one is left out and said
so).  Prints the first program that differs and ends with 1."""
import os
import random
import sys
import tempfile
from pathlib import Path

from fuzz_forms import functions
from fuzz_loops import ROOT, SEED, run

KINDS = ["text", "int", "float", "bool", "list", "object"]
NOTES = {"text": "str", "int": "int", "float": "float", "bool": "bool", "list": "list", "object": "Thing"}
HEAD = '''class Thing(a: int, b) {
    fn plus(n) { return self.a + n }
    fn text() { return "T" + str(self.a) }
    fn grow(n) {
        self.a = self.a + n
        return self
    }
}
fn said(f) { try { print(show(f())) } catch e { print("error", e.kind, e.message) } }
fn show(x) { return if x is Thing { x.text() } else { x } }
fn word() { return "w" }
fn seven() { return 7 }
fn same(x) { return x }
fn twice(x: float) -> float { return x * 2 }
fn pair(a, b) { return [a, b] }
fn fail(x) { throw "no " + str(x) }
var count = 0
fn tick(x) {
    count += 1
    return x
}
'''


class Maker:
    def __init__(self, rng):
        self.rng = rng
        self.promised = False       # does it say so?  (then it may break it: an argument that is worked out before a missing method is told would be seen)
        self.result = None          # what the function that is being written gives
        self.functions = []         # (how it is called, [(name, kind, has a default)], kind of the result)

    def value(self, kind, names, depth=0):
        """an expression of this kind over the names {name: kind}"""
        r = self.rng
        here = [n for n, k in names.items() if k == kind]
        if here and r.random() < (0.45 if depth < 2 else 0.85):
            return r.choice(here)
        if depth > 2 or r.random() < 0.12:
            return {"text": lambda: r.choice(['"a"', '"bc"', '""', '"long text of twenty"', "word()"]), "int": lambda: r.choice(["0", "1", "3", "-5", "12", "4611686018427387903", "seven()"]),
                    "float": lambda: r.choice(["0.5", "2.25", "-1.5", "3.0"]), "bool": lambda: r.choice(["true", "false"]), "list": lambda: r.choice(["[1, 2]", '["x"]', "[]", "[0.5, 1.5]"]),
                    "object": lambda: "Thing(%d, 0.5)" % r.randint(0, 9)}[kind]()
        if self.functions and r.random() < 0.3:
            fitting = [f for f in self.functions if f[2] == kind]
            if fitting:
                return self.call(r.choice(fitting), names, depth + 1)
        if r.random() < 0.15:
            return "%s(%s)" % (r.choice(["tick", "same"]), self.value(kind, names, depth + 1))
        v = lambda k: self.value(k, names, depth + 1)
        if kind == "text":
            return r.choice([lambda: "(%s + %s)" % (v("text"), v("text")), lambda: '("<" + "b" + %s)' % v("text"), lambda: "str(%s)" % v(r.choice(["int", "float", "bool", "list"])),
                             lambda: 'f"${%s}-${%s}"' % (r.choice(list(names) or ["count"]) if not [1 for k in names.values() if k == "object"] else "count", "count"), lambda: "%s.text()" % self.thing(names, depth),
                             lambda: "%s[0:3]" % v("text"), lambda: "%s.upper()" % self.closed(v("text"))])()
        if kind == "int":
            return r.choice([lambda: "(%s %s %s)" % (v("int"), r.choice("+-*"), v("int")), lambda: "len(%s)" % v(r.choice(["text", "list"])), lambda: "(%s %% %d)" % (v("int"), r.choice([3, 7, 16])),
                             lambda: "%s.a" % self.thing(names, depth), lambda: "%s.plus(%s)" % (self.thing(names, depth), v("int")), lambda: "(4611686018427387903 + 1 + %s)" % v("int")])()
        if kind == "float":
            return r.choice([lambda: "(%s %s %s)" % (v("float"), r.choice("+-*"), v("float")), lambda: "twice(%s)" % v(r.choice(["float", "float"])), lambda: "(%s / %d)" % (v("int"), r.choice([2, 4, 3])),
                             lambda: "(%s * %s)" % (v("float"), r.choice(["2", "0.25"])), lambda: "(0.5 + 0.25 + %s)" % v("float")])()
        if kind == "bool":
            return r.choice([lambda: "(%s %s %s)" % (v("int"), r.choice(["<", ">", "==", "!=", "<="]), v("int")), lambda: "(%s %s %s)" % (v("bool"), r.choice(["and", "or"]), v("bool")), lambda: "(not %s)" % v("bool"),
                             lambda: "(%s %s %s)" % (v("text"), r.choice(["==", "!="]), v("text")), lambda: "(%s < %s)" % (v("float"), v("float"))])()
        if kind == "list":
            return r.choice([lambda: "(%s + %s)" % (v("list"), v("list")), lambda: '(["x"] + ["y"] + %s)' % v("list"), lambda: "pair(%s, %s)" % (v(r.choice(KINDS[:5])), v(r.choice(KINDS[:5]))),
                             lambda: "[%s]" % ", ".join(v(r.choice(KINDS[:4])) for _ in range(r.randint(1, 3)))])()
        return r.choice([lambda: "Thing(%s, %s)" % (v("int"), v("float")), lambda: "%s.grow(%s)" % (self.thing(names, depth), v("int"))])()

    def closed(self, text):
        return text if text[0] in "(\"" or text.isidentifier() else "(%s)" % text

    def thing(self, names, depth):
        return self.closed(self.value("object", names, depth + 1))

    def call(self, function, names, depth):
        r = self.rng
        how, params, _ = function
        least = sum(1 for p in params if not p[2])
        given = r.randint(least, len(params))
        by_name = r.randint(0, given) if r.random() < 0.25 else given
        words = [self.value(params[i][1], names, depth) for i in range(by_name)] + ["%s = %s" % (params[i][0], self.value(params[i][1], names, depth)) for i in range(by_name, given)]
        return how % (self.value("object", names, 3) if "%s." in how else "", ", ".join(words)) if how.count("%s") == 2 else how % ", ".join(words)

    def statement(self, names, own, indent, depth):
        """lines; `names` gets what is declared at this level, `own`: variables that may be written"""
        r = self.rng
        pad = "    " * indent
        kind = r.random()
        fresh = "v%d" % self.number
        self.number += 1
        k = r.choice(KINDS)
        if kind < 0.3 or depth > 1:
            var = r.random() < 0.5
            line = "%s%s %s%s = %s" % (pad, "var" if var else "let", fresh, ": " + NOTES[k] if r.random() < 0.2 else "", self.value(k, names))
            names[fresh] = k
            if var:
                own.append(fresh)
            return [line]
        if kind < 0.42 and own:
            name = r.choice(own)
            return ["%s%s = %s" % (pad, name, self.value(names[name], names))]
        if kind < 0.56:
            out = ["%sif %s {" % (pad, self.value("bool", names))] + self.block(names, own, indent + 1, depth + 1)
            if r.random() < 0.5:
                out += [pad + "} else {"] + self.block(names, own, indent + 1, depth + 1)
            return out + [pad + "}"]
        if kind < 0.68:
            inner = {**names, "i%d" % self.number: "int"}
            head = "%sfor i%d in range(%s) {" % (pad, self.number, r.choice(["3", "2", "len(%s) %% 4" % self.value("list", names)]))
            return [head] + self.block(inner, own, indent + 1, depth + 1) + [pad + "}"]
        if kind < 0.78:
            return [pad + "try {"] + self.block(names, own, indent + 1, depth + 1) + ["%s    if %s { fail(%s) }" % (pad, self.value("bool", names), self.value("int", names)), pad + "} catch e%d {" % self.number,
                    "%s    print(e%d.message)" % (pad, self.number), pad + "}"]
        if kind < 0.84 and self.result:
            return self.leaving(names, own, indent, depth)
        if kind < 0.92:
            inner = {**names, "p": r.choice(KINDS[:4])}
            result = r.choice(KINDS[:4])
            return ["%slet %s = fn(p) => %s" % (pad, fresh, self.value(result, inner)), "%sprint(%s(%s))" % (pad, fresh, self.value(inner["p"], names))]
        return ["%sprint(%s)" % (pad, self.value(r.choice(KINDS[:5]), names))]

    def leaving(self, names, own, indent, depth):
        """`return` from inside of try, catch and finally, in a loop or not; now and then a value of another kind than the function promises"""
        r = self.rng
        pad = "    " * indent
        value = lambda: self.value(self.result if not self.promised or r.random() < 0.7 else r.choice(KINDS), names)
        end = lambda: "%s    if %s { return %s }" % (pad, self.value("bool", names), value())
        self.number += 1
        number = self.number
        out = [pad + "try {"] + self.block(names, own, indent + 1, depth + 1) + [end()] + (["%s    fail(%s)" % (pad, self.value("int", names))] if r.random() < 0.4 else [])
        handler = r.random() < 0.7
        if handler:
            out += ["%s} catch e%d {" % (pad, number), "%s    print(e%d.message)" % (pad, number)] + ([end()] if r.random() < 0.5 else [])
        if not handler or r.random() < 0.5:
            out += [pad + "} finally {"] + self.block(names, own, indent + 1, depth + 1) + ([end()] if r.random() < 0.15 else [])
        out.append(pad + "}")
        if r.random() < 0.3:
            return ["%sfor r%d in range(2) {" % (pad, number)] + ["    " + line for line in out] + [pad + "}"]
        return out

    def block(self, names, own, indent, depth):
        names = dict(names)
        own = list(own)
        self.number += 1
        return [line for _ in range(self.rng.randint(1, 2)) for line in self.statement(names, own, indent, depth)]

    def body(self, params, result, indent, extra=()):
        r = self.rng
        pad = "    " * indent
        self.number = 0
        self.result = result
        names = {n: k for n, k, _ in params}
        names.update(extra)
        own, out = [], []
        first = r.random()
        if first < 0.2:
            out.append('%slet s0 = "<" + "b" + ">" + word()' % pad)
            names["s0"] = "text"
        elif first < 0.35:
            out.append(pad + r.choice(["let s0 = 4611686018427387903 + 4611686018427387903", "let s0 = seven() + 1 + 2"]))
            names["s0"] = "int"
        elif first < 0.45:
            out.append(pad + 'let s0 = ["x"] + ["y"]')
            names["s0"] = "list"
        elif first < 0.5:
            out.append(pad + "tick(0)")
        elif first < 0.6:
            # nothing but one expression
            return ["%sreturn %s" % (pad, self.value(result, names))]
        for _ in range(r.randint(0, 4)):
            out += self.statement(names, own, indent, 0)
        if r.random() < 0.8 and params:
            late = r.sample(params, r.randint(1, len(params)))
            out.append("%sprint(%s)" % (pad, ", ".join(n + ".text()" if k == "object" else n for n, k, _ in late)))
        out.append("%sreturn %s" % (pad, self.value(result, names)))
        return out

    def params(self, most=8):
        r = self.rng
        out, late = [], False
        for i in range(r.randint(0, most)):
            kind = r.choice(KINDS)
            late = late or r.random() < 0.15
            out.append(("a%d" % i, kind, late))
        return out

    def written(self, params):
        r = self.rng
        return ", ".join(n + (": " + NOTES[k] if r.random() < 0.35 else "") + (" = " + self.value(k, {}, 3) if d else "") for n, k, d in params)

    def program(self):
        r = self.rng
        out = [HEAD.rstrip("\n")]
        for f in range(r.randint(3, 6)):
            params, result = self.params(), r.choice(KINDS)
            note = " -> " + NOTES[result] if r.random() < 0.5 else ""
            self.promised = note != ""
            text = ["fn f%d(%s)%s {" % (f, self.written(params), note)] + self.body(params, result, 1) + ["}"]
            out += text
            self.functions.append(("f%d(%%s)" % f, params, result))
        fields = [("x", r.choice(KINDS[:5])), ("y", r.choice(KINDS[:5]))]
        out.append("class Box(x, y) {")
        methods = []
        self.promised = False
        for m in range(r.randint(1, 3)):
            params, result = self.params(6), r.choice(KINDS)
            out += ["    fn m%d(%s) {" % (m, self.written(params))] + self.body(params, result, 2, {"self." + n: k for n, k in fields}) + ["    }"]
            methods.append(("m%d" % m, params, result))
        out.append("}")
        for name, params, result in methods:
            self.functions.append(("Box(%s, %s).%s(%%s)" % (self.value(fields[0][1], {}, 3), self.value(fields[1][1], {}, 3), name), params, result))
        calls = [self.call(f, {}, 1) for f in self.functions for _ in range(3)]
        out += ["said(fn() => %s)" % c for c in calls]
        if r.random() < 0.5:
            out.append("for f in [%s] { print(show(f)) }" % ", ".join(self.call(f, {}, 2) for f in self.functions[:3]))
        return "\n".join(out + ["print(count)"]) + "\n"


def compare(program):
    """program(seed) -> the text"""
    first = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    qemu = os.environ.get("YUMI_QEMU_AARCH64")
    if not qemu:
        print("left out: ARM64")
    lines = refused = left = 0
    with tempfile.TemporaryDirectory() as folder:
        source, exe, plain, looked, arm = (Path(folder) / n for n in ("p.yus", "p", "q", "l", "a"))
        for seed in range(first, first + count):
            source.write_text(program(seed))
            want = run([sys.executable, ROOT / "yumiscript.py", "run", source])
            if "MemoryError" in want[2] or "Exceeds the limit" in want[0] + want[2]:
                # (a list of 2 ** 62 items, a number of more than 4300 digits: only the reference has these texts)
                left += 1
                continue
            lines += want[0].count("\n")
            refused += want[1] != 0 or want[0].count("\nerror ")
            for target, options in [(exe, []), (plain, ["--no-opt"]), (looked, ["--check-elided"])] + ([(arm, ["--target=aarch64-linux"])] if qemu else []):
                built = run([SEED, "build", source, "-o", target, "--profile=v3", *options])
                if built[1] != 0:
                    print("seed %d does not build: %s" % (seed, built[0] + built[2]))
                    return 1
            jobs = [("native", [exe], {}), ("collector", [exe], {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}), ("--no-opt", [plain], {}), ("--check-elided", [looked], {})]
            if qemu:
                jobs.append(("ARM64", [qemu, arm], {}))
            for name, command, env in jobs:
                got = run(command, **env)
                if got[:2] != want[:2]:
                    print("seed %d differs: %s" % (seed, name))
                    a, b = want[0].splitlines(), got[0].splitlines()
                    for i in range(max(len(a), len(b))):
                        if a[i:i + 1] != b[i:i + 1]:
                            print("line %d\n  want %s\n  got  %s" % (i + 1, a[i:i + 1], b[i:i + 1]))
                            break
                    print(want[1:], got[1:])
                    return 1
    print("%d programs from seed %d: the same everywhere (%d lines, %d calls or programs that end with an error, %d left out: too large for the reference)" % (count, first, lines, refused, left))
    return 0


if __name__ == "__main__":
    sys.exit(compare(lambda seed: Maker(random.Random(seed)).program() + functions(random.Random(seed))))
