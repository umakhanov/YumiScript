"""H4: many simultaneous connections on the concurrent HTTP loop of ecosystem/http (docs/stages/H4_REPORT.md).

The server is tests/load/conns_server.yus (GET /ping -> "pong").  Everything on 127.0.0.1.  Checks, with the goals of stage H in mind:
  - more connections than the old 1024-handle table allowed (1200 idle keep-alive connections), while an active client keeps its latency
    (p99 of 300 requests under 200 ms, the goal of H_PLAN for 5000; this test uses 1200 to stay cheap),
  - the connection limit answers 503 beyond max_conns and the connections already open keep working,
  - connections closed by the peer are given back: after a mass close the same number can be opened again, descriptors return to the start value,
  - a limit far above the handle table is accepted at start (it is capped to MAX_CONNS_CAP inside) and the server works,
  - the cap itself: with a limit of a million the 7680th connection is served and the 7681st is answered 503, the server stays up and every
    descriptor comes back (needs a hard descriptor limit of at least 16000 for both sides; otherwise the test is skipped = NOT MEASURED).
The heavy measurements (1000 / 5000 connections, memory per connection) are tests/load/conns.py; they are not part of the regression.
Run: YUMIC=/path/to/yumic python3 -m unittest discover -s tests/apps -p test_many_conns.py -v"""
import os
import resource
import socket
import time
import unittest

import appsupport as A

SRC = "tests/load/conns_server.yus"
REQ = b"GET /ping HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"


def fd_count(pid):
    return len(os.listdir("/proc/%d/fd" % pid))


def raise_nofile(need):
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft < need:
        if hard != resource.RLIM_INFINITY and hard < need:
            raise unittest.SkipTest("the hard descriptor limit (%d) is below what this test needs (%d)" % (hard, need))
        resource.setrlimit(resource.RLIMIT_NOFILE, (need, hard))


def read_answer(s, timeout=20):
    """One HTTP answer with Content-Length: (status line, body)."""
    s.settimeout(timeout)
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = s.recv(65536)
        if not chunk:
            break
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    length = 0
    for line in head.split(b"\r\n")[1:]:
        k, _, v = line.partition(b":")
        if k.strip().lower() == b"content-length":
            length = int(v.strip())
    while len(rest) < length:
        chunk = s.recv(65536)
        if not chunk:
            break
        rest += chunk
    return head.split(b"\r\n")[0], rest[:length]


def ping(s):
    s.sendall(REQ)
    return read_answer(s)


def open_idle(port, n):
    socks = []
    try:
        for _ in range(n):
            s = socket.create_connection(("127.0.0.1", port), timeout=20)
            socks.append(s)
            status, body = ping(s)
            if not status.startswith(b"HTTP/1.1 200") or body != b"pong":
                raise AssertionError("unexpected answer %r %r" % (status, body))
    except BaseException:
        for s in socks:
            s.close()
        raise
    return socks


class ManyConnections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)

    def test_1200_idle_connections_do_not_slow_an_active_client(self):
        raise_nofile(1200 + 200)
        with A.Server(self.elf, [0, 5000]) as srv:
            idle = open_idle(srv.port, 1200)
            try:
                self.assertTrue(srv.alive())
                latencies = []
                with socket.create_connection(("127.0.0.1", srv.port), timeout=20) as active:
                    for _ in range(300):
                        t = time.perf_counter()
                        status, body = ping(active)
                        latencies.append((time.perf_counter() - t) * 1000)
                        self.assertEqual((status[:12], body), (b"HTTP/1.1 200", b"pong"))
                latencies.sort()
                p99 = latencies[int(len(latencies) * 0.99) - 1]
                self.assertLess(p99, 200, "p99 %.1f ms with 1200 idle connections" % p99)
                # the idle ones are still alive and answer
                for s in idle[::100]:
                    self.assertEqual(ping(s)[1], b"pong")
            finally:
                for s in idle:
                    s.close()
            self.assertTrue(srv.alive())

    def test_limit_answers_503_beyond_max_conns_and_open_ones_keep_working(self):
        with A.Server(self.elf, [0, 50]) as srv:
            held = open_idle(srv.port, 50)
            try:
                for _ in range(5):
                    extra = socket.create_connection(("127.0.0.1", srv.port), timeout=20)
                    try:
                        extra.sendall(REQ)
                        status, _ = read_answer(extra)
                        self.assertTrue(status.startswith(b"HTTP/1.1 503"), status)
                    finally:
                        extra.close()
                for s in held[::10]:
                    self.assertEqual(ping(s)[1], b"pong")
            finally:
                for s in held:
                    s.close()
            # the places come back once the peers are gone
            deadline = time.time() + 10
            while True:
                try:
                    again = open_idle(srv.port, 50)
                    break
                except (AssertionError, OSError):
                    if time.time() > deadline:
                        raise
                    time.sleep(0.1)
            for s in again:
                s.close()

    def test_closed_connections_are_given_back(self):
        raise_nofile(400 + 200)
        with A.Server(self.elf, [0, 5000]) as srv:
            base = fd_count(srv.proc.pid)
            for _ in range(3):  # three waves: the list of connections is compacted between them
                wave = open_idle(srv.port, 400)
                self.assertGreaterEqual(fd_count(srv.proc.pid), base + 400)
                for s in wave:
                    s.close()
                deadline = time.time() + 15
                while fd_count(srv.proc.pid) > base + 2 and time.time() < deadline:
                    time.sleep(0.1)
                self.assertLessEqual(fd_count(srv.proc.pid), base + 2, "descriptors were not given back")
            self.assertTrue(srv.alive())
            with socket.create_connection(("127.0.0.1", srv.port), timeout=20) as s:
                self.assertEqual(ping(s)[1], b"pong")

    def test_a_huge_limit_is_accepted_and_the_server_works(self):
        raise_nofile(300)
        with A.Server(self.elf, [0, 1000000]) as srv:  # asks for far more than the table can hold; server_new caps it
            socks = open_idle(srv.port, 200)
            for s in socks:
                s.close()
            self.assertTrue(srv.alive())

    def test_the_cap_of_7680_connections_is_reached_and_enforced(self):
        raise_nofile(7680 + 400)
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        if hard != resource.RLIM_INFINITY and hard < 16000:
            raise unittest.SkipTest("the hard descriptor limit (%d) is below what the server needs for 7680 connections (NOT MEASURED)" % hard)
        with A.Server(self.elf, [0, 1000000]) as srv:
            base = fd_count(srv.proc.pid)
            socks = open_idle(srv.port, 7680)
            try:
                self.assertTrue(srv.alive())
                extra = socket.create_connection(("127.0.0.1", srv.port), timeout=20)
                try:
                    extra.sendall(REQ)
                    status, _ = read_answer(extra)
                    self.assertTrue(status.startswith(b"HTTP/1.1 503"), status)
                finally:
                    extra.close()
                for s in socks[::500]:
                    self.assertEqual(ping(s)[1], b"pong")
            finally:
                for s in socks:
                    s.close()
            deadline = time.time() + 30
            while fd_count(srv.proc.pid) > base + 2 and time.time() < deadline:
                time.sleep(0.1)
            self.assertLessEqual(fd_count(srv.proc.pid), base + 2, "descriptors were not given back")
            with socket.create_connection(("127.0.0.1", srv.port), timeout=20) as s:
                self.assertEqual(ping(s)[1], b"pong")


if __name__ == "__main__":
    unittest.main()
