#!/usr/bin/env python3
"""fuzz_loops.py [SEED [PROGRAMS]]: random loops over lists (ir3.yus, LISTS CHECKED ONCE BEFORE A LOOP): the same output from the Python reference, a native build, one with the collector
at every third allocation and one without the optimizer, one that makes every check that the compiler leaves out (--check-elided) and ARM64 under qemu (YUMI_QEMU_AARCH64).  Prints the first program that differs and ends with 1."""
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from fuzz_forms import functions

ROOT = Path(__file__).resolve().parents[2]
SEED = os.environ.get("YUMI_SEED", str(ROOT / "bootstrap" / "yumic-seed"))
LISTS = ["[0.5, 1.5, -2.0, 4.0, 0.0, 8.25]", "[3, 1, -4, 1, 5, 9]", "[1, 2.5, 3, 0.5, 2, 7]", "[2 ** 61, 2 ** 62, 3, 4, 5, 6]", "[1.0, 2.0]", "[]", "[true, 2, 1.0, 4, 5, 6]", "[1, null, 2.0, 3, 4, 5]",
         "[10.0 ** 308 * 10.0, 1.0, -1.0, 2.0, 3.0, 4.0]", "[0.0] * 6", "[7] * 6"]
ROWS = ["[[1.0, 2.0, 3.0, 4.0, 5.0, 6.0]] * 6", "[[1, 2, 3, 4, 5, 6]] * 6", "[[1.0, 2.0], [3, 4], [5.0], [], [1.5] * 6, [2] * 6]", "[[0.5] * 6, null, [1.0] * 6, [1] * 6, 5, [2.5] * 6]"]


class Maker:
    def __init__(self, rng):
        self.rng = rng
        self.inner = []

    def number(self):
        return self.rng.choice(["0", "1", "2", "3", "0.5", "2.0", "-1.5", "10"])

    def key(self):
        r = self.rng
        return r.choice(["i", "i", "i", "j", "i + 1", "i - 1", "i % 3", "j + i", "5 - i", "2", "0 - i"])

    def value(self, depth=0):
        r = self.rng
        kind = r.random()
        if depth > 2 or kind < 0.2:
            return r.choice([self.number(), "s", "t", "i", "j", *self.inner])
        if kind < 0.55:
            return "%s[%s]" % (r.choice("xy"), self.key())
        if kind < 0.65:
            return "m[%s][%s]" % (r.choice(["i", "j", "2", "i % 3"]), self.key())
        if kind < 0.7:
            return "(-%s)" % self.value(depth + 1)
        return "(%s %s %s)" % (self.value(depth + 1), r.choice(["+", "-", "*", "*", "+", "/", "%"] if r.random() < 0.3 else ["+", "-", "*"]), self.value(depth + 1))

    def condition(self, depth=0):
        r = self.rng
        if depth < 2 and r.random() < 0.3:
            return "(%s %s %s)" % (self.condition(depth + 1), r.choice(["and", "or"]), self.condition(depth + 1))
        if r.random() < 0.1:
            return "not (%s)" % self.condition(depth + 1)
        return "%s %s %s" % (self.value(1), r.choice(["<", ">", "<=", ">=", "==", "!="]), self.value(1))

    def statements(self, depth, indent):
        r = self.rng
        out = []
        known = list(self.inner)
        for _ in range(r.randint(1, 4 if depth == 0 else 2)):
            kind = r.random()
            if kind < 0.35:
                out.append("%s = %s" % (r.choice("st"), self.value()))
            elif kind < 0.6:
                out.append("%s[%s] = %s" % (r.choice("xy"), self.key(), self.value()))
            elif kind < 0.7 and depth == 0:
                name = "k%d" % len(self.inner)
                out.append("%s %s = %s" % (r.choice(["let", "var"]), name, self.value()))
                self.inner.append(name)
            elif kind < 0.9 and depth < 2:
                text = "if %s {\n%s\n%s}" % (self.condition(), self.statements(depth + 1, indent + "    "), indent)
                if r.random() < 0.5:
                    text += " else {\n%s\n%s}" % (self.statements(depth + 1, indent + "    "), indent)
                out.append(text)
            elif kind < 0.915:
                out.append(self.wild(indent))
            elif kind < 0.94 and depth > 0:
                out.append(r.choice(["break", "continue"] if self.counted else ["break"]))
                break
            else:
                out.append("j = j + %s" % r.choice(["1", "1", "2", "0", "-1"]))
        self.inner = known
        return "\n".join(indent + line for line in out)

    def wild(self, indent):
        """what no loop has a fast way for: lists that grow, shrink, get other items or a second name, `match`, `??`, a `try`, a function that changes the list"""
        r = self.rng
        a, b = r.choice(["xy", "yx"])
        self.named += 1
        inner = indent + "    "
        ways = ["%s.add(%s)" % (a, self.value(1)), "if len(%s) > 2 { %s.remove(0) }" % (a, a), "%s = %s" % (a, b), "%s = %s" % (a, b), "%s = %s + [1.5]" % (a, a), "%s = %s + [7]" % (a, a), "%s[1] = null" % a,
                "%s = %s" % (a, r.choice(LISTS)), "%s = %s.map(fn(v) => v)" % (a, a), "let z%d = %s\n%s%s[0] = %s\n%ss = s + len(z%d)" % (self.named, a, indent, a, self.number_word(), indent, self.named),
                "s = null ?? %s" % self.value(1), "t = %s.get(%s) ?? %s" % (a, self.key(), self.number_word()),
                "match j {\n%scase 0, 1 { s = %s }\n%scase int if s > 2 { t = %s }\n%selse { j = 0 }\n%s}" % (inner, self.value(1), inner, self.value(1), inner, indent),
                "try { %s[%s] = %s } catch e%d { j = j + 1 }" % (a, self.key(), self.value(1), self.named), "same(%s)" % a]
        if self.nested:
            ways += ["change(%s)" % self.number_word()] * 4
        return r.choice(ways)

    def number_word(self):
        return self.rng.choice(["0", "1", "2.5", "4"])

    def function(self, name):
        r = self.rng
        self.named = 0
        self.nested = r.random() < 0.12
        self.counted = r.random() < 0.5
        start = "    var x = given\n    var y = other\n    var s = %s\n    var t = %s\n    var j = 0\n    var i = 0\n" % (r.choice(["0", "0.0", "1.5"]), r.choice(["0", "0.0"]))
        if self.counted:
            loop = "    for i in range(%s, n) {\n%s\n    }\n" % (r.choice(["0", "0", "1", "0 - 2"]), self.statements(0, " " * 8))
        else:
            loop = "    while i < n %s{\n%s\n        i = i + 1\n    }\n" % (r.choice(["", "", "and j < 50 "]), self.statements(0, " " * 8))
        if self.nested:
            start += "    fn change(k) {\n        x[k] = x[k] * 2\n        y = y + [k]\n    }\n"
        if r.random() < 0.6:
            pad = " " * 8
            around = lambda: "".join(pad + self.wild(pad) + "\n" for _ in range(r.randint(0, 2)))
            loop = "    for r in range(3) {\n%s%s%s    }\n" % (around(), "\n".join("    " + line if line else line for line in loop.rstrip("\n").split("\n")) + "\n", around())
        # what is left behind by an error counts too
        return ("fn %s(given, other, m, n) {\n%s    try {\n    %s    } catch e { print(e.message.replace(\"float \", \"\")) }\n    print(x, y, s, t, j)\n}\n" % (name + "_try", start, loop)
                + "fn %s(given, other, m, n) {\n%s%s    print(given, other)\n    return [x, y, s, t, j]\n}\n" % (name, start, loop))


def program(rng):
    text = "fn same(v) { return v }\nfn said(f) { try { print(f()) } catch e { print(e.message.replace(\"float \", \"\")) } }\n"
    calls = ""
    for k in range(6):
        maker = Maker(rng)
        text += maker.function("f%d" % k)
        for _ in range(4):
            a, b, m, n = rng.choice(LISTS), rng.choice(LISTS), rng.choice(ROWS), rng.choice(["6", "6", "5", "2", "7", "0"])
            calls += "said(fn() => f%d(%s, %s, %s, %s))\nf%d_try(%s, %s, %s, %s)\n" % (k, a, b, m, n, k, a, b, m, n)
    return text + calls


def run(command, **env):
    done = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=900, env=dict(os.environ, **env))
    return done.stdout, done.returncode, done.stderr[-600:]


def main():
    first = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    with tempfile.TemporaryDirectory() as folder:
        source, exe, plain, looked, arm = (Path(folder) / n for n in ("p.yus", "p", "q", "l", "a"))
        qemu = os.environ.get("YUMI_QEMU_AARCH64")
        if not qemu:
            print("left out: ARM64")
        too_large = 0
        for seed in range(first, first + count):
            source.write_text(program(random.Random(seed)) + functions(random.Random(seed)))
            want = run([sys.executable, ROOT / "yumiscript.py", "run", source])
            if "MemoryError" in want[2] or "Exceeds the limit" in want[0] + want[2] or want[1] < 0:
                too_large += 1                     # the reference has no answer
                continue
            for target, options in [(exe, []), (plain, ["--no-opt"]), (looked, ["--check-elided"])] + ([(arm, ["--target=aarch64-linux"])] if qemu else []):
                built = run([SEED, "build", source, "-o", target, "--profile=v3", *options])
                if built[1] != 0:
                    print("seed %d does not build: %s" % (seed, built[0] + built[2]))
                    return 1
            for name, command, env in [("native", [exe], {}), ("collector", [exe], {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}), ("--no-opt", [plain], {}), ("--check-elided", [looked], {})] + ([("ARM64", [qemu, arm], {})] if qemu else []):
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
    print("%d programs from seed %d: the same everywhere (%d left out, too large for the reference)" % (count - too_large, first, too_large))
    return 0


if __name__ == "__main__":
    sys.exit(main())
