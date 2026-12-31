"""Self-hosting, stage 1: the lexer written in YumiScript (selfhost/lexer.yus) running on the Rust runtime, without Python,
must produce exactly the token stream of the Python reference lexer (yumiscript_core.frontend.lex) for real programs,
malformed programs and generated programs. Python is only the oracle here."""
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

import nativebuild
from test_independent_frontend import BAD_SOURCES, Generator

from yumiscript_core import bytecode
from yumiscript_core.contracts import TypeSpec
from yumiscript_core.frontend import YumiScriptError, Node, Parser, lex

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "selfhost" / "lex_main.yus"
PARSE_DRIVER = ROOT / "selfhost" / "parse_main.yus"
CARGO = shutil.which("cargo")


def rows(tokens):
    """[kind, value, line, col] and, for an f-string with ${...}, its texts and lists of tokens in turn"""
    return [[t.kind, t.value, t.line, t.col] + ([[p if isinstance(p, str) else rows(p) for p in t.parts]] if t.parts else []) for t in tokens]


def oracle(source):
    try:
        return rows(lex(source))
    except YumiScriptError as exc:
        return {"error": {"detail": exc.detail, "line": exc.token.line, "col": exc.token.col}}


@unittest.skipUnless(CARGO, "cargo is not installed")
class SelfHostedLexer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.yus = nativebuild.binaries()[1]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def tokens(self, source):
        path = Path(self.tmp.name) / "input.yus"
        path.write_text(source, encoding="utf-8", newline="")
        env = {"PATH": "/nonexistent", "LANG": "C.UTF-8", "YUMI_LEX_INPUT": str(path)}  # no Python available to it
        done = subprocess.run([str(self.yus), "run", str(DRIVER), "--max-steps", "4000000000"], capture_output=True, text=True, encoding="utf-8", env=env, timeout=300)
        return done

    def check(self, source, label):
        want = oracle(source)
        done = self.tokens(source)
        if done.returncode == 3:
            self.fail(f"{label}: the Rust runtime does not support the lexer: {done.stderr}")
        self.assertEqual(done.returncode, 0, (label, done.stderr))
        got = json.loads(done.stdout)
        if isinstance(got, dict) and isinstance(got["error"], str):
            # a literal such as 1e400-long digits is a float infinity: valid for the lexer, but JSON cannot carry it
            infinite = isinstance(want, list) and any(isinstance(t[1], float) and t[1] in (float("inf"), float("-inf")) for t in want)
            self.assertTrue(infinite and "must be finite" in got["error"], (label, got))
            return "refused"
        if isinstance(got, dict) and got["error"]["detail"].startswith("unsupported"):
            return "refused"  # \N{...} and lone surrogates: documented
        self.assertEqual(got, want, (label, source[:200]))
        return "error" if isinstance(want, dict) else "ok"

    def test_unicode_identifier_classes_and_forbidden_characters(self):
        # no-break space is not a letter; a UTF-8 byte order mark is skipped at the very start only (KL-50), anywhere else it is an error; accented, Cyrillic, CJK letters and non-ASCII digits follow the reference
        for source in ("let a = \u00a0 1\n", "\ufeffprint(1)\n", "\ufeff", "\ufeff\ufeffprint(1)\n", "print(1)\n\ufeff", "\ufeff# c\nlet a = 1 @ 2\n", "\ufeffprint('\ufeff')\n", "let \u00e9 = 1\n", "let \u0436\u0436 = 1\n", "let \u4e2d = 1\n",
                       "let a\u0663 = 1\n", "let \u0663 = 1\n", "let \u2014 = 1\n", "let a\u200b = 1\n", "print('\u00a0')\n", "let a = 1 \u00a0\n"):
            with self.subTest(source=source):
                self.check(source, "unicode classes")

    def test_project_sources_tokenize_identically(self):
        files = sorted(p for p in ROOT.rglob("*.yus") if "vendor" not in p.parts and "target" not in p.parts)
        self.assertGreater(len(files), 60)
        for path in files:
            with self.subTest(str(path.relative_to(ROOT))):
                self.check(path.read_text(encoding="utf-8"), str(path))

    def test_the_lexer_tokenizes_itself(self):
        # the compiler of the future will have to read its own source: its first stage already can
        source = (ROOT / "selfhost" / "lexer.yus").read_text(encoding="utf-8")
        self.assertEqual(self.check(source, "selfhost/lexer.yus"), "ok")

    def test_malformed_and_unusual_sources(self):
        outcomes = [self.check(source, name) for name, source in BAD_SOURCES.items()]
        self.assertIn("error", outcomes)
        self.assertIn("ok", outcomes)

    def test_generated_programs(self):
        outcomes = []
        for seed in range(150):
            generator = Generator(77000 + seed)
            source = generator.program()
            if seed % 2:
                source = generator.mutate(source)
            outcomes.append(self.check(source, f"seed {seed}"))
        self.assertGreater(outcomes.count("ok"), 40)
        self.assertGreater(outcomes.count("error"), 5)

    def test_string_escapes(self):
        literals = [r'"a\nb"', r"'it\'s'", r'"\x41\u00e9\U0001F600"', r'"\101\7\0"', r'"\q\ "', '"""a\\\nb"""', r'"\x4"', r'"\u12"', r'"\U00110000"', r'f"v=\t$x"', '"""x\n"y"\nz"""', r"'''a''b'''", r'"\\"']
        for literal in literals:
            with self.subTest(literal):
                self.check(f"print({literal})\n", literal)

    def test_named_escapes_are_refused_not_guessed(self):
        done = self.tokens('print("\\N{BULLET}")\n')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)["error"]["detail"].startswith("unsupported"))

    def test_runs_without_python(self):
        done = self.tokens("let x = 1\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)[0], ["let", "let", 1, 1])


def dump(value):
    """The reference syntax tree in the plain form the YumiScript parser prints."""
    if isinstance(value, Node):
        return {"node": value.kind, "args": [dump(a) for a in value.args], "line": value.token.line, "col": value.token.col}
    if isinstance(value, TypeSpec):
        return {"type": value.name, "args": [dump(a) for a in value.args]}
    if isinstance(value, dict):
        return {k: dump(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [dump(a) for a in value]
    return value


JSON_DEPTH_LIMIT = 128  # std.json.encode refuses deeper values; the parse driver prints the tree as JSON
# Project files that are not meant to parse: benchmark templates with @N@ placeholders and a deliberately broken module.
INVALID_BY_DESIGN = ("benchmarks/kl/", "selfhost/vm/corpus/lib/broken.yus")
# The two largest sources have else-if ladders deeper than std.json takes, and the parse driver prints its tree as JSON.
STAGE0_DEPTH_LIMITED = ("selfhost/native/codegen.yus", "selfhost/vm/yumiscript_vm.yus")


def json_depth(value):
    if isinstance(value, dict):
        return 1 + max([json_depth(v) for v in value.values()] or [0])
    if isinstance(value, list):
        return 1 + max([json_depth(v) for v in value] or [0])
    return 0


def tree_oracle(source):
    try:
        return dump(Parser(source).program())
    except YumiScriptError as exc:
        return {"error": {"detail": exc.detail, "line": exc.token.line, "col": exc.token.col}}


SYNTAX = {
    "declarations": "let a = 1\nvar b: int = 2 + 3 * 4 ** 2\nlet c: list[int | str] = [1, 'x']\nlet d: map[str, tuple[int]]? = {}\nlet e: set[any] = @{1, 2}\n",
    "functions": "fn f(a: int, b = 2, c: str = 'x') -> int { return a }\nfn g() { }\nlet h = fn(x, y = 1) => x + y\nlet i = fn() -> int => 1\n",
    "calls": "f(1, 2)\nf(a = 1, b = 2)\nf()\nx.y.z(1)[2].w\nf(1,)\n(1)\n(1, 2)\n()\n(1,)\n",
    "control": "if a { b } else if c { d } else { e }\nif a { b }\nwhile x < 3 { break }\nfor i in [1, 2] { continue }\nfn f() { while true { return } }\n",
    "assignment": "x = 1\nx[0] = 1\nx[0][1][2] = 3\nx.y = 4\nx.y.z = 5\n",
    "classes": "class A(x: int, y = 1) extends B implements C, D { fn m(a) -> int { return a }\n fn n() { } }\nabstract class E { abstract fn m()\n fn k() { } }\ninterface I { fn m()\n fn n(a: int) -> str }\nstruct S(a: int, b: str)\nstruct T\nenum Color { Red, Green,\n Blue }\nenum Single { Only }\nlet v: A = A(1)\n",
    "match_try": "match x { case 1 { a }\n case 2 { b }\n else { c } }\nmatch x { }\ntry { a } catch e { b } finally { c }\ntry { a } finally { c }\ntry { a }\ncatch e { b }\nthrow 1\nthrow = 1\nmatch = 2\n",
    "imports": "import 'a.yus' as a\nimport std.json as j\nimport pkg.tool as t\nimport = 1\n",
    "strings": "f'a $x b $$ c $ d $1 $x_1y'\nf\"\"\nf'$a$b'\n'''multi\nline'''\n",
    "operators": "1 or 2 and 3 == 4 != 5 < 6 > 7 <= 8 >= 9 + 10 - 11 * 12 / 13 % 14 ** 2 ** 3\n-x ** 2\nnot a and !b\n+x\n1 + -2\n",
    "layout": "x = [\n1,\n2\n]\nlet m = {'a': 1, 'b': 2,}\nlet n = (\n1,\n2\n)\n;;a;b;\n",
}

ERRORS = {
    "stray close": "}\n", "no newline": "a b\n", "bad expr": "let x = )\n", "eof expr": "let x =", "return outside": "return 1\n",
    "break outside": "break\n", "break in fn in loop": "while true { fn f() { break } }\n", "dup param": "fn f(a, a) { }\n",
    "default order": "fn f(a = 1, b) { }\n", "dup arg": "f(a = 1, a = 2)\n", "positional after named": "f(a = 1, 2)\n",
    "unknown type": "let x: foo = 1\n", "number type": "let x: 5 = 1\n", "eof type": "let x:", "reserved": "class int { }\n",
    "reserved enum": "enum list { A }\n", "dup enum": "enum E { A, A }\n", "self param": "class A { fn m(self) { } }\n",
    "interface fields": "interface I(x: int) { }\n", "struct inherits": "struct S extends B\n", "interface inherits": "interface I extends B { }\n",
    "no handler": "try { a }\n", "bad assign": "f() = 1\n", "assign literal": "1 = 2\n", "missing as": "import 'a'\n",
    "std missing as": "import std.json\n", "unterminated block": "if a { b\n", "bad arity": "let x: list[int, int] = []\n",
    "map arity": "let x: map[int] = 1\n", "lambda no arrow": "let f = fn(x) x\n", "tuple": "let t = (1, 2\n", "lexer error": "let x = $\n",
    "member not name": "a.1\n", "nominal": "class A { }\nlet x: A[int] = 1\n", "nominal ok": "class A { }\nlet x: A = 1\nlet y: A? = null\n",
    "two defaults ok": "fn f(a = 1, b = 2) { }\n", "abstract no class": "abstract fn f() { }\n", "enum bad": "enum E { A B }\n",
}


@unittest.skipUnless(CARGO, "cargo is not installed")
class SelfHostedParser(unittest.TestCase):
    """Stage 2: lexer and parser both written in YumiScript, run by the Rust runtime without Python."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.yus = nativebuild.binaries()[1]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def tree(self, source):
        path = Path(self.tmp.name) / "input.yus"
        path.write_text(source, encoding="utf-8", newline="")
        env = {"PATH": "/nonexistent", "LANG": "C.UTF-8", "YUMI_LEX_INPUT": str(path)}
        return subprocess.run([str(self.yus), "run", str(PARSE_DRIVER), "--max-steps", "20000000000"], capture_output=True, text=True, encoding="utf-8", env=env, timeout=600)

    def check(self, source, label):
        want = tree_oracle(source)
        done = self.tree(source)
        self.assertNotEqual(done.returncode, 3, (label, done.stderr))
        self.assertEqual(done.returncode, 0, (label, done.stderr))
        got = json.loads(done.stdout)
        if isinstance(got, dict) and "error" in got and isinstance(got["error"], str):
            infinite = "must be finite" in got["error"]  # an infinite float literal: valid, but JSON cannot carry it
            too_deep = "JSON nesting exceeds 128" in got["error"] and json_depth(want) > JSON_DEPTH_LIMIT  # std.json.encode limit, documented
            self.assertTrue(infinite or too_deep, (label, got))
            return "refused"
        if isinstance(got, dict) and "error" in got and got["error"]["detail"].startswith("unsupported"):
            return "refused"  # \N{...} and lone surrogates in strings: documented in the lexer
        self.assertEqual(json.dumps(got), json.dumps(want), (label, source[:200]))
        return "error" if isinstance(want, dict) else "ok"

    def test_every_construct_parses_identically(self):
        for name, source in SYNTAX.items():
            with self.subTest(name):
                self.assertEqual(self.check(source, name), "ok")

    def test_every_error_is_the_same_error_at_the_same_place(self):
        outcomes = {}
        for name, source in ERRORS.items():
            with self.subTest(name):
                outcomes[name] = self.check(source, name)
        self.assertGreater(list(outcomes.values()).count("error"), 25)

    def test_project_sources_parse_identically(self):
        files = sorted(p for p in ROOT.rglob("*.yus") if "vendor" not in p.parts and "target" not in p.parts)
        self.assertGreater(len(files), 60)
        for path in files:
            rel = str(path.relative_to(ROOT))
            with self.subTest(rel):
                expected = "error" if rel.startswith(INVALID_BY_DESIGN) else ("refused" if rel in STAGE0_DEPTH_LIMITED else "ok")
                text = path.read_text(encoding="utf-8")
                if rel.startswith("tests/features/") and "// refused: " in text[:200]:
                    # refused by the parser or by the analyzer (tests/features/test_features.py checks the words): both parsers agree, check() sees to that
                    self.assertIn(self.check(text, str(path)), ("ok", "error"))
                    continue
                self.assertEqual(self.check(text, str(path)), expected)

    def test_the_parser_parses_itself(self):
        for name in ("lexer.yus", "parser.yus", "lex_main.yus", "parse_main.yus"):
            with self.subTest(name):
                self.assertEqual(self.check((ROOT / "selfhost" / name).read_text(encoding="utf-8"), name), "ok")

    def test_malformed_and_generated_programs(self):
        outcomes = [self.check(source, name) for name, source in BAD_SOURCES.items()]
        for seed in range(100):
            generator = Generator(88000 + seed)
            source = generator.program()
            if seed % 2:
                source = generator.mutate(source)
            outcomes.append(self.check(source, f"seed {seed}"))
        self.assertGreater(outcomes.count("ok"), 40)
        self.assertGreater(outcomes.count("error"), 10)

    def test_runs_without_python(self):
        done = self.tree("let x = 1\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)[0]["node"], "declare")


def reference_blob(source, name):
    """What the Python reference writes for this source, or its error."""
    try:
        return bytecode.dumps(bytecode.compile_source(source, name))
    except YumiScriptError as exc:
        position = (exc.token.line, exc.token.col) if exc.token else (0, 0)
        return {"error": {"detail": exc.detail, "line": position[0], "col": position[1]}}


SELFHOST_MODULES = ("lexer", "analyzer_std", "partnames", "parser", "values", "compiler", "analyzer", "compile_main", "yumic")
SELFHOST_LIBRARIES = ("lexer", "analyzer_std", "partnames", "parser", "values", "compiler")  # what the Stage 1 compiler program links with (the parser knows the std names: docs/yep/YEP-0013-imports.md)


@unittest.skipUnless(CARGO, "cargo is not installed")
class SelfHostedCompiler(unittest.TestCase):
    """Stage 3 and the bootstrap chain. Stage 0: the Rust tool builds the YumiScript compiler. Stage 1: that compiler compiles
    its own sources. Stage 2: the Stage 1 program (bytecode made by YumiScript, no source on disk) does it again. The three
    outputs must be identical to each other and to what the Python and Rust compilers write."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.yus = nativebuild.binaries()[1]
        # the sources live in a private copy that is deleted before Stage 2 runs
        cls.sources = cls.root / "selfhost"
        shutil.copytree(ROOT / "selfhost", cls.sources)
        cls.stage0 = cls.root / "stage0"
        cls.run_tool([cls.yus, "build", cls.sources / "compile_main.yus", "-o", cls.stage0])
        cls.stage1 = cls.compile_all(cls.stage0, cls.root / "s1")
        cls.link1 = cls.root / "yumic1"
        cls.run_tool([cls.yus, "build", cls.stage1["compile_main"], "-o", cls.link1] + [a for n in SELFHOST_LIBRARIES for a in ("--with", cls.stage1[n])])
        shutil.rmtree(cls.sources)  # from here on the compiler exists only as bytecode inside the program
        cls.stage2 = cls.compile_all(cls.link1, cls.root / "s2", cls.sources_copy())

    @classmethod
    def sources_copy(cls):
        return ROOT / "selfhost"

    @classmethod
    def run_tool(cls, command):
        done = subprocess.run([str(c) for c in command], capture_output=True, text=True, env=cls_env(), timeout=900)
        assert done.returncode == 0, (command, done.stderr)
        return done

    @classmethod
    def compile_all(cls, program, out, sources=None):
        out.mkdir()
        sources = sources or cls.sources
        made = {}
        for name in SELFHOST_MODULES:
            made[name] = out / f"{name}.ybc"
            env = {**cls_env(), "YUMI_SOURCE": str(sources / f"{name}.yus"), "YUMI_OUTPUT": str(made[name]), "YUMI_SOURCE_NAME": str(ROOT / "selfhost" / f"{name}.yus")}
            done = subprocess.run([str(program)], capture_output=True, text=True, env=env, timeout=900)
            assert done.stdout.strip() == "ok", (name, done.stdout, done.stderr)
        return made

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_chain_reaches_a_fixed_point_identical_to_the_references(self):
        for name in SELFHOST_MODULES:
            with self.subTest(name):
                source = (ROOT / "selfhost" / f"{name}.yus").read_text(encoding="utf-8")
                want = reference_blob(source, str(ROOT / "selfhost" / f"{name}.yus"))
                self.assertEqual(self.stage1[name].read_bytes(), want, "stage 1 differs from the Python compiler")
                self.assertEqual(self.stage2[name].read_bytes(), want, "stage 2 differs from the Python compiler")
                rust = self.root / f"rust_{name}.ybc"
                self.run_tool([self.yus, "compile", ROOT / "selfhost" / f"{name}.yus", "-o", rust])
                self.assertEqual(rust.read_bytes(), want, "the Rust compiler differs")

    def test_stage_two_ran_without_sources_and_without_python(self):
        self.assertFalse(self.sources.exists())
        self.assertTrue(self.link1.exists())
        self.assertGreater(len(self.stage2), 3)

    def compile_with(self, program, source, name):
        path = self.root / "input.yus"
        path.write_text(source, encoding="utf-8", newline="")
        output = self.root / "output.ybc"
        output.unlink(missing_ok=True)
        env = {**cls_env(), "YUMI_SOURCE": str(path), "YUMI_OUTPUT": str(output), "YUMI_SOURCE_NAME": name}
        done = subprocess.run([str(program)], capture_output=True, text=True, encoding="utf-8", env=env, timeout=900)
        self.assertEqual(done.returncode, 0, done.stderr)
        if done.stdout.strip() == "ok":
            return output.read_bytes()
        return json.loads(done.stdout)

    def check(self, source, label):
        want = reference_blob(source, "/virtual/input.yus")
        got = self.compile_with(self.link1, source, "/virtual/input.yus")
        if isinstance(got, dict) and isinstance(got["error"], str):
            self.assertIn("must be finite", got["error"], (label, got))  # an infinite float literal that JSON cannot carry
            return "refused"
        if isinstance(got, dict) and got["error"]["detail"].startswith("unsupported"):
            return "refused"
        self.assertEqual(got, want, (label, source[:200]))
        return "error" if isinstance(want, dict) else "ok"

    def test_every_construct_compiles_identically(self):
        for name, source in SYNTAX.items():
            with self.subTest(name):
                self.assertEqual(self.check(source, name), "ok")

    def test_every_error_is_the_same_error(self):
        outcomes = {}
        for name, source in ERRORS.items():
            with self.subTest(name):
                outcomes[name] = self.check(source, name)
        self.assertGreater(list(outcomes.values()).count("error"), 25)

    def test_project_sources_compile_identically(self):
        files = sorted(p for p in ROOT.rglob("*.yus") if "vendor" not in p.parts and "target" not in p.parts)
        self.assertGreater(len(files), 60)
        for path in files:
            rel = str(path.relative_to(ROOT))
            with self.subTest(rel):
                source = path.read_text(encoding="utf-8")
                got = self.compile_with(self.link1, source, str(path))
                want = reference_blob(source, str(path))
                self.assertEqual(got, want, str(path))

    def test_malformed_and_generated_programs(self):
        outcomes = [self.check(source, name) for name, source in BAD_SOURCES.items()]
        for seed in range(100):
            generator = Generator(99000 + seed)
            source = generator.program()
            if seed % 2:
                source = generator.mutate(source)
            outcomes.append(self.check(source, f"seed {seed}"))
        self.assertGreater(outcomes.count("ok"), 40)
        self.assertGreater(outcomes.count("error"), 10)

    def test_arithmetic_folding_and_huge_literals(self):
        big = "9" * 60
        samples = ["print(1 + 2 * 3 - 4)\n", f"print({big} + 1)\n", f"print({big} * {big})\n", "print(1 - 5)\n", "print(true + 1)\n", "print(1.5 + 2)\n", "let x = 340282366920938463463374607431768211455 + 1\n", "let y = 340282366920938463463374607431768211456 + 1\n", "print(2 ** 3 + 1 + 1)\n"]
        for source in samples:
            with self.subTest(source):
                self.assertEqual(self.check(source, source), "ok")

    def test_limits_are_the_same_errors(self):
        # 0.4.9 raised the verifier envelope (MAX_CHUNKS 2048 -> 16384, reports/YBC_LIMITS_0.4.9.md): 2100 closures compile now,
        # one more than the limit is still the same error in the Python, Rust and YumiScript compilers
        few = "".join(f"let f{i} = fn() => {i}\n" for i in range(2100))
        self.assertEqual(self.check(few, "2100 chunks"), "ok")
        many = "".join(f"let f{i} = fn() => {i}\n" for i in range(16384))  # 16384 closures + main = 16385 chunks
        self.assertEqual(self.check(many, "chunk table"), "error")
        self.assertEqual(self.check("print(1" + "0" * 400 + ".5)\n", "infinite float"), "error")

    def test_a_program_compiled_by_yumiscript_runs_on_the_runtime(self):
        source = "fn fib(n) { if n < 2 { return n }\n return fib(n - 1) + fib(n - 2) }\nclass P(x: int) { fn get() { return self.x } }\nprint(fib(15), P(3).get())\n"
        blob = self.compile_with(self.link1, source, str(self.root / "prog.yus"))
        program = self.root / "prog.ybc"
        program.write_bytes(blob)
        done = subprocess.run([str(self.yus), "run", str(program)], capture_output=True, text=True, env=cls_env(), timeout=60)
        self.assertEqual((done.stdout, done.returncode), ("610 3\n", 0))


def cls_env():
    return {"PATH": "/nonexistent", "LANG": "C.UTF-8"}  # no Python is reachable by the tools under test


if __name__ == "__main__":
    unittest.main()
