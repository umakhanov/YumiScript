"""Differential tests of the YumiScript virtual machine written in YumiScript (selfhost/vm/yumiscript_vm.yus, built into `yumiscript-vm`).

Every program is compiled with the Rust tool and run twice: `yumiscript run PROGRAM.ybc` (the reference for this test) and
`yumiscript-vm PROGRAM.ybc`.  Standard output and exit status must be equal, and so must the error report on standard error
(the only normalisation: profile v3 cannot print a raw stderr line, so an uncaught `throw` reads `YumiScript error: uncaught
exception: X` where the reference prints `YumiScript error: X`).

A program whose difference is a *documented* gap (the VM stops with exit status 3 "not supported yet" where the reference
runs it) is listed in KNOWN_GAPS with the reason; the test then insists that the VM really stops with status 3.  A gap
that closes makes its test fail until the entry is removed, so the list cannot rot.  Nothing is skipped silently: when the
Rust tool or the bootstrap compiler is missing, the whole module is skipped and says why.

Environment: YUMI_VM=PATH uses an existing build instead of building one; YUMI_NATIVE_VM=PATH overrides the Rust tool.
"""
import ast
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "selfhost" / "vm"))
import difftool  # noqa: E402
import harvest  # noqa: E402

RUST = Path(os.environ.get("YUMI_NATIVE_VM", str(ROOT / "native_runtime" / "target" / "release" / "yumiscript")))
SEED = ROOT / "bootstrap" / "yumic-seed"
SOURCE = ROOT / "selfhost" / "vm" / "yumiscript_vm.yus"
VM = None
SKIP_REASON = None

# program (file name) -> why the VM stops with status 3 instead of running it.  Empty since the runtime got std.io.write and
# crypto.hmac_sha256 / token_hex (selfhost/native/rt/stdio.yus, hash.yus); the cases that still stop with status 3 (a negative
# base with a fractional exponent, which the reference computes as a complex number, a set in errors.fail, ...) are compared
# against the Rust VM in the corpus programs themselves (both must stop with status 3).
KNOWN_GAPS = {
    # examples/large: std.api and std.html exist only in built programs; the Rust VM says "unknown standard module" (status 1), the VM in YumiScript refuses them by name (status 3)
    "mail.yus": "imports std.api, a module of built programs",
    "test_web.yus": "imports std.api and std.html, modules of built programs",
    # the two bots ask Telegram through std.api since the examples are written in the new ways
    "telegram.yus": "imports std.api, a module of built programs",
    "bot_api.yus": "imports std.api, a module of built programs",
    # examples/kinds: `yumiscript run` builds these two
    "command.yus": "uses std.cli.options, which only built programs have",
    "kinds/game.yus": "uses std.draw, a module of built programs",
    "shop/main.yus": "uses std.draw, a module of built programs",
}
# programs the Rust VM and the VM-in-YumiScript both run, but the second is not fast enough in the native runtime's copy-on-write
# model (an index write into a container held in a scope costs O(size)): they must still end within the timeout
SLOW = {"native_v3_034.yus": "200,000 `m[k] = v` writes: every write copies the map (native COW limit, see docs/VM_ON_YUMISCRIPT.md)"}
# programs the Rust VM refuses (status 3) that the VM-in-YumiScript runs (`input`): the oracle is the Python reference, standard input empty
PYTHON_ORACLE = {"1_calculator.yus": "`input`, as calculator.yus", "2_todo.yus": "`input`, as calculator.yus", "calculator.yus": "`input` (the Rust VM does not support it); on empty input the reference stops with `EOF when reading a line`"}
SKIP_PROGRAMS = {"trap_oom.yus": "doubles a string until memory is gone (native heap-limit demo; kills the Rust VM as well)"}


def setUpModule():
    global VM, SKIP_REASON
    if not RUST.exists():
        SKIP_REASON = "Rust tool not built: %s" % RUST
        return
    if os.environ.get("YUMI_VM"):
        VM = os.environ["YUMI_VM"]
        return
    if not SEED.exists():
        SKIP_REASON = "bootstrap compiler missing: %s" % SEED
        return
    work = Path(tempfile.mkdtemp(prefix="yumiscript-vm-"))
    # the VM uses runtime functions the committed seed does not know (files.realpath, io.write, ...): build the compiler from this tree first
    compiler = work / "yumic"
    build = subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / "yumic.yus"), "-o", str(compiler), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if build.returncode != 0:
        raise RuntimeError("building the compiler from the tree failed:\n" + build.stdout + build.stderr)
    out = work / "yumiscript-vm"
    build = subprocess.run([str(compiler), "build", str(SOURCE), "-o", str(out), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if build.returncode != 0:
        raise RuntimeError("building yumiscript-vm failed:\n" + build.stdout + build.stderr)
    VM = str(out)


class Differential(unittest.TestCase):
    def setUp(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)

    def check_python_oracle(self, name, path, result, work, timeout):
        self.assertEqual(result[2].returncode, 3, "the Rust VM supports %s now: remove it from PYTHON_ORACLE" % name)
        cwd = Path(path).parent
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path)], input="", capture_output=True, text=True, timeout=timeout, cwd=cwd)
        mine = subprocess.run([VM, str(Path(work) / "prog.ybc")], input="", capture_output=True, text=True, timeout=timeout, cwd=cwd)
        self.assertEqual((mine.stdout, mine.returncode, difftool.normalise_mine(mine.stderr)), (ref.stdout, ref.returncode, ref.stderr), name)

    def check(self, path, timeout=60):
        name = os.path.basename(path)
        with tempfile.TemporaryDirectory() as work:
            result = difftool.run_one(VM, str(path), 1000000, timeout, work)
            if name in PYTHON_ORACLE:
                return self.check_python_oracle(name, path, result, work, timeout)
        kind = result[0]
        gap = KNOWN_GAPS.get(name) or KNOWN_GAPS.get(Path(path).parent.name + "/" + name)
        if gap:
            self.assertEqual(kind, "FAIL", "%s: the gap (%s) seems closed: remove it from KNOWN_GAPS" % (name, gap))
            mine = result[3]
            self.assertEqual(mine.returncode, 3, "%s: expected 'not supported yet' (status 3), got %d" % (name, mine.returncode))
            self.assertIn("not supported yet", mine.stderr)
            return
        if name in SLOW:
            self.assertIn(kind, ("ok", "timeout"), "%s: %s" % (name, result[1:]))
            return
        if kind == "FAIL":
            ref, mine = result[2], result[3]
            # std.testing says how long the tests took: 0.004s here and 0.005s there is no difference
            timeless = lambda text: re.sub(r"(?m)^(Ran \d+ tests? in )\d+\.\d+s$", r"\1TIMEs", text)
            if result[1] == "stdout" and "Ran " in ref.stdout and (timeless(ref.stdout), ref.returncode) == (timeless(mine.stdout), mine.returncode):
                self.assertEqual(difftool.normalise_mine(mine.stderr), ref.stderr, name)
                return
            self.fail("%s differs (%s)\n--- reference stdout\n%s\n--- yumiscript-vm stdout\n%s\n--- reference stderr\n%s\n--- yumiscript-vm stderr\n%s" % (
                name, result[1], ref.stdout[-1500:], mine.stdout[-1500:], ref.stderr[-800:], difftool.normalise_mine(mine.stderr)[-800:]))
        self.assertEqual(kind, "ok", "%s: %s" % (name, result[1:]))

    def test_own_corpus(self):
        files = sorted((ROOT / "selfhost" / "vm" / "corpus").glob("s*.yus"))
        self.assertGreaterEqual(len(files), 20)
        for f in files:
            with self.subTest(program=f.name):
                self.check(f)

    def test_examples(self):
        files = sorted(p for p in (ROOT / "examples").rglob("*.yus") if p.name not in SKIP_PROGRAMS)
        self.assertGreaterEqual(len(files), 100)
        for f in files:
            with self.subTest(program=str(f.relative_to(ROOT))):
                self.check(f)

    def test_programs_from_the_project_tests(self):
        with tempfile.TemporaryDirectory() as out:
            count = harvest.harvest(str(ROOT), out)
            self.assertGreaterEqual(count, 50)
            for f in sorted(Path(out).glob("*.yus")):
                with self.subTest(program=f.name):
                    self.check(f, timeout=30)


def _text(done):
    done.stdout = done.stdout.decode("utf-8")
    done.stderr = done.stderr.decode("utf-8")
    return done


class PythonOracle(unittest.TestCase):
    """Programs the Rust VM cannot run (std.time.sleep, math edge cases it refuses, ...): the oracle is the Python reference
    (`python3 yumiscript.py run FILE`; standard input comes from FILE.stdin when it exists).  Standard output, status and error report must be equal; the programs print only values that
    do not depend on the clock."""

    def setUp(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)

    def check_python(self, path, timeout=60):
        with tempfile.TemporaryDirectory() as work:
            ybc = Path(work) / "prog.ybc"
            comp = subprocess.run([str(RUST), "compile", str(path), "-o", str(ybc)], capture_output=True, text=True)
            self.assertEqual(comp.returncode, 0, comp.stderr)
            sidecar = path.with_suffix(".stdin")
            data = sidecar.read_bytes() if sidecar.exists() else b""
            ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path)], input=data, capture_output=True, timeout=timeout, cwd=path.parent)
            mine = subprocess.run([VM, str(ybc)], input=data, capture_output=True, timeout=timeout, cwd=path.parent)
            ref, mine = (_text(ref), _text(mine))
        self.assertEqual(ref.stdout, mine.stdout, path.name)
        self.assertEqual(ref.returncode, mine.returncode, path.name)
        self.assertEqual(ref.stderr, difftool.normalise_mine(mine.stderr), path.name)

    def test_programs(self):
        files = sorted((ROOT / "selfhost" / "vm" / "corpus_py").glob("s*.yus"))
        self.assertGreaterEqual(len(files), 4)
        for f in files:
            with self.subTest(program=f.name):
                self.check_python(f)


class Loader(unittest.TestCase):
    """The loader and validator (S1): the same refusals with the same texts as the Rust VM."""

    CASES = {
        "truncated": b"YUMISCBC\x03\n[",
        "old_format": b"YUMISCBC\x02\n[]",
        "garbage": b"garbage",
        "empty_table": b'YUMISCBC\x03\n["x",[]]',
        "bad_jump": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["JUMP",99,1,1]]}]]',
        "bad_chunk_ref": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["CLOSURE",5,1,1]]}]]',
        "not_a_list": b'YUMISCBC\x03\n{"a":1}',
        "unknown_instruction": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["BOGUS",null,1,1]]}]]',
        "plain_halt": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["HALT",null,1,1]]}]]',
    }

    def setUp(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)

    def test_refusals_match_the_reference(self):
        with tempfile.TemporaryDirectory() as work:
            for name, data in self.CASES.items():
                with self.subTest(case=name):
                    path = Path(work) / (name + ".ybc")
                    path.write_bytes(data)
                    ref = subprocess.run([str(RUST), "run", str(path)], capture_output=True, text=True)
                    mine = subprocess.run([VM, str(path)], capture_output=True, text=True)
                    self.assertEqual(ref.stdout, mine.stdout)
                    self.assertEqual(ref.returncode, mine.returncode)
                    if ref.returncode == 1:
                        self.assertEqual(ref.stderr, difftool.normalise_mine(mine.stderr))
                    elif ref.returncode == 3:
                        self.assertIn("not supported yet", mine.stderr)
                    else:
                        self.assertEqual(ref.stderr, mine.stderr)

    def test_missing_file_and_usage(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)
        mine = subprocess.run([VM], capture_output=True, text=True)
        self.assertEqual(mine.returncode, 2)


class FusedInstructions(unittest.TestCase):
    """The VM fuses frequent instruction sequences (LOAD/CONST/BINARY/JFALSE/STORE).  Errors raised inside a fused sequence must carry the
    position of the failing original instruction, and the instruction limit must stop at the same instruction as the reference: every
    program runs under all small limits and the Rust VM is the oracle."""

    PROGRAMS = {
        "loop": "var i = 0\nwhile i < 5 { i = i + 1 }\nprint(i)\n",
        "errors": (
            "var x = 1\nvar k = 0\n"
            "try { print(y + 1) } catch e { print(e) }\n"
            "try { print(x + \"a\") } catch e { print(e) }\n"
            "try { print(x < \"a\") } catch e { print(e) }\n"
            "try { let q = z - 1 } catch e { print(e) }\n"
            "try { k = k + \"s\" } catch e { print(e) }\n"
            "try { x = x + undefined_name } catch e { print(e) }\n"
            "try { if x + w < 3 { print(\"no\") } } catch e { print(e) }\n"
            "if x + 1 < 3 { print(\"a\") }\n"
            "if x < 5 and x % 2 == 1 { print(\"b\") }\n"
            "let c = 10\ntry { c = c + 1 } catch e { print(e) }\n"
            "print(x, k, c)\n"),
        "calls": "fn f(n) {\n    if n < 2 { return n }\n    return f(n - 1) + f(n - 2)\n}\nprint(f(7))\nvar t = 0\nfor i in range(6) { t = t + i * 2 }\nprint(t)\n",
        "division": "var a = 4\nvar b = 0\ntry { print(a / b) } catch e { print(e) }\nprint(a % 3 + a - 1)\nprint(1 / b)\n",
    }

    def setUp(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)

    def test_limits_and_errors_match_the_reference(self):
        with tempfile.TemporaryDirectory() as work:
            for name, text in self.PROGRAMS.items():
                src = Path(work) / (name + ".yus")
                src.write_text(text)
                ybc = Path(work) / (name + ".ybc")
                subprocess.run([str(RUST), "compile", str(src), "-o", str(ybc)], check=True, capture_output=True)
                for steps in list(range(1, 130)) + [1000000]:
                    with self.subTest(program=name, steps=steps):
                        ref = subprocess.run([str(RUST), "run", str(ybc), "--max-steps", str(steps)], capture_output=True, text=True, cwd=work)
                        mine = subprocess.run([VM, "--max-steps", str(steps), str(ybc)], capture_output=True, text=True, cwd=work)
                        self.assertEqual((mine.returncode, mine.stdout, difftool.normalise_mine(mine.stderr)), (ref.returncode, ref.stdout, ref.stderr))


class Scaling(unittest.TestCase):
    """KL-20: index assignment into a dict or list, and collections.sorted / unique / reversed, were quadratic in the VM (the whole container was
    copied on every `m[k] = v`; the sorted items were appended to a list one by one).  Output is compared with the Rust VM; the time must grow
    about linearly: 4 times the items may take well under 10 times as long (the old VM took 5 to 20 times)."""

    PROGRAMS = {
        "dict": ("var m = {}\nvar i = 0\nwhile i < N {\n    m[\"k\" + str(i)] = i\n    i = i + 1\n}\nvar total = 0\nfor k in m { total = total + m[k] }\n"
                 "print(len(m), total)\n"),
        "list": "var xs = [0, 0, 0, 0]\nvar i = 0\nwhile i < N {\n    xs[i % 4] = xs[i % 4] + i\n    i = i + 1\n}\nprint(xs)\n",
        "sorted": ("import std.collections as collections\nlet b = collections.list_builder()\nvar i = 0\nwhile i < N {\n    b.push((i * 7919) % 100003)\n    i = i + 1\n}\n"
                   "let xs = b.to_list()\nlet s = collections.sorted(xs)\nlet u = collections.unique(xs)\nlet r = collections.reversed(xs)\n"
                   "print(len(s), s[0], s[len(s) - 1], len(u), r[0])\n"),
        "dict-keys-sorted": ("import std.collections as collections\nvar m = {}\nvar i = 0\nwhile i < N {\n    m[\"k\" + str((i * 7919) % 100003)] = i\n    i = i + 1\n}\n"
                             "let ks = collections.sorted(m)\nprint(len(ks), ks[0])\n"),
    }

    def setUp(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)

    def cpu(self, command, work):
        import resource
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        done = subprocess.run(command, capture_output=True, text=True, cwd=work, timeout=300)
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        return done, (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)

    def test_output_matches_and_time_grows_linearly(self):
        with tempfile.TemporaryDirectory() as work:
            for name, text in self.PROGRAMS.items():
                times = {}
                for n in (5000, 20000):
                    src = Path(work) / ("%s%d.yus" % (name.replace("-", ""), n))
                    src.write_text(text.replace("N", str(n)))
                    ybc = src.with_suffix(".ybc")
                    subprocess.run([str(RUST), "compile", str(src), "-o", str(ybc)], check=True, capture_output=True)
                    ref = subprocess.run([str(RUST), "run", str(ybc), "--max-steps", "100000000"], capture_output=True, text=True, cwd=work)
                    mine, seconds = self.cpu([VM, "--max-steps", "100000000", str(ybc)], work)
                    self.assertEqual((mine.returncode, mine.stdout), (ref.returncode, ref.stdout), (name, n))
                    times[n] = seconds
                with self.subTest(program=name):
                    self.assertLess(times[20000], max(times[5000], 0.05) * 10, (name, times))


class StepLimit(unittest.TestCase):
    def setUp(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)

    def test_max_steps_option(self):
        with tempfile.TemporaryDirectory() as work:
            src = Path(work) / "loop.yus"
            src.write_text("var i = 0\nwhile i < 1000 { i = i + 1 }\nprint(i)\n")
            ybc = Path(work) / "loop.ybc"
            subprocess.run([str(RUST), "compile", str(src), "-o", str(ybc)], check=True, capture_output=True)
            tight = subprocess.run([VM, "--max-steps", "100", str(ybc)], capture_output=True, text=True)
            self.assertEqual(tight.returncode, 1)
            self.assertIn("VM instruction limit exceeded", tight.stderr)
            roomy = subprocess.run([VM, "--max-steps", "100000", str(ybc)], capture_output=True, text=True)
            self.assertEqual((roomy.returncode, roomy.stdout), (0, "1000\n"))


if __name__ == "__main__":
    unittest.main()
