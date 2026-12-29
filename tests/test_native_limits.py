"""Limits of the native runtime's handle layer: read_line length (KL-14), process.run killing the process group on a timeout (KL-15) and the
handle table of 8192 records (1024 before 0.7.0) with O(1) lookup (rt/proc.yus, rt/net.yus, rt/poll.yus).  Oracles: Python sockets and /proc.  The compiler is
built from this tree with the bootstrap seed; the probe is tests/g2_programs/limits_probe.yus.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_limits
"""
import os
import resource
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
SOURCE = ROOT / "tests" / "g2_programs" / "limits_probe.yus"
PROBE = None
_tmp = None


def setUpModule():
    global PROBE, _tmp
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-limits-")
    work = Path(_tmp.name)
    for compiler, source, output in ((SEED, ROOT / "selfhost" / "yumic.yus", work / "yumic"), (work / "yumic", SOURCE, work / "probe")):
        r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))
    PROBE = str(work / "probe")


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def probe(*args, timeout=120, limit_files=None):
    def limits():
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        resource.setrlimit(resource.RLIMIT_NOFILE, (min(limit_files, hard), hard))
    r = subprocess.run([PROBE, *map(str, args)], capture_output=True, text=True, timeout=timeout, env={}, preexec_fn=limits if limit_files else None)
    return r.returncode, r.stdout, r.stderr


class NetLineLimit(unittest.TestCase):
    def serve(self, limit, chunks):
        """Run the probe server with `limit`, send `chunks` (bytes, with pauses between them) and return its output lines."""
        server = subprocess.Popen([PROBE, "net_server", str(limit)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={})
        try:
            port = int(server.stdout.readline().split()[1])
            client = socket.create_connection(("127.0.0.1", port), timeout=30)
            try:
                for chunk in chunks:
                    client.sendall(chunk)
                    time.sleep(0.02)
                client.shutdown(socket.SHUT_WR)
            except OSError:
                pass  # the server stopped reading after the error: that is the point
            out, err = server.communicate(timeout=60)
            client.close()
        finally:
            if server.poll() is None:
                server.kill()
            server.wait()
            server.stdout.close()
            server.stderr.close()
        self.assertEqual(server.returncode, 0, err)
        return _strip(out).splitlines()

    def test_default_limit_is_64_kib(self):
        self.assertEqual(self.serve("default", [b"a" * 65536 + b"\n", b"short\n"]), ["line 65536", "line 5", "eof"])
        self.assertEqual(self.serve("default", [b"a" * 65537 + b"\n"]), ["ERR std.net.read_line: line too long (limit 65536 bytes)"])

    def test_explicit_limit_and_lines_spanning_several_reads(self):
        self.assertEqual(self.serve(10, [b"0123456789\n", b"0123", b"456789\n", b"\n"]), ["line 10", "line 10", "line 0", "eof"])
        self.assertEqual(self.serve(10, [b"0123456789a\n"]), ["ERR std.net.read_line: line too long (limit 10 bytes)"])
        self.assertEqual(self.serve(10, [b"0123", b"4567", b"89ab", b"\n"]), ["ERR std.net.read_line: line too long (limit 10 bytes)"])
        big = b"x" * 300000
        self.assertEqual(self.serve(1000000, [big[:100000], big[100000:], b"\n"]), ["line 300000", "eof"])
        self.assertEqual(self.serve(1, [b"a\n", b"bc\n"]), ["line 1", "ERR std.net.read_line: line too long (limit 1 bytes)"])

    def test_a_peer_that_never_sends_a_newline_cannot_exhaust_memory(self):
        # KL-14: 70 MiB without a line feed used to be accepted whole
        started = time.monotonic()
        lines = self.serve("default", [b"z" * (1 << 20)] * 70)
        self.assertEqual(lines, ["ERR std.net.read_line: line too long (limit 65536 bytes)"])
        self.assertLess(time.monotonic() - started, 20)

    def test_bad_limits(self):
        code, out, err = probe("bad_limit")
        self.assertEqual(code, 0, err)
        limit = "ERR std.net.read_line: line limit must be an integer in 1..67108864"
        self.assertEqual(_strip(out).splitlines(), [limit, limit, limit, limit, "ERR std.process.read_line: line limit must be an integer in 1..67108864"])


class ProcessLineLimit(unittest.TestCase):
    def lines(self, script, limit, stream=1):
        code, out, err = probe("proc_lines", script, limit, stream)
        self.assertEqual(code, 0, err)
        return _strip(out).splitlines()

    def test_default_and_explicit_limits_on_both_streams(self):
        long_line = "head -c 200000 /dev/zero | tr '\\0' a"
        self.assertEqual(self.lines(long_line, "default"), ["ERR std.process.read_line: line too long (limit 65536 bytes)"])
        self.assertEqual(self.lines(long_line + "; echo", 300000), ["line 200000", "eof"])
        self.assertEqual(self.lines(long_line + " >&2", "default", 2), ["ERR std.process.read_line: line too long (limit 65536 bytes)"])
        self.assertEqual(self.lines("echo abc; echo defgh", 5), ["line 3", "line 5", "eof"])
        self.assertEqual(self.lines("echo abc; echo defghi", 5), ["line 3", "ERR std.process.read_line: line too long (limit 5 bytes)"])
        self.assertEqual(self.lines("echo out; echo err >&2", "default", 2), ["line 3", "eof"])


class ProcessGroupKill(unittest.TestCase):
    def test_timeout_of_run_kills_the_grandchild_too(self):
        pidfile = Path(_tmp.name) / "grandchild.pid"
        started = time.monotonic()
        code, out, err = probe("run_timeout", pidfile, 1)
        self.assertEqual(code, 0, err)
        self.assertEqual(_strip(out).splitlines(), ["ERR std.process.run: TimeoutExpired", "took-under-10s true"])
        self.assertLess(time.monotonic() - started, 10)
        pid = int(pidfile.read_text())
        deadline = time.monotonic() + 5
        state = None
        while time.monotonic() < deadline:
            try:
                data = Path("/proc/%d/stat" % pid).read_text()
            except OSError:
                state = "gone"
                break
            state = data[data.rindex(")") + 2]
            if state == "Z":
                break
            time.sleep(0.05)
        self.assertIn(state, ("gone", "Z"), "the grandchild %d is still running" % pid)


class HandleTable(unittest.TestCase):
    def test_a_thousand_handles(self):
        code, out, err = probe("handles", limit_files=16640)
        self.assertEqual(code, 0, err)
        self.assertEqual(_strip(out).splitlines(), [
            "opened 8192 std.net.listen: too many open handles",
            "distinct true",
            "all-usable true",
            "stale std.net.local_port: invalid or closed handle",
            "new-usable true",
            "reusable true",
        ])

    def test_lookup_cost_does_not_grow_with_the_number_of_open_handles(self):
        def seconds(n):
            code, out, err = probe("lookup_speed", n, limit_files=4096)
            self.assertEqual(code, 0, err)
            return float(out.split()[1])
        few, many = min(seconds(10) for _ in range(2)), min(seconds(1000) for _ in range(2))
        self.assertLess(many, few * 3 + 0.2, (few, many))


if __name__ == "__main__":
    unittest.main()
