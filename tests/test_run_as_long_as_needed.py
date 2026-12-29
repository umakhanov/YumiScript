"""`yumiscript run` and `yumiscript test` count no steps; Ctrl+C stops a program on the virtual machine and says where it stood.

Run:  cd tests && PYTHONPATH=.. python3 -m unittest -v test_run_as_long_as_needed      (YUMI_TEST_EXE names a finished `yumiscript`; without it the tools are built from the seed)"""
import os
import pty
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import native_cli  # noqa: E402

MILLION = "var x = 0\nfor i in range(1000000) { x += i }\nprint(x)\n"
EVER = """fn turn(n) {
    while n > 0 { let m = n }
}
try { turn(3) } catch e { print("caught") } finally { print("finally") }
"""


class AsLongAsNeeded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.yumiscript = native_cli.native()

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="steps_")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.env = {"PATH": "/usr/bin:/bin", "YUMI_LANG": "en", "TMPDIR": folder.name, "HOME": folder.name}

    def go(self, *args, text=MILLION, name="p.yus", command=None):
        (self.dir / name).write_text(text)
        done = subprocess.run([*(command or self.yumiscript), *args], cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=300)
        return done.returncode, done.stdout, done.stderr

    def test_a_million_turns(self):
        self.assertEqual(self.go("run", "p.yus"), (0, "499999500000\n", ""))
        self.assertEqual(self.go("run", "p.yus", "--vm", command=[sys.executable, str(ROOT / "yumiscript.py")]), (0, "499999500000\n", ""), "the reference")
        rust = ROOT / "native_runtime/target/release/yumiscript"
        if rust.exists():
            self.assertEqual(self.go("run", "p.yus", command=[str(rust)]), (0, "499999500000\n", ""), "the machine in Rust")

    def test_a_long_test(self):
        code, out, _ = self.go("test", "test_p.yus", name="test_p.yus", text="fn test_sum() {\n    var x = 0\n    for i in range(1000000) { x += i }\n    testing.equal(x, 499999500000)\n}\n")
        self.assertEqual((code, out.splitlines()[-1]), (0, "1/1 passed"), out)

    def test_the_limit_is_there_when_asked_for(self):
        code, out, err = self.go("run", "p.yus", "--max-steps", "1000")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("p.yus:2:", err)
        self.assertIn("VM instruction limit exceeded", err)

    def stop(self, *args, text, name="p.yus", wait=1.5, group=False, hints="1"):
        (self.dir / name).write_text(text)
        p = subprocess.Popen([*self.yumiscript, *args], cwd=self.dir, env={**self.env, "YUMI_HINTS": hints}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        time.sleep(wait)
        began = time.time()
        (os.killpg if group else os.kill)(p.pid, signal.SIGINT)
        p.wait(20)
        took = time.time() - began
        out, err = p.communicate()
        return p.returncode, out, err, took

    def test_ctrl_c_names_the_place_and_runs_finally(self):
        for group in (True, False):         # from a terminal the whole group gets the signal, from `kill` one process
            with self.subTest(group=group):
                code, out, err, took = self.stop("run", "p.yus", text=EVER, group=group)
                self.assertEqual((code, out), (130, "finally\n"), err)
                self.assertRegex(err, r"p\.yus:2:\d+: stopped with Ctrl\+C")
                self.assertRegex(err, r"turn called at \S*p\.yus:4:7")
                self.assertIn("something inside must change its condition", err)
                self.assertLess(took, 1)
        self.assertNotIn("Hint", self.stop("run", "p.yus", text=EVER, hints="0")[2])

    def test_ctrl_c_while_it_waits(self):
        code, _, err, took = self.stop("run", "p.yus", text="print(1)\ntime.sleep(60)\n")
        self.assertEqual(code, 130)
        self.assertIn("p.yus:2:1: stopped with Ctrl+C", err)
        self.assertNotIn("Hint", err)
        self.assertLess(took, 1)
        self.assertEqual(self.stop("run", "p.yus", text='let name = input("? ")\nprint(name)\n')[0], 130)

    def test_ctrl_c_in_a_test(self):
        code, _, err, _ = self.stop("test", "test_p.yus", name="test_p.yus", text="fn test_ever() {\n    while true { }\n}\n")
        self.assertEqual(code, 130)
        self.assertIn("STOPPED test_p.yus", err)
        self.assertRegex(err, r"test_p\.yus:2:\d+: stopped")

    def test_the_word_about_a_build(self):
        """only on a terminal, only after a program that worked for more than two seconds"""
        long = MILLION.replace("1000000", "8000000")
        self.assertEqual(self.go("run", "--vm", "p.yus", text=long)[2], "")
        self.env["YUMI_HINTS"] = "1"
        self.assertEqual(self.go("run", "--vm", "p.yus", text=long)[2], "note: this took a while; `yumiscript build p.yus` makes a program that does it faster\n")
        self.assertEqual(self.go("run", "--vm", "p.yus", text="time.sleep(2.5)\n")[2], "")
        self.assertEqual(self.go("run", "--vm", "p.yus")[2], "")

    def test_on_a_real_terminal(self):
        (self.dir / "p.yus").write_text(EVER)
        pid, fd = pty.fork()
        if pid == 0:
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            os.chdir(self.dir)
            os.execve(self.yumiscript[0], [*self.yumiscript, "run", "p.yus"], self.env)
        time.sleep(1.5)
        os.write(fd, b"\x03")
        seen = b""
        try:
            while True:
                seen += os.read(fd, 4096)
        except OSError:
            pass
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 130, seen)
        self.assertEqual(seen.count(b"stopped with Ctrl+C"), 1, seen)
        self.assertEqual(seen.count(b"finally\r\n"), 1, seen)
        self.assertIn(b"Hint: ", seen)


if __name__ == "__main__":
    unittest.main()
