"""What the optimizer of the native compiler relies on, and programs that do the opposite (tests/fixtures/broken_promises, written by hand).

The compiler leaves checks out where it knows something: a list was looked at before the loop, a number is small, a variable is a float without a box, a field has its place, a function stands
where it was called, a list has one holder.  Each program breaks one of these: another name of the same list, a change by a function, a closure, a thread, `next()` or the function of a sort
in the middle of a loop, a child with other fields, numbers at the edge of 63 bits, an error half way through a statement.  Files of a program with an import lie in a folder of its name.

Every program runs on the Python reference and as a native program built in the usual way, without the optimizer (--no-opt), with every check that was left out made all the same
(--check-elided), with the collector at every third allocation, and for ARM64 under qemu (YUMI_QEMU_AARCH64; without it that part is NOT MEASURED).  Output, errors with their places and the
exit status are the same everywhere.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_broken_promises          (ONLY="NAME NAME" picks programs, JOBS=4)"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ROOT / "tests" / "fixtures" / "broken_promises"
COMPILER = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
QEMU = os.environ.get("YUMI_QEMU_AARCH64") or shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
STRESS = {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}


def said(argv, folder, **env):
    """what a program wrote and its exit status; the reference shows the line of the mistake below an error, a native program does not"""
    done = subprocess.run([str(a) for a in argv], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=300, env={**os.environ, **env})
    out, err = [re.sub(r"/\S*/", "", part.decode("utf-8", "replace")) for part in (done.stdout, done.stderr)]
    return out, [line for line in err.splitlines() if line.strip() and (not line.startswith("  ") or " called at " in line)], done.returncode


class BrokenPromises(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ways = {"native": [], "without the optimizer": ["--no-opt"], "with every check": ["--check-elided"]}
        with tempfile.TemporaryDirectory(prefix="promise_") as work:
            (Path(work) / "a.yus").write_text("print(1)\n")
            done = subprocess.run([COMPILER, "build", "a.yus", "-o", "a", "--profile=v3", "--check-elided"], cwd=work, capture_output=True, text=True)
        if done.returncode == 2 and "unknown option --check-elided" in done.stdout + done.stderr:
            print("NOT MEASURED: --check-elided, this compiler does not have it", file=sys.stderr)
            del cls.ways["with every check"]
        # `yumiscript run`: the virtual machine; --max-steps keeps it from building the program instead, what it cannot run it refuses
        cls.home = tempfile.TemporaryDirectory(prefix="promise_home_")
        cls.addClassCleanup(cls.home.cleanup)
        for tool, source in (("yumiscript", "cli/yumiscript"), ("yumiscript-vm", "vm/yumiscript_vm")):
            subprocess.run([COMPILER, "build", ROOT / "selfhost" / (source + ".yus"), "-o", Path(cls.home.name) / tool, "--profile=v3"], check=True, capture_output=True)
        (Path(cls.home.name) / "yumic").symlink_to(COMPILER.resolve())

    def one(self, program):
        source = program / "main.yus" if program.is_dir() else program
        with tempfile.TemporaryDirectory(prefix="promise_") as work:
            wanted = said([sys.executable, ROOT / "yumiscript.py", "run", source], work)
            wrong = []

            def compare(what, got):
                if got != wanted:
                    wrong.append(f"{program.stem}, {what}:\n    reference {wanted}\n    here      {got}")
            for what, flags in self.ways.items():
                built = said([COMPILER, "build", source, "-o", Path(work) / "p", "--profile=v3", *flags], work)
                if built[2]:
                    compare(what + ", building", built)
                    continue
                compare(what, said(["./p"], work))
                if what != "without the optimizer":
                    compare(what + ", collecting all the time", said(["./p"], work, **STRESS))
            ran = said([Path(self.home.name) / "yumiscript", "run", "--max-steps", "300000000", source], work)
            compare("yumiscript run", ran)
            if QEMU:
                built = said([COMPILER, "build", source, "-o", Path(work) / "a", "--profile=v3", "--target=aarch64-linux"], work)
                compare("ARM64", built if built[2] else said([QEMU, "./a"], work))
            return wrong

    def test_all_programs(self):
        chosen = os.environ.get("ONLY", "").split()
        programs = [p for p in sorted(PROGRAMS.iterdir()) if (p.is_dir() or p.suffix == ".yus") and (not chosen or p.stem in chosen)]
        self.assertGreaterEqual(len(programs), 1 if chosen else 150)
        with ThreadPoolExecutor(int(os.environ.get("JOBS") or min(4, os.cpu_count() or 1))) as pool:
            for program, wrong in zip(programs, pool.map(self.one, programs)):
                with self.subTest(program=program.stem):
                    self.assertFalse(wrong, "\n" + "\n".join(wrong))
        if not QEMU:
            print("NOT MEASURED: ARM64 (YUMI_QEMU_AARCH64)", file=sys.stderr)

    def test_a_loop_without_an_end_meets_the_time_limit(self):
        """the loop asks a word that a signal sets (rt/coro.yus): the usual build, the one without the optimizer and the one with every check"""
        for flags in self.ways.values():
            with self.subTest(flags=flags), tempfile.TemporaryDirectory(prefix="promise_") as work:
                (Path(work) / "s.yus").write_text(SITE)
                self.assertEqual(said([COMPILER, "build", "s.yus", "-o", "s", "--profile=v3", *flags], work)[2], 0)
                server = subprocess.Popen(["./s"], cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                try:
                    address = server.stdout.readline().strip()
                    for page, wanted in (("/quick", 200), ("/calls", 503), ("/lists", 503), ("/empty", 503), ("/quick", 200)):
                        try:
                            with urllib.request.urlopen(address + page, timeout=30) as answer:
                                status = answer.status
                        except urllib.error.HTTPError as e:
                            status = e.code
                        except OSError as e:
                            status = f"no answer ({e}), the server ended with {server.poll()}"
                        self.assertEqual((page, status), (page, wanted))
                finally:
                    server.kill()
                    server.wait()
                    server.stdout.close()


SITE = """let app = web.app()
fn step(x) { return x % 5 + 1 }
fn calls(req) {
    var i = 1
    while i > 0 { i = step(i) }
    return web.text("never")
}
fn lists(req) {
    var xs = [1.5, 2.5]
    var i = 0
    while xs[i] > 0.0 {
        xs[i] = xs[i] + 1.0
        i = 1 - i
    }
    return web.text("never")
}
fn empty(req) { while true { } }
web.get(app, "/quick", fn(req) => web.text("hi"))
web.get(app, "/calls", calls)
web.get(app, "/lists", lists)
web.get(app, "/empty", empty)
web.cpu_limit(app, 1)
web.run(app, 0)
"""


if __name__ == "__main__":
    unittest.main()
