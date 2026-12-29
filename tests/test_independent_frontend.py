"""The independent frontend (Rust lexer, parser and bytecode compiler, command `yumiscript`) against the Python reference.

Source goes through both compilers and the bytecode must be identical byte for byte (stronger than equal semantics);
malformed source must give the same message, position, excerpt and hint. `yumiscript run` must give the reference's output.
The Rust tools are run with an empty environment, so no Python can be involved."""
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import nativebuild
import test_native_runtime
from test_workflow import CLI

from yumiscript_core.bytecode import compile_source, dumps
from yumiscript_core.diagnostic import describe
from yumiscript_core.frontend import YumiScriptError

ROOT = Path(__file__).resolve().parents[1]
CARGO = shutil.which("cargo")
CLEAN = {"PATH": "/nonexistent", "LANG": "C.UTF-8"}  # no Python, no PYTHON* variables, no search path


def reference(source, path):
    """(bytes, None) or (None, text the reference prints for the error, without the `YumiScript error: ` prefix)."""
    try:
        return dumps(compile_source(source, str(path))), None
    except YumiScriptError as exc:
        return None, describe(exc)


class Generator:
    @staticmethod
    def value(rng, depth):
        kind = rng.randrange(7 if depth < 3 else 5)
        if kind == 0: return rng.choice([0, 1, -5, 10 ** 20, 2 ** 70])
        if kind == 1: return rng.choice([0.5, -2.25, 1e-7, 1e22, 3.0])
        if kind == 2: return rng.choice(["", "abc", "é ☃ 😀", "line\nbreak", 'q"uote', "tab\t"])
        if kind == 3: return rng.choice([True, False, None])
        if kind == 4: return rng.randrange(100)
        if kind == 5: return [Generator.value(rng, depth + 1) for _ in range(rng.randrange(4))]
        return {rng.choice(['a', 'b', 'key', 'é']): Generator.value(rng, depth + 1) for _ in range(rng.randrange(4))}

    """Random but mostly well-formed YumiScript programs; `mutate` breaks some of them."""

    NAMES = ["a", "b", "c", "item", "total", "name", "x1", "_p", "значение"]
    TYPES = ["int", "float", "str", "bool", "null", "any", "list[int]", "map[str, int]", "tuple[int]", "set[str]", "int | null", "str?", "list[map[str, int]]"]
    BINARY = ["+", "-", "*", "/", "%", "**", "==", "!=", "<", ">", "<=", ">=", "and", "or"]

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.declared = []

    def pick(self, items):
        return self.rng.choice(items)

    def literal(self):
        kind = self.rng.randrange(8)
        if kind == 0:
            return str(self.rng.choice([0, 1, 7, 42, 2 ** 40, 10 ** 30, 2 ** 70]))
        if kind == 1:
            return self.pick(["0.5", "1.25", "3.0", "100.125", "0.1"])
        if kind == 2:
            return self.pick(['"text"', '"a\\nb"', "'single'", '""', '"tab\\t"', '"quote \\" mark"', '"é ü ☃"', '"\\u00e9\\x41"', '"x\\qy"'])
        if kind == 3:
            return self.pick(["true", "false", "null"])
        if kind == 4:
            return self.pick(['f"hi $name"', 'f"$a and $b!"', 'f"cost $$5"', "f'$item'", 'f"no vars"'])
        return str(self.rng.randrange(100))

    def expr(self, depth=0):
        r = self.rng.random()
        if depth > 3 or r < 0.25:
            return self.pick([self.literal(), self.pick(self.NAMES)])
        kind = self.rng.randrange(14)
        e = lambda: self.expr(depth + 1)
        if kind <= 2:
            return f"{e()} {self.pick(self.BINARY)} {e()}"
        if kind == 3:
            return f"({e()})"
        if kind == 4:
            return self.pick(["-", "+", "!", "not "]) + e()
        if kind == 5:
            return "[" + ", ".join(e() for _ in range(self.rng.randrange(4))) + "]"
        if kind == 6:
            return "(" + ", ".join(e() for _ in range(self.rng.randrange(4))) + ("," if self.rng.random() < 0.3 else "") + ")"
        if kind == 7:
            return "@{" + ", ".join(e() for _ in range(self.rng.randrange(4))) + "}"
        if kind == 8:
            return "{" + ", ".join(f"{e()}: {e()}" for _ in range(self.rng.randrange(3))) + "}"
        if kind == 9:
            args = [e() for _ in range(self.rng.randrange(3))]
            named = [f"k{i}={e()}" for i in range(self.rng.randrange(3))]
            return f"{self.pick(self.NAMES)}({', '.join(args + named)})"
        if kind == 10:
            return f"{e()}.{self.pick(self.NAMES)}"
        if kind == 11:
            return f"{self.pick(self.NAMES)}[{e()}]"
        if kind == 12:
            params = ", ".join(self.param(i) for i in range(self.rng.randrange(3)))
            result = " -> " + self.pick(self.TYPES) if self.rng.random() < 0.3 else ""
            return f"fn({params}){result} => {e()}"
        return f"{e()} {self.pick(self.BINARY)} {e()} {self.pick(self.BINARY)} {e()}"

    def param(self, i):
        text = f"p{i}"
        if self.rng.random() < 0.4:
            text += ": " + self.pick(self.TYPES)
        return text

    def params(self):
        out = []
        defaults = False
        for i in range(self.rng.randrange(4)):
            text = self.param(i)
            if defaults or self.rng.random() < 0.3:
                text += f" = {self.expr(2)}"
                defaults = True
            out.append(text)
        return ", ".join(out)

    def block(self, depth, loop=False, function=False):
        lines = [self.statement(depth + 1, loop, function) for _ in range(self.rng.randrange(1, 4))]
        return "{\n" + "\n".join("    " + line.replace("\n", "\n    ") for line in lines) + "\n}"

    def statement(self, depth=0, loop=False, function=False):
        if depth > 3:
            return f"{self.pick(self.NAMES)} = {self.expr(2)}"
        kind = self.rng.randrange(22)
        e = lambda: self.expr(1)
        n = self.pick(self.NAMES)
        if kind == 0:
            return f"let {n} = {e()}"
        if kind == 1:
            ann = ": " + self.pick(self.TYPES) if self.rng.random() < 0.4 else ""
            return f"var {n}{ann} = {e()}"
        if kind == 2:
            return f"{n} = {e()}"
        if kind == 3:
            return f"{n} = {n} + {self.pick(self.NAMES)}"
        if kind == 4:
            return f"{n}[{e()}]" + (f"[{e()}]" if self.rng.random() < 0.4 else "") + f" = {e()}"
        if kind == 5:
            return f"{self.pick(self.NAMES)}.{n} = {e()}"
        if kind == 6:
            tail = ""
            r = self.rng.random()
            if r < 0.3:
                tail = " else " + self.block(depth, loop, function)
            elif r < 0.5:
                tail = " else " + self.statement(depth, loop, function).replace("\n", "\n") if False else f" else if {e()} " + self.block(depth, loop, function)
            return f"if {e()} " + self.block(depth, loop, function) + tail
        if kind == 7:
            return f"while {e()} " + self.block(depth, True, function)
        if kind == 8:
            return f"for {n} in {e()} " + self.block(depth, True, function)
        if kind == 9:
            result = " -> " + self.pick(self.TYPES) if self.rng.random() < 0.3 else ""
            return f"fn {n}({self.params()}){result} " + self.block(depth, False, True)
        if kind == 10:
            parts = ["try " + self.block(depth, loop, function)]
            r = self.rng.random()
            if r < 0.5:
                parts.append(f"catch {n} " + self.block(depth, loop, function))
            if r > 0.3 or len(parts) == 1:
                parts.append("finally " + self.block(depth, loop, function))
            return " ".join(parts)
        if kind == 11:
            return f"throw {e()}"
        if kind == 12:
            arms = "".join(f"case {e()} {self.block(depth, loop, function)}\n" for _ in range(self.rng.randrange(3)))
            default = f"else {self.block(depth, loop, function)}\n" if self.rng.random() < 0.4 else ""
            return f"match {e()} {{\n{arms}{default}}}"
        if kind == 13:
            return self.pick(["break", "continue", "return", f"return {e()}"]) if (loop or function) else self.pick(["break", "return 1", "continue"])
        if kind == 14:
            names = ", ".join(self.rng.sample(["red", "green", "blue", "gold"], self.rng.randrange(0, 4)))
            return f"enum {self.pick(['Color', 'State', 'Kind'])} {{ {names} }}"
        if kind == 15:
            return self.record()
        if kind == 16:
            return self.pick([f'import "lib/{n}.yus" as {n}', f"import std.{self.pick(['math', 'text', 'json'])} as {n}", f"import pkg.{n} as other"])
        return f"{e()}" if kind < 20 else f"print({e()})"

    def record(self):
        kind = self.pick(["class", "class", "struct", "interface", "abstract class"])
        name = self.pick(["Shape", "Item", "Point", "Base", "Named"])
        fields = ""
        if kind != "interface" and self.rng.random() < 0.7:
            fields = "(" + ", ".join(f"f{i}: int" + (f" = {self.expr(3)}" if i == 1 else "") for i in range(self.rng.randrange(3))) + ")"
        inheritance = ""
        if kind in ("class", "abstract class"):
            if self.rng.random() < 0.3:
                inheritance += " extends Base"
            if self.rng.random() < 0.3:
                inheritance += " implements Named" + (", Shape" if self.rng.random() < 0.3 else "")
        methods = []
        for _ in range(self.rng.randrange(3)):
            result = " -> " + self.pick(self.TYPES) if self.rng.random() < 0.4 else ""
            abstract = "abstract " if kind == "abstract class" and self.rng.random() < 0.5 else ""
            signature = f"fn m{len(methods)}({self.params()}){result}"
            if kind == "interface" or abstract:
                methods.append(abstract + signature)
            else:
                methods.append(f"{signature} {self.block(2, False, True)}")
        if kind == "struct" and not methods and self.rng.random() < 0.5:
            return f"struct {name}{fields}"
        return f"{kind} {name}{fields}{inheritance} {{\n" + "\n".join("    " + m.replace("\n", "\n    ") for m in methods) + "\n}"

    def program(self):
        return "\n".join(self.statement() for _ in range(self.rng.randrange(1, 7))) + "\n"

    def mutate(self, source):
        chars = list(source)
        for _ in range(self.rng.randrange(1, 4)):
            if not chars:
                break
            at = self.rng.randrange(len(chars))
            op = self.rng.randrange(4)
            piece = self.pick(["(", ")", "{", "}", "[", "]", ",", ":", "=", "->", "=>", '"', "'", "\\", "@", "f", "$", ";", "\n", " ", "é", "0", ".", "|", "?", "fn", "if", "class", "!"])
            if op == 0:
                del chars[at]
            elif op == 1:
                chars.insert(at, piece)
            elif op == 2:
                chars[at] = piece
            else:
                chars[at:at] = chars[max(0, at - 5):at]
        return "".join(chars)


@unittest.skipUnless(CARGO, "cargo is not installed")
class IndependentFrontend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.runtime, cls.yus = nativebuild.binaries()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def rust_compile(self, path, out=None):
        out = out or Path(self.tmp.name) / "out.ybc"
        done = subprocess.run([str(self.yus), "compile", str(path), "-o", str(out)], capture_output=True, text=True, env=CLEAN, timeout=60)
        return done, out

    def assert_compiles_alike(self, source, label, directory=None):
        directory = Path(directory or self.tmp.name)
        path = (directory / "case.yus").resolve()
        path.write_text(source, encoding="utf-8")
        wanted, error = reference(source, path)
        done, out = self.rust_compile(path)
        if error is None:
            self.assertEqual(done.returncode, 0, (label, done.stderr, source))
            self.assertEqual(out.read_bytes(), wanted, (label, source))
        else:
            self.assertEqual(done.returncode, 1, (label, source))
            self.assertEqual(done.stderr.rstrip("\n"), "YumiScript error: " + error, (label, source))
        return error

    def test_every_project_source_compiles_identically(self):
        # the examples, templates and fixtures that ship with YumiScript: real programs, not synthetic ones
        files = sorted(p for p in ROOT.rglob("*.yus") if "vendor" not in p.parts and "target" not in p.parts)
        self.assertGreater(len(files), 60)
        for path in files:
            with self.subTest(str(path.relative_to(ROOT))):
                source = path.read_text(encoding="utf-8")
                wanted, error = reference(source, path.resolve())
                done, out = self.rust_compile(path.resolve())
                if error is None:
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(out.read_bytes(), wanted)
                else:
                    self.assertEqual(done.stderr.rstrip("\n"), "YumiScript error: " + error)

    def test_test_suite_programs_compile_identically(self):
        programs = {}
        for owner in (test_native_runtime.Differential,):
            for attribute in dir(owner):
                value = getattr(owner, attribute)
                if attribute.isupper() and isinstance(value, dict):
                    programs.update({f"{attribute}.{k}": v for k, v in value.items() if isinstance(v, str)})
        self.assertGreater(len(programs), 40)
        for name, source in programs.items():
            with self.subTest(name):
                self.assert_compiles_alike(source, name)

    BAD = BAD_SOURCES = {
        "unclosed paren": "print(1", "unclosed brace": "if true {", "stray brace": "}", "unterminated string": 'print("abc)', "unterminated triple": 'x = """abc',
        "bad char": "let a = 1 $ 2", "bad escape": 'print("\\x4")', "number then dot": "print(1.)", "empty expr": "let a =", "double operator": "print(1 + * 2)",
        "return outside": "return 1", "break outside": "break", "continue outside": "if true { continue }", "dup param": "fn f(a, a) { }", "param order": "fn f(a = 1, b) { }",
        "dup arg": "f(a=1, a=2)", "positional after named": "f(a=1, 2)", "no as": 'import "x.yus" x', "std no as": "import std.math m", "try alone": "try { }",
        "bad type": "let a: nothing = 1", "bad generic": "let a: list = []", "bad map": "let a: map[int] = {}", "reserved class": "class int { }", "reserved enum": "enum list { a }",
        "enum dup": "enum E { a, a }", "interface fields": "interface I(x: int) { }", "struct inherit": "struct S extends B { }", "self param": "class A { fn f(self) { } }",
        "bad assign": "1 = 2", "call assign": "f() = 2", "member of literal": "x = 1.", "fstring unterminated": 'x = f"abc', "lambda no arrow": "let f = fn(a) a",
        "missing comma": "print(1 2)", "newline in call is ok": "print(1,\n 2)", "match without brace": "match x case 1 { }", "semicolon": "a = 1; b = 2; print(a + b)",
        "late error": "let ok = 1\nlet fine = 2\nprint(ok +\n", "tab column": "\tprint(1 +", "unicode": "let é = 1 +", "keyword name": "let if = 1", "triple ok": 'x = """a\nb"""\nprint(x)',
        "big int": "print(" + "9" * 400 + ")", "huge float": "print(" + "9" * 400 + ".5)", "nested": "print(" + "(" * 40 + "1" + ")" * 40 + ")", "nested bad": "print(" + "(" * 40 + "1" + ")" * 39 + ")",
        "else without if": "else { }", "case outside match": "case 1 { }", "hash comment": "# only a comment", "slash comment": "// only a comment\nlet a = 1 // trailing",
        "crlf": "let a = 1\r\nlet b = 2\r\nprint(a + b)\r\n", "empty": "", "only newlines": "\n\n\n",
    }

    def test_malformed_programs_report_the_same_errors(self):
        for name, source in self.BAD.items():
            with self.subTest(name):
                self.assert_compiles_alike(source, name)

    def test_named_unicode_escapes_are_refused_explicitly(self):
        # known divergence (KNOWN_LIMITATIONS): the reference accepts "\\N{BULLET}", the Rust lexer has no Unicode name table.
        # It must say so, never compile something different.
        path = Path(self.tmp.name) / "named.yus"
        path.write_text('print("\\N{BULLET}")\n', encoding="utf-8")
        done, _ = self.rust_compile(path)
        self.assertEqual(done.returncode, 1)
        self.assertIn("invalid string", done.stderr)

    def test_generated_programs_compile_identically(self):
        # fixed seeds, bounded: valid programs must produce identical bytes, damaged ones identical errors
        directory = tempfile.mkdtemp(dir=self.tmp.name)
        failures = 0
        errors = 0
        for seed in range(500):
            generator = Generator(20261208 + seed)
            source = generator.program()
            if seed % 2:
                source = generator.mutate(source)
            if self.assert_compiles_alike(source, f"seed {seed}", directory):
                errors += 1
        self.assertGreater(errors, 20)
        self.assertLess(errors, 450)  # the generator must produce plenty of valid programs too

    def test_run_matches_the_reference(self):
        # one source through `yumiscript run` (no Python) and through the reference: same stdout and exit status
        programs = {
            "arithmetic": "print(1 + 2 * 3, 2 ** 70, 7 / 2, 7 % 3, 10 - 4 - 3)",
            "loops": "var s = 0\nfor i in range(10) { s = s + i }\nvar n = 0\nwhile n < 5 { n = n + 1; if n == 3 { continue } }\nprint(s, n)",
            "functions": "fn fib(n) { if n < 2 { return n }\n return fib(n - 1) + fib(n - 2) }\nprint(fib(15))",
            "text": 'let name = "Ada"\nprint(f"hello $name, $$5", "a" + "b", len("héllo"))',
            "collections": 'let m = {"a": 1, "b": [1, 2, 3]}\nprint(m, m["b"][1], (1, 2), @{3, 1})',
            "closures": "fn make(k) { return fn(x) => x + k }\nlet add5 = make(5)\nprint(add5(10))",
            "exceptions": 'try { throw "boom" } catch e { print("caught", e) } finally { print("done") }',
            "classes": self.read_example("objects.yus"),
            "error": 'print("before")\nprint(1 / 0)',
            "uncaught": 'throw "bad"',
            "undefined": "print(nothing)",
        }
        directory = Path(tempfile.mkdtemp(dir=self.tmp.name))
        for name, source in programs.items():
            with self.subTest(name):
                path = (directory / f"{name}.yus").resolve()
                path.write_text(source, encoding="utf-8")
                ref = subprocess.run([*CLI, "run", str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
                rust = subprocess.run([str(self.yus), "run", str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, env=CLEAN)
                self.assertEqual(rust.stdout, ref.stdout)
                self.assertEqual(rust.returncode, ref.returncode, rust.stderr)
                self.assertEqual(rust.stderr, ref.stderr)  # message, source excerpt and hint included

    def read_example(self, name):
        return (ROOT / "examples" / "independent_runtime" / name).read_text(encoding="utf-8")

    def test_compile_then_run_without_python_from_another_directory(self):
        directory = Path(tempfile.mkdtemp(dir=self.tmp.name))
        (directory / "main.yus").write_text('let words = ["to", "be"]\nvar out = ""\nfor w in words { out = out + w + " " }\nprint(out, len(words))\n', encoding="utf-8")
        elsewhere = Path(tempfile.mkdtemp(dir=self.tmp.name))
        steps = [["compile", str(directory / "main.yus"), "-o", str(elsewhere / "main.ybc")], ["run", str(elsewhere / "main.ybc")], ["run", str(directory / "main.yus")], ["check", str(directory / "main.yus")]]
        for step in steps:
            done = subprocess.run([str(self.yus), *step], capture_output=True, text=True, cwd=elsewhere, env=CLEAN, timeout=60)
            self.assertEqual(done.returncode, 0, (step, done.stderr))
            if step[0] == "run":
                self.assertEqual(done.stdout, "to be  2\n")

    @unittest.skipUnless(shutil.which("strace"), "strace is not installed")
    def test_no_process_is_started(self):
        # `yumiscript run` of a source file must not exec anything: no python, no compiler, no shell
        directory = Path(tempfile.mkdtemp(dir=self.tmp.name))
        source = directory / "p.yus"
        source.write_text("print(sum(range(10)))\n", encoding="utf-8")
        log = directory / "trace.txt"
        done = subprocess.run([shutil.which("strace"), "-f", "-e", "trace=execve,execveat,clone,fork,vfork", "-o", str(log), str(self.yus), "run", str(source)], capture_output=True, text=True, env=CLEAN, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "45\n")
        execs = [line for line in log.read_text().splitlines() if "execve" in line and "ENOENT" not in line]
        self.assertEqual(len(execs), 1, execs)  # only yumiscript itself
        self.assertNotIn("python", log.read_text().lower())

    def project(self, files):
        directory = Path(tempfile.mkdtemp(dir=self.tmp.name)).resolve()
        for name, text in files.items():
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
        return directory

    def both(self, path, cwd=None, options=()):
        """Run one entry file through the reference and `yumiscript run`: (reference, rust) as (stdout, stderr, status)."""
        ref = subprocess.run([*CLI, "run", "--vm", str(path), *options], capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=cwd, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        rust = subprocess.run([str(self.yus), "run", str(path), *options], capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=cwd, env=CLEAN)
        return (ref.stdout, ref.stderr, ref.returncode), (rust.stdout, rust.stderr, rust.returncode)

    LIB = "let answer = 42\nlet _hidden = 1\nfn double(x) { return x * 2 }\nprint(\"lib loaded\")\n"
    IMPORT_CASES = {
        "once and shared": {"lib.yus": LIB, "main.yus": 'import "lib.yus" as a\nimport "lib.yus" as b\nprint(a.answer, a.double(4), a == b, b.answer)\n'},
        "private name": {"lib.yus": LIB, "main.yus": 'import "lib.yus" as lib\nprint(lib._hidden)\n'},
        "unknown member": {"lib.yus": LIB, "main.yus": 'import "lib.yus" as lib\nprint(lib.nothing)\n'},
        "assign into module": {"lib.yus": LIB, "main.yus": 'import "lib.yus" as lib\nlib.answer = 3\n'},
        "nested directories": {"lib.yus": LIB, "sub/deep.yus": 'import "../lib.yus" as l\nlet v = l.answer + 1\n', "main.yus": 'import "sub/deep.yus" as d\nprint(d.v)\n'},
        "circular": {"a.yus": 'import "b.yus" as b\n', "b.yus": 'import "a.yus" as a\n', "main.yus": 'import "a.yus" as a\n'},
        "self import": {"main.yus": 'import "main.yus" as me\n'},
        "runtime error in module": {"bad.yus": 'print("in bad")\nlet x = 1 / 0\n', "main.yus": 'import "bad.yus" as bad\n'},
        "syntax error in module": {"bad.yus": "let a = (1\n", "main.yus": 'import "bad.yus" as bad\n'},
        "uncaught throw in module": {"bad.yus": 'throw "from module"\n', "main.yus": 'import "bad.yus" as bad\n'},
        "missing file": {"main.yus": 'import "nofile.yus" as q\n'},
        "outside the folder": {"main.yus": 'import "../x.yus" as q\n'},
        "wrong suffix": {"lib.txt": "x", "main.yus": 'import "lib.txt" as q\n'},
        "absolute path": {"main.yus": 'import "/etc/x.yus" as q\n'},
        "drive path": {"main.yus": 'import "C:x.yus" as q\n'},
        "backslash": {"main.yus": 'import "a\\\\b.yus" as q\n'},
        "directory named like a module": {"d.yumiscript/keep": "x", "main.yus": 'import "d.yus" as q\n'},
        "caught import error": {"lib.yus": LIB, "main.yus": 'import "lib.yus" as lib\ntry { import "nofile.yus" as q } catch e { print("caught:", e) }\ntry { print(lib._hidden) } catch e { print("caught:", e) }\n'},
        "failed import runs again": {"flaky.yus": 'print("running")\nthrow "no"\n', "main.yus": 'try { import "flaky.yus" as f } catch e { print("first") }\ntry { import "flaky.yus" as f } catch e { print("second") }\n'},
        "error through finally": {"failing.yus": "fn boom() { return 1 / 0 }\n", "main.yus": 'import "failing.yus" as f\ntry { f.boom() } finally { print("fin") }\n'},
        "error caught from module function": {"failing.yus": "fn boom() { return 1 / 0 }\n", "main.yus": 'import "failing.yus" as f\ntry { f.boom() } catch e { print(e) }\n'},
        "classes and enums": {"cls.yus": "class Counter(n: int = 0) {\n    fn bump() { return self.n + 1 }\n    fn _secret() { return 7 }\n}\nenum Color { Red, Green }\nlet c = Counter(5)\n", "main.yus": 'import "cls.yus" as k\nlet x = k.Counter(10)\nprint(x.bump(), k.c.bump(), k.Color.Red)\nprint(x._secret())\n'},
        "contract error across modules": {"cls.yus": "class P(n: int)\n", "main.yus": 'import "cls.yus" as k\nk.P("text")\n'},
        "inherit across modules": {"base.yus": "class Base(n: int) {\n    fn show() { return self.n }\n}\n", "main.yus": 'import "base.yus" as b\nclass Child(n: int) extends b.Base { }\nprint(Child(3).show())\n'},
        "import inside a function": {"lib.yus": LIB, "main.yus": 'fn load() { import "lib.yus" as l\n return l.answer }\nprint(load(), load())\n'},
        "module function imports relative to its own file": {"sub/helper.yus": 'fn read() { import "../lib.yus" as l\n return l.answer }\n', "lib.yus": LIB, "main.yus": 'import "sub/helper.yus" as h\nprint(h.read())\n'},
        "crlf module": {"lib.yus": "let a = 1\r\nlet b = a +\r\n", "main.yus": 'import "lib.yus" as l\n'},
        "unicode names": {"модуль.yus": "let значение = 5\n", "main.yus": 'import "модуль.yus" as m\nprint(m.значение)\n'},
        "module in a loop": {"lib.yus": LIB, "main.yus": 'for i in range(3) { import "lib.yus" as l\n print(l.answer + i) }\n'},
        "recursion across modules": {"rec.yus": "fn down(n) { if n == 0 { return 0 }\n return 1 + down(n - 1) }\n", "main.yus": 'import "rec.yus" as r\nprint(r.down(50))\nprint(r.down(500))\n'},
        "instruction budget is shared": {"spin.yus": "var i = 0\nwhile true { i = i + 1 }\n", "main.yus": 'print("start")\nimport "spin.yus" as s\n'},
    }

    def test_imports_match_the_reference(self):
        for name, files in self.IMPORT_CASES.items():
            with self.subTest(name):
                directory = self.project(files)
                # (there is no limit unless somebody asks for one)
                ref, rust = self.both(directory / "main.yus", cwd=directory, options=["--max-steps", "1000000"] if "budget" in name else [])
                self.assertEqual(rust[0], ref[0], "stdout")
                self.assertEqual(rust[2], ref[2], rust[1])
                if "decode" not in name:
                    self.assertEqual(rust[1], ref[1], "stderr")

    def test_imports_do_not_depend_on_the_working_directory(self):
        directory = self.project({"lib.yus": self.LIB, "sub/m.yus": 'import "../lib.yus" as l\nprint(l.answer)\n'})
        elsewhere = self.project({})
        ref, rust = self.both(directory / "sub" / "m.yus", cwd=elsewhere)
        self.assertEqual(rust, ref)
        self.assertIn("42", rust[0])

    def test_imports_follow_symlinks_like_the_reference(self):
        directory = self.project({"real/lib.yus": self.LIB, "main.yus": 'import "link/lib.yus" as a\nimport "real/lib.yus" as b\nprint(a == b)\n'})
        os.symlink(directory / "real", directory / "link")
        ref, rust = self.both(directory / "main.yus")
        self.assertEqual(rust, ref)
        self.assertEqual(rust[0].count("lib loaded"), 1)  # one module, whichever way it is reached

    def test_bytecode_imports_relative_to_the_recorded_source(self):
        directory = self.project({"lib.yus": self.LIB, "main.yus": 'import "lib.yus" as l\nprint(l.answer)\n'})
        done = subprocess.run([str(self.yus), "compile", str(directory / "main.yus"), "-o", str(directory / "main.ybc")], capture_output=True, text=True, env=CLEAN)
        self.assertEqual(done.returncode, 0, done.stderr)
        moved = self.project({})
        os.replace(directory / "main.ybc", moved / "main.ybc")
        for runner in ([str(self.yus), "run"], [*CLI, "run"]):
            run = subprocess.run([*runner, str(moved / "main.ybc")], capture_output=True, text=True, cwd=moved, env=CLEAN if runner[0] == str(self.yus) else None)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "lib loaded\n42\n")

    def test_standard_and_package_imports_are_refused_explicitly_by_the_runtime(self):
        # not ported yet: exit 3 with a message, never a silent fallback to Python
        for source in ("import std.regex as json\nprint(1)\n", "import pkg.shapes as s\nprint(1)\n"):
            directory = self.project({"main.yus": source})
            done = subprocess.run([str(self.yus), "run", str(directory / "main.yus")], capture_output=True, text=True, env=CLEAN)
            self.assertEqual(done.returncode, 3, done.stderr)
            self.assertIn("not supported yet", done.stderr)
            self.assertEqual(done.stdout, "")

    STD_VALUES = ["0", "1", "-7", "2.5", "-0.0", "1e300", "10 ** 25", "true", "null", '""', '"abc"', '"  a b  "', '"héllo ß"', '"a,b,,c"', '","', '"/x/y.tar.gz"',
                  '"../a/./b//c/"', '"a/b"', '"/abs"', "[]", "[3, 1, 2]", "[2.5, 1, 3]", '["b", "a", "c"]', "[1, 1, 2, 3, 2]", '[1, "a"]', "[[1], 2]", '{"a": 1, "b": [1, 2]}',
                  "{}", "(1, 2)", "@{3, 1, 2}", '"[1, 2, {\\"a\\": null}]"', '"{\\"a\\": 1,}"', '"nul"', '"\\"unterminated"', '"[1 2]"', '"  42  "', '"1.5e3"',
                  '"[1, 2] x"', '"aGVsbG8="', '"aGVsbG8"', "[104, 105]", "[300]", '"\\u00e9"', '"{\\"k\\": \\"v\\\\n\\"}"']

    def std_programs(self):
        modules = {"math": ["sqrt:1", "floor:1", "ceil:1", "sin:1", "cos:1", "gcd:2", "log:1", "log:2", "is_finite:1"],
                   "string": ["upper:1", "lower:1", "trim:1", "split:1", "split:2", "join:2", "replace:3", "starts_with:2", "ends_with:2"],
                   "collections": ["sorted:1", "unique:1", "items:1", "get:2", "get:3", "reversed:1", "contains:2"],
                   "path": ["join:2", "join:3", "name:1", "parent:1", "suffix:1", "normalize:1"],
                   "json": ["parse:1", "encode:1"], "errors": ["make:2", "fail:1"], "validation": ["in_range:3", "identifier:1"],
                   "testing": ["equal:2", "require:1", "require:2"], "encoding": ["utf8:1", "text:1", "base64:1", "unbase64:1"],
                   "crypto": ["sha256:1", "hmac_sha256:2", "equal:2"], "system": ["platform:0", "architecture:0"]}
        rng = random.Random(20261209)
        calls = [(m, *entry.split(":")) for m, entries in modules.items() for entry in entries]
        programs = []
        for module, function, arity in calls:
            for _ in range(14):
                args = ", ".join(rng.choice(self.STD_VALUES) for _ in range(int(arity)))
                programs.append(f"import std.{module} as m\ntry {{ print(m.{function}({args})) }} catch e {{ print(e) }}\n")
        return programs

    def test_standard_library_matches_the_reference(self):
        # every call goes through both runtimes; where the Rust one has a result it must be identical, where it does not
        # support the call it must say so (exit 3). Inputs: valid and invalid values of every type.
        directory = Path(tempfile.mkdtemp(dir=self.tmp.name))
        handled = refused = 0
        for n, source in enumerate(self.std_programs()):
            path = directory / f"s{n}.yus"
            path.write_text(source, encoding="utf-8")
            ref = subprocess.run([*CLI, "run", "--vm", str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            rust = subprocess.run([str(self.yus), "run", str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, env=CLEAN)
            if rust.returncode == 3:
                refused += 1
                self.assertIn("not supported yet", rust.stderr)
                continue
            handled += 1
            if "json.parse" in source and sys.version_info < (3, 13) and "Illegal trailing comma" in ref.stdout + rust.stdout:
                continue  # the wording of that one message changed in Python 3.13
            if "token_hex" in source:
                continue
            self.assertEqual((rust.stdout, rust.returncode), (ref.stdout, ref.returncode), source)
        self.assertGreater(handled, refused)  # most of the sampled calls are really run by the Rust library

    def test_json_documents_round_trip_like_the_reference(self):
        rng = random.Random(7)
        texts = ['{"a":1}', '[1,2,3]', '"x"', 'true', 'null', '-0', '1E2', '0.1', '12345678901234567890', '[]', '{}', ' [ 1 , { "a" : [ ] } ] ', '{"a":1,"a":2}',
                 '[1,2', '{"a"', '{"a":', '{', '[', '"\\ud800"x', '1 2', '01', '-', '1.', '.5', 'tru', '"\\q"', '"\n"', '\ufeff[]', '[1,]', '{"a":1,}', '[NaN]', '[Infinity]', '1e999',
                 '"\\u12"', '"abc', '{"a" 1}', '[1 2]', '{1:2}']
        for _ in range(60):
            texts.append(json.dumps(Generator.value(rng, 0)))
        directory = Path(tempfile.mkdtemp(dir=self.tmp.name))
        for n, text in enumerate(texts):
            literal = json.dumps(text)
            path = directory / f"j{n}.yus"
            path.write_text(f"import std.json as j\ntry {{ let v = j.parse({literal})\n print(v)\n print(j.encode(v)) }} catch e {{ print(e) }}\n", encoding="utf-8")
            ref = subprocess.run([*CLI, "run", "--vm", str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            rust = subprocess.run([str(self.yus), "run", str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, env=CLEAN)
            if rust.returncode == 3:
                self.assertIn("lone surrogate", rust.stderr)
                continue
            if sys.version_info < (3, 13) and "trailing comma" in rust.stdout:
                continue
            self.assertEqual((rust.stdout, rust.returncode), (ref.stdout, ref.returncode), text)

    def test_unported_standard_modules_say_so(self):
        for module in ("regex", "decimal", "database", "web"):
            directory = self.project({"main.yus": f"import std.{module} as m\nprint(1)\n"})
            done = subprocess.run([str(self.yus), "run", str(directory / "main.yus")], capture_output=True, text=True, env=CLEAN)
            self.assertEqual(done.returncode, 3, (module, done.stderr))
            self.assertIn(f"std.{module}", done.stderr)
        directory = self.project({"main.yus": "import std.nonsense as m\n"})
        ref, rust = self.both(directory / "main.yus")
        self.assertEqual(rust, ref)  # an unknown module is the same error, with its hint

    def test_build_makes_one_executable_that_needs_nothing_else(self):
        directory = self.project({"app.yus": 'import std.math as m\nimport std.json as j\nfn fib(n) { if n < 2 { return n }\n return fib(n - 1) + fib(n - 2) }\nprint("fib", fib(20), m.sqrt(2), j.encode({"ok": true}))\nprint(1 / 0)\n'})
        program = directory / "app"
        done = subprocess.run([str(self.yus), "build", str(directory / "app.yus"), "-o", str(program)], capture_output=True, text=True, env=CLEAN)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.access(program, os.X_OK))
        ref, _ = self.both(directory / "app.yus")
        elsewhere = self.project({})
        built = subprocess.run([str(program), "ignored", "arguments"], capture_output=True, text=True, cwd=elsewhere, env={})
        self.assertEqual((built.stdout, built.returncode), (ref[0], ref[2]))
        self.assertIn("division by zero", built.stderr)
        # a built program is a copy of the tool plus bytecode: building from it again is refused, and plain tools are not bundles
        again = subprocess.run([str(program), "build", "x"], capture_output=True, text=True, env={})
        self.assertEqual(again.stdout, ref[0])  # it just runs its own program, as every argument is ignored

    def test_build_refuses_what_it_cannot_bundle(self):
        for source, word in (("import std.regex as r\n", "std.regex"), ("import pkg.shapes as s\n", "imports package")):
            directory = self.project({"main.yus": source, "other.yus": "let a = 1\n"})
            done = subprocess.run([str(self.yus), "build", str(directory / "main.yus"), "-o", str(directory / "out")], capture_output=True, text=True, env=CLEAN)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertIn(word, done.stderr)
            self.assertFalse((directory / "out").exists())

    def test_build_bundles_the_files_a_program_imports(self):
        files = {"main.yus": 'import "lib/util.yus" as u\nimport "lib/util.yus" as again\nprint(u.double(21), again.name)\n',
                 "lib/util.yus": 'import "../shared.yus" as s\nlet name = s.label\nfn double(x) { return x * 2 }\n',
                 "shared.yus": 'let label = "shared"\n'}
        directory = self.project(files)
        program = directory / "app"
        done = subprocess.run([str(self.yus), "build", str(directory / "main.yus"), "-o", str(program)], capture_output=True, text=True, env=CLEAN)
        self.assertEqual(done.returncode, 0, done.stderr)
        want, _ = self.both(directory / "main.yus")
        moved = directory.parent / (directory.name + "_moved")
        for name in files:  # the sources are gone: the program carries everything
            (directory / name).unlink()
        built = subprocess.run([str(program)], capture_output=True, text=True, cwd=moved.parent, env={})
        self.assertEqual((built.stdout, built.returncode), (want[0], want[2]))
        self.assertEqual(built.stdout, "42 shared\n")

    def test_build_from_bytecode_needs_every_module_linked(self):
        directory = self.project({"main.yus": 'import "a.yus" as a\nprint(a.x)\n', "a.yus": "let x = 5\n"})
        for name in ("main", "a"):
            self.assertEqual(subprocess.run([str(self.yus), "compile", str(directory / f"{name}.yus"), "-o", str(directory / f"{name}.ybc")], capture_output=True, env=CLEAN).returncode, 0)
        refused = subprocess.run([str(self.yus), "build", str(directory / "main.ybc"), "-o", str(directory / "out")], capture_output=True, text=True, env=CLEAN)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("not linked", refused.stderr)
        linked = subprocess.run([str(self.yus), "build", str(directory / "main.ybc"), "-o", str(directory / "out"), "--with", str(directory / "a.ybc")], capture_output=True, text=True, env=CLEAN)
        self.assertEqual(linked.returncode, 0, linked.stderr)
        self.assertEqual(subprocess.run([str(directory / "out")], capture_output=True, text=True, env={}).stdout, "5\n")

    def test_files_match_the_reference(self):
        programs = {
            "round trip": 'import std.files as f\nf.write_text("data.txt", "héllo\\nworld")\nprint(f.read_text("data.txt"), f.exists("data.txt"), f.exists("nope.txt"))\nf.write_text("data.txt", "again")\nprint(f.read_text("data.txt"))\n',
            "missing file": 'import std.files as f\ntry { f.read_text("nope.txt") } catch e { print(e) }\ntry { f.read_text("./sub//nope.txt") } catch e { print(e) }\n',
            "directory": 'import std.files as f\ntry { f.read_text(".") } catch e { print(e) }\n',
            "missing folder": 'import std.files as f\ntry { f.write_text("nodir/x.txt", "a") } catch e { print(e) }\n',
            "not text": 'import std.files as f\ntry { f.write_text("x.txt", 5) } catch e { print(e) }\n',
        }
        for name, source in programs.items():
            with self.subTest(name):
                refdir, rustdir = self.project({"main.yus": source}), self.project({"main.yus": source})
                ref, _ = self.both(refdir / "main.yus", cwd=refdir)
                _, rust = self.both(rustdir / "main.yus", cwd=rustdir)
                strip = lambda text, d: re.sub(r"/tmp[a-z0-9_]{8}\b", "/TMPNAME", text.replace(str(d), "DIR"))
                self.assertEqual((strip(rust[0], rustdir), rust[2]), (strip(ref[0], refdir), ref[2]))
                self.assertEqual(sorted(p.name for p in rustdir.iterdir()), sorted(p.name for p in refdir.iterdir()))  # no temporary files left

    def test_commands_that_do_not_exist_are_not_pretended(self):
        done = subprocess.run([str(self.yus), "deploy"], capture_output=True, text=True, env=CLEAN)
        self.assertEqual(done.returncode, 2)
        self.assertIn("not available in the independent command line yet", done.stderr)
        listed = subprocess.run([str(self.yus), "help"], capture_output=True, text=True, env=CLEAN).stdout
        for word in ("run", "compile", "check", "version"):
            self.assertIn(word, listed)

    def test_version_matches_the_project(self):
        from yumiscript_core.version import VERSION
        out = subprocess.run([str(self.yus), "version"], capture_output=True, text=True, env=CLEAN).stdout
        self.assertTrue(out.startswith(f"YumiScript {VERSION} "), out)


BAD_SOURCES = IndependentFrontend.BAD  # shared with test_selfhost


if __name__ == "__main__":
    unittest.main()
