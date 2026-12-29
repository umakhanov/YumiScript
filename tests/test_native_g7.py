"""std.net.listen option reuse_port, std.net.peer, std.signal.watch/read/close and std.logging.write with fields (G2 round 7).

Native programs built from this tree (the bootstrap seed builds a compiler, the compiler builds the probes):
  tests/g2_programs/g7_probe.yus   net / signal behaviour: a deterministic `api` script and a `server` on a net.poll loop
  tests/g2_programs/log_probe.yus  logging with fields: the same program runs on the Python reference (the oracle) and natively, stdout and stderr compared
Only 127.0.0.1 is used.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_g7
"""
import collections
import re
import signal
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
PROGRAMS = ROOT / "tests" / "g2_programs"
PROBES = {}
_tmp = None

API_EXPECTED = """listen-null true
listen-reuse true
listen-reuse-false true
listen-empty-map true
listen-bad-type ERR std.net.listen: options must be a map
listen-bad-option ERR std.net.listen: unknown option
listen-bad-value ERR std.net.listen: reuse_port must be true or false
peer-of-accepted-is-client true
peer-of-client-is-server true
peer-listener ERR std.net.peer: invalid or closed handle
peer-bad ERR std.net.peer: invalid or closed handle
peer-closed ERR std.net.peer: invalid or closed handle
watch-empty ERR std.signal.watch: names must be a non-empty list of signal names
watch-type ERR std.signal.watch: names must be a non-empty list of signal names
watch-item ERR std.signal.watch: names must be a non-empty list of signal names
watch-unknown ERR std.signal.watch: unknown signal (use HUP, INT, QUIT, USR1, USR2, ALRM or TERM)
watch-unknown2 ERR std.signal.watch: unknown signal (use HUP, INT, QUIT, USR1, USR2, ALRM or TERM)
mask-before 0000000000000000
mask-blocked 0000000000004200
nothing-pending null
poll-idle []
child-mask SigBlk:\t0000000000000000
poll-ready true
read-names [TERM, USR1] of 2
drained null
poll-idle-again []
read-bad ERR std.signal.read: invalid or closed handle
close null
mask-after-close 0000000000000000
close-again ERR std.signal.close: invalid or closed handle
read-closed ERR std.signal.read: invalid or closed handle
two-watchers 0000000000000801
after-first-close 0000000000000800
after-second-close 0000000000000000
"""


def setUpModule():
    global _tmp
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-g7-")
    work = Path(_tmp.name)
    compiler = work / "yumic"
    r = subprocess.run([str(SEED), "build", "selfhost/yumic.yus", "-o", str(compiler), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building the compiler from the tree failed:\n" + r.stdout + r.stderr)
    for name in ("g7_probe", "log_probe"):
        out = work / name
        r = subprocess.run([str(compiler), "build", str(PROGRAMS / (name + ".yus")), "-o", str(out), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError("building %s failed:\n%s%s" % (name, r.stdout, r.stderr))
        PROBES[name] = str(out)


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


class Server:
    """a g7_probe server: .port, .proc; stdout lines are read with .line()"""

    def __init__(self, name, reuse, port=0):
        self.args = [PROBES["g7_probe"], "server", name, "1" if reuse else "0", str(port)]

    def __enter__(self):
        self.proc = subprocess.Popen(self.args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={})
        line = self.proc.stdout.readline()
        match = re.fullmatch(r"port (\d+)\n", line)
        if not match:
            self.proc.kill()
            raise AssertionError("server said %r: %s" % (line, self.proc.stderr.read()))
        self.port = int(match.group(1))
        return self

    def finish(self, sig=signal.SIGTERM):
        self.proc.send_signal(sig)
        out, err = self.proc.communicate(timeout=30)
        return self.proc.returncode, out, err

    def __exit__(self, *exc):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()
        self.proc.stderr.close()


def ask(port):
    with socket.create_connection(("127.0.0.1", port), timeout=20) as s:
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(100)
            if not chunk:
                break
            data += chunk
        return data.decode(), s.getsockname()[1]


class ApiTests(unittest.TestCase):
    def test_deterministic_script(self):
        r = subprocess.run([PROBES["g7_probe"], "api"], capture_output=True, text=True, timeout=60, env={})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(_strip(r.stdout), API_EXPECTED)


class SignalServerTests(unittest.TestCase):
    def test_sigterm_reaches_a_server_on_a_poll_loop(self):
        with Server("a", False) as server:
            self.assertEqual(ask(server.port)[0].split()[0], "a")
            code, out, err = server.finish(signal.SIGTERM)
        self.assertEqual((code, out, err), (0, "signal TERM\nserved 1\n", ""))

    def test_sigint_sent_the_moment_the_port_is_announced(self):
        with Server("b", False) as server:
            code, out, err = server.finish(signal.SIGINT)
        self.assertEqual((code, out, err), (0, "signal INT\nserved 0\n", ""))

    def test_an_unwatched_signal_still_kills(self):
        with Server("c", False) as server:
            code, out, err = server.finish(signal.SIGUSR2)
        self.assertEqual(code, -signal.SIGUSR2)

    def test_a_second_unwatched_signal_kills_too(self):
        # (SIGHUP is not used: a test run started with nohup inherits SIG_IGN for it)
        with Server("d", False) as server:
            code, out, err = server.finish(signal.SIGUSR1)
        self.assertEqual(code, -signal.SIGUSR1)


class ReusePortTests(unittest.TestCase):
    def test_without_the_option_a_second_listener_fails(self):
        with Server("one", False) as first:
            r = subprocess.run([PROBES["g7_probe"], "server", "two", "0", str(first.port)], capture_output=True, text=True, timeout=30, env={})
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Address already in use", r.stderr)
            first.finish()

    def test_two_servers_share_a_port_and_both_get_traffic(self):
        with Server("one", True) as first:
            with Server("two", True, first.port) as second:
                self.assertEqual(first.port, second.port)
                counts = collections.Counter()
                peers = set()
                for _ in range(200):
                    line, local = ask(first.port)
                    name, peer = line.split()
                    counts[name] += 1
                    self.assertEqual(peer, "127.0.0.1:%d" % local)
                    peers.add(peer)
                self.assertEqual(sum(counts.values()), 200)
                self.assertGreater(counts["one"], 0, counts)
                self.assertGreater(counts["two"], 0, counts)
                code2 = second.finish()
                code1 = first.finish()
        self.assertEqual(code1[0], 0)
        self.assertEqual(code2[0], 0)
        served = [int(re.search(r"served (\d+)", c[1]).group(1)) for c in (code1, code2)]
        self.assertEqual(sum(served), 200)
        self.assertEqual(served, [counts["one"], counts["two"]])


class LoggingTests(unittest.TestCase):
    def test_fields_match_the_reference(self):
        native = subprocess.run([PROBES["log_probe"]], capture_output=True, text=True, timeout=60, env={})
        reference = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(PROGRAMS / "log_probe.yus")], capture_output=True, text=True, timeout=120)
        self.assertEqual((native.returncode, native.stdout, native.stderr), (reference.returncode, reference.stdout, reference.stderr))
        self.assertIn('"message":"with fields","user":"ann","count":3', native.stderr)
        self.assertIn("ERR field name 'level' is reserved", native.stdout)


if __name__ == "__main__":
    unittest.main()
