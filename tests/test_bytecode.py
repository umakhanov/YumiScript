import contextlib
import io
import json
from pathlib import Path
import random
import sys
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from yumiscript_core.bytecode import (
    MAGIC, compile_source, disassemble, dumps, loads, run_program,
)
from yumiscript_core.frontend import YumiScriptError
from yumiscript_core.runtime import execute


class BytecodeTests(unittest.TestCase):
    def compare(self, source, variable=None):
        expected = io.StringIO()
        with contextlib.redirect_stdout(expected):
            ref = execute(source)
        program = loads(dumps(compile_source(source, "test.yus")))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            actual = run_program(program)
        self.assertEqual(expected.getvalue(), output.getvalue())
        if variable:
            self.assertEqual(ref.get(variable), actual.get(variable))

    def test_examples(self):
        for name in ("hello", "grade"):
            with self.subTest(name=name):
                self.compare((PROJECT / "examples" / (name + ".yus")).read_text())

    def test_collections_and_short_circuit(self):
        self.compare('var x = []; for n in range(7) { x = append(x,n*n) }; '
                     'let result = {"a":x[3],"b":false and missing,"c":1 or missing}', "result")

    def test_for_break_continue_nested(self):
        self.compare('var x = 0; for i in [3,0,9] { for j in range(6) { '
                     'if j == i { break }; if j == 2 { continue }; x = x + j } }', "x")

    def test_while_control_and_scope(self):
        self.compare('var i = 0; var n = 0; while i < 10 { i = i+1; if i == 2 { continue }; '
                     'if i == 6 { break }; let k = i; n = n+k }; print(n)', "n")

    def test_closure_and_itervar(self):
        self.compare('fn make(x: int) { fn f(y: int) -> int { return x+y }; return f }; '
                     'var fs = []; for i in range(4) { fn g() { return i }; fs = append(fs,g) }; '
                     'let x = make(9)(fs[1]()) + fs[3]()', "x")

    def test_early_return_inside_loop(self):
        self.compare('fn find() { for x in range(3) { if x == 2 { return x } } }; let r=find()', "r")

    def test_lambda_and_interpolation(self):
        self.compare('let add = fn(x: int) => x + 1; let x = add(4); '
                     'let r = f"x=$x"', "r")

    def test_instruction_and_frame_limits(self):
        with self.assertRaisesRegex(YumiScriptError, 'instruction limit'):
            run_program(compile_source("while true {}"), max_steps=30)
        with self.assertRaisesRegex(YumiScriptError, 'frame limit'):
            run_program(compile_source("fn f() { return f() }; f()"), max_frames=7)
        with self.assertRaisesRegex(YumiScriptError, 'positive integers'):
            run_program(compile_source(""), max_steps=-1)

    def test_contracts_and_locations(self):
        for src in ['fn f(x: list[int]) { }; f([true])', 'var n: int = 1; n = "s"',
                    'fn f() -> int { }; f()', 'fn f() {}; f(1)']:
            with self.subTest(src=src):
                with self.assertRaises(YumiScriptError):
                    execute(src)
                with self.assertRaisesRegex(YumiScriptError, 'error.yus:1:'):
                    run_program(compile_source(src, "error.yus"))

    def test_errors_and_order(self):
        for src in ['let x = 2/0', 'let f=0; f(1/0)', 'let x={[]:1, 0:missing}', 'let x=[][1]']:
            with self.subTest(src=src):
                with self.assertRaises(YumiScriptError) as expected:
                    execute(src)
                with self.assertRaises(YumiScriptError) as actual:
                    run_program(compile_source(src))
                self.assertEqual(actual.exception.detail, expected.exception.detail)

    def test_optimizer(self):
        source = 'fn f() { return 7*8; print("never") }; let r=f()'
        text = disassemble(compile_source(source))
        self.assertIn("56", text)
        self.assertNotIn("never", text)
        self.assertNotIn("BINARY", text)
        self.compare(source, "r")

    def test_round_trip(self):
        encoded = dumps(compile_source('let x=2'))
        self.assertEqual(dumps(loads(encoded)), encoded)

    def test_std_import_and_policy(self):
        from yumiscript_core.runtime import Loader, root
        src = 'import std.math as math; let x = math.sqrt(25)'
        self.compare(src, 'x')
        with self.assertRaisesRegex(YumiScriptError, "standard module denied"):
            run_program(compile_source(src), root(loader=Loader(allowed_std=[])))

    def test_index_assign_and_union_contract(self):
        self.compare('var x: list[int | null] = [1]; let original=x; x[0]=null; '
                     'let result=[x, original]', 'result')
        self.compare('var x = {"k":[2]}; x["k"][0] = 3', 'x')

    def test_malformed_bytecode(self):
        for blob in (b"", b"bad", MAGIC + b"\xff", MAGIC + b"{", MAGIC + b"[]"):
            with self.subTest(blob=blob), self.assertRaises(YumiScriptError):
                loads(blob)
        def ins(op, arg=None):
            return [op, arg, 1, 1]
        cases = [
            [ins("BAD")], [ins("JUMP", 7)], [ins("DROP"), ins("HALT")],
            [ins("LEAVE"), ins("HALT")], [ins("ENTER"), ins("HALT")],
            [ins("CONST", True), ins("JFALSE", 3), ins("CONST", 1), ins("HALT")],
            [ins("LOAD", [])], [ins("RETURN")], [ins("CHECK_CALL")], [ins("CLOSURE", 0)],
            [ins("CONST", 1), ins("DECLARE", ["n", True, ["list", []]]), ins("HALT")],
            [ins("LIST", True), ins("HALT")], [ins("JUMP", 1), ins("ENTER")],
        ]
        for code in cases:
            chunk = {"name":"main","params":[],"result":None,"code":code}
            with self.subTest(code=code), self.assertRaises(YumiScriptError):
                loads(MAGIC + json.dumps(["", [chunk]]).encode())

    def test_fuzz_portable_expressions(self):
        rng = random.Random(20261205)
        def expression(depth):
            if depth == 0:
                return str(rng.randrange(1, 11))
            left, right = expression(depth-1), expression(depth-1)
            return f"({left} {rng.choice(('+', '-', '*', '<', '=='))} {right})"
        for _ in range(50):
            self.compare("let x = " + expression(3), "x")

    def test_record_constructor(self):
        self.compare('struct Point(x: int); let result = Point(4).x', "result")
