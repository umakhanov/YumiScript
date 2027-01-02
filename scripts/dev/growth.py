#!/usr/bin/env python3
"""growth.py [--compiler FILE] [--do build,compile,check] [--limit 2.6] [--seconds 0.4] [NAME ...]: programs of one form in sizes n, 2n and 4n.  Four times the program must not take the
compiler sixteen times as long: where the time (without that of an empty program) or the memory grows more than LIMIT times from one size to the next, the form is named and the exit status is 1.

n begins small and is doubled until the largest of the three takes SECONDS, so a slow form is found at a small size and a fast one is looked at where the clock can see it."""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FORMS = {}


def form(name):
    def keep(make):
        FORMS[name] = make
        return make
    return keep


def many(n, one, between=""):
    return between.join(one(i) for i in range(n))


def chain(name, items, op=" + ", before='let x = 3\nlet s = "a"\nlet y = 2.5\nlet t = true\nlet xs = [1, 2]\n', after=""):
    FORMS[name] = lambda n: before + "print(" + many(n, lambda i: items[i % len(items)], op) + ")\n" + after


chain("numbers", ["1"])
chain("names", ["x"])
chain("texts", ['"<b>"', "s"])
chain("floats", ["y", "1.5"])
chain("mixed numbers", ["x", "y", "2", "0.5"])
chain("minus", ["x", "1"], " - ")
chain("times", ["x", "1"], " * ")
chain("divided", ["y", "2.0"], " / ")
chain("mixed signs", ["x * 2", "y", "x - 1"])
chain("items", ["xs[0]", "xs[1]"])
chain("calls", ["len(xs)", "abs(x)"])
chain("html", ['"<li>"', "str(x)", '"</li>"', "s.upper()"])
chain("and", ["x == 3", "t"], " and ")
chain("or", ["x == 4", "not t"], " or ")
chain("and or", ["x == 3 or t", "x < 9"], " and ")
chain("in a function", ["a", "b", '"x"'], before='fn f(a, b) { return a + b }\nlet a = "1"\nlet b = "2"\n')
FORMS["a loop with a chain"] = lambda n: "fn f(a, b) {\n    var s = 0.0\n    for i in range(3) { s = s + " + many(n, lambda i: ("a * b", "i", "1.5")[i % 3], " + ") + " }\n    return s\n}\nprint(f(1, 2.5))\n"
FORMS["comparisons"] = lambda n: "let x = 1\nprint(" + many(n, lambda i: "x <= %d" % (i + 1), " and ") + ")\n"
FORMS["one comparison"] = lambda n: "print(" + many(n, lambda i: str(i), " < ") + ")\n"
FORMS["right brackets"] = lambda n: "let x = 1\nprint(" + "".join("(x + " for _ in range(min(n, 60))) + "1" + ")" * min(n, 60) + ")\n" + many(n, lambda i: "print(x + (x + %d))\n" % i)
FORMS["calls in calls"] = lambda n: "fn f(a) { return a }\n" + many(n, lambda i: "print(" + "f(" * 40 + str(i) + ")" * 40 + ")\n")
FORMS["calls in calls, one deep"] = lambda n: "fn f(a, b) { return a + b }\n" + "print(" + "f(" * min(n, 400) + "1" + ", 2)" * min(n, 400) + ")\n" + many(n, lambda i: "print(f(%d, 1))\n" % i)
FORMS["calls with calls"] = lambda n: "fn f(a, b) { return a + b }\nprint(max(" + many(n, lambda i: "f(f(%d, 1), f(2, f(3, 4)))" % i, ", ") + "))\n"
FORMS["lists in lists"] = lambda n: "let a = [" + many(n, lambda i: "[[%d, [%d, [1.5]]], [], {\"a\": [%d]}]" % (i, i, i), ", ") + "]\nprint(len(a))\n"
FORMS["a list that is worked out"] = lambda n: "let x = 1\nlet a = [" + many(n, lambda i: "{\"id\": x + %d, \"name\": f\"n$x\"}" % i, ", ") + "]\nprint(len(a))\n"
FORMS["methods in a row"] = lambda n: 'let s = "a"\nprint(s' + ".upper()" * n + ")\n"
FORMS["items of items"] = lambda n: "let x = [[1]]\nfn f(x) { return x" + "[0]" * n + " }\n"
FORMS["fields of fields"] = lambda n: "class A(b) {}\nfn f(x) { return x" + ".b" * n + " }\n"
FORMS["else if"] = lambda n: "let x = 7\nif x == 0 { print(0) }" + many(n, lambda i: " else if x == %d { print(%d) }" % (i + 1, i)) + ' else { print("no") }\n'
FORMS["match"] = lambda n: "fn f(x) {\n    match x {\n" + many(n, lambda i: "        case %d { return %d }\n" % (i, i * 2)) + "        else { return -1 }\n    }\n}\nprint(f(3))\n"
FORMS["match texts"] = lambda n: "fn f(x) {\n    match x {\n" + many(n, lambda i: '        case "k%d", "q%d" { return %d }\n' % (i, i, i)) + '        else { return -1 }\n    }\n}\nprint(f("k3"))\n'
FORMS["a text with values"] = lambda n: 'let x = 1\nprint(f"' + many(n, lambda i: "<b>$x</b>") + '")\n'
FORMS["a long text"] = lambda n: 'print(len("' + "abcdefgh" * n + '"))\n'
FORMS["a text of many lines"] = lambda n: 'print(len("""' + "one line of it\n" * n + '"""))\n'
FORMS["a list of numbers"] = lambda n: "let a = [" + many(n, str, ", ") + "]\nprint(len(a))\n"
FORMS["a list of floats"] = lambda n: "let a = [" + many(n, lambda i: "%d.5" % i, ", ") + "]\nprint(len(a))\n"
FORMS["a list of texts"] = lambda n: "let a = [" + many(n, lambda i: '"t%d"' % i, ", ") + "]\nprint(len(a))\n"
FORMS["a list of maps"] = lambda n: "let a = [\n" + many(n, lambda i: '    {"id": %d, "name": "n%d", "tags": ["a", "b"]}' % (i, i), ",\n") + "\n]\nprint(len(a))\n"
FORMS["a list of lists"] = lambda n: "let a = [" + many(n, lambda i: "[%d, %d]" % (i, i + 1), ", ") + "]\nprint(len(a))\n"
FORMS["a map"] = lambda n: "let a = {" + many(n, lambda i: '"k%d": %d' % (i, i), ", ") + "}\nprint(len(a))\n"
FORMS["a list in a function"] = lambda n: "fn f(x) { return [" + many(n, lambda i: "x" if i % 2 else str(i), ", ") + "] }\nprint(len(f(1)))\n"
FORMS["a set"] = lambda n: "let a = collections.unique([" + many(n, str, ", ") + "])\nprint(len(a))\n"
FORMS["a call with many"] = lambda n: "print(max(" + many(n, str, ", ") + "))\n"
FORMS["statements"] = lambda n: "var x = 0\n" + "x += 1\n" * n + "print(x)\n"
FORMS["statements in a function"] = lambda n: "fn f() {\n    var x = 0\n" + "    x = x * 3 % 1000 + 1\n" * n + "    return x\n}\nprint(f())\n"
FORMS["parts of a page"] = lambda n: 'web.get("/", fn() => page("a") {\n' + many(n, lambda i: '    card(padding = %d, hover = "lift") {\n        title("t%d")\n        text("x")\n    }\n' % (i % 40, i)) + "})\n"
FORMS["parts in parts"] = lambda n: many(n, lambda i: 'fn p%d() => page("a") { ' % i + "card { " * 12 + 'text("x")' + " }" * 12 + " }\n") + "print(1)\n"
FORMS["parts that choose"] = lambda n: 'fn home(xs) => page("a") {\n' + many(n, lambda i: '    for x in xs { if x > %d { text(str(x)) } else { button("b", "/b") } }\n' % i) + "}\nprint(1)\n"
FORMS["lists by loops"] = lambda n: "let xs = [1, 2]\n" + many(n, lambda i: "let v%d = [for x in xs { if x > 1 { x * %d } }]\n" % (i, i)) + "print(v0)\n"
FORMS["a list by loops in loops"] = lambda n: "let xs = [1]\n" + many(n, lambda i: "print(" + "[for x in xs { " * 8 + "x" + " }]" * 8 + ")\n")
FORMS["short functions"] = lambda n: many(n, lambda i: "fn f%d(a, b = 2) => a * b + %d\n" % (i, i)) + "print(f0(1))\n"
FORMS["pairs"] = lambda n: "let xs = [(1, 2)]\n" + many(n, lambda i: "for (a, b) in xs { print(a + b + %d) }\nlet (c%d, d%d) = xs[0]\n" % (i, i, i)) + "print(c0)\n"
FORMS["prints"] = lambda n: many(n, lambda i: 'print("line %d")\n' % i)
FORMS["variables"] = lambda n: many(n, lambda i: "let v%d = %d\n" % (i, i)) + "print(v0)\n"
FORMS["variables of a function"] = lambda n: "fn f() {\n" + many(n, lambda i: "    let v%d = %s\n" % (i, i if i == 0 else "v%d + 1" % (i - 1))) + "    return v0\n}\nprint(f())\n"
FORMS["float variables"] = lambda n: "fn f(a) {\n    var v0 = 1.5\n" + many(n, lambda i: "    var v%d = v%d * 1.5\n" % (i + 1, i)) + "    return v%d\n}\nprint(f(1))\n" % n
FORMS["functions"] = lambda n: many(n, lambda i: "fn f%d(a, b = 1) {\n    if a > b { return a }\n    return b\n}\n" % i) + "print(f0(1))\n"
FORMS["functions that call the next"] = lambda n: many(n, lambda i: "fn f%d(a) { return f%d(a + 1.5) }\n" % (i, i + 1)) + "fn f%d(a) { return a }\nprint(f0(1.0))\n" % n
FORMS["functions in functions"] = lambda n: many(n, lambda i: "fn f%d(a) {\n    var k = 0\n    let g = fn(b) => a + b + k\n    k = 1\n    return g(1)\n}\n" % i) + "print(f0(1))\n"
FORMS["classes"] = lambda n: many(n, lambda i: "class C%d(a, b = 1.5) {\n    fn sum() { return self.a + self.b }\n}\n" % i) + "print(C0(1).sum())\n"
FORMS["fields"] = lambda n: "class C(" + many(n, lambda i: "a%d = %d" % (i, i), ", ") + ") {}\nprint(C().a0)\n"
FORMS["methods"] = lambda n: "class C(a) {\n" + many(n, lambda i: "    fn m%d(x) { return self.a + x }\n" % i) + "}\nprint(C(1).m0(2))\n"
FORMS["heirs"] = lambda n: "class C0(a) { fn f() { return 1 } }\n" + many(n, lambda i: "class C%d(b%d) extends C%d {}\n" % (i + 1, i % 30 + 1, i % 30)) + "print(C1(1, 2).f())\n"
FORMS["members of an enum"] = lambda n: "enum E { " + many(n, lambda i: "M%d" % i, ", ") + " }\nprint(E.M0)\n"
FORMS["blocks in blocks"] = lambda n: many(n, lambda i: "if true {\n    for i in range(1) {\n        while false { print(i) }\n        try { print(%d) } catch e { print(e) } finally { print(1) }\n    }\n}\n" % i)
FORMS["loops of a function"] = lambda n: "fn f(xs) {\n    var s = 0\n" + many(n, lambda i: "    for x in xs { s += x * %d }\n" % i) + "    return s\n}\nprint(f([1, 2]))\n"
FORMS["tries of a function"] = lambda n: "fn f(x) {\n    var s = 0\n" + many(n, lambda i: "    try { s += x } catch e { s = %d }\n" % i) + "    return s\n}\nprint(f(1))\n"
FORMS["routes"] = lambda n: "import std.web as web\nlet app = web.app()\n" + many(n, lambda i: 'web.get(app, "/p%d/:id", fn(id) => {"page": %d, "id": id})\n' % (i, i)) + "print(1)\n"
FORMS["comments"] = lambda n: "// a comment that says something\n" * n + "print(1)\n"
FORMS["words apart"] = lambda n: "print(1)" + " " * n + "\n" + "\n" * n


def took(command, limit):
    """seconds of the processor and MB"""
    done = subprocess.Popen([str(c) for c in command], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True, preexec_fn=lambda: __import__("resource").setrlimit(0, (limit, limit)))
    said = done.stderr.read()
    _, status, used = os.wait4(done.pid, 0)
    done.returncode = os.waitstatus_to_exitcode(status)
    done.stderr.close()
    return used.ru_utime + used.ru_stime, used.ru_maxrss / 1024, done.returncode, said.decode(errors="replace")


def look(folder, compiler, what, name, args):
    """-> (the line about it, bad?)"""
    source, out = folder / "p.yus", folder / "p.out"
    commands = {"build": [compiler, "build", source, "-o", out, "--profile=v3"], "compile": [compiler, "compile", source, "-o", out], "check": [compiler, "check", source]}

    def measure(n):
        source.write_text(FORMS[name](n))
        best = min((took(commands[what], args.most) for _ in range(args.times)), key=lambda x: x[0])
        if best[2] < 0:
            return args.most + 0.0, best[1]
        if best[2] and n > args.begin * 4 and "internal" not in best[3]:
            return None             # an expression can be only so deep, a class has only so many fields: the sizes before this one are looked at
        if best[2]:
            raise SystemExit("%s of %d does not go through %s: %s" % (name, n, what, best[3][:500]))
        return best[:2]

    source.write_text("print(1)\n")
    empty = took(commands[what], args.most)
    n = args.begin
    sizes = [measure(n), measure(2 * n), measure(4 * n)]
    while sizes[2][0] - empty[0] < args.seconds and n < args.end:
        more = measure(8 * n)
        if more is None:
            break
        n *= 2
        sizes = [sizes[1], sizes[2], more]
    # what is too short to be measured counts as half a hundredth of a second
    time = [max(s[0] - empty[0], 0.02) for s in sizes]
    room = [s[1] for s in sizes]
    ratios = [time[1] / time[0], time[2] / time[1], room[1] / room[0], room[2] / room[1]]
    # two steps that both grow too fast, or one that does so by far: a single measurement on a busy machine is no proof
    # (the heap grows in steps, so of the memory only both steps together count: four times the program, not more than eight times the room)
    bad = min(ratios[:2]) > args.limit or (ratios[1] > args.limit * 1.35 and time[1] >= 0.05) or ratios[2] * ratios[3] > 8
    return "%-8s %-30s n %7d  %6.2f %6.2f %6.2f s  x%.1f x%.1f   %5.0f %5.0f %5.0f MB  %s" % (what, name, n, *time, ratios[0], ratios[1], *[s[1] for s in sizes], "GROWS" if bad else ""), bad


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default=os.environ.get("YUMIC", str(ROOT / "bootstrap/yumic-seed")))
    parser.add_argument("--do", default="build")
    parser.add_argument("--limit", type=float, default=2.6)
    parser.add_argument("--seconds", type=float, default=0.4)
    parser.add_argument("--begin", type=int, default=50)
    parser.add_argument("--end", type=int, default=50000)
    parser.add_argument("--most", type=int, default=30, help="seconds for one program")
    parser.add_argument("--times", type=int, default=1)
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    bad = []
    with tempfile.TemporaryDirectory(prefix="growth_") as folder:
        for what in args.do.split(","):
            for name in args.names or FORMS:
                try:
                    line, grows = look(Path(folder), args.compiler, what, name, args)
                except SystemExit as refused:
                    line, grows = "%-8s %-30s REFUSED %s" % (what, name, str(refused)[:300].replace("\n", " ")), True
                if grows:
                    bad.append(what + " " + name)
                print(line, flush=True)
    print("%d forms, %d grow faster than their size%s" % (len(args.names or FORMS) * len(args.do.split(",")), len(bad), ": " + ", ".join(bad) if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
