"""The unified command line written in YumiScript (selfhost/cli/yumiscript.yus) against the Rust `yumiscript` (native_runtime/target/release/yumiscript).

All tools are built from this tree: the bootstrap seed builds a compiler, the compiler builds yumic (the native compiler), yumiscript-vm
(selfhost/vm/yumiscript_vm.yus), yumiscript-ypm (selfhost/ypm/main.yus) and yumiscript (the CLI) side by side in one directory, which is where the CLI
looks for them.  Every case runs the same arguments through both command lines in the same directory and compares exit status, standard output
and standard error (the texts that are the same by design); the places where they differ by design are tested on their own and listed in
docs/stages/g.md.  The Rust binary is `native_runtime/target/release/yumiscript` (or YUMI_RUST); without it the differential cases are
reported by tearDownModule as not run (a skip is not a pass).

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_cli_yumiscript
"""
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
RUST = Path(os.environ.get("YUMI_RUST", ROOT / "native_runtime" / "target" / "release" / "yumiscript"))
SKIPPED = []
_tmp = None
TOOLS = None
CLI = None


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))


def setUpModule():
    global _tmp, TOOLS, CLI
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-cli-")
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
    build(stage, ROOT / "selfhost" / "vm" / "yumiscript_vm.yus", TOOLS / "yumiscript-vm")
    build(stage, ROOT / "selfhost" / "ypm" / "main.yus", TOOLS / "yumiscript-ypm")
    build(stage, ROOT / "selfhost" / "cli" / "edit.yus", TOOLS / "yumiscript-edit")
    build(stage, ROOT / "selfhost" / "cli" / "sim.yus", TOOLS / "yumiscript-sim")
    build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", TOOLS / "yumiscript")
    CLI = TOOLS / "yumiscript"


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()
    if SKIPPED:
        print("\ncli tests: not run for lack of the Rust binary: " + ", ".join(SKIPPED), file=sys.stderr)


def run(binary, args, cwd, stdin=b"", env=None):
    environment = {"PATH": "/usr/bin:/bin"}
    environment.update(env or {})
    r = subprocess.run([str(binary), *args], cwd=cwd, input=stdin, capture_output=True, timeout=300, env=environment)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def without_usage(text):
    """how a command is written is told in the words of help.yus (tests/test_cli_help.py), what is wrong with this line in those of the reference"""
    return re.sub(r"(?s)\Ausage: .*?\n(?=yumiscript [\w-]+: error: )", "", text)


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="case-", dir=_tmp.name))
        # a private temporary directory for every command of the case: a test that looks for leftovers looks here, never in the shared /tmp
        # (other tests, other worktrees and other agents run at the same time)
        self.tmp = Path(tempfile.mkdtemp(prefix="tmp-", dir=_tmp.name))

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def mine(self, *args, stdin=b"", env=None):
        environment = {"TMPDIR": str(self.tmp)}
        environment.update(env or {})
        return run(CLI, args, self.dir, stdin, environment)

    def same_as_rust(self, *args, stdin=b"", compare_stderr=True):
        if not RUST.exists():
            SKIPPED.append("%s (%s)" % (self.id().split(".")[-1], RUST))
            self.skipTest("the Rust yumiscript is not built: %s" % RUST)
        mine = self.mine(*args, stdin=stdin)
        theirs = run(RUST, args, self.dir, stdin)
        self.assertEqual(mine[0], theirs[0], "exit status of %r: %r against %r" % (args, mine, theirs))
        self.assertEqual(mine[1], theirs[1], "standard output of %r" % (args,))
        if compare_stderr:
            self.assertEqual(without_usage(mine[2]), without_usage(theirs[2]), "standard error of %r" % (args,))
        return mine


class PythonOracle(Case):
    """The Python reference (yumiscript.py) is the oracle for the commands the Rust yumiscript does not have."""

    def same_as_python(self, *args, stdin=b"", compare_stderr=True, env=None):
        mine = self.mine(*args, stdin=stdin, env=env)
        environment = {"PATH": "/usr/bin:/bin", "PYTHONIOENCODING": "utf-8"}
        environment.update(env or {})
        r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), *args], cwd=self.dir, input=stdin, capture_output=True, timeout=300, env=environment)
        theirs = (r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"))
        self.assertEqual(mine[0], theirs[0], "exit status of %r: %r against %r" % (args, mine, theirs))
        self.assertEqual(mine[1], theirs[1], "standard output of %r" % (args,))
        if compare_stderr:
            self.assertEqual(without_usage(mine[2]), without_usage(theirs[2]), "standard error of %r" % (args,))
        return mine


class InlineAndRunOptionTests(PythonOracle):
    def test_dash_c_runs_code_like_the_python_cli(self):
        self.write("lib.yus", "fn twice(x) { return x * 2 }\n")
        cases = ['print(1 + 2)', 'print("a", [1, 2], {"k": 1})', 'let x = 5\nprint(x * x)', 'import std.system as system\nprint("bye")\nsystem.exit(7)',
                 'import "lib.yus" as l\nprint(l.twice(21))', 'print(1 / 0)', 'throw "custom"', 'let = 3', 'print(nope)', 'print(1 +)', '', 'let xs = [1]\nprint(xs[4])',
                 'import std.cli as cli\nprint(cli.args())\nprint(cli.program())']
        for code in cases:
            self.same_as_python("-c", code)
        self.same_as_python("-c", "import std.cli as cli\nprint(cli.args())", "--", "x")
        self.assertEqual(list(self.dir.glob(".yumiscript-inline-*")) + list(self.dir.glob("*.ybc")), [])

    def test_dash_c_usage_errors_exit_2(self):
        for args in (["-c"], ["-c", "print(1)", "extra"], ["-c", "-x"], ["-c", "print(1)", "--", "x"]):
            code, out, err = self.mine(*args)
            self.assertEqual((code, out), (2, ""), args)
            self.assertTrue(err.startswith("usage: yumiscript -c [-h] code\n"), err)
        code, out, err = self.mine("-c", "-h")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("usage: yumiscript -c [-h] code\n"), out)

    def test_a_file_name_is_run_without_the_word_run(self):
        self.write("hello.yus", 'import std.cli as cli\nprint("hello", cli.args())\n')
        self.write("bad.yus", "let = 1\n")
        self.same_as_python("hello.yus")
        self.same_as_python("bad.yus")
        self.same_as_python("nothere.yus", compare_stderr=False)
        # words behind the file are the program's (until 1.0 they were an error)
        self.assertEqual(self.same_as_python("hello.yus", "extra", "--more")[:2], (0, "hello [extra, --more]\n"))

    def test_run_source_root_runs_a_moved_bytecode_file_like_the_python_cli(self):
        self.write("proj/main.yus", 'import "lib.yus" as l\nprint(l.f())\n')
        self.write("proj/lib.yus", "fn f() { return 11 }\n")
        self.same_as_python("compile", "proj/main.yus", "-o", "main.ybc")
        shutil.copytree(self.dir / "proj", self.dir / "moved")
        (self.dir / "moved" / "lib.yus").write_text("fn f() { return 12 }\n")
        self.same_as_python("run", "main.ybc", "--source-root", "moved")
        self.same_as_python("run", "main.ybc", "--source-root", "nowhere")
        self.same_as_python("run", "proj/main.yus", "--source-root", "moved")
        self.assertEqual(self.mine("run", "main.ybc", "--source-root", "moved")[:2], (0, "12\n"))

    def test_the_arguments_of_a_program_need_no_dashes(self):
        self.write("p.yus", "import std.cli as cli\nprint(cli.args())\n")
        for args in (["10", "km", "mi"], ["a", "--b", "c d", "-h"], ["-", "x"], ["a", "--", "b"], ["--", "--vm", "x"], ["--vm", "a", "--vm"], ["--max-steps", "5000", "n", "--max-steps", "1"], ["x", "--help"], []):
            self.same_as_python("run", "p.yus", *args)
        self.same_as_python("run", "--vm", "p.yus", "one")
        # -h in front of the file still is the help of the command
        self.assertIn("usage: yumiscript run", self.mine("run", "-h", "p.yus")[1])
        self.assertEqual(self.mine("run", "p.yus", "--help")[:2], (0, "[--help]\n"))

    def test_a_program_that_lists_a_folder_runs(self):
        self.write("d/b.txt", "xy")
        self.write("p.yus", 'import std.files as files\nfiles.write_text("made", "1")\nfiles.mkdir("d/e")\nfiles.rename("made", "d/a")\n'
                   'print(files.list("d"), files.list_dir("d"), files.size("d/b.txt"), files.stat("d/e")["kind"])\nfiles.remove("d/a")\nfiles.remove_dir("d/e")\nprint(files.list("d"))\n')
        for more in ({}, {"YUMI_RUN_VM_ONLY": "1"}):      # on the virtual machine itself, not by a native build behind its back
            code, out, err = self.mine("run", "p.yus", env=more)
            self.assertEqual((code, out.splitlines()[-1], err), (0, "[b.txt]", ""))

    def test_a_program_the_machine_cannot_run_has_not_begun_there(self):
        # the refusal comes before the first line of the program: it is built natively and its work is done once
        self.write("p.yus", 'import std.files as files\nvar old = ""\nif files.exists("log") { old = files.read_text("log") }\nfiles.write_text("log", old + "x")\nfiles.chmod("log", 384)\nprint("done")\n')
        self.assertEqual(self.mine("run", "p.yus")[:2], (0, "done\n"))
        self.assertEqual((self.dir / "log").read_text(), "x")

    def test_a_name_of_the_program_is_not_a_library_function_the_machine_lacks(self):
        # std.crypto.open is native only; a function `open` of the program's own must not send it to a native build, whose error comes without the source line
        self.write("p.yus", 'import std.crypto as crypto\nfn open() { throw "shut " + crypto.sha256("x") }\nopen()\n')
        self.same_as_python("run", "p.yus")
        code, out, err = self.mine("run", "p.yus", env={"YUMI_RUN_VM_ONLY": "1"})
        self.assertEqual((code, out), (1, ""))
        self.assertIn("uncaught exception: shut 2d71", err)
        lines = err.rstrip().splitlines()
        self.assertTrue(lines[2].endswith("^"), err)
        self.assertRegex(lines[3], "^  open called at .*p.yus:3:1$")
        self.assertEqual(len(lines), 4, err)

    def test_run_cache_keeps_one_bytecode_file_per_source_and_reuses_it(self):
        self.write("p.yus", 'import std.cli as cli\nprint("hi", cli.args())\n')
        self.assertEqual(self.mine("run", "p.yus", "--cache", "--", "a")[:2], (0, "hi [a]\n"))
        files = list((self.dir / ".yumiscript-cache").glob("*.ybc"))
        self.assertEqual(len(files), 1, files)
        stamp = files[0].stat().st_mtime_ns
        self.assertEqual(self.mine("run", "p.yus", "--cache")[:2], (0, "hi []\n"))
        self.assertEqual([f.stat().st_mtime_ns for f in (self.dir / ".yumiscript-cache").glob("*.ybc")], [stamp])
        # a damaged cache file is replaced, a changed source gets a new file
        files[0].write_bytes(b"garbage")
        self.assertEqual(self.mine("run", "p.yus", "--cache")[:2], (0, "hi []\n"))
        self.assertTrue(files[0].read_bytes().startswith(b"YUMISCBC"))
        self.write("p.yus", 'print("changed")\n')
        self.assertEqual(self.mine("run", "p.yus", "--cache")[:2], (0, "changed\n"))
        self.assertEqual(len(list((self.dir / ".yumiscript-cache").glob("*.ybc"))), 2)

# `run --workers N` (round 20; it was exit 3 before).  The supervisor of the reference is yumiscript_core/workers.py; the native one builds the program once
# and starts N copies of the executable.  The arguments and the failures are compared with the Python CLI; a group of two is compared with a group of
# two reference workers over one request script (the program and the script of tests/test_native_web_workers.py), then killed and stopped.
def session_processes(leader):
    """pids of the live processes in the session `leader` started, the leader itself not included."""
    out = subprocess.run(["ps", "-e", "-o", "sid=,pid=,stat="], capture_output=True, text=True).stdout
    rows = [line.split() for line in out.splitlines() if line.strip()]
    # a zombie is no process any more (where nothing reaps the orphans of a container, the SQLite helper of a stopped worker stays one)
    return [int(pid) for sid, pid, stat in rows if int(sid) == leader and int(pid) != leader and not stat.startswith("Z")]


class WorkersArgumentTests(PythonOracle):
    def test_values_and_failures_agree_with_the_python_cli(self):
        self.write("hello.yus", 'print("hi")\n')
        self.write("bad.yus", "let = 1\n")
        for args in (["run", "hello.yus", "--workers", "0"], ["run", "hello.yus", "--workers", "33"], ["run", "hello.yus", "--workers", "-4"],
                     ["run", "hello.yus", "--workers", "abc"], ["run", "hello.yus", "--workers", "2.5"], ["run", "hello.yus", "--workers", ""],
                     ["run", "hello.yus", "--workers"], ["run", "--workers", "1", "hello.yus"], ["run", "hello.yus", "--workers=1"],
                     ["run", "hello.yus", "--workers=0"], ["run", "hello.yus", "--workers", "+1"], ["run", "hello.yus", "--workers", " 1 "]):
            self.same_as_python(*args)

    def test_a_group_cannot_be_nested(self):
        self.write("hello.yus", 'print("hi")\n')
        self.same_as_python("run", "hello.yus", "--workers", "2", env={"YUMI_WORKERS": "2"})
        self.same_as_python("run", "hello.yus", "--workers", "1", env={"YUMI_WORKERS": "2"})

    def test_a_program_that_never_serves_stops_the_group_like_the_reference(self):
        # worker 0 prints and ends without an address: "worker 0 did not start serving"; what it printed comes first, on standard output
        self.write("hello.yus", 'print("hi")\n')
        code, out, err = self.same_as_python("run", "hello.yus", "--workers", "2")
        self.assertEqual((code, out), (1, "hi\n"))
        self.assertEqual(err, "YumiScript error: worker 0 did not start serving; see its messages above\n")
        self.assertEqual(list(self.tmp.iterdir()), [], "the program, the shared directory and the temporary files are removed")

    def test_a_program_with_a_compile_error_shows_the_error_and_stops(self):
        self.write("bad.yus", "let = 1\n")
        code, out, err = self.mine("run", "bad.yus", "--workers", "2")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("bad.yus:1:", err)
        self.assertTrue(err.endswith("YumiScript error: worker 0 did not start serving; see its messages above\n"), err)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_a_saved_bytecode_file_is_refused_with_a_reason(self):
        self.write("hello.yus", 'print("hi")\n')
        self.assertEqual(self.mine("compile", "hello.yus", "-o", "hello.ybc")[0], 0)
        code, out, err = self.mine("run", "hello.ybc", "--workers", "2")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("--workers needs a source file", err)

    def test_a_group_that_keeps_crashing_stops(self):
        # every worker prints an address, lives a second and ends: restarted, and after more than 5 restarts in 30 s the group stops
        self.write("flap.yus", 'import std.time as time\nprint("http://127.0.0.1:1")\ntime.sleep(1)\n')
        theirs = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", "--workers", "2", "flap.yus"], cwd=self.dir, capture_output=True, text=True, timeout=300,
                                 env={**os.environ, "PYTHONUNBUFFERED": "1"})  # the reference block-buffers a program's print when stdout is a pipe; the native binary writes at once
        code, out, err = self.mine("run", "--workers", "2", "flap.yus")
        for what, result in (("native", (code, out, err)), ("reference", (theirs.returncode, theirs.stdout, theirs.stderr))):
            self.assertEqual(result[0], 1, what)
            self.assertEqual(result[1], "http://127.0.0.1:1\n", what)
            self.assertTrue(result[2].endswith("YumiScript error: workers keep crashing (more than 5 restarts in 30 s); stopping\n"), (what, result[2]))
            self.assertGreaterEqual(result[2].count("exited with code 0; restarting"), 6, what)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_a_dead_group_directory_is_swept_by_the_next_yumiscript(self):
        old = self.tmp / "yumiscript-99999999-0123456789abcdef.workers"
        old.mkdir()
        (old / "state.sqlite").write_text("x")
        (old / "state.sqlite-wal").write_text("x")
        recent = self.tmp / "yumiscript-99999998-0123456789abcdef.workers"
        recent.mkdir()
        os.utime(old, (1, 1))
        self.write("hello.yus", 'print("hi")\n')
        self.assertEqual(self.mine("run", "hello.yus")[:2], (0, "hi\n"))
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists(), "a directory younger than a minute is left alone")


class WorkersGroupTests(Case):
    @classmethod
    def setUpClass(cls):
        import test_native_sqlite
        cls.helpers, problem = test_native_sqlite.helper_dir()
        if problem:
            raise unittest.SkipTest("the sqlite helper is needed for the shared state of the group: " + problem)

    def start(self, command, env):
        process = subprocess.Popen(command, cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, start_new_session=True)
        self.addCleanup(self.reap, process)
        line = process.stdout.readline().strip()
        self.assertTrue(line.startswith("http://127.0.0.1:"), "no address: %r %s" % (line, process.stderr.read(400) if process.poll() is not None else ""))
        return process, int(line.rsplit(":", 1)[1])

    @staticmethod
    def reap(process):
        if process.poll() is None:
            try:
                os.killpg(process.pid, 9)
            except OSError:
                pass
            process.wait()
        for stream in (process.stdout, process.stderr):
            stream.close()

    def environment(self, native):
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": str(self.tmp), "YUMI_HELPER_DIR": str(self.helpers)}
        if not native:
            env = dict(os.environ, TMPDIR=str(self.tmp))
        return env

    def stop(self, process):
        process.send_signal(15)
        code = process.wait(30)
        return code

    def test_two_workers_share_sessions_guards_and_limits_like_the_reference(self):
        import re
        import time
        from test_native_web_workers import PROGRAM, STEPS
        from test_native_web_tier2 import run_script
        self.write("app.yus", PROGRAM)
        answers = {}
        for native in (True, False):
            if not native and importlib.util.find_spec("uvicorn") is None:
                self.skipTest("NOT MEASURED: the comparison with the reference, whose --workers needs uvicorn (pip install uvicorn); the native group was run and checked")
            command = [str(CLI), "run", "--workers", "2", "app.yus"] if native else [sys.executable, str(ROOT / "yumiscript.py"), "run", "--workers", "2", "app.yus"]
            process, port = self.start(command, self.environment(native))
            began = time.monotonic()
            answers[native] = run_script(port, [step for step in STEPS])
            elapsed = time.monotonic() - began
            # Retry-After is what is LEFT of the 60 s window, so it depends on the clock: each side is checked against its own elapsed time
            for answer in answers[native]:
                for name, value in answer[1]:
                    if name == "retry-after":
                        self.assertTrue(60 - elapsed - 1 <= int(value) <= 60, "retry-after %s after %.1f s" % (value, elapsed))
            self.assertEqual(sorted(session_processes(process.pid)) != [], True)
            self.assertEqual(self.stop(process), 0, "a stop by SIGTERM is a normal end")
            self.assertEqual(session_processes(process.pid), [], "no worker is left")
        self.assertEqual(len(answers[False]), len(answers[True]))

        def worker_free(answer):
            return (answer[0], [(k, "WINDOW" if k == "retry-after" else v) for k, v in answer[1]], re.sub(r'"worker": "[0-9-]+"', '"worker": "W"', answer[2]))
        mine = [step for step in STEPS if step[0] not in ("sleep", "forget", "stash", "restore")]
        problems = ["%s\n  reference %s\n  native    %s" % (step, str(want)[:400], str(got)[:400])
                    for step, want, got in zip(mine, answers[False], answers[True]) if worker_free(want) != worker_free(got)]
        self.assertEqual(problems, [], "\n".join(problems[:4]))
        served = {m.group(1) for a in answers[True] for m in [re.search(r'"worker": "([0-9-]+)"', a[2])] if m}
        self.assertEqual(served, {"0", "1"}, "both native workers served requests")
        self.assertIn(429, [a[0] for a in answers[True]])
        self.assertEqual(list(self.tmp.iterdir()), [], "the executable and the shared directory are removed")

    def test_a_killed_worker_is_restarted_and_the_group_goes_on(self):
        import time
        from test_native_web_workers import PROGRAM
        from test_native_web_tier2 import exchange
        self.write("app.yus", PROGRAM)
        process, port = self.start([str(CLI), "run", "--workers", "3", "app.yus"], self.environment(True))
        workers = session_processes(process.pid)
        self.assertEqual(len(workers), 3)
        os.kill(workers[1], 9)
        deadline = time.time() + 20
        while time.time() < deadline:
            now = session_processes(process.pid)
            if len(now) == 3 and workers[1] not in now:
                break
            time.sleep(0.2)
        else:
            self.fail("the killed worker was not replaced: %r" % session_processes(process.pid))
        self.assertEqual(exchange(port, "GET", "/visit")[0][0], 200)
        self.assertEqual(self.stop(process), 0)
        self.assertEqual(session_processes(process.pid), [])
        self.assertRegex(process.stderr.read(), r"worker [012] exited with code -9; restarting\n")
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_when_the_supervisor_is_killed_no_worker_survives(self):
        import time
        from test_native_web_workers import PROGRAM
        self.write("app.yus", PROGRAM)
        process, port = self.start([str(CLI), "run", "--workers", "2", "app.yus"], self.environment(True))
        self.assertEqual(len(session_processes(process.pid)), 2)
        os.kill(process.pid, 9)
        process.wait()
        deadline = time.time() + 10
        while session_processes(process.pid) and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual(session_processes(process.pid), [], "die_with_parent: the workers end with the supervisor")
        # what is left (the directory, named with the dead pid; the executable was in memory) is removed by the next yumiscript once it is older than a minute
        left = sorted(path.name for path in self.tmp.iterdir())
        self.assertEqual(len(left), 1, left)
        self.assertRegex(left[0], r"^yumiscript-%d-.*\.workers$" % process.pid)


class ToolCommandTests(PythonOracle):
    """disasm, repl, profile and doctor (the Python CLI has them; the Rust yumiscript does not)"""

    def test_disasm_prints_the_same_listing_as_the_python_cli(self):
        shutil.copytree(ROOT / "examples" / "modules", self.dir / "modules")
        self.write("d.yus", 'import std.system as system\nfn f(a, b) { return a + b * 2.5 }\nlet xs = [1, "two", 3.0, true, null, {"k": [1, 2]}]\n'
                   'print(xs, f(1, 2), -5, 10 ** 30, "tab\\t\\"q\\" \\\\ \\u00e9 \\u2603\\n")\nfor x in xs { print(x) }\ntry { throw "e" } catch e { print(e) }\n')
        self.write("s.yus", 'print("it\'s", "say \\"hi\\"", "both \' and \\"", "\\u0001x\\u007f", "\\u200b|\\u00a0|\\u00ad|\\u2028|\\ufeff", "Привет, мир", '
                   '"\\\\ back \\r\\n\\t", 10000000000000000.0, 0.00000015, 123456789012345678901234567890, -0.0, 0.1)\n')
        for source in ("d.yus", "s.yus", "modules/main.yus", "modules/scores.yus"):
            self.same_as_python("disasm", source)
        self.same_as_python("compile", "d.yus", "-o", "d.ybc")
        self.same_as_python("disasm", "d.ybc")
        self.write("bad.yus", "let = 1\n")
        self.same_as_python("disasm", "bad.yus")
        self.same_as_python("disasm", "nothere.yus", compare_stderr=False)
        self.write("junk.ybc", "garbage")
        code, out, err = self.mine("disasm", "junk.ybc")
        self.assertEqual((code, out, err), (1, "", "YumiScript error: invalid bytecode: unsupported magic or format version (v3 only)\n"))
        self.same_as_python("disasm")      # round 10: no file means the project entry (here: no yumiscript.toml)

    def test_disasm_of_the_selfhost_sources_matches_the_python_listing(self):
        # a sample of large real programs: the compiler's own lexer and values, the VM's loader
        for source in ("selfhost/lexer.yus", "selfhost/values.yus", "selfhost/vm/loader.yus"):
            expected = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "disasm", str(ROOT / source)], capture_output=True, text=True, cwd=self.dir)
            code, out, err = self.mine("disasm", str(ROOT / source))
            self.assertEqual((code, err), (expected.returncode, expected.stderr), source)
            self.assertEqual(out, expected.stdout, source)

    SESSIONS = [
        "let x = 1\nprint(x + 1)\nlet x = 5\nprint(x)\nprint(1/0)\nfn f(a) {\n  return a * 2\n}\nprint(f(4))\nlet y = [1,\n2]\nprint(y)\nlet = 3\nprint(nope)\nprint(\"after\")\n:quit\nprint(\"not run\")\n",
        'throw "boom"\nprint(5)\n', "import std.system as system\nprint(1)\nsystem.exit(4)\nprint(2)\n", "let x = [1,2,3\nprint(x)\n]\nprint(x)\n",
        'print("a"\n\nprint("b")\n', 'let s = "abc\nprint(s)\n', "import std.cli as cli\nprint(cli.args(), cli.program())\n",
        "let a = input()\nprint(a)\nhello\nprint(2)\n", "1 + 2\nlet y = 3 + 4\ny\nprint(y)\n", ":quit\nprint(1)\n", "  :quit  \nprint(1)\n",
        "fn g() {\n  :quit\n}\n", 'import "lib.yus" as l\nprint(l.twice(4))\n', "print(1)\r\nprint(2)\r\n", "fn f() {\nprint(3)", "print(1)\nprint(2/0)", "",
        "let a = 1\nlet a = 2\nprint(a)\n  \nx = 3\n", "var n = 0\nfn bump() { n = n + 1 }\nbump()\nbump()\nprint(n)\n", "return 5\nprint(1)\n", "break\nprint(2)\n",
        'print("é☃ ünï")\nprint(len("é☃"))\n', 'try { throw "x" } catch e { print("caught", e) }\nfor i in range(3) { print(i) }\n',
        'let m = {"a": 1}\nprint(m["b"])\nprint(m)\n', "record P { x: int }\nprint(P(1))\nprint(P(\"s\"))\n", "print(1)\n}\nprint(2)\n",
        "print(xs[0])\nlet xs = []\nprint(xs[0])\n", 'import "badlib.yus" as b\nprint(1)\n', 'import "boomlib.yus" as b\nb.boom()\nprint("ok")\n',
        'import std.json as json\nprint(json.parse("[1,"))\nprint("next")\n', "if true {\nprint(1)\n} else {\nprint(2)\n}\nprint(3)\n", "print(1); print(2)\n",
    ]

    def test_repl_sessions_match_the_python_session(self):
        self.write("lib.yus", "fn twice(x) { return x * 2 }\n")
        self.write("badlib.yus", "let = 1\n")
        self.write("boomlib.yus", "fn boom() {\n  return 1 / 0\n}\n")
        for text in self.SESSIONS:
            self.same_as_python("repl", stdin=text.encode())

    def test_repl_recovers_from_runaway_programs_and_prompts_only_on_a_terminal(self):
        # the Python session has no limit (it runs a loop for ever and overflows its own stack on deep recursion); here each statement gets the step
        # budget again and a failure leaves the session usable
        text = b"var i = 0\nwhile true { i = i + 1 }\nprint(\"alive\")\nfn f(n) { return f(n + 1) }\nf(0)\nprint(i > 0)\n"
        r = subprocess.run([str(TOOLS / "yumiscript-vm"), "--repl", "--max-steps", "20000"], input=text, capture_output=True, timeout=120, cwd=self.dir)
        self.assertEqual(r.returncode, 0, r)
        self.assertEqual(r.stdout.decode(), "alive\ntrue\n")
        self.assertEqual(r.stderr.decode().count("YumiScript error: <repl>:"), 2, r.stderr)
        self.assertNotIn(b"yumiscript> ", r.stdout)

    def test_repl_and_doctor_and_profile_arguments(self):
        for command in ("repl", "doctor"):
            code, out, err = self.mine(command, "x")
            self.assertEqual((code, out), (2, ""), command)
            self.assertTrue(err.startswith("usage: yumiscript %s\n" % command), err)
            self.assertEqual(self.mine(command, "-h"), self.mine("help", command))

    def test_doctor_reports_the_toolchain(self):
        code, out, err = self.mine("doctor")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertRegex(lines[0], r"^YumiScript \d+\.\d+\.\d+\S*$")
        self.assertEqual(lines[1], "Toolchain directory: %s" % TOOLS.resolve())
        for name in ("yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim"):
            self.assertIn("  %s: ok (%s)" % (name, TOOLS.resolve() / name), lines)
        self.assertTrue(any(line.startswith("Platform: Linux") for line in lines), out)
        self.assertRegex(lines[-1], r"^C compiler: (cc|gcc|clang|unavailable)$")
        # the C compiler line follows the Python CLI's rule (cc, gcc, clang on PATH)
        python = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "doctor"], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}).stdout.splitlines()
        self.assertEqual(lines[-1], python[-1])
        empty = self.dir / "empty"
        empty.mkdir()
        code, out, err = self.mine("doctor", env={"YUMI_HOME": str(empty)})
        self.assertEqual(code, 1)
        self.assertIn("  yumic: missing (%s/yumic)" % empty, out)
        self.assertIn("5 tool(s) of the toolchain missing", err)
        nopath = self.mine("doctor", env={"PATH": ""})
        self.assertEqual(nopath[0], 0)
        self.assertTrue(nopath[1].endswith("C compiler: unavailable\n"), nopath[1])

    def test_profile_runs_the_program_and_lists_functions_by_vm_steps(self):
        self.write("pr.yus", "fn fib(n) {\n    if n < 2 { return n }\n    return fib(n - 1) + fib(n - 2)\n}\nfn work() {\n    var t = 0\n"
                   "    for i in range(20) { t = t + fib(8) }\n    return t\n}\nprint(work())\n")
        code, out, err = self.mine("profile", "pr.yus")
        self.assertEqual((code, out), (0, "420\n"))
        rows = [line.split() for line in err.splitlines() if ":" in line and "pr.yus" in line]
        by_name = {row[-1]: row for row in rows}
        self.assertEqual(set(by_name), {"pr.yus:<main>", "pr.yus:work", "pr.yus:fib"})
        total = int(err.split()[0])
        self.assertEqual(int(by_name["pr.yus:<main>"][2]), total)
        self.assertEqual(sum(int(row[1]) for row in rows), total)
        # fib calls itself: 1 outermost call per work() iteration, recursive calls counted in the first column, "cumulative" counts the outer ones
        self.assertEqual(by_name["pr.yus:fib"][0], "%d/20" % (20 * 67))
        self.assertEqual(int(by_name["pr.yus:fib"][1]), int(by_name["pr.yus:fib"][2]))
        self.assertIn("VM steps in", err)
        # the program's own status and error are kept, the table comes first
        self.write("boom.yus", "fn f() { return 1 / 0 }\nprint(f())\n")
        code, out, err = self.mine("profile", "boom.yus")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("boom.yus:f", err)
        self.assertLess(err.index("boom.yus:f"), err.index("YumiScript error:"))
        self.write("exit.yus", "import std.system as system\nfn f() { system.exit(5) }\nf()\n")
        code, out, err = self.mine("profile", "exit.yus")
        self.assertEqual(code, 5)
        self.assertIn("exit.yus:f", err)
        self.write("args.yus", "import std.cli as cli\nprint(cli.args())\n")
        self.assertEqual(self.mine("profile", "args.yus", "--", "a")[:2], (0, "[a]\n"))
        for args in (["profile", "a.yus", "b.yus"], ["profile", "--vm", "pr.yus"]):
            code, out, err = self.mine(*args)
            self.assertEqual((code, out), (2, ""), args)
            self.assertTrue(err.startswith("usage: yumiscript profile [FILE.yus]\n"), err)
        # the Python CLI prints the table of cProfile (Python functions) on standard error and the program's output on standard output
        python = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "profile", "pr.yus"], capture_output=True, text=True, cwd=self.dir)
        self.assertEqual(python.stdout, "420\n")
        self.assertIn("function calls", python.stderr)


class ProjectEntryTests(PythonOracle):
    """run, profile and disasm without a file take [package] entry of the yumiscript.toml around the working directory"""

    def project(self, entry="src/main.yus", body='print("from the project")\n'):
        self.write("yumiscript.toml", '[package]\nname = "demo"\nversion = "0.1.0"\nentry = "%s"\n\n[dependencies]\n' % entry)
        self.write("src/main.yus", body)

    def test_run_disasm_and_profile_use_the_project_entry(self):
        self.project()
        (self.dir / "deep" / "er").mkdir(parents=True)
        self.same_as_python("run")
        self.same_as_python("run", "--max-steps", "100000")
        self.same_as_python("disasm")
        code, out, err = self.mine("profile")
        self.assertEqual((code, out), (0, "from the project\n"))
        self.assertIn("VM steps in", err)
        # from a subdirectory the manifest is looked for upwards
        for command in ("run", "disasm"):
            theirs = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), command], cwd=self.dir / "deep" / "er", capture_output=True, text=True)
            mine = run(CLI, [command], self.dir / "deep" / "er")
            self.assertEqual(mine, (theirs.returncode, theirs.stdout, theirs.stderr), command)

    def test_project_entry_errors_read_like_the_python_cli(self):
        self.same_as_python("run")      # no yumiscript.toml anywhere above: "yumiscript.toml not found" (the temporary directory has none)
        self.project(entry="src/nothere.yus")
        self.same_as_python("run")
        self.write("yumiscript.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
        self.same_as_python("run")
        self.write("yumiscript.toml", "garbage = = \n")
        self.same_as_python("run")
        self.write("yumiscript.toml", '[package]\nname = "x"\nversion = "0.1.0"\nentry = "../evil.yus"\n')
        self.same_as_python("run")
        self.write("yumiscript.toml", '[package]\nname = "x"\nversion = "0.1.0"\nentry = "link.yus"\n')
        self.write("real.yus", "print(7)\n")
        (self.dir / "link.yus").symlink_to("real.yus")
        self.same_as_python("run")
        self.same_as_python("disasm")


class DebugTests(PythonOracle):
    """yumiscript debug: the stop lines and the print / break / continue / quit commands against `python3 yumiscript.py debug` (it stops before every statement node
    and prints FILE:LINE KIND; this one stops before every source line and prints FILE:LINE and the line), then the commands only this one has"""

    PROGRAM = ("fn add(a, b) {\n    let s = a + b\n    return s * 2\n}\nlet x = add(1, 2)\nlet y = add(x, 3)\nlet words = [\"a\", \"b\"]\n"
               "print(x, y)\nprint(words)\n")
    LOOP = "var total = 0\nfor i in range(3) {\n    total = total + i\n}\nlet done = total\nprint(done)\n"

    def debug_both(self, name, script):
        mine = self.mine("debug", name, stdin=script.encode())
        theirs = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "debug", name], cwd=self.dir, input=script.encode(), capture_output=True, timeout=120)
        return mine, (theirs.returncode, theirs.stdout.decode(), theirs.stderr.decode())

    @staticmethod
    def lines_of(stderr):
        out = []
        for row in stderr.splitlines():
            if ".yus:" in row and row.split(":")[-1].split()[0].isdigit():
                out.append(int(row.split(":")[-1].split()[0]))
        return out

    def test_stepping_stops_on_the_same_lines_as_the_python_debugger(self):
        self.write("p.yus", self.PROGRAM)
        mine, theirs = self.debug_both("p.yus", "s\n" * 40)
        self.assertEqual((mine[0], mine[1]), (theirs[0], theirs[1]))
        self.assertEqual(mine[0], 0)
        self.assertEqual(self.lines_of(mine[2]), self.lines_of(theirs[2]))
        self.assertEqual(self.lines_of(mine[2]), [1, 5, 2, 3, 6, 2, 3, 7, 8, 9])
        # the output of the program is identical; the prompt is on standard output in both
        self.assertEqual(mine[1].count("(yumiscript) "), theirs[1].count("(yumiscript) "))

    def test_print_break_continue_quit_and_end_of_input(self):
        self.write("p.yus", self.PROGRAM)
        for script in ("break 8\nc\nprint x\nprint y\nprint words\nc\n", "break 3\nc\nprint a\nprint s\nc\nprint a\nq\n", "print nope\nq\n", "c\n", "", "\n\n\nq\n",
                       "print x\nfoo\nq\n"):
            mine, theirs = self.debug_both("p.yus", script)
            self.assertEqual(mine[0], theirs[0], script)
            self.assertEqual(mine[1], theirs[1], script)
            self.assertEqual(self.lines_of(mine[2]), self.lines_of(theirs[2]), script)
        self.assertEqual(self.debug_both("p.yus", "q\n")[0][0], 130)
        # an error message of print, a name that does not exist: the same text as the reference
        mine, theirs = self.debug_both("p.yus", "print nope\nq\n")
        self.assertIn("unknown name: nope", mine[2])
        self.assertIn("unknown name: nope", theirs[2])

    def test_a_loop_stops_at_its_header_in_every_iteration(self):
        self.write("l.yus", self.LOOP)
        mine, theirs = self.debug_both("l.yus", "s\n" * 40)
        self.assertEqual(mine[0], 0)
        # Python stops at the `for` statement once; here the header is a stop on each pass (lines, not statement nodes)
        self.assertEqual(self.lines_of(theirs[2]), [1, 2, 3, 3, 3, 5, 6])
        self.assertEqual(self.lines_of(mine[2]), [1, 2, 3, 2, 3, 2, 3, 2, 5, 6])

    def test_next_out_locals_backtrace_and_expressions(self):
        self.write("p.yus", self.PROGRAM)
        code, out, err = self.mine("debug", "p.yus", stdin=b"n\nn\ns\ns\nlocals\nbt\np a + b * 10\np s\nout\nn\nprint x\nc\n")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.lines_of(err), [1, 5, 6, 2, 3, 7, 8])
        # `n` stepped over the call at line 5, then over nothing at 6 (the next stop is line 6's call): `s` goes into add(x, 3), `out` returns to the next line
        self.assertIn("a = 6\nb = 3\ns = 9\n", out)
        self.assertIn("#0 add ", out)
        self.assertIn("p.yus:3\n#1 <main> ", out)
        self.assertIn("(yumiscript) 36\n", out)           # a + b * 10
        self.assertIn("(yumiscript) 9\n", out)             # s
        self.assertIn("(yumiscript) 6\n", out)             # x, after the first call returned

    def test_breakpoints_by_file_and_line_and_their_removal(self):
        self.write("lib.yus", "fn twice(n) {\n    return n * 2\n}\n")
        self.write("m.yus", 'import "lib.yus" as lib\nlet a = lib.twice(2)\nlet b = lib.twice(a)\nprint(a, b)\n')
        code, out, err = self.mine("debug", "m.yus", stdin=b"break lib.yus:2\nbreaks\nc\np n\nc\np n\ndelete lib.yus:2\nbreaks\nc\n")
        self.assertEqual(code, 0, err)
        self.assertEqual([row.split(":")[-1].split()[0] for row in err.splitlines() if "lib.yus:" in row], ["2", "2"])
        self.assertIn("lib.yus:2\n", out)          # the list of breakpoints
        self.assertIn("(yumiscript) 2\n", out)
        self.assertIn("(yumiscript) 4\n", out)
        self.assertTrue(out.rstrip().endswith("4 8") or "4 8\n" in out, out)
        code, out, err = self.mine("debug", "m.yus", stdin=b"break nowhere.yus:2\nbreak x\nfrobnicate\nq\n")
        self.assertEqual(code, 130)
        self.assertIn("no such file or line: nowhere.yus:2", err)
        self.assertIn("no such file or line: x", err)
        self.assertIn("step | next | out | continue", err)

    def test_a_breakpoint_in_another_file_is_accepted_by_the_reference_debugger_too(self):
        # KL-51 (round 9): `break FILE:LINE` used to work only in the YumiScript debugger; the reference took a bare line of the current file
        self.write("lib.yus", "fn twice(n) {\n    return n * 2\n}\n")
        self.write("m.yus", 'import "lib.yus" as lib\nlet a = lib.twice(2)\nlet b = lib.twice(a)\nprint(a, b)\n')
        mine, theirs = self.debug_both("m.yus", "break lib.yus:2\nc\nprint n\nc\nprint n\nc\n")
        for code, out, err in (mine, theirs):
            self.assertEqual(code, 0, err)
            self.assertEqual([row.split(":")[-1].split()[0] for row in err.splitlines() if "lib.yus:" in row], ["2", "2"], err)
            self.assertIn("(yumiscript) 2\n", out)
            self.assertIn("(yumiscript) 4\n", out)
            self.assertIn("4 8", out)
        # a file or a line that does not exist: the same text, and the session goes on
        mine, theirs = self.debug_both("m.yus", "break nowhere.yus:2\nbreak x\nbreak lib.yus:z\nc\n")
        for code, out, err in (mine, theirs):
            self.assertEqual(code, 0, err)
            for text in ("no such file or line: nowhere.yus:2", "no such file or line: x", "no such file or line: lib.yus:z"):
                self.assertIn(text, err)

    def test_the_program_reads_its_input_from_the_same_stream_and_errors_are_reported(self):
        self.write("in.yus", 'let a = input()\nlet b = a + "!"\nprint(b)\n')
        mine, theirs = self.debug_both("in.yus", "s\nhello\nc\n")
        self.assertEqual((mine[0], mine[1]), (theirs[0], theirs[1]))
        self.write("boom.yus", "let a = 1\nprint(a / 0)\n")
        code, out, err = self.mine("debug", "boom.yus", stdin=b"c\n")
        self.assertEqual(code, 1)
        self.assertIn("division by zero", err)
        self.write("bad.yus", "let = 1\n")
        self.same_as_python("debug", "bad.yus")
        for args in (["debug", "a.yus", "b.yus"], ["debug", "--vm", "p.yus"]):
            code, out, err = self.mine(*args)
            self.assertEqual((code, out), (2, ""), args)
            self.assertTrue(err.startswith("usage: yumiscript debug [FILE.yus]\n"), err)

    def test_debug_without_a_file_uses_the_project_entry(self):
        self.write("yumiscript.toml", '[package]\nname = "demo"\nversion = "0.1.0"\nentry = "src/main.yus"\n\n[dependencies]\n')
        self.write("src/main.yus", "let v = 41\nprint(v + 1)\n")
        code, out, err = self.mine("debug", stdin=b"s\nprint v\nc\n")
        self.assertEqual(code, 0, err)
        self.assertIn("(yumiscript) 41\n", out)
        self.assertIn("42\n", out)


class RegistryHttpTests(PythonOracle):
    """ypm with a registry given as http://127.0.0.1:PORT: a registry directory served by a local http.server (started here), the Python yumiscript is the
    oracle (output, status and every file the command writes); round 16: the same registry over https (a local TLS server with a throw-away certificate, the
    yhp-tls helper built from experiments/syslib/helpers/tls_pipe.go), and exit 3 with the helper's own text when the helper is missing"""

    @classmethod
    def setUpClass(cls):
        import functools
        import http.server
        import threading
        cls.root = Path(tempfile.mkdtemp(prefix="registry-", dir=_tmp.name))
        cls.registry = cls.root / "registry"
        for name, version, deps in (("util", "1.0.0", ""), ("greet", "0.1.0", ""), ("greet", "0.2.0", ""), ("greet", "0.3.0", 'util = "1.0.0"\n')):
            project = cls.root / "src" / (name + "-" + version)
            (project / "src").mkdir(parents=True)
            (project / "src" / "main.yus").write_text('print("%s %s")\n' % (name, version))
            (project / "yumiscript.toml").write_text('[package]\nentry = "src/main.yus"\nname = "%s"\nversion = "%s"\n\n[dependencies]\n%s' % (name, version, deps))
            r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "publish", "--registry", str(cls.registry)], cwd=project, capture_output=True, text=True)
            assert r.returncode == 0, r
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a, **k):
                pass
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(cls.registry)))
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = "http://127.0.0.1:%d" % cls.port
        # the same directory over TLS; the certificate is for localhost and 127.0.0.1
        import ssl
        import test_native_http
        cls.secure = None
        cls.secure_problem = None
        cert, problem = test_native_http.certificate()
        helpers, helper_problem = test_native_http.helper_dir()
        if problem or helper_problem:
            cls.secure_problem = problem or helper_problem
        else:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(str(cert[0]), str(cert[1]))
            cls.secure = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(cls.registry)))
            cls.secure.socket = context.wrap_socket(cls.secure.socket, server_side=True)
            cls.secure_port = cls.secure.server_address[1]
            threading.Thread(target=cls.secure.serve_forever, daemon=True).start()
            # the Python reference CLI has no signature policy: these comparisons check transport and installation, so the native CLI accepts unsigned
            # packages explicitly here; its default (a network registry must sign, 0.6.1 / SEC-06) is checked by test_https_registry_requires_signed_packages
            cls.secure_env = {"SSL_CERT_FILE": str(cert[0]), "YUMI_HELPER_DIR": str(helpers), "YUMI_YPM_ALLOW_UNSIGNED": "1"}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        if cls.secure is not None:
            cls.secure.shutdown()
            cls.secure.server_close()

    def init_project(self):
        subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "init", ".", "--name", "app"], cwd=self.dir, capture_output=True, check=True)

    def both(self, *args, env=None, setup=None):
        """run the same command in two fresh projects (Python and this CLI); compare output, status and the files written"""
        base = Path(tempfile.mkdtemp(prefix="pair-", dir=_tmp.name))
        results = []
        for side in ("py", "nat"):
            project = base / side
            project.mkdir()
            subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "init", ".", "--name", "app"], cwd=project, capture_output=True, check=True)
            if setup:
                setup(project, side)
            environment = {"PATH": "/usr/bin:/bin"}
            environment.update(env or {})
            command = [sys.executable, str(ROOT / "yumiscript.py"), *args] if side == "py" else [str(CLI), *args]
            r = subprocess.run(command, cwd=project, capture_output=True, text=True, env=environment, timeout=120)
            results.append((r.returncode, r.stdout, r.stderr))
        self.assertEqual(results[1], results[0], args)

        def tree(project):
            return {str(f.relative_to(project)): f.read_bytes() for f in sorted(project.rglob("*")) if f.is_file()}
        self.assertEqual(tree(base / "nat"), tree(base / "py"), args)
        return results[1]

    def test_add_install_update_and_clean_match_the_python_cli(self):
        for args in (["add", "greet"], ["add", "greet", "0.1.0"], ["add", "greet", "0.3.0"], ["add", "util"], ["clean"]):
            code, out, err = self.both(*args, "--registry", self.url)
            self.assertEqual(code, 0, (args, out, err))
        code, out, err = self.both("add", "greet", "--registry", self.url + "/")
        self.assertEqual(code, 0)
        for command in ("install", "update"):
            self.both(command, env={"YUMI_REGISTRY": self.url})

        def with_greet(project, side):
            r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "add", "greet", "--registry", self.url], cwd=project, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r)
        for command in ("install", "update"):
            self.both(command, "--registry", self.url, setup=with_greet)
        # the locked packages are read from the store, and fetched again after `clean` removed the cache
        code, out, err = self.both("add", "greet", "0.3.0", "--registry", self.url)
        self.assertIn("2 packages locked", out)

    def test_errors_of_the_http_registry_read_like_the_python_cli(self):
        for args, expected in ((["add", "nopkg", "--registry", self.url], "HTTP Error 404: "),
                               (["add", "greet", "--registry", "http://127.0.0.1:1"], "<urlopen error [Errno 111] Connection refused>"),
                               (["add", "greet", "--registry", "http://example.com/x"], "registry requires an HTTPS URL (loopback HTTP allowed)"),
                               (["add", "greet", "--registry", "http://u:p@127.0.0.1:%d" % self.port], "registry requires an HTTPS URL (loopback HTTP allowed)"),
                               (["add", "greet", "--registry", self.url + "?q=1"], "registry requires an HTTPS URL (loopback HTTP allowed)"),
                               (["add", "greet", "--registry", self.url + "#f"], "registry requires an HTTPS URL (loopback HTTP allowed)"),
                               (["add", "greet", "--registry", "ftp://127.0.0.1/x"], "registry requires an HTTPS URL (loopback HTTP allowed)"),
                               (["add", "greet", "9.9.9", "--registry", self.url], "unable to resolve dependency versions or sources"),
                               (["clean", "--registry", "http://example.com"], "registry requires an HTTPS URL (loopback HTTP allowed)")):
            code, out, err = self.both(*args)
            self.assertEqual(code, 1, args)
            self.assertIn(expected, err, args)

    def test_publishing_to_a_url_is_refused_like_the_python_cli(self):
        def project_with_version(project, side):
            (project / "yumiscript.toml").write_text('[package]\nentry = "src/main.yus"\nname = "app"\nversion = "0.1.0"\n\n[dependencies]\n')
        code, out, err = self.both("publish", "--registry", self.url, setup=project_with_version)
        self.assertEqual(code, 1)
        self.assertIn("publishing requires a local registry directory", err)

    def test_a_changed_archive_or_index_is_detected(self):
        archive = self.registry / "greet" / "0.2.0.ypkg"
        index = self.registry / "greet" / "index.json"
        original, original_index = archive.read_text(), index.read_text()
        try:
            archive.write_text(original.replace("0.2.0", "0.2.1", 1) if "0.2.0" in original else original + " ")
            code, out, err = self.both("add", "greet", "0.2.0", "--registry", self.url)
            self.assertEqual(code, 1)
            self.assertIn("registry digest mismatch", err)
            archive.write_text(original)
            for broken, expected in (('{"0.1.0": "xyz"}', "invalid index digest"), ('{"x.y": "%s"}' % ("a" * 64), "expected MAJOR.MINOR.PATCH, got 'x.y'"), ("[1]", "invalid registry index")):
                index.write_text(broken)
                code, out, err = self.both("add", "greet", "--registry", self.url)
                self.assertEqual(code, 1, broken)
                self.assertIn(expected, err, broken)
            # an index that is not JSON: the Python decoder's wording is not ported, the native tool exits 3 and says so
            index.write_text("not json")
            self.init_project()
            code, out, err = self.mine("add", "greet", "--registry", self.url)
            self.assertEqual((code, out), (3, ""))
            self.assertIn("not valid JSON", err)
        finally:
            archive.write_text(original)
            index.write_text(original_index)

    def test_https_registry_without_the_helper_is_refused_with_exit_3(self):
        self.init_project()
        code, out, err = self.mine("add", "greet", "--registry", "https://registry.example.org/ypm")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("helper yhp-tls not found", err)
        # the checks of the URL come first, and `clean` needs no network
        self.both("clean", "--registry", "https://registry.example.org/ypm")
        code, out, err = self.both("add", "greet", "--registry", "https://u:p@registry.example.org/ypm")
        self.assertEqual(code, 1)

    def secure_url(self, host="localhost"):
        if self.secure is None:
            self.skipTest(self.secure_problem)
        return "https://%s:%d" % (host, self.secure_port)

    def test_https_registry_matches_the_python_cli(self):
        for host in ("localhost", "127.0.0.1"):
            url = self.secure_url(host)
            for args in (["add", "greet"], ["add", "greet", "0.1.0"], ["add", "greet", "0.3.0"], ["add", "util"], ["clean"]):
                code, out, err = self.both(*args, "--registry", url, env=self.secure_env)
                self.assertEqual(code, 0, (host, args, out, err))
        code, out, err = self.both("add", "greet", "--registry", self.secure_url() + "/", env=self.secure_env)
        self.assertEqual(code, 0)
        env = dict(self.secure_env, YUMI_REGISTRY=self.secure_url())
        for command in ("install", "update"):
            self.both(command, env=env)

        def with_greet(project, side):
            r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "add", "greet", "--registry", self.secure_url()], cwd=project, capture_output=True, text=True,
                               env=dict(os.environ, **self.secure_env))
            self.assertEqual(r.returncode, 0, r)
        for command in ("install", "update"):
            self.both(command, "--registry", self.secure_url(), setup=with_greet, env=self.secure_env)
        code, out, err = self.both("add", "greet", "0.3.0", "--registry", self.secure_url(), env=self.secure_env)
        self.assertIn("2 packages locked", out)

    def test_https_registry_requires_signed_packages(self):
        # SEC-06 (0.6.1): without YUMI_YPM_TRUSTED_KEYS (and without the explicit opt-out) an unsigned package of an https registry is refused
        env = {k: v for k, v in self.secure_env.items() if k != "YUMI_YPM_ALLOW_UNSIGNED"}
        code, out, err = self.run_native("add", "greet", "--registry", self.secure_url(), env=env)
        self.assertEqual(code, 1, (out, err))
        self.assertIn("comes from a network registry: set YUMI_YPM_TRUSTED_KEYS", err)

    def test_https_registry_errors(self):
        url = self.secure_url()
        # same exit status and the same first words; the phrase after the status is the standard one (std.http returns the status only), so a server that
        # sends its own phrase ("File not found") reads differently
        for args, expected in ((["add", "nopkg", "--registry", url], "HTTP Error 404: "),
                               (["add", "greet", "9.9.9", "--registry", url], "unable to resolve dependency versions or sources")):
            ref = self.run_python(*args, env=self.secure_env)
            mine = self.run_native(*args, env=self.secure_env)
            self.assertEqual((ref[0], mine[0]), (1, 1), (args, ref, mine))
            self.assertIn(expected, ref[2])
            self.assertIn(expected, mine[2])
        # a certificate nobody trusts: both refuse with status 1; the texts differ (OpenSSL's against Go's), both start with the urllib wrapper
        env = {"YUMI_HELPER_DIR": self.secure_env["YUMI_HELPER_DIR"]}
        ref = self.run_python("add", "greet", "--registry", url, env=env)
        mine = self.run_native("add", "greet", "--registry", url, env=env)
        self.assertEqual((ref[0], mine[0]), (1, 1), (ref, mine))
        self.assertIn("<urlopen error", ref[2])
        self.assertIn("<urlopen error", mine[2])
        # a refused connection
        ref = self.run_python("add", "greet", "--registry", "https://localhost:1", env=self.secure_env)
        mine = self.run_native("add", "greet", "--registry", "https://localhost:1", env=self.secure_env)
        self.assertEqual((ref[0], mine[0]), (1, 1), (ref, mine))

    def run_python(self, *args, env=None):
        return self.run_side("py", args, env)

    def run_native(self, *args, env=None):
        return self.run_side("nat", args, env)

    def run_side(self, side, args, env):
        project = Path(tempfile.mkdtemp(prefix="one-", dir=_tmp.name))
        subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "init", ".", "--name", "app"], cwd=project, capture_output=True, check=True)
        command = [sys.executable, str(ROOT / "yumiscript.py"), *args] if side == "py" else [str(CLI), *args]
        environment = {"PATH": "/usr/bin:/bin"}
        environment.update(env or {})
        r = subprocess.run(command, cwd=project, capture_output=True, text=True, env=environment, timeout=120)
        return r.returncode, r.stdout, r.stderr


class RunTests(PythonOracle):
    def test_programs_print_and_exit_like_the_rust_yumiscript(self):
        self.write("hello.yus", 'print("hello", 1 + 2)\n')
        self.write("exit7.yus", 'import std.system as system\nprint("bye")\nsystem.exit(7)\n')
        self.write("args.yus", 'import std.cli as cli\nprint(cli.args())\nprint(cli.program())\n')
        self.write("stdin.yus", 'let a = input()\nlet b = input()\nprint(b, a)\n')
        self.write("loop.yus", "var i = 0\nwhile true { i = i + 1 }\n")
        self.write("boom.yus", 'let xs = [1, 2]\nprint("before")\nprint(xs[5])\n')
        self.write("thrown.yus", 'throw "custom failure"\n')
        self.write("div.yus", "print(1 / 0)\n")
        self.same_as_rust("run", "hello.yus")
        self.same_as_rust("run", "exit7.yus")
        self.same_as_rust("run", "args.yus", "--", "a", "--b", "c d")
        self.same_as_rust("run", "args.yus")
        # the Rust VM has no input() (it stops with "not supported yet"), the Python reference reads standard input: the oracle here
        self.assertEqual(self.mine("run", "stdin.yus", stdin=b"first\nsecond\n"), (0, "second first\n", ""))
        self.same_as_rust("run", "loop.yus", "--max-steps", "5000")
        self.same_as_rust("run", "boom.yus")
        self.same_as_rust("run", "thrown.yus")
        self.same_as_rust("run", "div.yus")

    def test_imports_resolve_relative_to_the_file_not_to_the_directory(self):
        shutil.copytree(ROOT / "examples" / "modules", self.dir / "modules")
        self.same_as_rust("run", "modules/main.yus")
        other = self.dir / "elsewhere"
        other.mkdir()
        mine = run(CLI, ["run", str(self.dir / "modules" / "main.yus")], other)
        self.assertEqual(mine[0], 0, mine)
        self.assertEqual(mine[1], self.mine("run", "modules/main.yus")[1])

    def test_a_compile_error_is_reported_like_the_rust_frontend_and_runs_nothing(self):
        self.write("bad.yus", 'print("never")\nlet x = \n')
        self.write("bad2.yus", "print(1 +)\n")
        self.write("bad3.yus", "fn f( {\n}\n")
        for name in ("bad.yus", "bad2.yus", "bad3.yus"):
            code, out, err = self.same_as_rust("run", name)
            self.assertEqual((code, out), (1, ""))
            self.assertTrue(err.startswith("YumiScript error: %s/%s:" % (self.dir.resolve(), name)), err)
        self.assertEqual(list(self.dir.glob("*.ybc")) + list(self.tmp.iterdir()), [])

    def test_missing_and_misused_files(self):
        self.write("hello.yus", 'print("x")\n')
        # round 19: the texts of a missing / misused file are the reference's (`[Errno 2] No such file or directory: 'ABSOLUTE PATH'`), no longer the Rust yumiscript's
        self.same_as_python("run", "nothere.yus")
        self.same_as_python("run", "nothere.ybc")
        self.same_as_python("run", ".")
        self.same_as_python("compile", "nothere.yus")
        self.same_as_python("disasm", "nothere.yus")
        self.assertEqual(self.mine("run", "hello.yus", "extra.yus")[:2], (0, "x\n"))       # an argument of the program (until 1.0 an error)
        for args in (["run", "hello.yus", "--max-steps"], ["run", "hello.yus", "--max-steps", "ten"]):
            mine = self.mine(*args)
            self.assertEqual(mine[0], 2, args)
            self.assertTrue(mine[2].startswith("usage: yumiscript run FILE.yus|FILE.ybc [--max-steps N] [ARGS...]\n"), mine[2])
            if RUST.exists():
                self.assertEqual(run(RUST, args, self.dir)[0], 2, args)

    def test_words_after_the_file_go_to_the_program(self):
        # 1.0: `yumiscript run app.yus 10 km mi` works without `--`, as with python; an option after the file is still an option of `run` unless `--` stands before it
        self.write("args.yus", 'import std.cli as cli\nprint(cli.args())\n')
        self.assertEqual(self.mine("run", "args.yus", "10", "km", "extra.yus")[:2], (0, "[10, km, extra.yus]\n"))
        self.assertEqual(self.mine("run", "args.yus", "--", "--max-steps", "x")[:2], (0, "[--max-steps, x]\n"))
        self.same_as_python("run", "args.yus", "10", "km")

    def test_bytecode_files_run_too(self):
        self.write("p.yus", 'import std.cli as cli\nprint("from bytecode", cli.args())\n')
        self.same_as_rust("compile", "p.yus", "-o", "p.ybc")
        self.same_as_rust("run", "p.ybc", "--", "x")


class CompileCheckTests(PythonOracle):
    def test_compile_writes_the_same_bytes_as_the_rust_yumiscript(self):
        if not RUST.exists():
            SKIPPED.append("compile bytes (%s)" % RUST)
            self.skipTest("the Rust yumiscript is not built")
        shutil.copytree(ROOT / "examples" / "modules", self.dir / "modules")
        for source in ("modules/main.yus", "modules/scores.yus"):
            mine = self.mine("compile", source, "-o", "mine.ybc")
            theirs = run(RUST, ["compile", source, "-o", "rust.ybc"], self.dir)
            self.assertEqual((mine[0], mine[1].replace("mine", "X")), (theirs[0], theirs[1].replace("rust", "X")))
            self.assertEqual((self.dir / "mine.ybc").read_bytes(), (self.dir / "rust.ybc").read_bytes(), source)
        # the default output name
        self.same_as_rust("compile", "modules/main.yus")
        self.assertTrue((self.dir / "modules" / "main.ybc").exists())

    def test_compile_and_check_errors(self):
        self.write("ok.yus", 'print(1)\n')
        self.write("bad.yus", "let = 3\n")
        self.same_as_rust("compile", "bad.yus", "-o", "x.ybc")
        self.assertFalse((self.dir / "x.ybc").exists())
        # round 19: `check` prints the editor diagnostics of the reference (`PATH:LINE:COL: CODE message` on standard output), checked against the Python CLI
        self.same_as_python("check", "bad.yus")
        self.same_as_python("check", "ok.yus")
        self.same_as_python("check", "nothere.yus")
        self.same_as_python("check", "ok.yus", "bad.yus")
        code, out, err = self.mine("check", "ok.yus", "bad.yus")
        self.assertEqual((code, err), (1, ""))
        self.assertIn("bad.yus:1:5", out)
        self.assertEqual(self.mine("check", "ok.yus", "ok.yus")[:2], (0, ""))
        self.assertEqual(self.mine("check", "bad.yus", "ok.yus")[0], 1)
        self.same_as_python("compile", "nothere.yus")
        self.same_as_rust("compile", "ok.yus", "-o", "ok.yus")
        self.assertEqual((self.dir / "ok.yus").read_text(), "print(1)\n")
        for args in (["compile"], ["compile", "a.yus", "b.yus"]):       # `check` without a file looks at the whole project: tests/test_checker.py
            self.assertEqual(self.mine(*args)[0], 2, args)
            if RUST.exists():
                self.assertEqual(run(RUST, args, self.dir)[0], 2, args)


class MiscTests(PythonOracle):
    def test_version_help_and_unknown_commands(self):
        code, out, err = self.mine("version")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"^YumiScript \d+\.\d+\.\d+\S* \(self-hosted")
        code, out, err = self.mine("help")
        self.assertEqual((code, err), (0, ""))
        # which commands and options stand there: tests/test_cli_help.py
        for name in ("run", "compile", "check", "build", "test", "fmt", "init", "dev", "deploy", "telegram-sim", "help"):
            self.assertRegex(out, r"(?m)^  %s +\S" % name)
        self.assertEqual(self.mine("--version")[0], 0)
        self.assertEqual(self.mine("-h")[0], 0)
        # round 19: `yumiscript` alone prints the help on standard output and succeeds, like the reference (it was a usage text and status 2)
        code, out, err = self.mine()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, self.mine("--help")[1])
        for args in (["frobnicate"],):
            code, out, err = self.mine(*args)
            self.assertEqual((code, out), (2, ""), args)
            self.assertTrue(err.startswith("yumiscript: `"), err)
            if RUST.exists():
                self.assertEqual(run(RUST, args, self.dir)[0], 2, args)

    def test_playground_arguments_are_the_python_clis(self):
        # round 16: the playground is implemented (tests/test_cli_playground.py serves it); arguments are refused as by the reference, the help is that of help.yus (1.0)
        self.same_as_python("playground", "x")
        self.assertEqual(self.mine("playground", "--help"), self.mine("help", "playground"))

    def test_build_options_without_a_native_counterpart_exit_3_with_a_reason(self):
        self.write("hello.yus", 'print("hi")\n')
        # round 16: --web and --native are implemented (tests/test_cli_web.py)
        for args in (["--with", "x.ybc"],):
            code, out, err = self.mine("build", "hello.yus", "-o", "hello", *args)
            self.assertEqual((code, out), (3, ""), args)
            self.assertIn("not available in the YumiScript command line", err)
            self.assertFalse((self.dir / "hello").exists())
        self.mine("compile", "hello.yus", "-o", "hello.ybc")
        code, out, err = self.mine("build", "hello.ybc", "-o", "hello")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("bytecode", err)

    def test_run_and_compile_options_of_the_python_cli(self):
        self.write("hello.yus", 'print("hi")\n')
        self.assertEqual(self.mine("run", "hello.yus", "--vm")[:2], (0, "hi\n"))
        # round 16: compile --web / --native are implemented (tests/test_cli_web.py); round 20: --workers too (WorkersArgumentTests, WorkersGroupTests)

    def test_build_of_programs_outside_the_native_profile_exits_3(self):
        self.write("rec.yus", "import pkg.libx as l\nprint(1)\n")
        code, out, err = self.mine("build", "rec.yus", "-o", "rec")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("unsupported", err)

    def test_build_makes_a_static_executable_with_every_import_inside(self):
        self.write("lib.yus", "fn f() { return 2 }\n")
        self.write("main.yus", 'import "lib.yus" as l\nprint(l.f())\n')
        code, out, err = self.mine("build", "main.yus", "-o", "prog")
        self.assertEqual((code, err), (0, ""))
        (self.dir / "lib.yus").unlink()
        self.assertEqual((self.dir / "prog").read_bytes()[:4], b"\x7fELF")
        self.assertEqual(run(self.dir / "prog", [], self.dir)[:2], (0, "2\n"))

    def test_tools_are_found_by_variable_and_missing_tools_are_reported(self):
        self.write("hello.yus", 'print("hi")\n')
        lonely = self.dir / "bin"
        lonely.mkdir()
        shutil.copy(CLI, lonely / "yumiscript")
        code, out, err = run(lonely / "yumiscript", ["run", "hello.yus"], self.dir)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("YumiScript error: cannot find yumic (looked in %s;" % lonely.resolve(), err)
        self.assertEqual(run(lonely / "yumiscript", ["run", "hello.yus"], self.dir, env={"YUMI_HOME": str(TOOLS)})[:2], (0, "hi\n"))
        env = {"YUMI_YUMIC": str(TOOLS / "yumic"), "YUMI_VM": str(TOOLS / "yumiscript-vm")}
        self.assertEqual(run(lonely / "yumiscript", ["run", "hello.yus"], self.dir, env=env)[:2], (0, "hi\n"))

    def test_a_tool_killed_by_a_signal_gives_128_plus_the_number(self):
        fake = self.dir / "fake-vm"
        fake.write_text("#!/bin/sh\nkill -TERM $$\n")
        fake.chmod(0o755)
        self.write("hello.yus", 'print("hi")\n')
        code, out, err = self.mine("run", "--vm", "hello.yus", env={"YUMI_VM": str(fake), "YUMI_HOME": str(TOOLS)})
        self.assertEqual(code, 128 + 15, (out, err))
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_build_makes_a_native_executable(self):
        self.write("prog.yus", 'import std.cli as cli\nprint("native", cli.args())\n')
        code, out, err = self.mine("build", "prog.yus", "-o", "prog")
        self.assertEqual((code, out, err), (0, "prog\n", ""))
        done = subprocess.run([str(self.dir / "prog"), "a", "b"], capture_output=True, text=True, env={})
        self.assertEqual((done.returncode, done.stdout), (0, "native [a, b]\n"))
        self.assertEqual(self.mine("build", "nothere.yus")[0], 1)
        self.write("bad.yus", "print(1 +)\n")
        code, out, err = self.mine("build", "bad.yus", "-o", "bad")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("YumiScript error: %s/bad.yus:1:10: expected expression" % self.dir.resolve()), err)
        self.assertEqual(self.mine("build", "prog.yus", "--bogus")[0], 2)

    def test_ypm_resolve_passes_through_to_the_package_resolver(self):
        project = self.dir / "proj"
        project.mkdir()
        code, out, err = self.mine("ypm", "resolve", str(project), "nothing")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("YumiScript error: "), err)
        self.assertEqual(self.mine("ypm")[0], 2)
        self.assertEqual(self.mine("ypm", "frobnicate")[0], 2)
        # the same refusal text as the reference's package_entry
        sys.path.insert(0, str(ROOT))
        try:
            from yumiscript_core import ypm
            try:
                ypm.package_entry(project, "nothing")
                reference = None
            except Exception as problem:  # noqa: BLE001 - the text is what is compared
                reference = str(problem)
        finally:
            sys.path.remove(str(ROOT))
        if reference is not None:
            self.assertIn(reference, err)


if __name__ == "__main__":
    unittest.main()
