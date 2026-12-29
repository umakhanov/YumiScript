"""`yumiscript run` builds the program and starts it; the virtual machine (`--vm`) does what cannot be built.  Both say the same.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_run_builds"""
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

import native_cli

NAN = 'let n = float("nan")\n'
SAME = {
    "a function above a function": 'fn a() { return b() }\nfn b() { return 1 }\nprint(a())\n',
    "an import that is not reached": 'let on = false\nif on {\n    import "side.yus" as side\n    print(side.x)\n}\nprint("end")\nif true {\n    import "side.yus" as side\n    print(side.x)\n}\n',
    "an import in a function": 'fn f() {\n    import "side.yus" as side\n    return side.up()\n}\nprint("begin")\nprint(f())\nprint(f())\n',
    "an import that fails runs again": 'fn f() { import "bad.yus" as bad }\nfor i in 1..3 { try { f() } catch e { print(i, e) } }\ntry { import "bad.yus" as b } catch e { print(e) }\nimport "side.yus" as side\nprint(side.x)\n',
    "an error passes a finally that catches one of its own": 'fn div(x) { return 1 / x }\nfn bad() { throw "no" }\nfn f() {\n    try { bad() } finally {\n        try { div(0) } catch e { print(e.message) }\n    }\n}\nf()\n',
    "the same with an error of the runtime": 'fn div(x) { return 1 / x }\nfn bad() { throw "no" }\nfn f() {\n    try { div(0) } finally {\n        try { bad() } catch e { print(e.message) }\n    }\n}\ntry { f() } catch e { print(e) }\nf()\n',
    "an import of something else": 'print("begin")\nimport "side.txt" as side\n',
    "an import that fails": 'fn f() {\n    import "bad.yus" as bad\n    return bad.x\n}\nprint("begin")\nf()\n',
    "an enum as a value": 'enum Color { RED, BLUE }\nlet x = Color\nprint(x, x.RED, x == Color, [x], x != Color)\nfor c in x { print("it", c) }\n'
                          'for f in [fn() => len(x), fn() => x["RED"], fn() => x.NONE, fn() => x(1), fn() => x.RED in x, fn() => x + 1] { try { print(f()) } catch e { print(e) } }\n'
                          'print({x: 1})\nfn status() { return Color }\nprint(status().BLUE)\nfn put(k) { k.RED = 1 }\ntry { put(x) } catch e { print(e) }\n',
    "functions as values": 'print(print, [str], {"a": abs})\ntry { print(input + "a") } catch e { print(e) }\nprint(len == len, len == abs)\nlet f = len\nprint(f([1, 2]), f)\nclass P(a) {}\nprint(P, P == P)\n',
    "one of several endings": 'print(string.ends_with("hello", ("lo", "x")), string.starts_with("hello", ("x", "he")), string.starts_with("a", ()))\n',
    "a plus in front": 'let x = 3\nprint(+x, +2.5, + -4, +true)\nfor v in ["a", null, [1]] { try { print(+v) } catch e { print(e) } }\n',
    "its own name": 'print(cli.program(), cli.args())\n',
    "a default value fails": 'fn bad() { return 1 / 0 }\nfn f(a, b = bad()) { return a }\nfn g() { return f(1) }\ng()\n',
    "arguments of a method that is missing": 'fn f() {\n    print("f")\n    return 1\n}\nlet x = 5\ntry { x.add(f()) } catch e { print(e) }\n',
    "a mistake before the start": 'print("a")\nlet x = \n',
    "a name that nobody made": 'print("a")\nprint(nobody)\n',
    "a variable below the function that names it": 'fn show() { return total }\ntry { print(show()) } catch e { print(e) }\nvar total = 5\nprint(show())\nfn more() { total += 1 }\nmore()\nprint(total)\n',
    "a member that an enum has not": 'enum Color { RED }\ntry { print(Color.values()) } catch e { print(e) }\nlet c = Color\ntry { print(c.values()) } catch e { print(e) }\n',
    "a status": 'print(1)\nsystem.exit(7)\n',
}


class RunBuilds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.yumiscript = native_cli.native()

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="run_builds_")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.tmp = self.dir / "tmp"
        self.tmp.mkdir()
        self.env = {"PATH": "/usr/bin:/bin", "YUMI_LANG": "en", "YUMI_HINTS": "1", "TMPDIR": str(self.tmp), "HOME": folder.name}
        (self.dir / "side.yus").write_text('print("side runs")\nvar x = 7\nfn up() {\n    x += 1\n    return x\n}\n')
        (self.dir / "side.txt").write_text("let x = 1\n")
        (self.dir / "bad.yus").write_text('print("bad begins")\nlet x = 1 / 0\n')

    def go(self, *args, text=None, env=None):
        if text is not None:
            (self.dir / "p.yus").write_text(text)
        done = subprocess.run([*self.yumiscript, *args], cwd=self.dir, env=env or self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        return done.returncode, done.stdout, done.stderr

    def nothing_left(self):
        self.assertEqual(os.listdir(self.tmp), [])

    def test_both_say_the_same(self):
        for name, text in SAME.items():
            with self.subTest(name):
                self.assertEqual(self.go("run", "p.yus", "a", "--b", text=text), self.go("run", "--vm", "p.yus", "a", "--b"))
                self.nothing_left()

    def test_not_a_number(self):
        """it equals nothing; another one is not found in a list, and a list equals itself whatever it holds"""
        text = NAN + 'let xs = [n, 1.0]\nprint(n == n, n != n, float("nan") in xs, [n] == [float("nan")], xs == xs)\n'
        self.assertEqual(self.go("run", "p.yus", text=text), (0, "false true false false true\n", ""))
        self.assertEqual(self.go("run", "--vm", "p.yus")[:2], (0, "false true false false true\n"))

    def test_what_is_no_ending(self):
        """the words of the reference, which the machine has not"""
        code, out, err = self.go("run", "p.yus", text='for f in [fn() => string.ends_with("a", ("b", 1)), fn() => string.ends_with("a", ["b"]), fn() => string.starts_with("a", 1)] { try { print(f()) } catch e { print(e.message) } }\n')
        self.assertEqual((code, [line.split(": ", 2)[-1] for line in out.splitlines()], err),
                         (0, ["tuple for endswith must only contain str, not int", "endswith first arg must be str or a tuple of str, not list", "startswith first arg must be str or a tuple of str, not int"], ""))

    def test_it_is_a_build(self):
        """a loop that takes the machine seconds"""
        text = "var s = 0\nfor i in range(20000000) { s += i % 7 }\nprint(s)\n"
        began = time.monotonic()
        self.assertEqual(self.go("run", "p.yus", text=text)[:2], (0, "59999997\n"))
        self.assertLess(time.monotonic() - began, 4)

    def test_what_belongs_to_the_machine_stays_there(self):
        text = "var s = 0\nfor i in range(100000) { s += i }\nprint(s)\n"
        code, _, err = self.go("run", "p.yus", "--max-steps", "1000", text=text)
        self.assertEqual(code, 1)
        self.assertIn("VM instruction limit exceeded", err)
        self.assertEqual(self.go("run", "--cache", "p.yus")[:2], (0, "4999950000\n"))
        self.assertEqual(len(list((self.dir / ".yumiscript-cache").glob("*.ybc"))), 1)
        self.assertEqual(self.go("compile", "p.yus", "-o", "p.ybc")[0], 0)
        self.assertEqual(self.go("run", "p.ybc")[:2], (0, "4999950000\n"))
        code, out, err = self.go("profile", "p.yus")
        self.assertEqual(code, 0)
        self.assertIn("4999950000", out)

    def test_finally_runs_when_the_program_is_stopped(self):
        loop = 'fn turn(n) {\n    try {\n        while n > 0 { let m = n }\n    } catch e { print("caught") } finally { print("inner") }\n}\ntry {\n    print("on")\n    turn(3)\n} catch e { print("caught") } finally { print("outer") }\n'
        for flags in ([], ["--vm"]):
            with self.subTest(flags=flags):
                code, out, err, _ = self.stop(loop, *flags)
                self.assertEqual((code, out), (130, "inner\nouter\n"), err)
                self.assertRegex(err, r"p\.yus:3:\d+: stopped with Ctrl\+C\n")

    def test_a_second_ctrl_c_ends_it_at_once(self):
        code, out, err, seconds = self.stop('import std.time as time\ntry {\n    print("on")\n    while true { let m = 1 }\n} finally {\n    print("last")\n    time.sleep(60)\n    print("never")\n}\n', again=True)
        self.assertEqual((code, out), (130, "last\n"), err)
        self.assertLess(seconds, 20)
        self.assertEqual(err.count("stopped with Ctrl+C"), 1, err)

    def test_finally_runs_when_the_stack_is_full(self):
        code, out, err = self.go("run", "p.yus", text='fn d(n) { return d(n + 1) }\ntry { d(1) } catch e { print("caught") } finally { print("last") }\n')
        self.assertEqual((code, out), (1, "last\n"))
        self.assertIn("maximum nesting or recursion depth exceeded", err)

    def stop(self, text, *flags, again=False):
        (self.dir / "p.yus").write_text(text)
        program = subprocess.Popen([*self.yumiscript, "run", *flags, "p.yus"], cwd=self.dir, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        self.assertEqual(program.stdout.readline(), "on\n")
        time.sleep(0.3)
        began = time.monotonic()
        program.send_signal(signal.SIGINT)
        if again:
            time.sleep(0.3)
            program.send_signal(signal.SIGINT)
        out, err = program.communicate(timeout=60)
        self.nothing_left()
        return program.returncode, out, err, time.monotonic() - began

    def both(self):
        """scratch files in memory, and in a folder as on macOS and Windows"""
        for where in ("memory", "files"):
            with self.subTest(where):
                yield where, dict(self.env, YUMI_SCRATCH=where)

    def left(self):
        return sorted(os.listdir(self.tmp))

    def test_nothing_is_left_when_it_is_killed(self):
        """the program goes with the command.  From a folder its file was gone when it began to run, and the folder goes with one of the next starts"""
        (self.dir / "p.yus").write_text('print("on")\nwhile true { let m = 1 }\n')
        for where, env in self.both():
            program = subprocess.Popen([*self.yumiscript, "run", "p.yus"], cwd=self.dir, env=env, stdout=subprocess.PIPE, text=True)
            self.assertEqual(program.stdout.readline(), "on\n")
            time.sleep(0.2)
            for folder in self.left():
                self.assertEqual(os.listdir(self.tmp / folder), [])
            program.kill()
            program.wait(20)
            self.assertEqual(program.stdout.read(), "", "the end of its output: the program has ended too")
            program.stdout.close()
            if where == "memory":
                self.nothing_left()
            else:
                self.assertEqual(len(self.left()), 1)
                os.utime(self.tmp / self.left()[0], (1, 1))
                self.assertEqual(self.go("run", "p.yus", text="print(1)\n", env=env)[:2], (0, "1\n"))
                self.nothing_left()

    def test_a_signal_in_the_first_moments(self):
        (self.dir / "p.yus").write_text("print(1)\n")
        for where, env in self.both():
            for i in range(80):
                program = subprocess.Popen([*self.yumiscript, "run", "p.yus"], cwd=self.dir, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
                time.sleep(i * 0.0004)
                program.send_signal((signal.SIGINT, signal.SIGTERM)[i % 2])
                self.assertIn(program.wait(20), (0, 130, 143, -signal.SIGINT, -signal.SIGTERM))
            self.nothing_left()

    def test_two_hundred_at_once(self):
        (self.dir / "p.yus").write_text("print(cli.args()[0])\n")
        for where, env in self.both():
            waiting = [subprocess.Popen([*self.yumiscript, "run", "p.yus", str(i)], cwd=self.dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for i in range(200)]
            self.assertEqual([program.communicate(timeout=120)[0] for program in waiting], ["%d\n" % i for i in range(200)])
            self.nothing_left()

    def test_nobody_else_reads_or_replaces_the_program(self):
        """another user looks at everything in the folder for temporary files while a program is built and runs"""
        if os.geteuid() != 0:
            self.skipTest("needs two users: run as root")
        # (where the other user can go)
        public = tempfile.TemporaryDirectory(prefix="run_builds_", dir="/tmp")
        self.addCleanup(public.cleanup)
        self.tmp = Path(public.name)
        self.env["TMPDIR"] = public.name
        os.chmod(self.tmp, 0o1777)
        (self.dir / "p.yus").write_text('let key = "the-secret-of-this-program"\nprint("on", len(key))\ntime.sleep(0.2)\n')
        spy = """import os, sys, time
os.setgroups([]); os.setgid(65534); os.setuid(65534)
end = time.time() + float(sys.argv[2]); found = 0; seen = 0
while time.time() < end:
    for folder, folders, names in os.walk(sys.argv[1]):
        seen += len(names) + len(folders)
        for name in names:
            try: found += b"the-secret-of-this-program" in open(os.path.join(folder, name), "rb").read()
            except OSError: pass
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try: target = os.listdir("/proc/%s/fd" % pid)
        except OSError: continue
        for n in target:
            try: found += b"the-secret-of-this-program" in open("/proc/%s/fd/%s" % (pid, n), "rb").read() if "memfd" in os.readlink("/proc/%s/fd/%s" % (pid, n)) else 0
            except OSError: pass
print(found, seen)
"""
        for where, env in self.both():
            for umask in (0o022, 0):
                watcher = subprocess.Popen([os.sys.executable, "-I", "-c", spy, str(self.tmp), "3"], stdout=subprocess.PIPE, text=True, cwd="/")
                time.sleep(0.3)
                for _ in range(8):
                    done = subprocess.run([*self.yumiscript, "run", "p.yus"], cwd=self.dir, env=env, capture_output=True, text=True, umask=umask)
                    self.assertEqual((done.returncode, done.stdout), (0, "on 26\n"), done.stderr)
                found, seen = watcher.communicate(timeout=60)[0].split()
                self.assertEqual(found, "0")
                self.assertEqual(int(seen) > 0, where == "files", "the other user looked where the scratch files are")
        # a folder where everybody may move the files of others: from memory it runs, a file is not put there
        os.chmod(self.tmp, 0o777)
        self.assertEqual(self.go("run", "p.yus")[:2], (0, "on 26\n"))
        code, out, err = self.go("run", "p.yus", env=dict(self.env, YUMI_SCRATCH="files"))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("chmod +t", err)

    def test_a_site_is_kept_as_well(self):
        """std.web is not on the machine: that way to a build is the same"""
        os.chmod(self.tmp, 0o755)
        (self.dir / "p.yus").write_text('import std.web as web\nlet app = web.app()\nprint("on")\ntime.sleep(30)\n')
        for where, env in self.both():
            program = subprocess.Popen([*self.yumiscript, "run", "p.yus"], cwd=self.dir, env=env, stdout=subprocess.PIPE, text=True)
            self.assertEqual(program.stdout.readline(), "on\n")
            time.sleep(0.2)
            for folder in self.left():
                self.assertEqual((os.stat(self.tmp / folder).st_mode & 0o777, os.listdir(self.tmp / folder)), (0o700, []))
            program.terminate()
            program.wait(20)
            program.stdout.close()
            self.nothing_left()

    def test_a_folder_that_starts_no_programs(self):
        """noexec, and one without room for the program: from memory it runs all the same; from a folder the machine does it, and a site says what to do"""
        if os.geteuid() != 0 or shutil.which("unshare") is None:
            self.skipTest("a file system of its own needs root and unshare")
        (self.dir / "p.yus").write_text('print("runs", cli.program())\n')
        (self.dir / "site.yus").write_text('import std.web as web\nlet app = web.app()\nprint("site")\n')
        for where, env in self.both():
            for options in ("noexec,size=4m", "size=60k"):
                for file, text in (("p.yus", "runs p.yus\n"), ("site.yus", "site\n")):
                    script = 'mount -t tmpfs -o %s none "$TMPDIR" || exit 99; "$0" run %s; code=$?; ls "$TMPDIR"; exit $code' % (options, file)
                    done = subprocess.run(["unshare", "-m", "sh", "-c", script, *self.yumiscript], cwd=self.dir, env=env, capture_output=True, text=True, timeout=60)
                    if done.returncode == 99:
                        self.skipTest("mounting is not allowed here: " + done.stderr)
                    if where == "memory" or file == "p.yus":
                        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, text, ""))
                    else:
                        self.assertNotEqual(done.returncode, 0)
                        self.assertEqual(done.stdout, "")
                        if "noexec" in options:
                            self.assertIn("give another directory in TMPDIR", done.stderr)
                        self.assertNotIn("yumiscript.yus:", done.stderr)

    def test_a_folder_that_is_none(self):
        (self.dir / "file").write_text("x")
        for name in ("file", "none"):
            env = dict(self.env, TMPDIR=str(self.dir / name), YUMI_SCRATCH="files")
            code, out, err = self.go("run", "p.yus", text="print(1)\n", env=env)
            self.assertEqual((code, out), (1, ""))
            self.assertRegex(err, r"^YumiScript error: no place for temporary files, .*/%s .*: give another directory in TMPDIR\n$" % name)
            self.assertEqual(self.go("run", "p.yus", env=dict(env, YUMI_SCRATCH="memory"))[:2], (0, "1\n"))

    def test_a_source_that_cannot_be_read(self):
        if os.geteuid() != 0:
            self.skipTest("needs another user: run as root")
        (self.dir / "p.yus").write_text("print(1)\n")
        os.chmod(self.dir / "p.yus", 0)
        os.chmod(self.dir, 0o755)
        tools = self.dir / "tools"
        shutil.copytree(Path(self.yumiscript[0]).parent, tools, ignore=lambda folder, names: [n for n in names if n not in ("yumiscript", "yumic", "yumiscript-vm", "tools")])
        done = subprocess.run([tools / "yumiscript", "run", "p.yus"], cwd=self.dir, env={**self.env, "TMPDIR": "/tmp"}, capture_output=True, text=True, user=65534, group=65534, extra_groups=[])
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertRegex(done.stderr, r"^YumiScript error: \[Errno 13\] Permission denied: '.*p\.yus'")
        self.assertNotIn("yumiscript.yus:", done.stderr)

    def test_the_program_starts_itself(self):
        text = 'if len(cli.args()) > 0 {\n    print("again", cli.args()[0], cli.program())\n    system.exit(3)\n}\nlet done = process.run([system.executable(), "two words"])\nprint(done["code"], done["stdout"])\n'
        for where, env in self.both():
            code, out, err = self.go("run", "p.yus", text=text, env=env)
            self.assertEqual((code, err), (0, ""))
            self.assertRegex(out, r"^3 again two words /proc/[0-9]+/exe\n\n$")
        # the program of the tests of the platforms: arguments, streams, a child with children of its own
        shutil.copy(Path(__file__).resolve().parent / "platform/programs/sys_process.yus", self.dir / "own.yus")
        built = subprocess.run([*self.yumiscript, "build", "own.yus", "-o", "own"], cwd=self.dir, env=self.env, capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        wanted = subprocess.run([self.dir / "own"], cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=120)
        code, out, err = self.go("run", "own.yus")
        self.assertEqual((code, out.replace(os.path.realpath(self.dir) + "/", "")), (wanted.returncode, wanted.stdout))
        self.assertIn("own.yus:" + wanted.stderr.split("own.yus:")[1].strip(), err)

    def test_what_a_child_knows(self):
        """the name of the program that `run` started is not the name of the programs that it starts"""
        (self.dir / "child.yus").write_text('print(cli.program(), system.getenv("YUMI_TOLD"), system.getenv("YUMI_PROGRAM"))\nlet o = cli.options({"n": 1})\n')
        self.assertEqual(subprocess.run([*self.yumiscript, "build", "child.yus", "-o", "child"], cwd=self.dir, env=self.env, capture_output=True).returncode, 0)
        code, out, err = self.go("run", "p.yus", "--help", text='print(process.run(["./child", "--help"])["stdout"])\nlet o = cli.options({"n": 1})\n')
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"^\./child null null\nusage: child \[")
        self.assertIn("\nusage: p.yus [", out)

    def test_without_a_standard_input(self):
        (self.dir / "p.yus").write_text("print(1 / 0)\n")
        for flag in ("", "--vm"):
            done = subprocess.run(["sh", "-c", '"$0" run %s p.yus <&-' % flag, *self.yumiscript], cwd=self.dir, env=self.env, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertRegex(done.stderr, r"p\.yus:1:7: division by zero\n")

    def test_ctrl_c_while_it_waits_for_a_line(self):
        (self.dir / "p.yus").write_text('try {\n    print("on")\n    let line = input()\n} finally { print("last") }\n')
        program = subprocess.Popen([*self.yumiscript, "run", "p.yus"], cwd=self.dir, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
                                   preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        self.assertEqual(program.stdout.readline(), "on\n")
        time.sleep(0.3)
        program.send_signal(signal.SIGINT)
        self.assertEqual(program.wait(20), 130)
        out, err = program.communicate()
        self.assertEqual(out, "last\n")
        self.assertRegex(err, r"p\.yus:3:\d+: stopped with Ctrl\+C\n")

    def test_a_program_that_is_no_file(self):
        """a pipe is read once.  Errors name it as the person did, and it can import what lies in the current folder"""
        text = 'import "side.yus" as side\nprint(side.x, cli.program(), cli.args())\nprint(1 / 0)\n'
        for flag in ("", "--vm"):
            done = subprocess.run([*self.yumiscript, "run", *flag.split(), "/dev/stdin", "a"], cwd=self.dir, env=self.env, input=text, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stdout), (1, "side runs\n7 /dev/stdin [a]\n"), done.stderr)
            self.assertRegex(done.stderr, r"^YumiScript error: /dev/stdin:3:7: division by zero\n  print\(1 / 0\)\n        \^\n")
            done = subprocess.run([*self.yumiscript, "run", *flag.split(), "/dev/stdin"], cwd=self.dir, env=self.env, input="let x = \n", capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertRegex(done.stderr, r"^YumiScript error: /dev/stdin:1:9: expected expression")
        self.nothing_left()

    def test_a_command_leaves_nothing_in_the_folder_of_the_person(self):
        before = sorted(os.listdir(self.dir))
        self.assertEqual(self.go("-c", 'import "side.yus" as side ; print(side.up())')[:2], (0, "side runs\n8\n"))
        program = subprocess.Popen([*self.yumiscript, "-c", 'print("on") ; time.sleep(30)'], cwd=self.dir, env=self.env, stdout=subprocess.PIPE, text=True)
        self.assertEqual(program.stdout.readline(), "on\n")
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        program.kill()
        program.wait(20)
        program.stdout.close()
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        self.nothing_left()

    def test_why_it_is_slow(self):
        """what the compiler refuses runs on the machine; a person is told, a pipe is not"""
        text = "let h = fn(a) => a\nprint(h(a = 1))\n"
        code, out, err = self.go("run", "p.yus", text=text)
        self.assertEqual((code, out), (0, "1\n"))
        self.assertRegex(err, r"^note: this program cannot be built yet \(.* at 2:7\), so it runs slowly, step by step\n$")
        self.assertEqual(self.go("run", "p.yus", env=dict(self.env, YUMI_HINTS="0")), (0, "1\n", ""))
        self.assertEqual(self.go("run", "--vm", "p.yus"), (0, "1\n", ""))

    def test_a_link_to_the_program(self):
        """imports are looked for beside the file, not beside the link"""
        (self.dir / "links").mkdir()
        (self.dir / "p.yus").write_text('import "side.yus" as side\nprint(side.x)\n')
        (self.dir / "links/q.yus").symlink_to("../p.yus")
        self.assertEqual(self.go("run", "links/q.yus")[:2], (0, "side runs\n7\n"))
        self.assertEqual(self.go("run", "--vm", "links/q.yus")[:2], (0, "side runs\n7\n"))
        self.assertEqual(self.go("build", "links/q.yus", "-o", "q")[0], 0)
        self.assertEqual(subprocess.run([self.dir / "q"], capture_output=True, text=True).stdout, "side runs\n7\n")

    def test_tests_are_built_too(self):
        (self.dir / "test_a.yus").write_text("fn test_one() { testing.equal(1, 1) }\nfn test_two() {\n    var s = 0\n    for i in range(20000000) { s += i % 7 }\n    testing.equal(s, 1)\n}\n")
        (self.dir / "test_b.yus").write_text("print(1 / 0)\n")
        began = time.monotonic()
        code, out, err = self.go("test", ".")
        self.assertLess(time.monotonic() - began, 8)
        self.assertEqual(code, 1)
        self.assertIn("  ok   test_one\n", out)
        self.assertRegex(out + err, r"FAIL test_two: .*test_a\.yus:5:\d+: std\.testing\.equal: values are not equal: got 59999997, expected 1")
        self.assertRegex(err, r"FAIL (?:\./)?test_b\.yus .*test_b\.yus:1:7: division by zero\n  print\(1 / 0\)\n        \^\n  Hint: ")
        self.nothing_left()

    def test_a_test_that_ends_the_program_has_not_passed(self):
        """and those behind it are named as not run; the same on the machine"""
        folder = self.dir / "t"
        folder.mkdir()
        (folder / "test_a.yus").write_text("fn test_one() { system.exit(0) }\nfn test_two() { testing.equal(1, 2) }\n")
        (folder / "test_b.yus").write_text("fn test_one() { }\nfn test_two() { system.exit(4) }\nfn test_three() { }\n")
        (folder / "test_c.yus").write_text("fn test_one() { }\nsystem.exit(0)\n")
        (folder / "test_d.yus").write_text("fn deep(n) { return deep(n + 1) }\nfn test_one() { deep(1) }\nfn test_two() { }\n")
        # (a file that calls its tests itself gives its own status)
        (folder / "test_e.yus").write_text("fn test_one() { print(1) }\ntest_one()\nsystem.exit(0)\n")
        code, out, err = self.go("test", "t")
        self.assertEqual(code, 1)
        ended = "  FAIL %s: the program ended here with status %d (system.exit), so this test has not passed\n"
        self.assertEqual(out, ended % ("test_one", 0) + "  not run: test_two\n" + "  ok   test_one\n" + ended % ("test_two", 4) + "  not run: test_three\n" + ended % ("test_one", 0)
                         + "  FAIL test_one: the error below ended the whole program\n  not run: test_two\n" + "1\nPASS t/test_e.yus\n1/5 passed\n")
        self.assertEqual([line for line in err.splitlines() if line.startswith("FAIL")][:3],
                         ["FAIL t/test_a.yus 2 of 2 test functions did not run to their end", "FAIL t/test_b.yus 2 of 3 test functions did not run to their end",
                          "FAIL t/test_c.yus 1 of 1 test functions did not run to their end"])
        self.assertIn("maximum nesting or recursion depth exceeded", err)
        # what cannot be built runs on the machine
        (folder / "test_a.yus").write_text("let h = fn(a) => a\nh(a = 1)\nfn test_one() { system.exit(0) }\nfn test_two() { testing.equal(1, 2) }\n")
        code, out, err = self.go("test", "t/test_a.yus")
        self.assertEqual((code, out), (1, ended % ("test_one", 0) + "  not run: test_two\n0/1 passed\n"))
        # a chosen one alone
        (folder / "test_f.yus").write_text("fn test_f1() { system.exit(0) }\nfn test_f2() { }\n")
        self.assertEqual(self.go("test", "t", "test_f2")[:2], (0, "  ok   test_f2\nPASS t/test_f.yus\n1/1 passed\n"))
        self.nothing_left()

    def test_many_small_tests(self):
        """the next file is built while a test runs"""
        folder = self.dir / "many"
        folder.mkdir()
        for i in range(60):
            (folder / ("test_%02d.yus" % i)).write_text("fn test_n%d() { testing.equal(%d, %s) }\n" % (i, i, i if i % 20 else "-1"))
        (folder / "test_30.yus").write_text("let x = \n")
        code, out, err = self.go("test", "many")
        self.assertEqual(code, 1)
        self.assertEqual([line for line in out.splitlines() if line.startswith("PASS")], ["PASS many/test_%02d.yus" % i for i in range(60) if i % 20 and i != 30])
        self.assertEqual([line.split(" ")[1] for line in err.splitlines() if line.startswith("FAIL")], ["many/test_%02d.yus" % i for i in (0, 20, 30, 40)])
        self.assertTrue(out.endswith("56/60 passed\n"))
        self.nothing_left()

    def test_an_output_that_is_full(self):
        for flag in ([], ["--vm"]):
            (self.dir / "p.yus").write_text("print(1)\n")
            with open("/dev/full", "w") as full:
                done = subprocess.run([*self.yumiscript, "run", *flag, "p.yus"], cwd=self.dir, env=self.env, stdout=full, stderr=subprocess.PIPE, text=True)
            self.assertEqual((done.returncode, done.stderr), (1, "YumiScript error: standard output cannot be written: [Errno 28] No space left on device\n"))


if __name__ == "__main__":
    unittest.main()
