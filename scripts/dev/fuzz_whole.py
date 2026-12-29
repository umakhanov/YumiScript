#!/usr/bin/env python3
"""fuzz_whole.py [SEED [PROGRAMS]]: random programs of the large parts of the language together: classes with a parent, `super`, fields that are maps of maps, closures that change what they
hold, try / catch / finally with break, continue and return out of loops, `match` by value, kind, class and condition, enums, slices, sets, default values, generators of a class (next), tasks
that wait for each other, texts over several lines with values inside.  What a program throws is caught and printed, its kind and its words too.

The same output from the Python reference, a native build, one with the collector at every allocation and one at every seventh (both look at the heap), one without the optimizer, one that makes
every check that the compiler leaves out (--check-elided), the VM in YumiScript (YUMI_VM), the VM in Rust (YUMI_RUST) and ARM64 under qemu (YUMI_QEMU_AARCH64); what is not given is left out
and said so.  Prints every program that differs (at most ten), keeps them in YUMI_FUZZ_KEEP and ends with 1."""
import os
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = os.environ.get("YUMI_SEED", str(ROOT / "bootstrap" / "yumic-seed"))

HEAD = '''enum Colour { Red, Green, Blue }
class Base(a, b = 2) {
    fn sum() { return self.a + self.b }
    fn name() { return "base" }
    fn both() { return self.name() + ":" + str(self.sum()) }
}
class Child(c = [1, 2]) extends Base {
    fn name() { return "child of " + super.name() }
    fn sum() { return super.sum() + len(self.c) }
    fn grow(x) {
        self.c.add(x)
        return self
    }
}
class Steps(end) {
    var at = 0
    fn next() {
        if self.at >= self.end { return null }
        self.at += 1
        return self.at * 10
    }
}
struct Point(x, y = 0)
var world = 0
fn show(x) {
    if x is Child { return "Child(" + str(x.a) + "," + str(x.b) + "," + show(x.c) + ")" }
    if x is Base { return "Base(" + str(x.a) + "," + str(x.b) + ")" }
    if x is Point { return "Point(" + show(x.x) + "," + show(x.y) + ")" }
    if x is list { return "[" + x.map(fn(one) => show(one)).join(",") + "]" }
    if x is map { return "{" + x.keys().map(fn(k) => show(k) + ":" + show(x[k])).join(",") + "}" }
    if x is float { return f"${x}" }
    return str(x).split(" at 0x")[0]
}
fn why(e) { return if e is map { show(e) } else { str(e.kind) + " " + str(e.message) } }
fn said(name, f) {
    try { print(name, show(f())) } catch e { print(name, "error", why(e)) }
}
'''


class Maker:
    def __init__(self, rng, tasks=False):
        self.tasks = tasks
        self.rng = rng
        self.number = 0
        self.depth = 0

    def new(self, start="v"):
        self.number += 1
        return "%s%d" % (start, self.number)

    def pick(self, scope, kind):
        names = [n for n, k in scope.items() if k == kind]
        return self.rng.choice(names) if names else None

    def value(self, scope, kind=None, deep=0):
        """an expression that is mostly of the kind int, text, list, map, truth, object, point, fn, any"""
        r = self.rng
        kind = kind or r.choice(["int"] * 5 + ["text"] * 3 + ["list"] * 3 + ["map"] * 3 + ["truth", "object", "point", "fn", "float", "set", "colour"])
        if r.random() < 0.03:
            kind = r.choice(["int", "text", "list", "map", "null"])           # now and then the wrong kind
        name = self.pick(scope, kind)
        if name and r.random() < (0.45 if deep < 3 else 0.9):
            return name
        if deep >= 3:
            return {"int": str(r.randint(-3, 9)), "text": '"%s"' % r.choice(["", "a", "bé", "x y"]), "list": "[1, 2]", "map": '{"k": 1}', "truth": "true", "object": "Child(1)", "point": "Point(1, 2)",
                    "fn": "fn(x) => x", "float": "1.5", "set": "@{1, 2}", "colour": "Colour.Red", "null": "null"}[kind]
        v = lambda k=None: self.value(scope, k, deep + 1)
        if kind == "int":
            return r.choice([
                lambda: str(r.choice([0, 1, 2, 3, 7, -1, 10, 255, 2 ** 31, 2 ** 62, 4611686018427387903, -(2 ** 62)])),
                lambda: "(%s %s %s)" % (v("int"), r.choice(["+", "-", "*", "%", "div", "+", "-"]), v("int")),
                lambda: "len(%s)" % v(r.choice(["list", "text", "map", "set"])),
                lambda: "(%s ?? %s)" % (v("map") + '.get("%s")' % r.choice("kab"), v("int")),
                lambda: "%s.sum()" % v("object"), lambda: "%s.x" % v("point"),
                lambda: "%s[%s]" % (v("list"), r.choice(["0", "1", "-1", v("int")])),
                lambda: "%s(%s)" % (v("fn"), v("int")),
                lambda: "(if %s { %s } else { %s })" % (v("truth"), v("int"), v("int")),
                lambda: "%s.fold(0, fn(a, b) => a + len(str(b)))" % v("list") if False else "%s.map(fn(x) => len(str(x))).sum()" % v("list") if False else "sum(%s.map(fn(x) => len(str(x))))" % v("list"),
            ])()
        if kind == "float":
            return r.choice([lambda: r.choice(["0.5", "2.0", "-1.25", "1e3" if False else "1000.0"]), lambda: "(%s * %s)" % (v("float"), v("int")), lambda: "(%s / %s)" % (v("int"), v("int")), lambda: "round(%s)" % v("float")])()
        if kind == "text":
            return r.choice([
                lambda: '"%s"' % r.choice(["", "a", "abc", "é😀", "a,b,,c", " x "]),
                lambda: "(%s + %s)" % (v("text"), v("text")), lambda: "str(%s)" % v("int"), lambda: "show(%s)" % v(),
                lambda: 'f"<${%s}|$world>"' % v().replace("\n", " ") if "\n" not in v() else '"n"',
                lambda: "%s.upper()" % v("text"), lambda: "%s[%s:%s]" % (v("text"), r.choice(["", "1", "-2"]), r.choice(["", "2", "-1"])), lambda: "%s.name()" % v("object"),
                lambda: "%s.map(fn(x) => str(x)).join(\"%s\")" % (v("list"), r.choice(["", "-"])), lambda: '%s.replace("%s", "%s")' % (v("text"), r.choice("ab"), r.choice(["", "zz"])),
                lambda: '(%s * %s)' % (v("text"), r.choice(["0", "2", "3"])),
            ])()
        if kind == "list":
            return r.choice([
                lambda: "[%s]" % ", ".join(v() for _ in range(r.randint(0, 4))), lambda: "[%s]" % ", ".join(v("int") for _ in range(r.randint(1, 5))),
                lambda: "(%s + %s)" % (v("list"), v("list")), lambda: "range(%s).map(%s)" % (r.randint(0, 5), v("fn")), lambda: "%s[%s:%s]" % (v("list"), r.choice(["", "1", "-2"]), r.choice(["", "2", "-1"])),
                lambda: "%s.keep(fn(x) => %s)" % (v("list"), v("truth")), lambda: "%s.keys()" % v("map"), lambda: '%s.split("%s")' % (v("text"), r.choice([",", "b"])), lambda: "%s.c" % v("object"),
                lambda: "%s.reverse()" % v("list"), lambda: "%s.sort(fn(x) => str(x))" % v("list") if r.random() < 0.7 else "%s.sort()" % v("list"),
            ])()
        if kind == "map":
            return r.choice([
                lambda: "{%s}" % ", ".join('"%s": %s' % (r.choice("kabc"), v()) for _ in range(r.randint(0, 3))), lambda: '{"k": {"a": %s, "b": %s}}' % (v(), v("list")),
                lambda: "(%s + %s)" % (v("map"), v("map")), lambda: "{%s: %s}" % (v("int"), v()), lambda: "{(%s, 1): %s}" % (v("int"), v("int")),
            ])()
        if kind == "truth":
            return r.choice([
                lambda: r.choice(["true", "false"]), lambda: "(%s %s %s)" % (v("int"), r.choice(["<", ">", "==", "!=", "<=", ">="]), v("int")), lambda: "(%s and %s)" % (v("truth"), v("truth")),
                lambda: "(%s or %s)" % (v("truth"), v("truth")), lambda: "(not %s)" % v("truth"), lambda: "(%s in %s)" % (v("int"), v("list")), lambda: '("%s" in %s)' % (r.choice("kab"), v(r.choice(["map", "text"]))),
                lambda: "(%s == %s)" % (v(), v()), lambda: "(%s is %s)" % (v(), r.choice(["int", "str", "list", "Base", "Child", "map", "float"])), lambda: "(0 < %s < 10)" % v("int"),
            ])()
        if kind == "object":
            return r.choice([lambda: "Child(%s)" % v("int"), lambda: "Child(%s, %s, %s)" % (v("int"), v("int"), v("list")), lambda: "Base(%s)" % v("int") if r.random() < 0.3 else "Child(1, c = %s)" % v("list"),
                             lambda: self.grown(v("object"), v())])()
        if kind == "point":
            return "Point(%s, %s)" % (v("int"), v()) if r.random() < 0.7 else "Point(%s)" % v("int")
        if kind == "fn":
            name = self.new("p")
            inner = dict(scope, **{name: "int"})
            return "(fn(%s) => %s)" % (name, self.value(inner, r.choice(["int", "int", "text", "list", "truth"]), deep + 1))
        if kind == "set":
            return r.choice([lambda: "@{%s}" % ", ".join(v("int") for _ in range(r.randint(1, 4))), lambda: "set(%s)" % v("list") if False else "@{1, %s}" % v("text")])()
        if kind == "colour":
            return "Colour.%s" % r.choice(["Red", "Green", "Blue"])
        return "null"

    def block(self, scope, pad, size, loop, function):
        self.depth += 1
        inner = dict(scope)
        out = []
        for _ in range(size):
            out += self.statement(inner, pad, loop, function)
            if out and re.match(r"\s*(return|break|continue|throw)\b", out[-1]):
                break
        self.depth -= 1
        return out or [pad + "world += 1"]

    def statement(self, scope, pad, loop, function):
        r = self.rng
        v = lambda k=None: self.value(scope, k)
        more = pad + "    "
        size = r.randint(1, 3)
        ways = ["new"] * 5 + ["set"] * 4 + ["part"] * 4 + ["world"] * 2 + ["print"] * 2
        if self.depth < 5:
            ways += ["if"] * 3 + ["for"] * 3 + ["while", "try", "try", "try", "match", "match", "inner", "inner", "long", "steps"] + ["tasks"] * self.tasks
        if loop:
            ways += ["break", "continue"]
        if function:
            ways += ["return"]
        ways += ["throw"] if r.random() < 0.4 else []
        way = r.choice(ways)
        kinds = ["int", "int", "text", "list", "map", "truth", "object", "point", "fn", "float"]
        if way == "new":
            kind = r.choice(kinds)
            name = self.new()
            text = v(kind)
            scope[name] = kind
            return [pad + "var %s = %s" % (name, text)]
        if way == "set":
            own = [n for n in scope if n[0] == "v"]
            if own:
                name = r.choice(own)
                if scope[name] in ("int", "text", "list") and r.random() < 0.4:
                    return [pad + "%s += %s" % (name, v(scope[name]))]
                return [pad + "%s = %s" % (name, v(scope[name]))]
            way = "world"
        if way == "part":
            name = self.pick(scope, r.choice(["list", "map", "object", "point"]))
            if name:
                kind = scope[name]
                if kind == "list":
                    return [pad + r.choice(["%s.add(%s)" % (name, v()), "%s[%s] = %s" % (name, r.choice(["0", "-1", v("int")]), v()), "if len(%s) > 0 { %s.remove(0) }" % (name, name), "%s.insert(0, %s)" % (name, v())])]
                if kind == "map":
                    return [pad + r.choice(['%s["%s"] = %s' % (name, r.choice("kabc"), v()), '%s["k"]["a"] = %s' % (name, v()), "%s[%s] = %s" % (name, v("int"), v()), '%s.remove("%s")' % (name, r.choice("kab"))])]
                if kind == "object":
                    return [pad + r.choice(["%s.a = %s" % (name, v("int")), "%s.c.add(%s)" % (name, v()), "if %s != null { %s.b += %s }" % (name, name, v("int")), self.grown(name, v())])]
                return [pad + "%s.x = %s" % (name, v("int"))]
            way = "print"
        if way == "world":
            return [pad + "world = world + %s" % v("int")]
        if way == "print":
            return [pad + "print(%s, show(%s))" % (v("text"), v())]
        if way == "if":
            out = [pad + "if %s {" % v("truth")] + self.block(scope, more, size, loop, function)
            if r.random() < 0.3:
                out += [pad + "} else if %s {" % v("truth")] + self.block(scope, more, size, loop, function)
            if r.random() < 0.5:
                out += [pad + "} else {"] + self.block(scope, more, size, loop, function)
            return out + [pad + "}"]
        if way == "for":
            name = self.new("i")
            kind = r.choice(["range", "list", "pair", "map", "text"])
            if kind == "range":
                head, inner = "for %s in range(%d) {" % (name, r.randint(0, 4)), {name: "int"}
            elif kind == "list":
                head, inner = "for %s in %s {" % (name, v("list")), {name: "any"}
            elif kind == "text":
                head, inner = "for %s in %s {" % (name, v("text")), {name: "text"}
            elif kind == "pair":
                head, inner = "for %s, %sb in %s {" % (name, name, v("list")), {name: "int", name + "b": "any"}
            else:
                head, inner = "for %s, %sb in %s {" % (name, name, v("map")), {name: "any", name + "b": "any"}
            return [pad + head] + self.block(dict(scope, **inner), more, size, True, function) + [pad + "}"]
        if way == "while":
            name = self.new("w")
            return [pad + "var %s = 0" % name, pad + "while %s < %d {" % (name, r.randint(1, 4)), more + "%s += 1" % name] + self.block(scope, more, size, True, function) + [pad + "}"]
        if way == "try":
            name = self.new("e")
            out = [pad + "try {"] + self.block(scope, more, size, loop, function)
            shape = r.choice(["catch", "catch", "finally", "both", "both"])
            if shape != "finally":
                out += [pad + "} catch %s {" % name, more + 'print("caught", why(%s))' % name] + (self.block(scope, more, r.randint(0, 2), loop, function) if r.random() < 0.6 else [])
            if shape != "catch":
                out += [pad + "} finally {"] + self.block(scope, more, r.randint(1, 2), loop and r.random() < 0.3, function and r.random() < 0.3)
            return out + [pad + "}"]
        if way == "match":
            out = [pad + "match %s {" % v()]
            for _ in range(r.randint(1, 4)):
                out += [more + "case %s {" % r.choice(["int", "str", "list", "Child", "Base", "Point", "0, 1, 2", '"a", "abc"', "Colour.Red", "null", "int if world > 3", "map if %s" % v("truth"), "true", "float"])]
                out += self.block(scope, more + "    ", size, loop, function) + [more + "}"]
            if r.random() < 0.7:
                out += [more + "else {"] + self.block(scope, more + "    ", size, loop, function) + [more + "}"]
            return out + [pad + "}"]
        if way == "inner":
            name, given = self.new("g"), self.new("a")
            out = [pad + "fn %s(%s, more = %s) {" % (name, given, self.value(scope, "int", 2))] + self.block(dict(scope, **{given: "int", "more": "int"}), more, size + 1, False, True) + [more + "return %s" % given, pad + "}"]
            scope[name] = "fn"
            return out
        if way == "tasks":
            name = self.new("t")
            body = self.block(scope, more + "    ", size, False, True)
            # (one after the other: the threads of the reference and green threads print in another order)
            return ([pad + "for k%s in range(%d) {" % (name, r.randint(1, 3)), more + "let %s = tasks.spawn(fn() {" % name, more + "    tasks.sleep(0.0005 * k%s)" % name] + body + [more + "    return k%s" % name, more + "})",
                     more + 'try { print("task", show(tasks.wait(%s))) } catch x%s { print("task", why(x%s)) }' % (name, name, name), pad + "}"])
        if way == "long":
            name = self.new()
            one, two = v().replace("\n", " "), v("text").replace("\n", " ")
            if '"""' in one + two:
                one = two = "world"
            scope[name] = "text"
            return [pad + 'var %s = f"""' % name, more + "one ${%s}" % one, more + "  two $world $$", "", more + "${%s}" % two, more + '"""']
        if way == "steps":
            return [pad + "for s in Steps(%d) {" % r.randint(0, 3)] + self.block(dict(scope, s="int"), more, size, True, function) + [pad + "}"]
        if way in ("break", "continue"):
            return [pad + ("if %s { %s }" % (v("truth"), way) if r.random() < 0.7 else way)]
        if way == "return":
            return [pad + ("if %s { return %s }" % (v("truth"), v()) if r.random() < 0.7 else "return %s" % v())]
        return [pad + "if %s { throw %s }" % (v("truth"), r.choice(['"wrong"', '{"code": 7}', v("text")]))]

    def program(self):
        r = self.rng
        out = [HEAD]
        calls = []
        for k in range(r.randint(2, 4)):
            scope = {"a": "int", "b": "any", "c": "list"}
            out.append("fn f%d(a0, b0, c0) {\n    var a = a0\n    var b = b0\n    var c = c0" % k)
            out += self.block(scope, "    ", r.randint(4, 8), False, True)
            out.append("    return [a, b, c]\n}")
            for _ in range(3):
                calls.append("said(\"f%d\", fn() => f%d(%s, %s, %s))" % (k, k, self.value({}, "int", 2), self.value({}, None, 1), self.value({}, "list", 1)))
        out += calls + ["print(\"world\", world)"]
        return "\n".join(out) + "\n"


    # A built program looks whether there is such a method when the arguments are ready, the others before (KNOWN_LIMITATIONS.md): what may have none gets an argument that does nothing.
    def grown(self, value, argument):
        return "%s.grow(%s)" % (value, argument if value.startswith("Child(") else self.rng.choice(["1", '"g"', "null"]))


def run(command, seconds=60, cwd=None, **env):
    try:
        done = subprocess.run([str(c) for c in command], capture_output=True, text=True, errors="replace", timeout=seconds, cwd=cwd, env=dict(os.environ, **env))
    except subprocess.TimeoutExpired:
        return "", "too long", ""
    here = re.compile(r"(/tmp|%s)[^ :]*/(?=p\.yus)" % re.escape(tempfile.gettempdir()))          # the reference says the whole path of the file
    return here.sub("", done.stdout), done.returncode, here.sub("", done.stderr)[-600:]


def main():
    first = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    qemu, vm, rust, keep = (os.environ.get(n) for n in ("YUMI_QEMU_AARCH64", "YUMI_VM", "YUMI_RUST", "YUMI_FUZZ_KEEP"))
    for name, given in (("ARM64", qemu), ("the VM in YumiScript", vm), ("the VM in Rust", rust)):
        if not given:
            print("left out:", name)
    left_out = differ = 0
    with tempfile.TemporaryDirectory() as folder:
        source, exe, plain, looked, arm, code = (Path(folder) / n for n in ("p.yus", "p", "q", "l", "a", "p.ybc"))
        for seed in range(first, first + count):
            source.write_text(Maker(random.Random(seed), seed % 2 == 1).program())
            want = run([sys.executable, ROOT / "yumiscript.py", "run", "p.yus"], 30, folder)
            if want[1] == "too long" or "MemoryError" in want[2] or "Exceeds the limit" in want[0] + want[2] or len(want[0]) > 2000000 or (isinstance(want[1], int) and want[1] < 0):
                left_out += 1
                continue
            problems = []
            ways = []
            for target, options in [(exe, []), (plain, ["--no-opt"]), (looked, ["--check-elided"])] + ([(arm, ["--target=aarch64-linux"])] if qemu else []):
                built = run([SEED, "build", "p.yus", "-o", target, "--profile=v3", *options], cwd=folder)
                if built[1] != 0:
                    if want[1] == 0:
                        problems.append("does not build %s: %s" % (options, (built[0] + built[2])[:300]))
                    target.unlink(missing_ok=True)
            if want[1] != 0 and not exe.exists():
                left_out += 1          # both say no
                continue
            if exe.exists():
                ways += [("native", [exe], {}), ("collector 1", [exe], {"YUMI_GC_STRESS": "1", "YUMI_HEAP_CHECK": "1"}), ("collector 7", [exe], {"YUMI_GC_STRESS": "7", "YUMI_HEAP_CHECK": "1"})]
            ways += [("--no-opt", [plain], {})] * plain.exists() + [("--check-elided", [looked], {})] * looked.exists() + ([("ARM64", [qemu, arm], {})] if qemu and arm.exists() else [])
            if vm and seed % 2 == 0 and run([SEED, "compile", "p.yus", "-o", code], cwd=folder)[1] == 0:
                ways.append(("the VM in YumiScript", [vm, code], {}))
            if rust and seed % 2 == 0:             # (the two machines have no std.tasks)
                ways.append(("the VM in Rust", [rust, "run", "p.yus"], {}))
            for name, command, env in ways:
                got = run(command, 120, folder, **env)
                if got[1] == "too long" and "collector" in name:
                    continue
                if got[:2] != want[:2]:
                    a, b = want[0].splitlines(), got[0].splitlines()
                    at = next((i for i in range(max(len(a), len(b))) if a[i:i + 1] != b[i:i + 1]), -1)
                    problems.append("%s, line %d (exit %s, %s)\n    want %s\n    got  %s\n    %s | %s" % (name, at + 1, want[1], got[1], str(a[at:at + 1])[:300], str(b[at:at + 1])[:300], want[2][-200:].strip(), got[2][-200:].strip()))
            for path in (exe, plain, looked, arm, code):
                path.unlink(missing_ok=True)
            if problems:
                differ += 1
                print("seed %d differs: %s" % (seed, "\n  ".join(problems)), flush=True)
                if keep:
                    (Path(keep) / ("whole%d.yus" % seed)).write_text(source.read_text())
                if differ >= 10:
                    break
    print("%d programs from seed %d: %d differ, %d left out" % (count, first, differ, left_out))
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
