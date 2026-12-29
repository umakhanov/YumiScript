"""Large generated sources (100 KB .. 1 MB) compiled by the YumiScript-written compiler (selfhost/compiler.yus) on the independent
Rust VM, compared byte for byte with the Python reference and the Rust compiler, and the compiled result run.

0.4.8 stopped at ~500 KB with `invalid YumiScript bytecode: invalid chunk table`: the verifier envelope (2048 chunks, 100 000
instructions, 4 MiB) is a deliberate safety cap shared by the Python and Rust compilers and loaders, not a format field. 0.4.9
raises it for all of them at once (reports/YBC_LIMITS_0.4.9.md): these tests pin the new values, show that the sizes that used
to fail now compile and run, and that one step over each limit is still the same error everywhere.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import nativebuild

from yumiscript_core import bytecode
from yumiscript_core.bytecode import MAGIC, MAGIC_V1, MAGIC_V2, MAX_BYTES, MAX_CHUNKS, MAX_INSNS, compile_source, dumps, loads
from yumiscript_core.frontend import YumiScriptError

ROOT = Path(__file__).resolve().parents[1]
EMPTY_ENV = {"PATH": "/nonexistent", "LANG": "C.UTF-8"}  # no Python is reachable by the tools under test
MAX_STEPS = "4000000000"
SIZES = (100_000, 250_000, 500_000, 1_000_000)


def function(i):
    return f'''fn calc_{i}(a, b) {{
    var total = 0
    let items = [a, b, {i}, "item_{i}"]
    for x in items {{
        if x != null {{ total = total + 1 }}
    }}
    return total * 2 + b
}}
'''


def generate(size):
    """About `size` bytes of generated functions plus a tail that calls every n-th one and prints the sum.

    Every call is calc_i(1, 2) = 4 non-null items * 2 + 2 = 10, so the expected output is known without running anything."""
    count = 0
    body = []
    total = 0
    while total < size - 8000:
        text = function(count)
        body.append(text)
        total += len(text)
        count += 1
    step = max(1, count // 200)
    calls = list(range(0, count, step))
    tail = "var acc = 0\n" + "".join(f"acc = acc + calc_{i}(1, 2)\n" for i in calls) + "print(acc)\n"
    source = "".join(body) + tail
    return source, str(10 * len(calls)), count


def blob(payload, magic=MAGIC):
    return magic + json.dumps(payload, separators=(",", ":")).encode()


def minimal_chunk(name):
    return {"name": name, "params": [], "result": None, "code": [["CONST", None, 1, 1], ["RETURN", None, 1, 1]]}


def chunk_program(count):
    """A valid program with `count` chunks in all (main + count - 1 functions that nobody calls)."""
    main = {"name": "<main>", "params": [], "result": None, "code": [["HALT", None, 1, 1]]}
    return ["x", [main] + [minimal_chunk(f"f{i}") for i in range(count - 1)]]


def instruction_program(total):
    """A valid program of exactly `total` instructions in one chunk: CONST, UNARY + (k times), DROP, HALT."""
    k = total - 3
    code = [["CONST", 1, 1, 1]] + [["UNARY", "+", 1, 1]] * k + [["DROP", None, 1, 1], ["HALT", None, 1, 1]]
    return ["x", [{"name": "<main>", "params": [], "result": None, "code": code}]]


class LargeSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name).resolve()
        cls.rt, cls.yus = nativebuild.binaries()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    # ---- helpers -------------------------------------------------------------------------------------------------------------
    def run_tool(self, args, timeout=1800, ok=True):
        done = subprocess.run([str(a) for a in args], capture_output=True, text=True, encoding="utf-8", env=EMPTY_ENV, timeout=timeout)
        if ok:
            self.assertEqual(done.returncode, 0, (args[:3], done.stdout[-500:], done.stderr[-500:]))
        return done

    def yumiscript_compile(self, source_path, output):
        """The YumiScript-written compiler on the Rust VM; returns its stdout ('ok' or a JSON error)."""
        done = self.run_tool([self.yus, "run", "--max-steps", MAX_STEPS, ROOT / "selfhost/compile_main.yus", "--", source_path, output, f"--name={source_path}"])
        return done.stdout.strip()

    def python_reference(self, source, name):
        try:
            return dumps(compile_source(source, name))
        except YumiScriptError as exc:
            return {"error": {"detail": exc.detail}}

    # ---- sizes that compile ------------------------------------------------------------------------------------------------------
    def test_generated_sources_compile_identically_and_run(self):
        for size in SIZES:
            with self.subTest(size=size):
                source, expected, functions = generate(size)
                self.assertGreaterEqual(len(source), size - 8200)
                self.assertLess(len(source), size + 4000)
                path = self.root / f"gen_{size}.yus"
                path.write_text(source, encoding="utf-8", newline="")
                mine = self.root / f"gen_{size}.ybc"
                self.assertEqual(self.yumiscript_compile(path, mine), "ok")
                want = dumps(compile_source(source, str(path)))
                self.assertEqual(mine.read_bytes(), want, "the YumiScript compiler differs from the Python reference")
                rust = self.root / f"gen_{size}_rust.ybc"
                self.run_tool([self.yus, "compile", path, "-o", rust])
                self.assertEqual(rust.read_bytes(), want, "the Rust compiler differs from the Python reference")
                # what size the old envelope would have refused
                program = loads(want)
                chunks, insns = len(program.chunks), sum(len(c["code"]) for c in program.chunks)
                if size >= 500_000:
                    self.assertGreater(chunks, 2048, "this size must need more chunks than 0.4.8 allowed")
                if size >= 1_000_000:
                    self.assertGreater(len(want), 4 * 1024 * 1024, "this size must need more bytes than 0.4.8 allowed")
                self.assertLessEqual(chunks, MAX_CHUNKS)
                self.assertLessEqual(insns, MAX_INSNS)
                # the compiled result runs: on the Rust VM, and on the Python VM, with the known answer
                ran = self.run_tool([self.yus, "run", "--max-steps", MAX_STEPS, mine])
                self.assertEqual(ran.stdout, expected + "\n")
                reference = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(mine)], capture_output=True, text=True, timeout=1800)
                self.assertEqual((reference.returncode, reference.stdout), (0, expected + "\n"), reference.stderr[-500:])
                self.assertGreater(functions, 100)

    def test_the_sizes_are_what_the_tests_claim(self):
        source, expected, functions = generate(100_000)
        self.assertEqual(int(expected) % 10, 0)
        self.assertGreater(functions, 400)

    # ---- the new limits, one step at and over each ----------------------------------------------------------------------------
    def test_the_envelope_values(self):
        self.assertEqual((MAX_CHUNKS, MAX_INSNS, MAX_BYTES), (16_384, 500_000, 16 * 1024 * 1024))
        rust_source = (ROOT / "native_runtime/src/vm.rs").read_text()
        for line in ("pub const MAX_BYTES: usize = 16 * 1024 * 1024;", "pub const MAX_INSNS: usize = 500_000;", "pub const MAX_CHUNKS: usize = 16_384;"):
            self.assertIn(line, rust_source)
        yumiscript_source = (ROOT / "selfhost/compiler.yus").read_text()
        for line in ("let MAX_INSNS = 500000", "let MAX_CHUNKS = 16384", "let MAX_BYTES = 16777216"):
            self.assertIn(line, yumiscript_source)
        self.assertEqual(bytecode.MAX_OPERAND, 100_000)  # the per-operand caps did not move

    def test_chunk_table_limit_in_both_loaders(self):
        at = self.root / "chunks_at.ybc"
        over = self.root / "chunks_over.ybc"
        at.write_bytes(blob(chunk_program(MAX_CHUNKS)))
        over.write_bytes(blob(chunk_program(MAX_CHUNKS + 1)))
        loads(at.read_bytes())
        with self.assertRaisesRegex(YumiScriptError, "invalid chunk table"):
            loads(over.read_bytes())
        self.assertEqual(self.run_tool([self.yus, "run", "--max-steps", MAX_STEPS, at]).returncode, 0)
        refused = self.run_tool([self.yus, "run", "--max-steps", MAX_STEPS, over], ok=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("invalid chunk table", refused.stderr)

    def test_instruction_limit_in_both_loaders(self):
        at = self.root / "insns_at.ybc"
        over = self.root / "insns_over.ybc"
        at.write_bytes(blob(instruction_program(MAX_INSNS)))
        over.write_bytes(blob(instruction_program(MAX_INSNS + 1)))
        self.assertLess(at.stat().st_size, MAX_BYTES)
        loads(at.read_bytes())
        with self.assertRaisesRegex(YumiScriptError, "instruction limit exceeded"):
            loads(over.read_bytes())
        self.assertEqual(self.run_tool([self.yus, "run", "--max-steps", MAX_STEPS, at]).returncode, 0)
        refused = self.run_tool([self.yus, "run", "--max-steps", MAX_STEPS, over], ok=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("instruction limit exceeded", refused.stderr)

    def test_file_size_limit_in_both_loaders(self):
        # a v3 header and spaces: well-formed up to the size check, which both loaders do first
        for extra, accepted in ((MAX_BYTES - len(MAGIC), True), (MAX_BYTES - len(MAGIC) + 1, False)):
            path = self.root / f"size_{accepted}.ybc"
            path.write_bytes(MAGIC + b" " * extra)
            self.assertEqual(path.stat().st_size, MAX_BYTES + (0 if accepted else 1))
            with self.assertRaises(YumiScriptError) as caught:
                loads(path.read_bytes())
            done = self.run_tool([self.yus, "run", "--max-steps", MAX_STEPS, path], ok=False)
            self.assertNotEqual(done.returncode, 0)
            if accepted:
                self.assertNotIn("size", str(caught.exception))  # past the size check: refused later, as a payload
                self.assertNotIn("too large", done.stderr)
            else:
                self.assertIn("invalid magic, version or size", str(caught.exception))
                self.assertIn("file too large", done.stderr)

    def test_older_versions_are_still_read_under_the_same_envelope(self):
        payload = chunk_program(3000)  # more than the 2048 chunks of 0.4.8
        for magic in (MAGIC_V1, MAGIC_V2, MAGIC):
            with self.subTest(magic=magic):
                program = loads(blob(payload, magic))
                self.assertEqual(len(program.chunks), 3000)

    def test_the_compilers_reach_exactly_the_same_limits(self):
        # 16383 closures + main = 16384 chunks: accepted; one more: the same error from Python, Rust and YumiScript
        for closures, ok in ((MAX_CHUNKS - 1, True), (MAX_CHUNKS, False)):
            source = "".join(f"let f{i} = fn() => {i}\n" for i in range(closures))
            path = self.root / f"closures_{closures}.yus"
            path.write_text(source, encoding="utf-8", newline="")
            want = self.python_reference(source, str(path))
            rust = self.run_tool([self.yus, "compile", path, "-o", self.root / "rust.ybc"], ok=ok)
            output = self.root / f"closures_{closures}.ybc"
            output.unlink(missing_ok=True)
            mine = self.yumiscript_compile(path, output)
            if ok:
                self.assertIsInstance(want, bytes)
                self.assertEqual(mine, "ok")
                self.assertEqual(output.read_bytes(), want)
                self.assertEqual((self.root / "rust.ybc").read_bytes(), want)
            else:
                self.assertEqual(want["error"]["detail"], "invalid YumiScript bytecode: invalid chunk table")
                self.assertEqual(json.loads(mine)["error"]["detail"], want["error"]["detail"])
                self.assertIn(want["error"]["detail"], rust.stderr)

    def test_instruction_limit_is_the_same_error_in_all_three_compilers(self):
        # statement `x` is LOAD + DROP: 250001 of them plus HALT is 500003 instructions
        source = "x\n" * 250_001
        path = self.root / "insns.yus"
        path.write_text(source, encoding="utf-8", newline="")
        want = self.python_reference(source, str(path))
        self.assertEqual(want["error"]["detail"], "invalid YumiScript bytecode: instruction limit exceeded")
        rust = self.run_tool([self.yus, "compile", path, "-o", self.root / "insns_rust.ybc"], ok=False)
        self.assertIn("instruction limit exceeded", rust.stderr)
        mine = self.yumiscript_compile(path, self.root / "insns_mine.ybc")
        self.assertEqual(json.loads(mine)["error"]["detail"], want["error"]["detail"])


if __name__ == "__main__":
    unittest.main()
