"""`yumiscript run` of a program that is built (it imports a module that the virtual machine lacks) tells its errors as the machine does: the line of the source, who called, the hint;
Ctrl+C says where the program stood.  A built program that is started by hand is as before.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_built_errors"""
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest

import native_cli

BUILT = "import std.decimal as only_here\n"
MACHINE = "import std.string as only_here\n"
ERRORS = [
    'fn f(x) { return 1 / x }\nprint("a")\nf(0)\n',
    'fn d(n) {\n    if n == 0 { return [1, 2][5] }\n    return d(n - 1)\n}\nd(30)\n',
    'throw "x"\n',
    'throw "two\\nlines"\n',
    'let name = "Ann"\nprint(name + 5)\n',
    'let m = {"a": 1}\nprint(m["b"])\n',
    'let n = int("12a")\n',
    'import std.system as system\nprint(1)\nsystem.exit(7)\n',
    'print("fine")\n',
]
SPIN = 'fn spin(n) {\n    var i = 0\n    print("on")\n    while true { i = i + 1 }\n}\nspin(3)\n'


class BuiltErrors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.yumiscript = native_cli.native()

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="built_errors_")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        (self.dir / "tmp").mkdir()
        self.env = {"PATH": "/usr/bin:/bin", "YUMI_LANG": "en", "YUMI_HINTS": "1", "TMPDIR": str(self.dir / "tmp"), "HOME": folder.name}

    def tearDown(self):
        self.assertEqual(os.listdir(self.dir / "tmp"), [], "nothing is left behind")

    def go(self, text):
        (self.dir / "p.yus").write_text(text)
        done = subprocess.run([*self.yumiscript, "run", "p.yus"], cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=300)
        return done.returncode, done.stdout, done.stderr

    def stop(self, text, group=False, signals=1):
        """start, wait for the line "on", press Ctrl+C: status, the rest of the output, the errors, the seconds"""
        (self.dir / "p.yus").write_text(text)
        program = subprocess.Popen([*self.yumiscript, "run", "p.yus"], cwd=self.dir, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        self.assertEqual(program.stdout.readline(), "on\n")
        time.sleep(0.3)
        began = time.monotonic()
        if group:
            os.killpg(program.pid, signal.SIGINT)
        else:
            program.send_signal(signal.SIGINT)
        code = program.wait(60)
        seconds = time.monotonic() - began
        out, err = program.stdout.read(), program.stderr.read()
        for stream in (program.stdin, program.stdout, program.stderr):
            stream.close()
        return code, out, err, seconds

    def test_as_the_machine_tells_it(self):
        for text in ERRORS:
            with self.subTest(text):
                self.assertEqual(self.go(BUILT + text), self.go(MACHINE + text))

    def test_an_endless_call(self):
        code, _, err = self.go(BUILT + "fn d(n) { return d(n + 1) }\nd(1)\n")
        self.assertEqual(code, 1)
        self.assertIn("p.yus:2:18: maximum nesting or recursion depth exceeded\n  fn d(n) { return d(n + 1) }\n                   ^\n  d called at ", err)
        self.assertIn("a function calls itself again and again", err)

    def test_stopped_in_a_loop(self):
        for group in (False, True):
            with self.subTest(group=group):
                code, out, err, _ = self.stop(BUILT + SPIN, group)
                self.assertEqual((code, out), (130, ""), err)
                self.assertRegex(err, r"^YumiScript error: /.*/p\.yus:5:\d+: stopped with Ctrl\+C\n      while true \{ i = i \+ 1 \}\n +\^\n  spin called at /.*/p\.yus:7:1\n  Hint: ")

    def test_stopped_while_it_sleeps(self):
        code, out, err, seconds = self.stop(BUILT + 'import std.time as time\nprint("on")\ntime.sleep(30)\nprint("after")\n')
        self.assertEqual((code, out), (130, ""), err)
        self.assertIn("p.yus:4:1: stopped with Ctrl+C\n", err)
        self.assertLess(seconds, 20)

    def test_stopped_while_it_waits_for_a_line(self):
        code, out, err, _ = self.stop(BUILT + 'print("on")\nlet x = input()\nprint("after")\n')
        self.assertEqual((code, out), (130, ""), err)
        self.assertRegex(err, r"^YumiScript error: /.*/p\.yus:3:9: stopped with Ctrl\+C\n  let x = input\(\)\n +\^\n$")

    def test_stopped_with_workers(self):
        text = 'import std.parallel as parallel\nfn w(n) {\n    var i = 0\n    while true { i = i + 1 }\n    return i\n}\nprint("on")\nprint(parallel.map(w, [1, 2, 3]))\n'
        for group in (False, True):
            with self.subTest(group=group):
                code, out, err, _ = self.stop(text, group)
                self.assertEqual((code, out), (130, ""), err)
                self.assertEqual(err.count("stopped with Ctrl+C"), 1, err)
                self.assertIn("p.yus:8:", err)

    def test_a_program_that_watches_ctrl_c_itself(self):
        text = 'import std.signal as signal\nimport std.time as time\nlet s = signal.watch(["INT"])\nprint("on")\nwhile signal.read(s) == null { time.sleep(0.05) }\ntime.sleep(2)\nprint("closed")\n'
        self.assertEqual(self.stop(BUILT + text)[:3], (0, "closed\n", ""))

    def test_a_program_of_its_own(self):
        """without the command the errors go to standard error, and Ctrl+C ends the program at once"""
        (self.dir / "p.yus").write_text(BUILT + SPIN)
        subprocess.run([*self.yumiscript, "build", "p.yus", "-o", "p"], cwd=self.dir, env=self.env, check=True, capture_output=True, timeout=300)
        for env in (self.env, {**self.env, "YUMI_TOLD": ""}):
            program = subprocess.Popen(["./p"], cwd=self.dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
            self.assertEqual(program.stdout.readline(), "on\n")
            program.send_signal(signal.SIGINT)
            self.assertEqual((program.wait(60), program.stderr.read()), (-signal.SIGINT, ""))
            program.stdout.close()
            program.stderr.close()


if __name__ == "__main__":
    unittest.main()
