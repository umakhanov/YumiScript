"""net.poll / poll_write / accept_some / read_some / send_some / process.read_some of the native runtime (selfhost/native/rt/poll.yus).

Oracles: Python sockets (many simultaneous clients, slow readers, silent clients, partial lines, clients that vanish) talk to a line-echo server
written in YumiScript (tests/g2_programs/poll_probe.yus, `server`), and /proc is read for descriptors.  `api` is a deterministic single-process
script whose whole output is written out below.  The compiler is built from this tree with the bootstrap seed (the seed does not know the new
functions).  Only 127.0.0.1 is used.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_poll
"""
import os
import re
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
PROBE_SOURCE = ROOT / "tests" / "g2_programs" / "poll_probe.yus"
PROBE = None
_tmp = None

API_EXPECTED = """empty-listener []
accept_some-none null
listener-ready 1
accepted true
accept_some-again null
server-side-idle []
read_some-nothing []
client-writable 1
send_some 6
send_some-bytes 2
send_some-empty 0
server-readable 1
line1 ab
buffered-ready 1
read_some-from-buffer [99, 100]
read_some-rest [10, 101, 102]
drained []
eof-is-readable 1
read_some-eof null
read_some-eof-again null
order true
poll-timeout-returns-empty []
poll-timeout-took-at-least-100 true
poll-timeout-took-under-600 true
empty-list-is-sleep []
sleep-took true
peer-closed 1
peer-closed-eof true
peer-closed-eof2 null
poll-closed-handle ERR std.net.poll: invalid or closed handle
poll-bad-type ERR std.net.poll: handles must be a list
poll-bad-timeout ERR std.net.poll: timeout must be an integer in 0..3600000 (milliseconds)
poll-bad-timeout2 ERR std.net.poll: timeout must be an integer in 0..3600000 (milliseconds)
poll-nothing ERR std.net.poll: nothing to wait for (an empty list needs a timeout)
poll-write-listener ERR std.net.poll_write: only connections can be waited on for writing
read_some-zero ERR std.net.read_some: byte count must be an integer in 1..67108864
read_some-listener ERR std.net.read_some: invalid or closed handle
accept_some-conn ERR std.net.accept_some: invalid or closed handle
send_some-closed ERR std.net.send_some: invalid or closed handle
send_some-bad ERR std.net.send_some: data must be text or a list of bytes
proc-nothing-yet []
proc-ready 1
proc-stdout one
two
three
proc-stderr err

proc-both-streams-ended true
proc-eof null
proc-eof-stderr null
proc-wait 0
proc-poll-after-wait ERR std.net.poll: invalid or closed handle
proc-null-never-ready []
proc-null-eof null
proc-null-wait 0
send_some-stops true
poll_write-full []
sent-some true
reader-got-all-sent true
end
"""


def setUpModule():
    global PROBE, _tmp
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-poll-")
    work = Path(_tmp.name)
    compiler = work / "yumic"
    r = subprocess.run([str(SEED), "build", "selfhost/yumic.yus", "-o", str(compiler), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building the compiler from the tree failed:\n" + r.stdout + r.stderr)
    probe = work / "probe"
    r = subprocess.run([str(compiler), "build", str(PROBE_SOURCE), "-o", str(probe), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building the probe failed:\n" + r.stdout + r.stderr)
    PROBE = str(probe)


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def fd_count(pid):
    return len(os.listdir("/proc/%d/fd" % pid))


class Server:
    """The YumiScript echo server as a context manager: .port, .pid, and .finish() returns the last line it printed."""

    def __init__(self, idle_ms=0):
        self.idle_ms = idle_ms

    def __enter__(self):
        self.proc = subprocess.Popen([PROBE, "server", str(self.idle_ms)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={})
        line = self.proc.stdout.readline()
        match = re.fullmatch(r"port (\d+)\n", line)
        if not match:
            self.proc.kill()
            raise AssertionError("server said %r" % line)
        self.port = int(match.group(1))
        self.pid = self.proc.pid
        return self

    def connect(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=20)
        return s

    def finish(self):
        s = self.connect()
        s.sendall(b"quit\n")
        s.close()
        out, err = self.proc.communicate(timeout=30)
        self.last = out.strip()
        assert self.proc.returncode == 0, (self.proc.returncode, err)
        return self.last

    def __exit__(self, *exc):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()
        self.proc.stderr.close()


def recv_line(sock):
    data = b""
    while not data.endswith(b"\n"):
        chunk = sock.recv(1)
        if not chunk:
            raise AssertionError("connection closed after %r" % data)
        data += chunk
    return data


class ApiTests(unittest.TestCase):
    def test_deterministic_script(self):
        done = subprocess.run([PROBE, "api"], capture_output=True, text=True, timeout=120, env={})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(_strip(done.stdout), API_EXPECTED)

    def test_no_descriptor_leak(self):
        done = subprocess.run([PROBE, "fd_leak"], capture_output=True, text=True, timeout=120, env={})
        before, after = re.fullmatch(r"fds (\d+) (\d+)\n", done.stdout).groups()
        self.assertEqual(before, after)

        def limits():
            resource.setrlimit(resource.RLIMIT_NOFILE, (24, 24))
        done = subprocess.run([PROBE, "fd_leak"], capture_output=True, text=True, timeout=120, env={}, preexec_fn=limits)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class ServerTests(unittest.TestCase):
    def test_many_simultaneous_clients_are_served_concurrently(self):
        errors = []
        with Server() as server:
            def client(number):
                try:
                    s = server.connect()
                    for round_ in range(4):
                        s.sendall(("c%d r%d\n" % (number, round_)).encode())
                        time.sleep(0.15)
                        if recv_line(s) != ("echo:c%d r%d\n" % (number, round_)).encode():
                            errors.append("bad echo for %d" % number)
                    s.close()
                except Exception as problem:  # noqa: BLE001 - reported below
                    errors.append("%d: %r" % (number, problem))
            started = time.monotonic()
            threads = [threading.Thread(target=client, args=(n,)) for n in range(60)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
            elapsed = time.monotonic() - started
            last = server.finish()
        self.assertEqual(errors, [])
        # one at a time this would take 60 clients x 0.6 s = 36 s
        self.assertLess(elapsed, 12, elapsed)
        self.assertRegex(last, r"done lines 241 accepted 61 max_conns (\d+) idle_closed 0")
        self.assertGreaterEqual(int(re.search(r"max_conns (\d+)", last).group(1)), 20)

    def test_a_slow_reader_does_not_hold_up_the_others(self):
        with Server() as server:
            slow = server.connect()
            slow.sendall(b"big 3000000\n")
            time.sleep(0.8)  # the server has filled the socket buffers and must keep going
            fast = server.connect()
            for i in range(20):
                started = time.monotonic()
                fast.sendall(b"ping %d\n" % i)
                self.assertEqual(recv_line(fast), b"echo:ping %d\n" % i)
                self.assertLess(time.monotonic() - started, 1.0)
            total = 0
            slow.settimeout(30)
            data = b""
            while not data.endswith(b"\n"):
                chunk = slow.recv(1 << 20)
                if not chunk:
                    break
                data += chunk
            self.assertEqual(len(data), 3000001)
            self.assertEqual(data, b"x" * 3000000 + b"\n")
            slow.close()
            fast.close()
            server.finish()

    def test_a_silent_client_is_dropped_after_the_idle_time_and_blocks_nobody(self):
        with Server(idle_ms=400) as server:
            silent = server.connect()
            other = server.connect()
            other.sendall(b"hello\n")
            self.assertEqual(recv_line(other), b"echo:hello\n")
            silent.settimeout(10)
            started = time.monotonic()
            self.assertEqual(silent.recv(10), b"")  # the server closed it
            self.assertLess(time.monotonic() - started, 5)
            silent.close()
            other.close()
            last = server.finish()
        self.assertRegex(last, r"idle_closed [1-9]")

    def test_partial_lines_and_byte_by_byte_writes(self):
        with Server() as server:
            a = server.connect()
            b = server.connect()
            a.sendall(b"he")
            time.sleep(0.2)
            b.sendall(b"other\n")
            self.assertEqual(recv_line(b), b"echo:other\n")
            a.sendall(b"llo\nsecond")
            self.assertEqual(recv_line(a), b"echo:hello\n")
            time.sleep(0.1)
            a.sendall(b" line\n")
            self.assertEqual(recv_line(a), b"echo:second line\n")
            for byte in b"slow\n":
                a.sendall(bytes([byte]))
                time.sleep(0.03)
            self.assertEqual(recv_line(a), b"echo:slow\n")
            a.sendall(b"one\ntwo\nthree\n")  # three lines in one segment
            self.assertEqual([recv_line(a) for _ in range(3)], [b"echo:one\n", b"echo:two\n", b"echo:three\n"])
            a.close()
            b.close()
            server.finish()

    def test_clients_that_vanish_mid_line_or_with_unread_data(self):
        with Server() as server:
            for i in range(30):
                s = server.connect()
                s.sendall(b"abc")  # no newline, then gone
                if i % 3 == 0:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")  # reset instead of FIN
                s.close()
            for i in range(10):
                s = server.connect()
                s.sendall(b"big 500000\n")  # asks for output and leaves without reading it
                s.close()
            survivor = server.connect()
            survivor.sendall(b"still alive\n")
            self.assertEqual(recv_line(survivor), b"echo:still alive\n")
            time.sleep(0.5)
            survivor.close()
            time.sleep(0.3)
            before = fd_count(server.pid)
            self.assertLessEqual(before, 5, os.listdir("/proc/%d/fd" % server.pid))  # 0 1 2, the listener (and at most the quit connection)
            server.finish()

    def test_many_connections_in_a_row_leave_no_descriptors(self):
        with Server() as server:
            baseline = fd_count(server.pid)
            for i in range(200):
                s = server.connect()
                s.sendall(b"x\n")
                recv_line(s)
                s.close()
            time.sleep(0.4)
            self.assertEqual(fd_count(server.pid), baseline)
            server.finish()


if __name__ == "__main__":
    unittest.main()
