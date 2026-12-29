"""WebAssembly module writer (selfhost/native/targets/wasm/): a PROTOTYPE builder for the integer/function subset, not a YumiScript target.
Nothing here compiles YumiScript programs to WebAssembly.  Checked with node's WebAssembly (the engine, not a model of it):
  * arith.wasm validates and its five exports (add, fact, fib, gcd, max) give the values computed independently in Python, including i32 wrap-around, 64-bit
    results and recursion;
  * hello.wasm and exit7.wasm run under node:wasi (real WASI preview1: fd_write to stdout, proc_exit code);
  * a flipped byte / a truncated file is rejected by the engine (negative control: validation is not vacuous);
  * llvm-objdump reads the files; the native-ELF generator writes the same bytes as the Python reference.
Needs node (22 recommended; YUMI_NODE or /opt/node22/bin/node or PATH) and python3."""
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from _support import ROOT, applicable, build_native, compiler, host_is_linux_x86_64, llvm_tool, require

TARGET = ROOT / "selfhost" / "native" / "targets" / "wasm"
_state = {}

CALL_JS = r"""
const fs = require('fs');
(async () => {
  const bytes = fs.readFileSync(process.argv[2]);
  if (process.argv[3] === 'validate') { console.log(WebAssembly.validate(bytes)); return; }
  const e = (await WebAssembly.instantiate(bytes)).instance.exports;
  const show = (v) => (typeof v === 'bigint' ? v.toString() : String(v));
  const calls = JSON.parse(process.argv[3]);
  console.log(JSON.stringify(calls.map(([name, ...args]) => show(e[name](...args.map((a) => (typeof a === 'string' ? BigInt(a) : a)))))));
})();
"""
WASI_JS = r"""
const { WASI } = require('node:wasi'); const fs = require('fs');
(async () => {
  const wasi = new WASI({ version: 'preview1', returnOnExit: true });
  const module = await WebAssembly.compile(fs.readFileSync(process.argv[2]));
  const instance = await WebAssembly.instantiate(module, wasi.getImportObject());
  process.exitCode = wasi.start(instance);
})();
"""


def node():
    for candidate in (os.environ.get("YUMI_NODE"), "/opt/node22/bin/node", shutil.which("node")):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def work():
    if "dir" not in _state:
        d = Path(tempfile.mkdtemp(prefix="yumiscript-wasm-"))
        import atexit
        atexit.register(shutil.rmtree, str(d), True)
        _state["dir"] = d
        (d / "call.js").write_text(CALL_JS)
        (d / "wasi.js").write_text(WASI_JS)
    return _state["dir"]


def generated():
    if "gen" not in _state:
        out = work() / "ref"
        out.mkdir()
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(TARGET / "wasm_main.yus"), "--", str(out)], capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stderr
        _state["gen"] = out
    return _state["gen"]


def call(wasm, calls):
    import json
    done = subprocess.run([node(), str(work() / "call.js"), str(wasm), json.dumps(calls)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def validates(path):
    done = subprocess.run([node(), str(work() / "call.js"), str(path), "validate"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip() == "true"


def wasi(path):
    return subprocess.run([node(), "--no-warnings", str(work() / "wasi.js"), str(path)], capture_output=True, text=True, timeout=60)


def fib(n):
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return a


class Engine(unittest.TestCase):
    def setUp(self):
        require(self, node() is not None, "node is not installed (YUMI_NODE, /opt/node22/bin/node or PATH)")

    def test_modules_validate(self):
        for name in ("arith", "hello", "exit7"):
            self.assertTrue(validates(generated() / (name + ".wasm")), name)

    def test_integer_functions_give_the_independent_values(self):
        i32 = lambda v: (v + 2**31) % 2**32 - 2**31
        calls = [["add", 2, 40], ["add", 2**31 - 1, 1], ["add", -5, 3], ["fact", "1"], ["fact", "20"], ["fact", "21"], ["fib", 0], ["fib", 1], ["fib", 10], ["fib", 90],
                 ["gcd", "1071", "462"], ["gcd", "17", "0"], ["gcd", "0", "9"], ["max", 3, -9], ["max", -3, 9], ["max", 4, 4]]
        expected = [str(i32(2 + 40)), str(i32(2**31)), "-2", "1", str(math.factorial(20)), str((math.factorial(21) + 2**63) % 2**64 - 2**63),
                    "0", "1", "55", str(fib(90)), str(math.gcd(1071, 462)), "17", "9", "3", "9", "4"]
        self.assertEqual(call(generated() / "arith.wasm", calls), expected)

    def test_wasi_hello_and_exit_code(self):
        done = wasi(generated() / "hello.wasm")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "Hello from YumiScript on WebAssembly (WASI)\n", ""))
        done = wasi(generated() / "exit7.wasm")
        self.assertEqual((done.returncode, done.stdout), (7, ""))

    def test_the_engine_rejects_damaged_modules(self):
        good = (generated() / "arith.wasm").read_bytes()
        bad = work() / "bad.wasm"
        # truncated, wrong magic, and a function body with the wrong type (i32.add replaced by i64.add)
        bad.write_bytes(good[:len(good) - 5])
        self.assertFalse(validates(bad))
        bad.write_bytes(b"\x01" + good[1:])
        self.assertFalse(validates(bad))
        position = good.index(bytes([0x20, 0x00, 0x20, 0x01, 0x6a, 0x0b]))
        mutated = bytearray(good)
        mutated[position + 4] = 0x7c          # i64.add on two i32 operands: a type error the validator must find
        bad.write_bytes(bytes(mutated))
        self.assertFalse(validates(bad))


class Tools(unittest.TestCase):
    def test_llvm_objdump_disassembles_the_functions(self):
        objdump = llvm_tool("llvm-objdump")
        require(self, objdump is not None, "llvm-objdump missing")
        done = subprocess.run([objdump, "-d", str(generated() / "arith.wasm")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        for needle in ("# 5 functions in section", "i32.add", "i64.mul", "i64.le_s", "i64.rem_u", "loop", "br_if", "call\t1"):
            self.assertIn(needle, done.stdout)

    def test_native_generator_writes_the_same_bytes_as_the_reference(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        require(self, compiler() is not None, "native compiler not found")
        gen = work() / "wasm_gen"
        done = build_native(TARGET / "wasm_main.yus", gen)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = work() / "native"
        out.mkdir(exist_ok=True)
        run = subprocess.run([str(gen), str(out)], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        for name in ("arith", "hello", "exit7"):
            self.assertEqual((out / (name + ".wasm")).read_bytes(), (generated() / (name + ".wasm")).read_bytes(), name)


if __name__ == "__main__":
    unittest.main()
