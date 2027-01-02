"""What `yumiscript check` says before a program starts (docs/yep/YEP-0020-checked-before-the-start.md; selfhost/checker.yus, checks.yus).

  * every code of the YEP with a program: the place, the text, and that the program really fails when it runs (rule 1), or that only a promise is broken (rule 2);
  * programs that are right and say nothing: null after a question, loops, inner functions, inheritance, matches;
  * a project: every file once, exit codes, a folder with a project of its own;
  * no false alarm on the .yus files of the repository; the forty planted mistakes of devtools/large/planted_mistakes.py.

Run:  cd tests && PYTHONPATH=.. YUMI_TOOLS_DIR=DIRECTORY python3 -m unittest test_checker      (YUMI_TOOLS_DIR: the tools, by default they are built from this tree)"""
import inspect
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from yumiscript_core import stdlib

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
TOOLS = {"yumiscript": "cli/yumiscript.yus", "yumic": "yumic.yus", "yumiscript-vm": "vm/yumiscript_vm.yus", "yumiscript-edit": "cli/edit.yus", "yumiscript-ypm": "ypm/main.yus"}
U = "class User(name: str, age: int = 3) {\n    fn greet(word: str) -> str { return word + self.name }\n}\n"

# program -> [what is said]; "fails": it ends with an error when it runs; "promise": only an annotation is broken, it may run
FAILS = {
    'class A(x) { let y = x * 2 }\nlet a = A(1)\na.y = 5': ["3:1: E223 y of A cannot be changed: it is made with let"],
    'class A(x) { let y = x * 2 }\nprint(A(1, y = 3))': ["2:7: E203 A has no argument y, it has x"],
    'class A(x, _c = 1) { }\nclass B(y = 2) extends A { }\nprint(B(1, 2))': ["3:7: E203 B: argument 2 would go into _c, which is private in A: give the others by name"],
    'class A(x: int) { let y: str = x }\nA(1)': ["1:32: E201 y: expected str, found int"],
    'fn f(v) { return if v is int { v.upper() } else { "" } }\nf(1)': ["1:33: E224 a number has no .upper"],
    'fn f(v) {\n    match v {\n        case int { return v.upper() }\n    }\n}\nf(1)': ["3:28: E224 a number has no .upper"],
    U + 'fn f(v) { if v is User { return v.nmae } }\nf(User("a"))': ["4:34: E223 User has no nmae, did you mean name?"],
    U + 'print(User("ann").nmae)': ["4:18: E223 User has no nmae, did you mean name?"],
    U + 'let u = User("ann")\nu.greet()': ["5:1: E203 greet needs the argument word"],
    U + 'let u = User("ann")\nu.agee = 4': ["5:1: E223 User has no field agee, did you mean age?"],
    U + 'User()': ["4:1: E203 User needs the argument name"],
    U + 'User("a", 1, 2)': ["4:1: E203 User takes 2 arguments, not 3"],
    U + 'User("a", agge = 1)': ["4:1: E203 User has no argument agge, it has name, age"],
    U + 'User("a", "b")': ["4:11: E201 age: expected int, found str"],
    U + 'print(User("a") + 1)': ["4:7: E224 an object of User + a number does not exist"],
    U + 'for x in User("a") { print(x) }': ["4:10: E224 `for` cannot go over an object of User: it has no method next"],
    'class Card(_pin) { }\nlet c = Card(1)\nprint(c._pin)': ["3:8: E223 _pin is private in Card"],
    'struct P(x: int)\nlet p = P(1)\np.x = 2': ["3:1: E223 a field of the struct P cannot be changed"],
    'enum Role { Admin, Guest }\nprint(Role.Boss)': ["2:11: E223 Role has no Boss, it has Admin, Guest"],
    'interface Shape {\n    fn area() -> int\n}\nclass Sq(a: int) implements Shape { }': ["4:1: E222 Sq does not have the promised method area"],
    'abstract class A(x) { }\nA(1)': ["2:1: E222 A is abstract, no object can be made of it"],
    'class A(x) {\n    fn f() { return 1 }\n    fn f() { return 2 }\n}': ["1:1: E222 A has f twice"],
    'class A(x) { }\nclass B(x) extends A { }': ["2:1: E222 B has the field x, and A above it has it too: only the new fields are written here"],
    'let xs = [1]\nxs.append(2)': ["2:3: E223 a list has no method append, it has add, insert, remove, has, find, sort, reverse, map, keep, join, first, last, get, count"],
    'let m = {"a": 1}\nprint(m["b"])': ['2:7: E224 this map has no b, it has a'],
    'print("n: " + 5)': ['1:7: E224 a text + a number does not exist: write + str(...), or put it into a text with f"${...}"'],
    'fn half(n: int) { return "x" + n }\nhalf(1)': ['1:26: E224 a text + a number does not exist: write + str(...), or put it into a text with f"${...}"'],
    'for i in 5 { print(i) }': ["1:10: E224 `for` cannot go over a number: write range(...)"],
    'let n = 5\nn()': ["2:1: E224 this is a number, it cannot be called"],
    'print(datetime.local())': ["1:7: E203 datetime.local needs the argument value"],
    'print(ui.html("Page"))': ["1:7: E203 ui.html needs the argument tree"],
    'print(web.json({}, code = 404))': ["1:7: E203 web.json has no argument code, it has data, status"],
    'print(datetime.parts("2026-01-01", 2))': ["1:7: E203 datetime.parts takes 1 argument, not 2"],
    'print(len(5))': ["1:11: E224 a number has no length"],
    'print([1]["a"])': ["1:11: E224 a list is read with the number of a place, not with a text"],
    'print("a" < 1)': ["1:7: E224 a text < a number does not exist"],
    'print(3 in "123")': ["1:7: E224 only a text can be in a text, not a number"],
    'let x = null\nprint(x.name)': ["2:7: E220 x is null here: it has no .name"],
    'fn f(row) { return row["a"] + f2(row) }\nfn f2(n: int) { return n }\nf({"a": 1})': ["1:34: E201 n: expected int, found map"],
    'fn half(n: float) -> float { return n / 2 }\nhalf(9007199254740993)': ["2:6: E201 n: 9007199254740993 does not fit exactly into a float; float(...) rounds it"],
    'fn total(v: list[float]) { return sum(v) }\nlet there = [1, 2]\ntotal(there)': ["3:7: E201 v: expected list[float], found list[int]; xs.map(float) makes a list of floats"],
    'fn total(v: list[float]) { return sum(v) }\ntotal([1, "a"])': ["2:11: E201 expected float, found str"],
    'let have = {"tea": 3}\nlet p: map[str, float] = have': ["2:26: E201 expected map[str, float], found map[str, int]"],
    'let row = [1]\nlet p: map[str, list[float]] = {"a": row}': ["2:32: E201 expected map[str, list[float]], found map[str, list[int]]"],
    'let p: list[map[str, float]] = [{"a": 9007199254740993}]': ["1:39: E201 9007199254740993 does not fit exactly into a float; float(...) rounds it"],
    'fn half(n: float) { return n / 2 }\nprint(half(5))\nhalf(true)': ["3:6: E201 n: expected float, found bool"],
    'var xs: list[float] = [1, 2]\nxs[0] = 3': ["2:9: E201 expected float, found int"],
    'print("a".trim(1))': ["1:16: E201 characters: expected str | null, found int"],
    'class User(name) {}\nlet u = json.parse("{}", User)\nprint(u.nmae)': ["3:8: E223 User has no nmae, did you mean name?"],
    'class User(name) {}\nfor u in json.load("f", [User], extra = true) { print(u.nmae) }': ["2:56: E223 User has no nmae, did you mean name?"],
    'enum C { red, blue }\nfor c in C { print(c.nam) }': ["2:21: E224 C has no .nam, only .name, its name as a text"],
    'enum C { red, blue }\nprint(C.values())': ["2:8: E223 C has no values, it has red, blue; all of them: for x in C { ... }"],
    'enum C { red, blue }\nfor c in C { print(c.name + 1) }': ['2:20: E224 a text + a number does not exist: write + str(...), or put it into a text with f"${...}"'],
    'enum C { red, blue }\nfor i, c in C { print(i.upper()) }': ["2:24: E224 a number has no .upper"],
    'enum C { red, blue }\nprint(C.red in C)': ["2:16: E224 nothing can be in the enum C"],
    'print(json.encode())': ["1:7: E203 json.encode takes 1 to 2 arguments, not 0"],
    'fn f(name) { return f"$nmae" }\nf(1)': ["1:21: E103 unknown name: nmae, did you mean name?"],
    'fn label() { return "a" }\nprint(label() + 1)': ['2:7: E224 a text + a number does not exist: write + str(...), or put it into a text with f"${...}"'],
}
PROMISES = {
    'class A(b: str, c: int?) {}\nfn find(n) -> A? { return null }\nlet a = find(1)\nprint(a?.b.upper(), a?.nme)\nprint((a?.b ?? "x").upper(), a?.b + "x")': [
        "4:23: E223 A has no nme, it has b, c", "5:32: E220 this value may be null here: + needs a value"],
    'class A(b: str, c: int?) {}\nfn find(n) -> A? { return null }\nlet n: int = find(1)?.c': ["3:22: E220 expected int, but this may be null"],
    'let m = {"a": 1}\nprint(m?["b"], m?["b"] ?? 0)\nprint(m["b"])\nlet n: int = m?["a"]': ["3:7: E224 this map has no b, it has a", "4:16: E220 expected int, but this may be null"],
    'print(5?["a"])\nprint([1]?["a"])\nlet xs = [1]\nprint(xs?[4] + 1)\nprint((xs?[4] ?? 0) + 1)': ["1:9: E224 a number has no [ ]", "2:12: E224 a list is read with the number of a place, not with a text", "4:10: E220 this value may be null here: + needs a value"],
    'fn find(n) -> map[str, int]? { return null }\nlet m = find(1)\nif m?["a"] != null { print(m["a"] + 1) }\nprint(m["a"])': ["4:7: E220 m may be null here: it has no [ ]"],
    'fn find(n) -> str? { if n == 1 { return "a" } ; return null }\nprint(find(1).upper())': ["2:7: E220 find(...) may be null here: it has no .upper"],
    'fn find(n) -> str? { if n == 1 { return "a" } ; return null }\nlet x = find(1)\nprint(x + "b")': ["3:7: E220 x may be null here: + needs a value"],
    'fn find(n) -> int? { return n }\nfn half(n: int) { return n }\nhalf(find(1))': ["3:6: E220 n: expected int, but this may be null"],
    'fn f(n: int) -> int {\n    if n > 0 { return 1 }\n}\nf(1)': ["1:1: E221 f promises int, but it can end without a return"],
    U + 'fn show(u: User) { print(u.nmae) }': ["4:27: E223 User has no nmae, did you mean name?"],
    'interface Named {\n    fn name() -> str\n}\nclass A() implements Named {\n    fn name() -> str { return "a" }\n    fn more() { return 1 }\n}\nfn f(x: Named) { print(x.name()) }\nf(A())\nclass B() { }\nfn g() { f(B()) }': ["11:12: E201 x: expected Named, found B"],
}
WARNINGS = {
    'let n = 1\nif n == true { print(n) }': ["2:4: W409 a number is compared with true or false: 1 == true and 0 == false are true, every other number is neither"],
    'let at = "abc".find("z")\nif at == -1 { print("none") }': ["2:4: W408 find gives null when there is nothing, not -1: write at == null"],
    'let xs = [1]\nlet at = xs.find(1)\nif at >= 0 { print(at) }': ["3:4: W408 find gives null when there is nothing, not -1: write at != null"],
    'if "abc".find("a") < 0 { print(1) }': ["1:4: W408 find gives null when there is nothing, not -1: write x.find(...) == null"],
    'if "abc".find("a") { print(1) }': ["1:4: W408 find gives a place, and the first place 0 counts as false: write x.find(...) != null"],
    'try {\n    print("start")\n    print("a" + 1)\n} catch e { print("no") }': ['3:11: W405 a text + a number does not exist: write + str(...), or put it into a text with f"${...}" (the catch hides it)'],
    'import std.csv as csv\nprint(1)': ["1:1: W401 nobody uses the import csv"],
    'fn f() {\n    let a = 1\n    return 2\n}\nf()': ["2:5: W401 nobody uses a"],
    'fn f() {\n    return 2\n    print(1)\n}\nf()': ["3:5: W402 this line is never reached"],
    'fn f(n) -> int? {\n    if n > 0 { return n }\n}\nf(1)': ["1:1: W403 f can end without a return, then it gives null; if that is meant, write return null"],
    U + 'let u = User("a")\nif u.greet { print(1) }': ["5:5: W404 u.greet is a function, so this is always true; its answer is u.greet()"],
    'let name = "a"\nprint(f"hi {name}, {name}")': ["2:7: W302 `{name}` stays as it is in this text. The value is written with a dollar: $name or ${name}"],
    'class O(n) { fn total() { return 1 } }\nlet o = O(1)\nprint(f"{o.n} {o.total() + 1}")': ["3:7: W302 `{o.n}` stays as it is in this text. The value is written with a dollar: ${o.n}", "3:7: W302 `{o.total() + 1}` stays as it is in this text. The value is written with a dollar: ${o.total() + 1}"],
}
# `case CLASS` (docs/yep/YEP-0023-match-by-class.md)
K = "abstract class Shape(name) { }\nclass Circle(r: int) extends Shape { }\nclass Ring(hole: int) extends Circle { }\nclass Box(w: int) { }\ninterface Named { fn label() }\nenum Color { red }\n"
BRANCHES = {
    K + 'fn f(v) { match v { case Circle { print(v.rr) } case Ring { print(v.hole) } case Circle { print(1) } } }\nf(1)': ["7:42: E223 Circle has no rr, it has name, r",
        "7:54: W406 an object of Ring never comes to case Ring: case Circle above fits it too; put case Ring before it", "7:82: W406 case Circle stands here twice: the first one wins"],
    K + 'fn f(s: Shape) { match s { case Ring { print(s.hole, s.hle) } case Box { print(1) } } }': ["7:55: E223 Ring has no hle, did you mean hole?", "7:68: W406 case Box never fits: the value is Shape"],
    K + 'fn f(u: Circle | Box | null) { match u { case Box { print(u.w, u.r) } case Shape { print(u.r, u.q) } } }': ["7:65: E223 Box has no r, it has w", "7:96: E223 Circle has no q, it has name, r"],
    K + 'fn f(c: Color) { match c { case Color { print(1) } case Circle { print(2) } } }': ["7:57: W406 case Circle never fits: the value is Color"],
    K + 'fn f(c: Color | null, n: int) {\n    match c { case Color { print(1) } case Color.red { print(2) } case null { print(3) } case Color { print(4) } }\n    match n { case Color.red { print(2) } case Color { print(3) } }\n}': [
        "8:49: W406 case Color.red is never reached: case Color above fits every member", "8:95: W406 case Color stands here twice: the first one wins", "9:25: W406 case Color.red never fits: the value is int", "9:48: W406 case Color never fits: the value is int"],
    K + 'fn f(s: Shape) { match s { case Ring if s.hole > s.hle { print(1) } case Ring, Circle { print(s.r) } case Ring { print(2) } } }': ["7:51: E223 Ring has no hle, did you mean hole?", "7:107: W406 case Ring stands here twice: the first one wins"],
    K + 'fn f(c: Color) -> int { match c { case Color.red if 1 + null == 2 { return 1 } case 1 or 2 { return 2 } } }': ["7:1: E221 f promises int, but it can end without a return", "7:57: E220 this value is null here: + needs a value",
        "7:85: W406 case A or B fits only what `A or B` gives, one value; for several values write a comma: case A, B"],
    'enum Day { sat, sun, mon }\nfn f(d: Day) -> int { match d { case Day.sat, Day.sun { return 1 } case Day.mon { return 2 } } }': [],
    K + 'match Circle("a", 1) { case Ring { print(1) } case Named { print(2) } case Shape { print(3) } }': ["7:29: W406 case Ring never fits: the value is Circle", "7:52: W406 case Named never fits: the value is Circle"],
}
BRANCHES_RIGHT = [
    'fn f(given) {\n    var v = given\n    match v {\n        case Ring { print(v.hole, v.r, v.name) }\n        case Circle { print(v.r) }\n        case Named { print(v.label()) }\n        case Box { v = 5 ; print(v + 1) }\n        case null { print(v == null) }\n    }\n    print(v)\n}\nf(1)',
    'fn f(s: Shape) {\n    match s { case Named { print(s.label(), s.name) } case Circle { print(s.r) } }\n    print(s.name)\n}\nf(Circle("a", 1))',                  # an heir may have the interface too
    'fn f(s: Named) { match s { case Box { print(s.label(), s.w) } } }\nprint(f)',
    'let k = Circle\nmatch k { case Circle { print("the class") } case Ring { print(1) } }',
    'class Cart(item) { fn show() { match self.item { case Ring { print(self.item.hole) } case Box { print(self.item.w) } } ; print(self.item) } }\nCart(1).show()',
]
# braces that are no Python habit: JSON, CSS, LaTeX, patterns, numbers, doubled braces, names that the program does not have, and texts without the f
BRACES = r'''let name = "a"
let color = "red"
let n = 3
print(f"{\"name\": $n}", f"a {color: red; margin: 0} b", f"x{2,3} {0} {} { } {{name}} {{ name }}", f"{other} {no.such()} {name", f"{\"n\": [${n}]}", "{name}", f"body { color: $color }", f"\\\\frac{1}{2} ${name}")
'''
RIGHT = [
    'class A(b: str, c: int?) { fn next_one() -> A? { return null } }\nfn find(n) -> A? { return if n == 1 { A("x", 2) } else { null } }\nlet a = find(1)\nif a?.b == "x" { print(a.b.upper()) }\nif a?.c != null { print(a.c + 1, a.b) }\nif a?.next_one() == null { print(a?.next_one()?.next_one()?.b ?? "no") }\nlet n: int = a?.c ?? 0\nif a?.b == null { system.exit(0) }\nprint(n, a.b)',
    'fn find(n) -> str? { return if n == 1 { "a" } else { null } }\nlet x = find(1)\nif x != null { print(x.upper()) }\nif x == null { print("none") } else { print(x + "b") }\nprint(x != null and x.upper() == "A", x == null or x.upper() == "A")\nif not x { system.exit() }\nprint(x.upper())',
    'fn find(n) -> str? { return "a" }\nfn stop() { throw "no" }\nfn f() -> str {\n    let x = find(1)\n    if x == null { stop() }\n    return x\n}\nprint(f())',
    'fn find(n) -> str? { return "a" }\nvar best: str? = null\nfor i in range(3) { if best == null or best < "b" { best = find(i) } }\nprint(best)',
    'var last = null\nfor i in range(3) { last = {"n": i} }\nprint(last["n"])',
    'var found = null\nfn look() { found = "x" }\nlook()\nprint(found.upper())',
    'var x = 1\nx = "a"\nprint(x.upper())\nx = [1]\nx.add(2)\nprint(x.join("-"))',
    'class A(n) {\n    fn show() { return "A" + self.tail() }\n    fn tail() { return "." }\n}\nclass B(m) extends A {\n    fn tail() { return str(self.n + self.m) }\n}\nprint(B(1, 2).show())',
    'abstract class R(t) {\n    abstract fn body()\n    fn text() { return self.t + self.body() + self.more }\n}\nclass S(more) extends R { fn body() { return "b" } }\nprint(S("a", "c").text())',
    'enum E { A, B }\nfn f(e: E) -> int {\n    match e {\n        case E.A { return 1 }\n        case E.B { return 2 }\n    }\n}\nprint(f(E.B))',
    'fn f() -> int { while true { if random.integer(1, 2) > 0 { return 1 } } }\nprint(f())',
    'fn f(n: int) -> int { try { return int("5") } catch e { throw e } }\nprint(f(1))',
    'let m = {}\nfn g(k) { return m.get(k) }\nprint(g("a") == null)\nvar t = {"a": 1}\nt["b"] = 2\nprint(t["b"])',
    'let p: map[str, float] = {"tea": 3}\nlet g: list[list[float]] = [[1, 2], [3, 4.5]]\nlet d: list[map[str, float]] = [{"a": 1}]\nlet have = [1.5]\nlet m: map[str, list[float]] = {"a": have, "b": [1]}',
    'let f = fn(x) => x * 2\nlet ok = f\nprint([1, 2].map(f), (fn(a, b = 2) => a + b)(1), ok(2))',
    'fn each(work) { if work { work() } }\neach(fn() { print("a") })\neach(null)',
    'let node = {"node": 1, "args": 2}\nfn h(node, args) { return node }\nprint(h(node, 1))',
    'let a, b = "x y".split(" ")\nprint(a + b)\nlet _unused = 1',
    'for name, n in {"a": 1} { print(name + str(n), n + 1) }\nfor i, c in "ab" { print(i + 1, c + "!") }\nvar s = {}\nfor c in "aba" { s.add(c) }\nfor k, n in s { if k >= "a" { print(n) } }',
    'class Counter(n: int) { fn next() { self.n -= 1 ; return if self.n < 0 { null } else { self.n } } }\nfor i in Counter(3) { print(i) }',
    'fn fact(n) { return if n < 2 { 1 } else { n * fact(n - 1) } }\nprint(fact(5) + 1, 2 ** -1, 7 div 2 + 1, 1.5 * 2, "a" * 3, [0] * 2, true + 1)',
    'try { let probe = int("x") } catch e { print("no") }',
    'try { print("a" + 1) } catch e { print("no") }\ntry { print({"a": 1}["b"]) } catch e { print("no") }',
]
# files that show how a program fails: what they catch, or what the first line says, is certain to fail
MEANT_TO_FAIL = re.compile(r"^(tests/features/|tests/fixtures/|tests/platform/programs/a64_exceptions|selfhost/vm/corpus/|examples/native/v[23]/unsupported_|examples/native/v3/annotations|tests/load/soak_site)")


class Checker(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="checker-"))
        cls.bin = Path(os.environ["YUMI_TOOLS_DIR"]) if os.environ.get("YUMI_TOOLS_DIR") else cls.dir / "bin"
        if not os.environ.get("YUMI_TOOLS_DIR"):
            cls.bin.mkdir()
            for name, source in TOOLS.items():
                subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / source), "-o", str(cls.bin / name), "--profile=v3"], check=True, capture_output=True, timeout=600)
        cls.env = {k: v for k, v in os.environ.items() if k not in ("YUMI_HINTS", "YUMI_NATIVE_VM")}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def yumiscript(self, *args, cwd=None):
        return subprocess.run([str(self.bin / "yumiscript"), *map(str, args)], cwd=cwd or self.dir, capture_output=True, text=True, timeout=300, env=self.env, stdin=subprocess.DEVNULL)

    def said(self, text, name="p.yus"):
        (self.dir / name).write_text(text + "\n", encoding="utf-8")
        r = self.yumiscript("check", name)
        return [line.split(":", 1)[1] for line in r.stdout.splitlines()], r

    def test_what_is_certain_to_fail(self):
        for text, wanted in FAILS.items():
            with self.subTest(text):
                said, r = self.said(text)
                self.assertEqual(said, wanted, r.stderr)
                self.assertEqual(r.returncode, 1)
                run = self.yumiscript("run", "p.yus")
                self.assertNotEqual(run.returncode, 0, "it is no mistake: " + run.stdout)

    def test_a_broken_promise(self):
        for text, wanted in PROMISES.items():
            with self.subTest(text):
                said, r = self.said(text)
                self.assertEqual((said, r.returncode), (wanted, 1), r.stderr)

    def test_branches_with_a_class(self):
        for text, want in BRANCHES.items():
            with self.subTest(text[len(K):]):
                self.assertEqual(sorted(self.said(text)[0]), sorted(want))
        for text in BRANCHES_RIGHT:
            with self.subTest(text):
                self.assertEqual(self.said(K + text)[0], [])

    def test_warnings_do_not_fail(self):
        for text, wanted in WARNINGS.items():
            with self.subTest(text):
                said, r = self.said(text)
                self.assertEqual((said, r.returncode), (wanted, 0), r.stderr)
                self.assertEqual(self.yumiscript("run", "p.yus").returncode, 0)

    def test_braces_that_mean_themselves(self):
        said, r = self.said(BRACES)
        self.assertEqual((said, r.returncode, self.yumiscript("run", "p.yus").returncode), ([], 0, 0), r.stderr)

    def test_right_programs_are_left_alone(self):
        for text in RIGHT:
            with self.subTest(text):
                said, r = self.said(text)
                self.assertEqual((said, r.returncode, r.stderr), ([], 0, ""))
                self.assertEqual(self.yumiscript("run", "p.yus").returncode, 0, self.yumiscript("run", "p.yus").stderr)

    def test_an_import_that_is_needed_without_being_named(self):
        for name, text in {"routes.yus": 'var seen = 0\nprint("adds a route")\n', "through.yus": 'import "routes.yus" as routes\nfn f() { return 1 }\n',
                           "plain.yus": 'class Box(n) { fn twice() { return self.n * 2 } }\nlet SIZES = [1, 2]\nlet twice = fn(x) => max(x, 2)\n', "started.yus": "let now = time.unix()\n"}.items():
            (self.dir / name).write_text(text, encoding="utf-8")
        for name in ("routes", "through", "started"):
            self.assertEqual(self.said('import "%s.yus" as x\nprint(1)' % name)[0], [], name)
        self.assertEqual(self.said('import "plain.yus" as x\nprint(1)')[0], ["1:1: W401 nobody uses the import x"])
        self.assertEqual(self.said('import "plain.yus" as plain\nimport std.json as json')[0], ["2:1: W401 nobody uses the import json"])       # a file of imports hands its files on
        self.assertEqual(self.said('import std.json as json\nprint(1)')[0], ["1:1: W401 nobody uses the import json"])

    def test_a_project(self):
        project = self.dir / "shop"
        for name, text in {"yumiscript.toml": '[package]\nname = "shop"\nversion = "0.1.0"\nentry = "src/main.yus"\n', "src/main.yus": 'import "goods/price.yus" as price\nprint(price.total([1]))\n',
                           "src/goods/price.yus": 'fn total(xs: list[int]) -> int { return sum(xs) }\nclass Item(sku: str) { }\nlet TAX = 21\n', ".hidden/x.yus": "(", "sub/yumiscript.toml": "", "sub/y.yus": "("}.items():
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            (project / name).write_text(text, encoding="utf-8")
        r = self.yumiscript("check", cwd=project)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "2 files: no errors, no warnings\n", ""))
        (project / "src/main.yus").write_text('import "goods/price.yus" as price\nimport std.csv as csv\nprint(price.total("1"), price.Item(5), price.Item("a").skuu, price.TAX + "a")\n', encoding="utf-8")
        r = self.yumiscript("check", cwd=project / "src")                    # from a folder inside: the same project
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), [
            "main.yus:3:19: E201 xs: expected list[int], found str", "main.yus:3:36: E201 sku: expected str, found int", "main.yus:3:55: E223 Item has no skuu, did you mean sku?",
            'main.yus:3:62: E224 a number + a text does not exist: write str(...) +, or put it into a text with f"${...}"', "main.yus:2:1: W401 nobody uses the import csv", "2 files: 4 errors, 1 warning"])
        empty = self.dir / "empty"
        empty.mkdir()
        self.assertEqual(self.yumiscript("check", cwd=empty).returncode, 2)

    def test_the_repository_has_no_false_alarm(self):
        files = subprocess.run(["git", "ls-files", "*.yus"], cwd=ROOT, capture_output=True, text=True).stdout.split()
        files = [f for f in files if (ROOT / f).stat().st_size < 1000000 and not MEANT_TO_FAIL.match(f)]
        self.assertGreater(len(files), 700)
        said = []
        for i in range(0, len(files), 80):
            r = subprocess.run([str(self.bin / "yumiscript-edit"), "check", *files[i:i + 80]], cwd=ROOT, capture_output=True, text=True, timeout=300, env=self.env)
            self.assertEqual(r.stderr, "")
            said += [line for line in r.stdout.splitlines() if re.search(r": (E20[13]|E22\d|W40[234]|W302) ", line)]
        self.assertEqual(said, [])

    def test_the_planted_mistakes(self):
        env = dict(self.env, YUMI_BIN=str(self.bin))
        # number 13 is found only by its side effect (an import that nobody uses any more): it does not count
        for option, not_found in (([], ["7", "8", "13", "14"]), (["--second"], ["10", "11"])):
            r = subprocess.run([sys.executable, str(ROOT / "devtools" / "large" / "planted_mistakes.py"), "--check", *option], capture_output=True, text=True, timeout=300, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            rows = [line.split("|") for line in r.stdout.splitlines()]
            self.assertEqual(len(rows), 20)
            self.assertEqual([row[0] for row in rows if row[2] == "check: " or (not option and row[0] == "13")], not_found)

    def test_the_numbers_of_arguments_of_the_library(self):
        table = re.findall(r'"(\w+)\.(\w+)": \[(\d+), (\d+), "\w+"\]', (ROOT / "selfhost" / "checker_library.yus").read_text(encoding="utf-8"))
        self.assertGreater(len(table), 60)
        for module, name, least, most in table:
            function = stdlib.MODULES[module][name]
            try:
                parameters = [p for p in inspect.signature(function).parameters.values() if p.name != "self"]
            except ValueError:
                continue
            if any(p.kind == p.VAR_POSITIONAL for p in parameters):
                continue
            with self.subTest(module + "." + name):
                self.assertGreaterEqual(int(most), len(parameters) if name not in ("unquote", "run") else 0)


if __name__ == "__main__":
    unittest.main()
