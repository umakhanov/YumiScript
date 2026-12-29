"""Stage G, round 16: the tools the `yumiscript` command line starts die with it, SIGKILL included (std.process.spawn option die_with_parent = prctl PR_SET_PDEATHSIG).

SIGTERM, SIGINT and SIGHUP were already passed on (tests/test_telegram_sim_native.py, FrontEndSignals); SIGKILL cannot be caught, so the kernel has to do it.  Each test starts
`yumiscript` with a command that keeps a child busy (the VM running an endless loop, the language server waiting for input, the compiler building a big program, the simulator serving
and the bot it started), records the whole process tree below it, kills the front with SIGKILL and requires every process of the tree to be gone (a zombie that nobody has reaped
yet counts as gone).  All tools are built from this tree by the bootstrap seed.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_front_children
"""
import json
import os
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
PROGRAMS = ROOT / "tests" / "g2_programs"
_tmp = None
TOOLS = None
ENV = {"PATH": "/usr/bin:/bin"}


def build(compiler, source, output):
    done = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def setUpModule():
    global _tmp, TOOLS
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-front-test-")
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
    for name, source in (("yumiscript", "cli/yumiscript.yus"), ("yumiscript-vm", "vm/yumiscript_vm.yus"), ("yumiscript-edit", "cli/edit.yus"), ("yumiscript-sim", "cli/sim.yus"),
                         ("yumiscript-ypm", "ypm/main.yus")):
        build(stage, ROOT / "selfhost" / source, TOOLS / name)


def tearDownModule():
    _tmp.cleanup()


def default_signals():
    for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, signal.SIG_DFL)


def state(pid):
    """The kernel's state letter of a process, or None when it is gone."""
    try:
        with open("/proc/%d/stat" % pid) as handle:
            return handle.read().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return None


def children_of(pid):
    found = []
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                fields = Path("/proc/%s/stat" % entry).read_text().rsplit(")", 1)[1].split()
            except OSError:
                continue
            if int(fields[1]) == pid:
                found.append(int(entry))
    return found


def tree(pid):
    """Every descendant of pid (not pid itself)."""
    out = []
    todo = children_of(pid)
    while todo:
        child = todo.pop()
        out.append(child)
        todo += children_of(child)
    return out


def alive(pid):
    return state(pid) not in (None, "Z", "X")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FrontKilled(unittest.TestCase):
    def check(self, args, expect_children, cwd=None, stdin=subprocess.DEVNULL, wanted=None):
        """Start `yumiscript ARGS`, wait until it has at least `expect_children` descendants (and `wanted`, a predicate on their command lines), SIGKILL it, and require all of them gone."""
        # a SIGKILLed front cannot remove its scratch bytecode: keep it in a directory of this test, not in /tmp (other tests assert that /tmp is clean)
        scratch = Path(_tmp.name) / "scratch"
        scratch.mkdir(exist_ok=True)
        front = subprocess.Popen([str(TOOLS / "yumiscript")] + args, stdin=stdin, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(ENV, TMPDIR=str(scratch)), cwd=cwd,
                                 start_new_session=True, preexec_fn=default_signals)
        family = []
        try:
            deadline = time.time() + 60
            while time.time() < deadline:
                family = tree(front.pid)
                if len(family) >= expect_children and (wanted is None or wanted(family)):
                    break
                time.sleep(0.05)
            self.assertGreaterEqual(len(family), expect_children, "the front started %r" % family)
            time.sleep(0.3)
            family = sorted(set(family) | set(tree(front.pid)))
            os.kill(front.pid, signal.SIGKILL)
            front.wait(timeout=20)
            deadline = time.time() + 10
            while time.time() < deadline and any(alive(p) for p in family):
                time.sleep(0.05)
            self.assertEqual([p for p in family if alive(p)], [], "left behind after SIGKILL of the front")
            return family
        finally:
            for p in tree(front.pid) + family:
                try:
                    os.kill(p, signal.SIGKILL)
                except OSError:
                    pass
            if front.poll() is None:
                front.kill()
                front.wait()

    def test_the_vm_of_yumiscript_run_dies_with_the_front(self):
        source = Path(_tmp.name) / "endless.yus"
        source.write_text("var n = 0\nwhile true { n = n + 1 }\n")
        self.check(["run", str(source), "--max-steps", "100000000000"], 1)

    def test_the_language_server_dies_with_the_front(self):
        # `yumiscript lsp` waits for requests on standard input; the pipe stays open
        pipe = subprocess.Popen(["sleep", "60"], stdout=subprocess.PIPE)
        try:
            self.check(["lsp"], 1, stdin=pipe.stdout)
        finally:
            pipe.kill()
            pipe.wait()
            pipe.stdout.close()

    def test_the_compiler_dies_with_the_front(self):
        out = Path(_tmp.name) / "built"
        self.check(["build", str(ROOT / "selfhost" / "yumic.yus"), "-o", str(out), "--profile=v3"], 1)

    def test_the_simulator_and_the_bot_it_started_die_with_the_front(self):
        work = Path(tempfile.mkdtemp(prefix="sim-", dir=_tmp.name))
        # one update, five replies expected: the simulator keeps waiting (30 s) with the bot running
        (work / "s.json").write_text(json.dumps({"updates": [{"text": "hi", "chat": 1}], "expect": [{"reply_count": 5}]}))
        family = self.check(["telegram-sim", "s.json", "--port", str(free_port()), "--run", str(PROGRAMS / "sim_echo_native.yus")], 2, cwd=work,
                            wanted=lambda pids: len(pids) >= 2 and any("yumiscript-sim" in Path("/proc/%d/cmdline" % p).read_text() for p in pids if alive(p)))
        self.assertGreaterEqual(len(family), 2)


if __name__ == "__main__":
    unittest.main()
