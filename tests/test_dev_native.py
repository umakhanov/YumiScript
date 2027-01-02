"""`yumiscript dev` written in YumiScript (selfhost/cli/yumiscript.yus, cmd_dev) against the Python watcher (yumiscript_core/watch.py, the oracle) in a temporary project.

The same session is run through both: start `dev`, let the program run, save a changed source file, save a changed test file, save a file the watcher does
not look at, stop it with SIGTERM.  Compared: the standard output (the program's lines and `YumiScript dev: restarting`), the exit status (130) and that no
child process is left.  Errors outside a project and a bad argument are compared too.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_dev_native
"""
import http.client
import json
import os
import pty
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
TOOLS = None


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))


def setUpModule():
    global _tmp, TOOLS
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-dev-")
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    for name, source in (("yumic", "selfhost/yumic.yus"), ("yumiscript-vm", "selfhost/vm/yumiscript_vm.yus"), ("yumiscript-ypm", "selfhost/ypm/main.yus"),
                         ("yumiscript", "selfhost/cli/yumiscript.yus")):
        build(stage, ROOT / source, TOOLS / name)


def tearDownModule():
    _tmp.cleanup()


def project(base, entry_text, name="app"):
    (base / "src").mkdir(parents=True)
    (base / "tests").mkdir()
    (base / "yumiscript.toml").write_text('[package]\nentry = "src/main.yus"\nname = "%s"\nversion = "0.1.0"\n\n[dependencies]\n' % name)
    (base / "src" / "main.yus").write_text(entry_text)
    (base / "tests" / "test_a.yus").write_text("print(1)\n")


def command(kind):
    if kind == "python":
        return [sys.executable, str(ROOT / "yumiscript.py"), "dev"]
    return [str(TOOLS / "yumiscript"), "dev"]


SHOP = '''let names = {7: "tea"}
let prices = {}
let app = web.app()
web.get(app, "/price/:id", fn(id: int) => [names[id], prices[id]])
web.get(app, "/name/:id", fn(id: int) => names[id])
web.run(app, 8000)
'''
ENV = {"PATH": "/usr/bin:/bin", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def children_of(marker):
    found = []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                cmd = Path("/proc/%s/cmdline" % pid).read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            except OSError:
                continue
            if marker in cmd and "/proc" not in cmd:
                found.append((pid, cmd))
    return found


class DevTests(unittest.TestCase):
    def session(self, kind):
        base = Path(tempfile.mkdtemp(prefix="proj-", dir=_tmp.name)) / "app"
        project(base, 'print("version one")\nimport std.time as time\ntime.sleep(60)\n')
        process = subprocess.Popen(command(kind), cwd=base / "src", stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV, text=True)
        time.sleep(2.0)
        (base / "src" / "main.yus").write_text('print("version two")\nimport std.time as time\ntime.sleep(60)\n')
        time.sleep(2.0)
        (base / "tests" / "test_a.yus").write_text("print(2)\n")
        time.sleep(2.0)
        (base / "README.md").write_text("not watched\n")
        (base / "src" / "notes.txt").write_text("not watched\n")
        time.sleep(1.0)
        (base / "src" / "extra.yus").write_text("let x = 1\n")
        time.sleep(2.0)
        left_before = children_of(str(base))
        process.send_signal(signal.SIGTERM)
        try:
            out, err = process.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            out, err = process.communicate()
        time.sleep(0.5)
        left = children_of(str(base))
        return process.returncode, out.replace(str(base), "<D>"), err.replace(str(base), "<D>"), len(left_before) >= 1, left

    def test_restarts_on_a_saved_source_or_test_file_and_stops_on_sigterm(self):
        ref = self.session("python")
        mine = self.session("native")
        self.assertEqual(mine[:3], ref[:3])
        self.assertEqual(ref[0], 130)
        self.assertEqual(ref[1], "version one\n" + "YumiScript dev: restarting\nversion two\n" * 3)
        self.assertEqual(mine[4], [], "a child process is left")
        self.assertEqual(ref[4], [])

    def test_a_404_of_a_missing_key_is_told_to_the_author(self):
        """YEP-0022: the second map lost an entry, so a fault of the program looks like a wrong address.  `yumiscript dev` and `yumiscript run` in a terminal name file, line and key, once a minute
        for one place; without a terminal and in a built program nothing is written unless the program asks for an access log."""
        base = Path(tempfile.mkdtemp(prefix="shop-", dir=_tmp.name)) / "app"
        project(base, SHOP)
        source = base / "src" / "main.yus"
        build(SEED, source, base / "shop")
        log = "%s:4:55: 7" % source

        def told(command, ask, terminal=False, wait=0):
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            reader, writer = pty.openpty() if terminal else os.pipe()
            process = subprocess.Popen(command, cwd=base / "src", stdout=subprocess.DEVNULL, stderr=writer, env={**ENV, "YUMI_PORT": str(port)})
            os.close(writer)
            seen = []

            def read():
                while True:
                    try:
                        data = os.read(reader, 65536)
                    except OSError:         # the other side of a terminal is gone
                        return
                    if not data:
                        return
                    seen.append(data)
            thread = threading.Thread(target=read)
            thread.start()
            try:
                for _ in range(600):
                    try:
                        socket.create_connection(("127.0.0.1", port), 1).close()
                        break
                    except OSError:
                        time.sleep(0.05)
                for path in ask:
                    if path is None:
                        time.sleep(wait)
                        continue
                    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                    c.request("GET", path)
                    self.assertEqual(c.getresponse().status, 404, path)
                    c.close()
            finally:
                process.send_signal(signal.SIGTERM)
                process.wait(30)
                thread.join(30)
                os.close(reader)
            return [json.loads(line)["message"] for line in b"".join(seen).decode().splitlines() if line.startswith("{")]
        self.maxDiff = None
        first, again, other = "GET /price/7: 404, no such key: " + log, "GET /price/7: 404, no such key: " + log, "GET /name/9: 404, no such key: %s:5:42: 9" % source
        asks = ["/price/7"] * 30 + ["/name/9", "/price/7"]
        self.assertEqual(told(command("native"), asks), [first, other])
        self.assertEqual(told([str(TOOLS / "yumiscript"), "run", str(source)], asks + [None, "/price/7"], terminal=True, wait=61), [first, other, again])
        self.assertEqual(told([str(TOOLS / "yumiscript"), "run", str(source)], asks), [])
        self.assertEqual(told([str(base / "shop")], asks, terminal=True), [])

    def test_outside_a_project_and_with_arguments(self):
        empty = Path(tempfile.mkdtemp(prefix="empty-", dir=_tmp.name))
        outs = []
        for kind in ("python", "native"):
            r = subprocess.run(command(kind), cwd=empty, capture_output=True, text=True, env=ENV, timeout=30)
            q = subprocess.run(command(kind) + ["extra"], cwd=empty, capture_output=True, text=True, env=ENV, timeout=30)
            # how a command is written is told in the words of help.yus (tests/test_cli_help.py): the native one takes a file and --phone too
            self.assertRegex(q.stderr, r"\Ausage: yumiscript dev")
            outs.append(((r.returncode, r.stdout, r.stderr), (q.returncode, q.stdout, q.stderr.splitlines()[-1])))
        self.assertEqual(outs[1], outs[0])
        self.assertEqual(outs[0][0][0], 1)
        self.assertEqual(outs[0][1][0], 2)

    def test_a_broken_manifest(self):
        base = Path(tempfile.mkdtemp(prefix="bad-", dir=_tmp.name))
        (base / "yumiscript.toml").write_text("[package]\nname = 3\n")
        outs = []
        for kind in ("python", "native"):
            r = subprocess.run(command(kind), cwd=base, capture_output=True, text=True, env=ENV, timeout=30)
            outs.append((r.returncode, r.stdout, r.stderr.replace(str(base), "<D>")))
        self.assertEqual(outs[1], outs[0])
        self.assertEqual(outs[0][0], 1)


if __name__ == "__main__":
    unittest.main()
