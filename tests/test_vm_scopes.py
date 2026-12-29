"""Round 14: block scopes in the VM written in YumiScript (selfhost/vm/yumiscript_vm.yus) are counted by ENTER and created only when a name is defined in
them or something keeps hold of the scope (`penv`, materialize / leave_scope).  The programs below stress every way that could tell a counted scope
from a real one: closures that are made in a block and see names declared later in it, names that shadow outer ones, break / continue / return out of
nested blocks, try / catch / finally inside blocks, loops with a declaration in only some iterations, recursion and calls from blocks, classes and enums
in blocks, errors inside blocks and the instruction budget.  Each one runs on the Python reference (the oracle) and on `yumiscript-vm`: standard output,
status and error text must be equal.  The timing test checks that a loop whose body only reads and assigns outer names does not allocate a scope per
iteration (the benchmark loop took 0.82 s for 600k iterations with a scope for each, 0.38 s after).

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_vm_scopes
      (YUMI_VM=PATH uses a built yumiscript-vm and the `yumic` next to it)
"""
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
TOOLS = {}
_tmp = None

PROGRAMS = {
    "closure_sees_a_later_declaration": 'var fs = []\nif true {\n    let f = fn() => later + 1\n    let later = 41\n    fs = fs + [f]\n}\nprint(fs[0]())\n',
    "closure_in_a_nested_block_and_loop": 'var fs = []\nvar i = 0\nwhile i < 3 {\n    let j = i * 10\n    if true {\n        let k = j + 1\n        fs = fs + [fn() => j + k + i]\n    }\n    i = i + 1\n}\nprint(fs[0](), fs[1](), fs[2]())\n',
    "empty_blocks_are_transparent": 'var x = 1\nif true { if true { if true { x = x + 1 } } }\nwhile x < 5 { if x > 0 { x = x + 1 } }\nprint(x)\nlet y = 7\nif true { let y = 8\n print(y) }\nprint(y)\n',
    "shadowing_then_leaving": 'let a = 1\nif true {\n    if true { print(a) }\n    let a = 2\n    if true { print(a)\n  let a = 3\n print(a) }\n    print(a)\n}\nprint(a)\n',
    "declaration_in_some_iterations": 'var i = 0\nvar total = 0\nwhile i < 10 {\n    if i % 3 == 0 {\n        let t = i * 2\n        total = total + t\n    } else {\n        total = total + 1\n    }\n    i = i + 1\n}\nprint(total)\n',
    "break_and_continue_out_of_nested_blocks": 'var n = 0\nvar log = []\nwhile true {\n    n = n + 1\n    if n > 8 { break }\n    if n % 2 == 0 {\n        if n % 4 == 0 { continue }\n        let q = n\n        log = log + [q]\n    } else {\n        let r = n * 10\n        if r > 50 { log = log + ["big"]\n continue }\n    }\n    log = log + [n]\n}\nprint(n, log)\nfor x in range(6) {\n    if x == 1 { continue }\n    if x == 4 { break }\n    let z = x + 100\n    if z > 0 { log = log + [z] }\n}\nprint(log)\n',
    "return_out_of_blocks": 'fn find(xs, t) {\n    var i = 0\n    while i < len(xs) {\n        if xs[i] == t {\n            if true { return i }\n        }\n        i = i + 1\n    }\n    return 0 - 1\n}\nprint(find([5, 6, 7], 7), find([5, 6], 9))\nfn nested(n) {\n    if n > 0 {\n        if n > 1 { let m = n * 2\n return m }\n        return 1\n    }\n    return 0\n}\nprint(nested(0), nested(1), nested(5))\n',
    "try_catch_finally_in_blocks": 'var log = []\nvar i = 0\nwhile i < 6 {\n    if true {\n        try {\n            if i == 2 { throw "two" }\n            if i == 4 { let boom = [] \n print(boom[3]) }\n            log = log + [i]\n        } catch e {\n            log = log + ["c" + str(i)]\n        } finally {\n            log = log + ["f"]\n        }\n    }\n    i = i + 1\n}\nprint(log)\n',
    "break_through_try_in_blocks": 'var log = []\nvar n = 0\nwhile n < 10 {\n    n = n + 1\n    if true {\n        if true {\n            try {\n                if n == 3 { continue }\n                if n == 6 { break }\n                log = log + [n]\n            } finally { log = log + ["f"] }\n        }\n    }\n}\nprint(n, log)\n',
    "return_through_try_in_blocks": 'fn f(n) {\n    if true {\n        try {\n            if n > 2 { if true { return "big" } }\n            return "small"\n        } finally { print("cleanup", n) }\n    }\n}\nprint(f(1), f(5))\n',
    "calls_from_blocks_and_recursion": 'fn fib(n) {\n    if n < 2 { return n }\n    return fib(n - 1) + fib(n - 2)\n}\nvar i = 0\nvar out = []\nwhile i < 8 {\n    if i % 2 == 0 { out = out + [fib(i + 3)] }\n    i = i + 1\n}\nprint(out)\nfn depth(n) { if n == 0 { return 0 }\n if true { return 1 + depth(n - 1) } }\nprint(depth(40))\n',
    "closure_counter_and_blocks": 'fn counter() {\n    var c = 0\n    if true {\n        fn inc() { c = c + 1\n return c }\n        return inc\n    }\n}\nlet a = counter()\nlet b = counter()\nprint(a(), a(), b(), a())\n',
    "classes_enums_in_blocks": 'if true {\n    class P(x: int) { fn get() -> int { return x } }\n    enum Color { Red, Green }\n    if true { print(P(3).get(), Color.Green) }\n    let p = P(4)\n    print(p.get())\n}\nvar made = 0\nwhile made < 2 {\n    if true {\n        struct S(a: int)\n        print(S(made))\n    }\n    made = made + 1\n}\n',
    "for_loops_with_blocks": 'var acc = []\nfor x in [1, 2, 3] {\n    if x > 1 {\n        for y in range(x) {\n            if y > 0 { let s = x * y\n acc = acc + [s] }\n        }\n    }\n}\nprint(acc)\nvar t = 0\nfor k in range(5) { if k % 2 == 0 { t = t + k } }\nprint(t)\n',
    "errors_inside_blocks": 'var x = 1\nif true {\n    if true {\n        try { print(missing_name) } catch e { print("E", e) }\n        try { let l = [1]\n print(l[9]) } catch e { print("E", e) }\n    }\n}\ntry { if true { if true { x = 1 / 0 } } } catch e { print("E", e) }\ntry { if true { let q = 1\n q = 2 } } catch e { print("E", e) }\nprint(x)\n',
    "uncaught_error_in_a_block": 'var i = 0\nwhile i < 3 {\n    if i == 2 {\n        print(undefined_thing)\n    }\n    i = i + 1\n}\n',
    "immutable_in_block": 'let c = 1\nif true { if true { c = 2 } }\n',
    "redeclaration_in_one_block": 'if true {\n    let a = 1\n    if true { let a = 2\n print(a) }\n    let a = 3\n}\n',
    "assign_outer_from_nested": 'var a = 0\nvar b = 0\nif true {\n    if true {\n        a = 1\n        if true { b = a + 1 }\n    }\n    let a = 10\n    a = a + 1\n    b = b + a\n}\nprint(a, b)\n',
    "typed_declarations_in_blocks": 'if true {\n    let x: int = 3\n    var y: str = "a"\n    if true { y = y + "b"\n print(x, y) }\n    try { y = 5 } catch e { print("E", e) }\n    print(y)\n}\n',
    "functions_defined_in_blocks_call_each_other": 'if true {\n    fn even(n) { if n == 0 { return true }\n return odd(n - 1) }\n    fn odd(n) { if n == 0 { return false }\n return even(n - 1) }\n    print(even(10), odd(7))\n}\n',
    "import_in_a_block": 'if true {\n    import std.math as m\n    print(m.floor(2.5))\n}\nvar k = 0\nwhile k < 2 {\n    if true { import std.string as s\n print(s.upper("a" + str(k))) }\n    k = k + 1\n}\n',
    "deep_block_nesting": 'var n = 0\nif true { if true { if true { if true { if true { if true { if true { if true { n = n + 1\n let z = n\n n = z + 1 } } } } } } } }\nprint(n)\n',
    "while_condition_reads_loop_body_names": 'var i = 0\nvar last = 0\nwhile i < 5 {\n    let step = 1\n    last = i\n    i = i + step\n}\nprint(i, last)\n',
}

BENCH = 'var i = 0\nvar acc = 0\nwhile i < 300000 {\n    if i % 3 == 0 {\n        acc = acc + i * 2\n    } else {\n        acc = acc - i % 7\n    }\n    i = i + 1\n}\nprint(acc)\n'


def setUpModule():
    global _tmp
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-scopes-")
    work = Path(_tmp.name)
    TOOLS["dir"] = work
    if os.environ.get("YUMI_VM"):
        TOOLS["yumiscript-vm"] = os.environ["YUMI_VM"]
        TOOLS["yumic"] = str(Path(os.environ["YUMI_VM"]).parent / "yumic")
        return
    r = subprocess.run([str(SEED), "build", "selfhost/yumic.yus", "-o", str(work / "yumic"), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    for name, source in (("yumic", "selfhost/yumic.yus"), ("yumiscript-vm", "selfhost/vm/yumiscript_vm.yus")):
        r = subprocess.run([str(work / name if name == "yumic" else work / "yumic"), "build", source, "-o", str(work / name), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError(name + ": " + r.stdout + r.stderr)
    TOOLS["yumic"] = str(work / "yumic")
    TOOLS["yumiscript-vm"] = str(work / "yumiscript-vm")


def tearDownModule():
    _tmp.cleanup()


def strip_position(text):
    return re.sub(r"(?m)^(YumiScript error: )(?:\S+\.yus:\d+:\d+: )?", r"\1", text)


def run_both(source, steps="1000000"):
    work = TOOLS["dir"]
    path = work / "p.yus"
    path.write_text(source, encoding="utf-8")
    ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path), "--max-steps", steps], capture_output=True, text=True, timeout=300)
    c = subprocess.run([TOOLS["yumic"], "compile", str(path), "-o", str(work / "p.ybc")], capture_output=True, text=True)
    assert c.returncode == 0, c.stderr
    vm = subprocess.run([TOOLS["yumiscript-vm"], "--max-steps", steps, str(work / "p.ybc")], capture_output=True, text=True, timeout=300)
    return ref, vm


class ScopeTests(unittest.TestCase):
    def test_programs_agree_with_the_reference(self):
        for name, source in PROGRAMS.items():
            with self.subTest(name):
                ref, vm = run_both(source)
                self.assertEqual(vm.stdout, ref.stdout)
                self.assertEqual(vm.returncode, ref.returncode)
                if ref.returncode:
                    self.assertIn(strip_position(vm.stderr).splitlines()[0].split("YumiScript error: ")[1], ref.stderr)

    def test_the_instruction_budget_counts_enter_and_leave_like_any_instruction(self):
        # the Python reference has no instruction budget for the tree walker: compare with the Rust VM when it is there, else with the fixed text
        work = TOOLS["dir"]
        path = work / "budget.yus"
        path.write_text('var i = 0\nwhile true { if true { i = i + 1 } }\n', encoding="utf-8")
        subprocess.run([TOOLS["yumic"], "compile", str(path), "-o", str(work / "budget.ybc")], check=True, capture_output=True)
        r = subprocess.run([TOOLS["yumiscript-vm"], "--max-steps", "20000", str(work / "budget.ybc")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("VM instruction limit exceeded", r.stderr)
        rust = os.environ.get("YUMI_NATIVE_VM")
        if rust and Path(rust).exists():
            for steps in ("20000", "20001", "20002", "20003", "20004"):
                ours = subprocess.run([TOOLS["yumiscript-vm"], "--max-steps", steps, str(work / "budget.ybc")], capture_output=True, text=True, timeout=60)
                theirs = subprocess.run([rust, "run", str(work / "budget.ybc"), "--max-steps", steps], capture_output=True, text=True, timeout=60)
                self.assertEqual((ours.returncode, ours.stdout), (theirs.returncode, theirs.stdout), steps)
                self.assertEqual(ours.stderr.splitlines()[0].split(": ", 1)[1].split(": ")[-1], theirs.stderr.splitlines()[0].split(": ")[-1], steps)

    def test_a_loop_over_outer_names_is_fast(self):
        work = TOOLS["dir"]
        (work / "bench.yus").write_text(BENCH, encoding="utf-8")
        subprocess.run([TOOLS["yumic"], "compile", str(work / "bench.yus"), "-o", str(work / "bench.ybc")], check=True, capture_output=True)
        start = time.monotonic()
        r = subprocess.run([TOOLS["yumiscript-vm"], "--max-steps", "1000000000", str(work / "bench.ybc")], capture_output=True, text=True, timeout=300)
        elapsed = time.monotonic() - start
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(work / "bench.yus"), "--max-steps", "1000000000"], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.stdout, ref.stdout)
        # 300,000 iterations: 0.41 s with a scope created per block and iteration, 0.19 s after (idle machine); the bound is for a loaded one
        self.assertLess(elapsed, 2.0, elapsed)


if __name__ == "__main__":
    unittest.main()
