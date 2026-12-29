"""Stage A of self-hosting: the semantic analysis written in YumiScript (selfhost/analyzer.yus) against the Python reference
(yumiscript_core.tooling.analyze). Both must report the same issues, with the same messages and positions, in the same order.
The analyzer runs as a built program on the independent Rust runtime with an empty environment (no Python)."""
import contextlib
import io
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import sys
import unittest

import nativebuild
from test_independent_frontend import BAD_SOURCES, Generator

from yumiscript_core import ypm
from yumiscript_core.tooling import analyze

ROOT = Path(__file__).resolve().parents[1]
CARGO = shutil.which("cargo")


def source_file(stem):
    for suffix in (".yus",):
        path = ROOT / "selfhost" / (stem + suffix)
        if path.exists():
            return path
    raise FileNotFoundError(stem)


def reference(source):
    return [[i.code, i.message, i.line, i.col] for i in analyze(source).issues]


def reference_file(path, imports=False, lint=False):
    """What the reference reports for a file on disk (the way `yumiscript check` / `yumiscript lint` call it)."""
    source = path.read_bytes().decode("utf-8")
    data = analyze(source, str(path), lint=lint, module_path=path.resolve() if imports else None)
    return [[i.code, i.message, i.line, i.col] for i in data.issues]


EMPTY_ENV = {"PATH": "/nonexistent", "LANG": "C.UTF-8"}  # no Python is reachable by the tools under test


CASES = {
    # KL-48 (2026-12-07): bodies of methods and of match arms, unknown std modules, members of the application layers
    "kl48_method_unknown_name": "class A(x) {\n    fn m(y) { return self.x + y + nothing }\n}\n",
    "kl48_method_field_by_bare_name": "class A(x) { fn m() { return x } }\nstruct P(a) { fn n() { return get() } }\n",
    "kl48_method_ok": "class A(x) { fn m(y, z = 2) { return self.x + y + z + later } }\nlet later = 1\ninterface I { abstract fn m() }\nclass B implements I { fn m() { return A(1).m(2) } }\n",
    "kl48_method_param_default": "struct P(x) { fn m(d = nothing) { return d } }\n",
    "kl48_method_inner_scopes": "class A { fn m() {\n    if true { let inner = 1 }\n    print(inner)\n    return 1\n} }\n",
    "kl48_match_arms": "let v = 2\nmatch v {\n    case nothing { print(1) }\n    case 2 { print(missing) }\n    else { print(other) }\n}\n",
    "kl48_match_ok": "let v = 2\nmatch v {\n    case 1 { let t = 1\n print(t, v) }\n    else { print(v) }\n}\nprint(v)\n",
    "kl48_match_scope_leak": "match 1 {\n    case 1 { let inner = 1 }\n}\nprint(inner)\n",
    "kl48_unknown_std_module": "import std.nonexistent as n\nprint(n.x)\nimport std.string as string\nprint(string.upper(\"a\"))\n",
    "kl48_known_std_modules": "import std.web as w\nimport std.coro as c\nimport std.python as p\nimport std.regex as r\nimport std.net as n\nprint(w, c, p, r, n)\n",
    "kl48_web_unknown_member": "import std.web as w\nprint(w.route, w.stream_route, w.sse_publish, w.anything)\n",
    "kl48_python_members_unchecked": "import std.python as p\nprint(p.anything)\n",
    "clean": "let a = 1\nvar b = 2\nb = a + b\nprint(b)\n",
    "immutable": "let a = 1\na = 2\n",
    "immutable in fn": "let a = 1\nfn f() { a = 3 }\n",
    "duplicate": "let a = 1\nlet a = 2\n",
    "duplicate fn": "fn f() { }\nfn f() { }\n",
    "duplicate param": "fn f(a, b) { let a = 1 }\n",
    "shadow in block": "let a = 1\nif true { let a = 2 }\n",
    "annotation int": "let a: int = 'x'\n",
    "annotation str": "var s: str = 5\n",
    "annotation float ok": "let f: float = 1\n",
    "annotation bool": "let b: bool = 1\n",
    "annotation null": "let n: int? = null\nlet m: int? = 'x'\n",
    "annotation union": "let u: int | str = 1.5\nlet v: int | str = 'a'\n",
    "list elements": "let xs: list[int] = [1, 'a', 3]\n",
    "list nested": "let xs: list[list[int]] = [[1], ['a']]\n",
    "map values": "let m: map[str, int] = {'a': 1, 'b': 'x'}\nlet k: map[str, int] = {1: 1}\n",
    "tuple annotation": "let t: tuple[int] = [1]\n",
    "any ok": "let a: any = 'x'\nlet l: list[any] = [1, 'a']\n",
    "inferred assign": "var a = 1\na = 'x'\n",
    "inferred str": "var s = 'a'\ns = 2\nlet t = s + 'b'\n",
    "binary types": "let a = 1 + 2\nvar b: str = a\nlet c = 1 / 2\nvar d: int = c\nlet e = 1 < 2\nvar f: int = e\n",
    "unary": "var a: int = -1\nvar b: bool = not 1\nvar c: str = -'x'\n",
    "return type": "fn f() -> int { return 'x' }\nfn g() -> str { return }\nfn h() -> int { return 1 }\n",
    "return in loop": "fn f() -> int { while true { return 'a' } return 1 }\n",
    "return union": "fn f() -> int | null { return null }\nfn g() -> int | null { return 'x' }\n",
    "call ok": "fn f(a: int, b = 2) { }\nf(1)\nf(1, 2)\nf(a = 1)\nf(1, b = 3)\n",
    "call too many": "fn f(a) { }\nf(1, 2)\n",
    "call missing": "fn f(a, b) { }\nf(1)\n",
    "call unknown name": "fn f(a) { }\nf(a = 1, c = 2)\n",
    "call twice": "fn f(a, b) { }\nf(1, a = 2)\n",
    "call arg type": "fn f(a: int) { }\nf('x')\nf(a = 'y')\n",
    "call result": "fn f() -> int { return 1 }\nvar s: str = f()\n",
    "call default type": "fn f(a: int = 'x') { }\n",
    "lambda": "let g = fn(x: int, y = 1) => x + y\nlet h = fn(x) => x\n",
    "lambda scope": "let k = fn(x) => x\nlet x = 1\nlet z = fn(a, a) => 1\n",
    "for loop": "for i in [1, 2] { let i = 5 }\nfor j in [1] { j = 2 }\n",
    "while": "var n = 0\nwhile n < 3 { n = n + 1 }\n",
    "if else": "if true { let a = 1 } else { let a = 'x' }\nif false { } else if true { var q: int = 'x' }\n",
    "index assign": "var xs = [1]\nxs[0] = 2\nxs[zz] = 3\n",
    "throw try": "try { throw 'x' } catch e { print(e) } finally { let a = 1 }\ntry { let b = 1 } catch e { let e = 2 }\n",
    "import binds": "import std.json as j\nimport 'x.yus' as m\nimport pkg.tool as t\nlet j = 1\n",
    "import same name": "import std.json as json\nlet x = 1\n",
    "template": "let name = 'a'\nlet t = f'hi $name'\nvar n: int = t\n",
    "member": "import std.math as m\nprint(m.pi)\nlet v = [1].x\n",
    "class ignored": "class A { fn m() { let q: int = 'x' } }\nlet a: A = A()\nstruct S(a: int)\nenum E { A, B }\n",
    "match ignored": "match 1 { case 1 { let a: int = 'x' } else { } }\n",
    "name unknown": "print(undefined)\nlet a = undefined2\n",
    "later function": "fn g() { f() }\nfn f() { }\n",
    "nested functions": "fn outer() { fn inner(a: int) -> int { return 'x' }\n inner('y') }\n",
    "unknown names": "print(undefined)\nlet a = undefined2 + 1\nundefined3 = 1\nundefined4[0] = 1\nundefined5(1)\n",
    "unknown name in block": "if true { let inner = 1 }\nprint(inner)\nfor i in [1] { }\nprint(i)\n",
    "unknown name used before its declaration": "print(later)\nlet later = 1\nprint(f())\nfn f() { return 1 }\nfn g() { return after }\nlet after = 2\n",
    "known names": "print(len([1]))\nlet f = native_mem_stats\nlet g = native_failure\nlet h = native_gc\nlet i = input\nprint(append([], 1))\n",
    "types are known": "class A { fn m() { return B() } }\nlet a = A()\nstruct S(a: int)\nlet s = S(1)\nenum E { X, Y }\nlet e = E.X\ninterface I { abstract fn f() }\nabstract class C { }\nfn f() { return Later() }\nclass Later { }\n",
    "unknown names in functions": "fn f(a) { return a + b }\nlet g = fn(x) => x + y\nfn h() { let k = 1\n return k + z }\n",
    "parameters and catch names": "fn f(a, b = a) { return a + b }\ntry { throw 1 } catch err { print(err) }\nprint(err)\n",
    "unknown name in template and class bodies": "let t = f'hi $nothing'\nclass A { fn m() { return nothing } }\nmatch 1 { case nothing { print(nothing) } }\n",
    "runtime part is not checked": "// Profile v3 runtime, part 99: a test.\nlet a = shr(ld(1, 0), 16)\n",
    "unknown std member": "import std.string as string\nprint(string.upper('a'))\nprint(string.nope('a'))\nlet v = string.other\nimport std.math as m\nprint(m.pi, m.tau)\n",
    "std members of application modules are not checked": "import std.web as w\nprint(w.anything)\nimport std.python as p\nprint(p.x)\n",
    "std member of an unknown module is not checked": "import std.nonexistent as n\nprint(n.x)\n",
    "std alias shadowing": "import std.string as s\nfn f(s) { return s.nope }\nlet t = s.nope2\n",
    "syntax error": "let = 1\n",
    "syntax error 2": "if { }\n",
    "lexer error": "let a = $\n",
    "empty": "",
    "unicode names": "let значение = 1\nзначение = 2\nfn функция(а: int) { }\nфункция('x')\n",
    "unicode before name": "let ü = 'é'\nlet w = 1\nw = 2\n",
}


@unittest.skipUnless(CARGO, "cargo is not installed")
class SelfHostedAnalyzer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.yus = nativebuild.binaries()[1]
        cls.program = Path(cls.tmp.name) / "analyzer"
        built = subprocess.run([str(cls.yus), "build", str(source_file("analyze_main")), "-o", str(cls.program)], capture_output=True, text=True, timeout=300)
        assert built.returncode == 0, built.stderr

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def issues(self, source):
        path = Path(self.tmp.name) / "input.yus"
        path.write_text(source, encoding="utf-8", newline="")
        done = subprocess.run([str(self.program), str(path)], capture_output=True, text=True, encoding="utf-8",
                              env={"PATH": "/nonexistent", "LANG": "C.UTF-8"}, timeout=300)  # no Python available to it
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def check(self, source, label):
        want = reference(source)
        self.assertEqual(self.issues(source), want, (label, source[:200]))
        return want

    def test_cases_report_the_same_issues(self):
        flagged = 0
        for name, source in CASES.items():
            with self.subTest(name):
                flagged += bool(self.check(source, name))
        self.assertGreater(flagged, 35)

    def test_every_issue_code_of_a_single_file_is_covered(self):
        seen = set()
        for source in CASES.values():
            seen |= {issue[0] for issue in reference(source)}
        self.assertEqual(seen, {"E001", "E101", "E102", "E103", "E104", "E107", "E201", "E203"})

    def test_syntax_errors_from_the_frontend_corpus(self):
        for name, source in list(BAD_SOURCES.items())[:80]:
            with self.subTest(name):
                self.check(source, name)

    def test_project_sources_are_analysed_identically(self):
        files = sorted(p for p in ROOT.rglob("*") if p.suffix == ".yus" and not {"vendor", "target", "build"} & set(p.parts))
        self.assertGreater(len(files), 60)
        for path in files:
            with self.subTest(str(path.relative_to(ROOT))):
                self.check(path.read_text(encoding="utf-8"), str(path))

    def test_generated_programs(self):
        flagged = 0
        for seed in range(60):
            source = Generator(seed).program()
            with self.subTest(seed):
                flagged += bool(self.check(source, f"seed {seed}"))
        self.assertGreater(flagged, 3)

    def test_the_analyzer_analyses_itself(self):
        for stem in ("analyzer", "values", "lexer"):
            path = source_file(stem)
            with self.subTest(stem):
                self.check(path.read_text(encoding="utf-8"), stem)


LIB = """fn add(a: int, b: int = 1) -> int { return a + b }
fn greet(name: str, shout: bool = false) { }
fn plain(x, y) { }
fn _hidden() { }
let LIMIT: int = 5
var counter = 0
let _secret = 1
class Box(v: int) { fn get() { return self.v } }
struct Point(x: int, y: int)
enum Color { Red, Green }
import std.json as json
import "other.yus" as other
"""

USE = """import "lib.yus" as lib
lib.add(1, 2)
lib.add("x")
lib.add(1, 2, 3)
lib.add()
lib.add(a = 1, b = "z")
lib.add(1, a = 2)
lib.add(c = 1)
lib.greet("a")
lib.greet(1, shout = 2)
lib.plain(1)
lib.plain(1, 2)
lib.nothing
lib.nothing()
lib._hidden()
lib._secret
let z: str = lib.LIMIT
let y: int = lib.LIMIT
let c = lib.counter
lib.Box(1)
lib.Point(1, 2)
lib.Color
lib.json
lib.other
let r: str = lib.add(1)
fn inside() { lib.missing_in_fn() }
let f = fn(q) => lib.also_missing
"""

# the reference's answer for a drive-letter import depends on how the host Python's path code treats "C:x" (differs before 3.13)
DRIVE_FIXTURE = {"main.yus": "import \"sub\\\\lib.yus\" as a\nimport \"C:lib.yus\" as b\nimport \"c:/lib.yus\" as c\nimport \"1:x.yus\" as d\n"}

MODULE_FIXTURES = {
    "exports and calls": {"lib.yus": LIB, "other.yus": "let x = 1\n", "main.yus": USE},
    "missing file": {"main.yus": "import \"nope.yus\" as nope\nnope.x\nnope.f(1)\n"},
    "directory named like a module": {"main.yus": "import \"d.yus\" as d\nd.x\n", "d.yus/inner.txt": "x"},
    "wrong suffix": {"main.yus": "import \"lib.py\" as lib\nimport \"lib\" as bare\nimport \"x.yus.bak\" as bak\nimport \".yus\" as dot\n"},
    "absolute path": {"main.yus": "import \"/etc/passwd.yus\" as a\nimport \"/lib.yus\" as b\n"},
    "subdirectory and parent": {"main.yus": "import \"sub/inner.yus\" as inner\nimport \"sub/../sub/inner.yus\" as again\nimport \"./sub/inner.yus\" as dotted\ninner.value\nagain.value\ndotted.nope\nimport \"sub/up.yus\" as up\nup.top\n",
                                 "sub/inner.yus": "let value = 1\n", "sub/up.yus": "import \"../main.yus\" as top\nlet top2 = 1\n"},
    "legacy suffix": {"main.yus": "import \"old.yumiscript\" as old\nold.f(1)\nold.f()\n", "old.yumiscript": "fn f(a: int) { }\n"},
    "alias equal to path": {"main.yus": "import \"lib.yus\" as lib\nimport std.json as json\nimport pkg.lib as lib\n", "lib.yus": "let a = 1\n"},
    "duplicate alias before E210": {"main.yus": "let m = 1\nimport \"gone.yus\" as m\nimport \"lib.yus\" as m\nm.nothing\n", "lib.yus": "let a = 1\n"},
    "syntax error in module": {"main.yus": "import \"bad.yus\" as bad\nbad.x\n", "bad.yus": "let = 1\n"},
    "lexer error in module": {"main.yus": "import \"bad.yus\" as bad\n", "bad.yus": "let a = 1\nlet b = $\n"},
    "syntax error deep": {"main.yus": "import \"bad.yus\" as bad\n", "bad.yus": "fn f() {\n    if {\n    }\n}\n"},
    "empty module": {"main.yus": "import \"empty.yus\" as e\ne.anything\ne.f()\n", "empty.yus": ""},
    "module with only private names": {"main.yus": "import \"p.yus\" as p\np._x\np.y\n", "p.yus": "let _x = 1\nfn _f() { }\n"},
    "module redefines names": {"main.yus": "import \"r.yus\" as r\nr.f(1)\nr.f(1, 2)\nvar s: str = r.v\n", "r.yus": "fn f(a) { }\nfn f(a, b) { }\nlet v = 1\nlet v: int = 2\n"},
    "non-UTF-8 module": {"main.yus": "import \"b.yus\" as b\nimport \"c.yus\" as c\nimport \"d.yus\" as d\nimport \"e.yus\" as e\nimport \"f.yus\" as f\nimport \"g.yus\" as g\n",
                         "b.yus": b"let a = 1\n\xff\xfe", "c.yus": b"\xe2\x82", "d.yus": b"ok\n\xc3\x28", "e.yus": b"\xed\xa0\x80", "f.yus": b"\xf0\x9f\x98", "g.yus": b"\xf4\x90\x80\x80\xc0"},
    "crlf and unicode module": {"main.yus": "import \"crlf.yus\" as m\nm.\u0444\u0443\u043d\u043a\u0446\u0438\u044f(1)\nm.\u0444\u0443\u043d\u043a\u0446\u0438\u044f('x')\n",
                                "crlf.yus": "fn \u0444\u0443\u043d\u043a\u0446\u0438\u044f(\u0430: int) { }\r\nlet \u00fc = '\u00e9'\r\n".encode("utf-8")},
    "module larger than the limit": {"main.yus": "import \"big.yus\" as big\nimport \"fits.yus\" as fits\nfits.x\n",
                                     "big.yus": "// " + "x" * (1024 * 1024) + "\nlet a = 1\n", "fits.yus": "// " + "x" * (1024 * 1024 - 60) + "\nlet x = 1\n"},
    "multibyte module at the limit": {"main.yus": "import \"wide.yus\" as wide\nimport \"wide2.yus\" as wide2\n",
                                      "wide.yus": "// " + "\u044f" * (524288 - 2) + "\nlet a = 1\n", "wide2.yus": "// " + "\u044f" * (524288 - 4) + "\nlet a = 1\n"},
    "same module twice": {"main.yus": "import \"lib.yus\" as one\nimport \"./lib.yus\" as two\nimport \"sub/../lib.yus\" as three\none.add(1)\ntwo.add()\nthree.x\n", "lib.yus": LIB, "other.yus": "let x = 1\n"},
    "member of a non-import": {"main.yus": "let v = [1]\nv.x\nimport std.math as m\nm.pi\nm.nothing\nfn f(a) { a.b }\n"},
    "imports inside blocks": {"main.yus": "if true {\n    import \"lib.yus\" as lib\n    lib.add()\n}\nfn f() {\n    import \"gone.yus\" as g\n    g.x\n}\n", "lib.yus": LIB, "other.yus": "let x = 1\n"},
    "shadowed module alias": {"main.yus": "import \"lib.yus\" as lib\nfn f(lib) { lib.nothing }\nfn g() { let lib = 1\n lib.nothing }\nlib.nothing\n", "lib.yus": "let a = 1\n"},
    "syntax error in main": {"main.yus": "import \"lib.yus\" as lib\nlet = 1\n", "lib.yus": "let a = 1\n"},
    "call result types": {"main.yus": "import \"t.yus\" as t\nvar a: str = t.number()\nvar b: int = t.number()\nvar c: str = t.text('x')\nt.text(1)\nlet d = t.number() + 1\nvar e: str = d\n",
                          "t.yus": "fn number() -> int { return 1 }\nfn text(s: str) -> str { return s }\n"},
}

LINT_SOURCES = {
    "clean": "let a = 1\n",
    "spaces": "let a = 1   \nlet b = 2\t\n",
    "only whitespace line": "let a = 1\n    \n\t\n",
    "no newline at the end": "let a = 1  ",
    "crlf": "let a = 1  \r\nlet b = 2\r\n  \r\n",
    "bare cr": "let a = 1 \rlet b = 2\t\r",
    "vertical tab and form feed": "let a = 1 \x0b\nlet b = 2 \x0c let c = 3\x0c\n",
    "separators": "let a = 1 \x1c \x1d\x1e \nlet b = 1\x85 \u2028 let c = 2 \u2029 ",
    "unicode before the end": "let \u0444 = '\u00e9' \nlet w = 'x' \n",
    "syntax error and lint": "let = 1   \nlet b = 2 \n",
    "lexer error and lint": "let a = $  \n",
    "empty": "",
    "only newlines": "\n\n\n",
    "comment": "// note   \n#another  \nlet a = 1\n",
    "multiline string": "let s = '''a  \nb\t\n'''\n",
    "immutable and lint": "let a = 1  \na = 2 \n",
    "tab in the middle": "let\ta = 1\t\n",
}


def write_tree(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            content = content.encode("utf-8")
        path.write_bytes(content)


@unittest.skipUnless(CARGO, "cargo is not installed")
class SelfHostedAnalyzerModules(unittest.TestCase):
    """E210/E211 imported modules, the lint warnings, whole trees and the yumic check command: YumiScript against the reference."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name).resolve()
        cls.yus = nativebuild.binaries()[1]
        cls.program = cls.base / "analyzer"
        built = subprocess.run([str(cls.yus), "build", str(source_file("analyze_main")), "-o", str(cls.program)], capture_output=True, text=True, timeout=300)
        assert built.returncode == 0, built.stderr
        cls.counter = 0

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def folder(self):
        type(self).counter += 1
        path = self.base / f"case{self.counter}"
        path.mkdir()
        return path

    def run_analyzer(self, path, imports=False, lint=False):
        args = [str(self.program), str(path)] + (["--imports"] if imports else []) + (["--lint"] if lint else [])
        done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=EMPTY_ENV, timeout=600)
        self.assertEqual(done.returncode, 0, (path, done.stderr))
        return json.loads(done.stdout)

    def compare(self, path, label, imports=True, lint=False):
        want = reference_file(path, imports, lint)
        self.assertEqual(self.run_analyzer(path, imports, lint), want, label)
        return want

    def test_bom_module_and_no_break_space_match_the_reference(self):
        # the YumiScript lexer follows Python's classes: U+FEFF and U+00A0 are not letters, so the errors are the same
        root = self.folder()
        (root / "bom.yus").write_bytes(b"\xef\xbb\xbflet a = 1\n")
        (root / "main.yus").write_text('import "bom.yus" as bom\nlet b = 1\n', encoding="utf-8")
        (root / "nbsp.yus").write_text("let a = 1\u00a0\n", encoding="utf-8")
        (root / "word.yus").write_text("let caf\u00e9 = 1\nlet \u0436\u0436 = \u0663\n", encoding="utf-8")
        self.compare(root / "main.yus", "module with a byte order mark")
        self.compare(root / "nbsp.yus", "trailing no-break space", lint=True)
        self.compare(root / "word.yus", "non-ASCII letters and digits", lint=True)

    def test_a_null_byte_in_an_import_path(self):
        root = self.folder()
        write_tree(root, {"main.yus": 'import "a\\x00b.yus" as a\nimport "x/\\x00.yus" as b\nimport "ok.yus" as ok\n', "ok.yus": "let a = 1\n"})
        want = reference_file(root / "main.yus", True)
        got = self.run_analyzer(root / "main.yus", True)
        # CPython 3.13 says "lstat: embedded null character in path", older versions "embedded null byte"
        normal = lambda issues: [[c, m.replace("embedded null byte", "lstat: embedded null character in path"), l, k] for c, m, l, k in issues]
        self.assertEqual(normal(got), normal(want))
        self.assertEqual([i[0] for i in want], ["E210", "E210"])

    def test_invalid_utf8_messages_match_python_decoder(self):
        pool = [0x41, 0x0a, 0x80, 0xbf, 0xc0, 0xc2, 0xe0, 0xe2, 0xed, 0xf0, 0xf4, 0xf5, 0xa0, 0x90, 0x8f, 0x9f, 0x82, 0xac, 0xc3, 0xa9, 0xff]
        rng = random.Random(4242)
        samples = []
        while len(samples) < 200:
            data = bytes(rng.choice(pool) for _ in range(rng.randint(1, 7)))
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                samples.append(data)
        for start in range(0, len(samples), 100):
            root = self.folder()
            files = {f"m{i}.yus": data for i, data in enumerate(samples[start:start + 100])}
            files["main.yus"] = "".join(f'import "m{i}.yus" as m{i}\n' for i in range(len(files)))
            write_tree(root, files)
            want = self.compare(root / "main.yus", f"utf-8 samples {start}")
            self.assertEqual(len(want), len(files) - 1)
            self.assertTrue(all("codec can't decode" in i[1] for i in want))

    # ---- E210 / E211 --------------------------------------------------------------------------------------------------------
    @unittest.skipUnless(sys.version_info >= (3, 13), "the reference path handling of drive-letter imports differs before CPython 3.13; the YumiScript port follows 3.13")
    def test_backslash_and_drive_imports_match_the_reference(self):
        root = self.folder()
        write_tree(root, DRIVE_FIXTURE)
        self.compare(root / "main.yus", "backslash and drive")

    def test_module_fixtures_report_the_same_issues(self):
        codes = set()
        reasons = set()
        for name, files in MODULE_FIXTURES.items():
            with self.subTest(name):
                root = self.folder()
                write_tree(root, files)
                want = self.compare(root / "main.yus", name)
                codes |= {issue[0] for issue in want}
                reasons |= {issue[1] for issue in want if issue[0] == "E210"}
        self.assertTrue({"E210", "E211", "E201", "E203", "E101", "E001"} <= codes, codes)
        for part in ("not a regular file", "expected a relative", "exceeds analysis limit", "codec can't decode byte 0xff in position 10: invalid start byte",
                     "unexpected end of data", "invalid continuation byte", "invalid start byte", "expected ID, got =", "unexpected character '$'", "expected {, got NL",
                     "yumiscript.toml not found"):
            self.assertTrue(any(part in text for text in reasons), (part, sorted(reasons)))

    def test_imports_are_not_read_without_a_module_path(self):
        root = self.folder()
        write_tree(root, {"main.yus": "import \"gone.yus\" as g\ng.x\ng.f(1)\n", "lib.yus": "let a = 1\n"})
        self.assertEqual(self.compare(root / "main.yus", "no imports", imports=False), [])
        self.assertTrue(self.compare(root / "main.yus", "imports", imports=True))

    def test_the_module_limit_of_128_files(self):
        root = self.folder()
        count = 130
        for i in range(count):
            (root / f"m{i}.yus").write_text(f"let v{i} = {i}\n")
        imports = "".join(f"import \"m{i}.yus\" as m{i}\n" for i in range(count))
        imports += "import \"m0.yus\" as again\nimport \"m127.yus\" as last_cached\nimport \"m128.yus\" as over\n"
        (root / "main.yus").write_text(imports)
        want = self.compare(root / "main.yus", "128 modules")
        self.assertEqual(sum(1 for i in want if "module analysis limit exceeded" in i[1]), 3)

    def test_failed_imports_are_not_cached_and_do_not_use_up_the_limit(self):
        root = self.folder()
        (root / "ok.yus").write_text("let a = 1\n")
        body = "".join(f"import \"gone{i}.yus\" as g{i}\n" for i in range(140)) + "import \"ok.yus\" as ok\nok.a\nok.b\n"
        (root / "main.yus").write_text(body)
        want = self.compare(root / "main.yus", "failures")
        self.assertEqual(len(want), 141)

    def test_generated_modules_and_callers(self):
        types = [None, "int", "str", "bool", "float", "any", "int | null", "list[int]", "map[str, int]", "tuple[int]", "set[str]"]
        literals = ["1", "2.5", "'s'", "true", "null", "[1]", "['a']", "{'a': 1}", "(1, 2)", "{1}", "-3", "1 + 2", "'a' + 'b'", "x", "not true", "[1, 'a']"]
        flagged = 0
        for seed in range(60):
            rng = random.Random(7000 + seed)
            lines = []
            functions = []
            for i in range(rng.randint(1, 5)):
                params = []
                seen_default = False
                for j in range(rng.randint(0, 4)):
                    annotation = rng.choice(types)
                    default = seen_default or rng.random() < 0.3
                    seen_default = default
                    params.append(f"p{j}" + (f": {annotation}" if annotation else "") + (f" = {rng.choice(literals[:12])}" if default else ""))
                result = rng.choice(types + [None, None])
                body = "return " + rng.choice(literals[:12]) if result else ""
                lines.append(f"fn f{i}({', '.join(params)})" + (f" -> {result}" if result else "") + " { " + body + " }")
                functions.append((i, len(params)))
            for i in range(rng.randint(0, 3)):
                annotation = rng.choice(types)
                lines.append(f"{rng.choice(['let', 'var'])} v{i}" + (f": {annotation}" if annotation else "") + f" = {rng.choice(literals[:12])}")
            lines.append("let _private = 1")
            calls = ["import \"gen.yus\" as gen"]
            for _ in range(rng.randint(2, 9)):
                kind = rng.random()
                i, arity = rng.choice(functions)
                if kind < 0.6:
                    calls.append(f"gen.f{i}({', '.join(rng.choice(literals) for _ in range(rng.randint(0, arity + 1)))})")
                elif kind < 0.75:
                    calls.append(f"gen.f{i}({', '.join(f'p{rng.randint(0, 4)} = {rng.choice(literals)}' for _ in range(rng.randint(1, 3)))})")
                elif kind < 0.85:
                    calls.append(f"var r{len(calls)}: {rng.choice(types[1:])} = gen.f{i}({', '.join(rng.choice(literals) for _ in range(arity))})")
                elif kind < 0.93:
                    calls.append(f"var w{len(calls)}: {rng.choice(types[1:])} = gen.v{rng.randint(0, 3)}")
                else:
                    calls.append(rng.choice(["gen._private", "gen.zzz", "gen.f99(1)", "gen.v9"]))
            root = self.folder()
            write_tree(root, {"gen.yus": "\n".join(lines) + "\n", "main.yus": "\n".join(calls) + "\n"})
            with self.subTest(seed):
                flagged += bool(self.compare(root / "main.yus", f"seed {seed}"))
        self.assertGreater(flagged, 25)

    def test_bad_inputs_with_imports_and_lint(self):
        root = self.folder()
        (root / "lib.yus").write_text("fn f(a: int) { }\n")
        flagged = 0
        for name, source in list(BAD_SOURCES.items())[:80]:
            path = root / "bad.yus"
            path.write_bytes(('import "lib.yus" as lib\n' + source + "   \n").encode("utf-8"))
            with self.subTest(name):
                want = self.compare(path, name, imports=True, lint=True)
                flagged += any(i[0] == "E001" for i in want)
        self.assertGreater(flagged, 40)

    def test_every_issue_code_of_the_reference_is_covered(self):
        seen = set()
        for name, files in MODULE_FIXTURES.items():
            root = self.folder()
            write_tree(root, files)
            seen |= {i[0] for i in reference_file(root / "main.yus", True, True)}
        for source in CASES.values():
            seen |= {i[0] for i in reference(source)}
        for source in LINT_SOURCES.values():
            seen |= {i.code for i in analyze(source, lint=True).issues}
        self.assertEqual(seen, {"E001", "E101", "E102", "E103", "E104", "E107", "E201", "E203", "E210", "E211", "W301"})

    # ---- packages (import pkg.NAME) -------------------------------------------------------------------------------------------
    def project(self, root, name="demo"):
        return ypm.initialize(root / name, name)

    def package(self, root, name, text, version="1.0.0", deps=None):
        folder = ypm.initialize(root / f"{name}-src", name)
        info = ypm.manifest(folder)
        info["package"]["version"] = version
        info["dependencies"] = deps or {}
        (folder / "yumiscript.toml").write_text(ypm.manifest_text(info), encoding="utf-8")
        (folder / "src/main.yus").write_text(text, encoding="utf-8")
        return folder

    def add(self, project, dependency, folder):
        out = io.StringIO()
        old = Path.cwd()
        try:
            os.chdir(project)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                status = ypm.dispatch(["add", dependency, "--path", str(folder), "--registry", str(project.parent / "registry")])
        finally:
            os.chdir(old)
        self.assertEqual(status, 0, out.getvalue())

    def test_package_imports(self):
        root = self.folder()
        project = self.project(root)
        math = self.package(root, "mathbox", "let number = 42\nfn double(x: int) -> int { return x * 2 }\nfn _private() { }\nlet label: str = 'm'\n")
        self.add(project, "mathbox", math)
        main = project / "src/main.yus"
        main.write_text("import pkg.mathbox as m\nlet a = m.number\nm.double(1)\nm.double('x')\nm.double()\nm.nothing\nm._private()\nvar s: int = m.label\n"
                        "import pkg.other as o\nimport pkg.Bad as b\nimport pkg.mathbox as again\nagain.double(2, 3)\n", encoding="utf-8")
        want = self.compare(main, "installed package")
        messages = [i[1] for i in want]
        for part in ("undeclared dependency: other", "invalid package name: 'Bad'", "unknown public module member: nothing"):
            self.assertTrue(any(part in m for m in messages), (part, messages))

    def test_package_import_failures_in_order(self):
        root = self.folder()
        loose = root / "loose"
        loose.mkdir()
        (loose / "main.yus").write_text("import pkg.mathbox as m\nm.x\n")
        self.assertTrue(any("yumiscript.toml not found" in i[1] for i in self.compare(loose / "main.yus", "no project")))
        project = self.project(root)
        main = project / "src/main.yus"
        main.write_text("import pkg.mathbox as m\n")
        self.assertTrue(any("expected regular file" in i[1] for i in self.compare(main, "lock missing")))
        shutil.rmtree(project / ".yumiscript")
        self.assertTrue(any("packages not installed" in i[1] for i in self.compare(main, "not installed")))
        math = self.package(root, "mathbox", "let number = 42\n")
        project2 = self.project(root, "demo2")
        self.add(project2, "mathbox", math)
        main2 = project2 / "src/main.yus"
        main2.write_text("import pkg.mathbox as m\nm.number\n")
        self.assertEqual(self.compare(main2, "installed"), [])
        manifest = (project2 / "yumiscript.toml").read_text()
        (project2 / "yumiscript.toml").write_text(manifest.replace("0.1.0", "0.2.0"))
        self.assertTrue(any("manifest changed" in i[1] for i in self.compare(main2, "manifest changed")))
        (project2 / "yumiscript.toml").write_text(manifest)
        self.assertEqual(self.compare(main2, "manifest restored"), [])
        lock = (project2 / "yumiscript.lock").read_text()
        for label, text in {"empty lock": "", "bad json": "{bad", "not a dict": "[]", "format": '{"format": 2}', "digest": '{"format": 1, "manifest": "zz", "packages": {}}',
                            "lock string": '"x"', "truncated": lock[:20]}.items():
            (project2 / "yumiscript.lock").write_text(text)
            self.assertTrue(self.compare(main2, "lock: " + label))
        (project2 / "yumiscript.lock").write_text(lock)
        manifests = {"empty": "", "syntax": "name = demo\n", "section": "[other]\n", "duplicate section": "[package]\n[package]\n", "duplicate key": "[package]\nname = 'a'\nname = 'b'\n",
                     "key outside": "name = 'a'\n", "missing parts": "[package]\nname = 'a'\n", "bad name": "[package]\nname = 'A'\nversion = '1.0.0'\nentry = 'src/main.yus'\n",
                     "bad version": "[package]\nname = 'a'\nversion = '1.0'\nentry = 'src/main.yus'\n", "bad entry": "[package]\nname = 'a'\nversion = '1.0.0'\nentry = 'main.yus'\n",
                     "bad escape": '[package]\nname = "a\\q"\nversion = "1.0.0"\nentry = "src/main.yus"\n', "bad spec": "[package]\nname = 'a'\nversion = '1.0.0'\nentry = 'src/main.yus'\n[dependencies]\nx = '^1'\n",
                     "comment and spaces": "# c\n[package] # p\nname = 'a' # x\n  version =  '1.0.0'\nentry='src/main.yus'\n[dependencies]\n", "header junk": "[package] x\n"}
        for label, text in manifests.items():
            (project2 / "yumiscript.toml").write_text(text)
            self.assertTrue(self.compare(main2, "manifest: " + label))
        (project2 / "yumiscript.toml").write_bytes(b"\xff\xfe[package]")
        self.assertTrue(self.compare(main2, "manifest: binary"))
        (project2 / "yumiscript.toml").write_text(manifest)

    def test_installed_package_importing_another_package(self):
        root = self.folder()
        project = self.project(root)
        inner = self.package(root, "inner", "let deep = 1\nfn call(a: int) { }\n")
        outer = self.package(root, "outer", "import pkg.inner as inner\nlet shallow = inner.deep\ninner.call('x')\ninner.nope\n", deps={"inner": "path:../inner-src"})
        self.add(project, "outer", outer)
        main = project / "src/main.yus"
        main.write_text("import pkg.outer as outer\nouter.shallow\nimport pkg.inner as inner\nouter.inner.deep\n")
        self.compare(main, "project importing outer")
        stored = sorted((project / ".yumiscript/packages").iterdir())
        self.assertGreaterEqual(len(stored), 1)
        for folder in stored:
            self.compare(folder / "src/main.yus", f"inside the store {folder.name[:8]}")
        (stored[0] / "src/extra.yus").write_text("import pkg.zzz as z\n")
        self.compare(stored[0] / "src/extra.yus", "caller in the store, undeclared")

    # ---- lint --------------------------------------------------------------------------------------------------------------------------
    def test_lint_warnings(self):
        flagged = 0
        for name, source in LINT_SOURCES.items():
            root = self.folder()
            path = root / "input.yus"
            path.write_bytes(source.encode("utf-8"))
            with self.subTest(name):
                want = self.compare(path, name, imports=False, lint=True)
                flagged += any(i[0] == "W301" for i in want)
                plain = self.compare(path, name + " (lint off)", imports=False, lint=False)
                self.assertFalse(any(i[0] == "W301" for i in plain))
        self.assertGreater(flagged, 10)

    def test_lint_is_added_after_the_analysis_issues(self):
        root = self.folder()
        path = root / "input.yus"
        path.write_text("let a = 1 \na = 2\nlet b: int = 'x' \n")
        want = self.compare(path, "order", imports=False, lint=True)
        self.assertEqual([i[0] for i in want], ["E102", "E201", "W301", "W301"])

    # ---- whole trees, templates ----------------------------------------------------------------------------------------------------
    def test_the_whole_project_tree_with_imports_and_lint(self):
        files = sorted(p for p in ROOT.rglob("*") if p.suffix == ".yus" and not {"vendor", "target", "build", "__pycache__"} & set(p.parts))
        self.assertGreater(len(files), 60)
        names = {p.relative_to(ROOT).parts[0] for p in files}
        self.assertTrue({"selfhost", "examples", "tests"} <= names, names)
        with_imports = 0
        for path in files:
            with self.subTest(str(path.relative_to(ROOT))):
                self.compare(path, str(path), imports=True, lint=True)
                with_imports += "import" in path.read_text(encoding="utf-8")
        self.assertGreater(with_imports, 30)

    def test_every_template_project(self):
        from test_workflow import cli
        count = 0
        for name in ypm.TEMPLATES:
            root = self.folder()
            made = cli("init", name, "--template", name, cwd=root, ok=False)
            if made.returncode:
                continue
            for path in sorted((root / name).rglob("*.yus")):
                if ".yumiscript" in path.parts:
                    continue
                count += 1
                with self.subTest(f"{name}/{path.name}"):
                    self.compare(path, str(path), imports=True, lint=True)
        self.assertGreater(count, 15)

    def test_the_analyzer_sources_analyse_themselves_identically(self):
        stems = ["analyzer", "analyzer_modules", "analyzer_packages", "analyzer_text", "analyze_main", "values", "lexer", "parser", "compiler", "yumic"]
        for stem in stems:
            with self.subTest(stem):
                want = self.compare(source_file(stem), stem, imports=True, lint=True)
                self.assertEqual(want, [], stem)

    # ---- yumic check -----------------------------------------------------------------------------------------------------------
    def build_yumic(self):
        if not hasattr(type(self), "yumic"):
            out = self.base / "yumic"
            built = subprocess.run([str(self.yus), "build", str(source_file("yumic")), "-o", str(out)], capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr)
            type(self).yumic = out
        return self.yumic

    def yumic_check(self, *args, cwd=None):
        return subprocess.run([str(self.build_yumic()), "check", *map(str, args)], capture_output=True, text=True, encoding="utf-8", env=EMPTY_ENV, cwd=cwd, timeout=600)

    @staticmethod
    def printed(path, imports=True, lint=False):
        return "".join(f"{path}:{i[2]}:{i[3]}: {i[0]} {i[1]}\n" for i in reference_file(path, imports, lint))

    def test_yumic_check_prints_what_the_reference_prints_and_exits_with_the_documented_codes(self):
        root = self.folder()
        write_tree(root, {"lib.yus": "fn add(a: int) { }\nlet x = 1 \n", "clean.yus": "let a = 1\n", "bad.yus": "import \"lib.yus\" as lib\nlib.add('x')\nlib.nope\nimport \"gone.yus\" as g\nlet s = 1 \n",
                          "syntax.yus": "let = 1\n"})
        clean = self.yumic_check(root / "clean.yus")
        self.assertEqual((clean.returncode, clean.stdout), (0, ""))
        for name, lint in (("bad.yus", False), ("bad.yus", True), ("lib.yus", True), ("lib.yus", False), ("syntax.yus", False)):
            path = root / name
            done = self.yumic_check(*(["--lint"] if lint else []), path)
            want = self.printed(path, True, lint)
            self.assertEqual(done.stdout, want, (name, lint))
            self.assertEqual(done.returncode, 1 if want else 0, (name, lint))
        several = self.yumic_check(root / "clean.yus", root / "bad.yus", root / "syntax.yus")
        self.assertEqual(several.returncode, 1)
        self.assertEqual(several.stdout, self.printed(root / "bad.yus") + self.printed(root / "syntax.yus"))
        self.assertEqual(self.yumic_check().returncode, 2)
        self.assertEqual(self.yumic_check("--lint").returncode, 2)
        self.assertEqual(self.yumic_check("--nonsense", root / "clean.yus").returncode, 2)
        missing = self.yumic_check(root / "missing.yus")
        self.assertEqual(missing.returncode, 3)
        self.assertIn("cannot read", missing.stdout)

    def test_yumic_check_resolves_imports_next_to_the_checked_file_not_the_working_directory(self):
        root = self.folder()
        write_tree(root, {"sub/lib.yus": "fn f(a: int) { }\n", "sub/main.yus": "import \"lib.yus\" as lib\nlib.f('x')\n", "elsewhere/keep": ""})
        path = root / "sub/main.yus"
        done = self.yumic_check(path, cwd=root / "elsewhere")
        self.assertEqual(done.stdout, self.printed(path))
        self.assertEqual(done.returncode, 1)


if __name__ == "__main__":
    unittest.main()
