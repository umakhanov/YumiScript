"""The concurrent HTTP server loop of ecosystem/http (std.net.poll, one thread, many connections): behaviour tests with Python clients as oracle.
Covers 50+ parallel clients, slowloris, silent clients, big uploads (fixed and chunked), keep-alive and pipelining, slow readers, the connection limit,
header limits fed byte by byte, descriptor leaks.  Everything on 127.0.0.1.  Needs a compiler that knows net.poll (see docs/stages/h.md: YUMIC).
Run: YUMIC=/path/to/yumic python3 -m unittest discover -s tests/apps -p test_http_concurrent.py -v"""
import http.client
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import unittest

import appsupport as A

SRC = "tests/apps/yus/http_loop_server.yus"


def get_json(port, method, path, body=None, headers=None, timeout=30):
    import json
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        data = r.read()
        return r.status, data, r
    finally:
        c.close()


def recv_until_close(s, timeout=10):
    s.settimeout(timeout)
    out = b""
    while True:
        try:
            chunk = s.recv(65536)
        except (socket.timeout, ConnectionResetError):
            break
        if not chunk:
            break
        out += chunk
    return out


def fd_count(pid):
    return len(os.listdir("/proc/%d/fd" % pid))


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)

    def server(self, *kv):
        return A.Server(self.elf, [0, *kv])


class TestConcurrency(Base):
    def test_sixty_parallel_clients_with_a_slow_one_among_them(self):
        with self.server("timeout_ms=5000") as srv:
            results = []
            lock = threading.Lock()

            def worker(i):
                for k in range(5):
                    st, data, _ = get_json(srv.port, "POST", "/sum", body=bytes([i % 256]) * (100 + k), headers={"Content-Type": "application/octet-stream"})
                    with lock:
                        results.append((i, k, st, data))

            def dribbler():
                # one client that sends its request a byte at a time over ~1.5 s while the others are served
                s = socket.create_connection(("127.0.0.1", srv.port))
                req = b"GET /ok HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
                for ch in req:
                    s.send(bytes([ch]))
                    time.sleep(1.5 / len(req))
                out = recv_until_close(s)
                s.close()
                with lock:
                    results.append(("dribble", 0, int(out[9:12]), out))

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(60)] + [threading.Thread(target=dribbler)]
            t0 = time.time()
            for t in threads:
                t.start()
            for t in threads:
                t.join(120)
            elapsed = time.time() - t0
            self.assertEqual(len(results), 60 * 5 + 1)
            self.assertTrue(all(r[2] == 200 for r in results), [r for r in results if r[2] != 200][:3])
            for i, k, st, data in results:
                if i != "dribble":
                    import json
                    d = json.loads(data)
                    self.assertEqual((d["len"], d["first"], d["sum"]), (100 + k, i % 256, ((100 + k) * (i % 256)) % 1000003))
            self.assertLess(elapsed, 60)

    def test_silent_clients_and_slowloris_do_not_block_others_and_are_dropped(self):
        with self.server("timeout_ms=1500", "idle_ms=1500") as srv:
            silent = [socket.create_connection(("127.0.0.1", srv.port)) for _ in range(40)]
            loris = []
            for _ in range(40):
                s = socket.create_connection(("127.0.0.1", srv.port))
                s.send(b"GET /ok HTTP/1.1\r\nHost: x\r\nX-A: ")
                loris.append(s)
            t0 = time.time()
            for _ in range(20):
                st, data, _ = get_json(srv.port, "GET", "/ok")
                self.assertEqual((st, data), (200, b"ok"))
            self.assertLess(time.time() - t0, 5)           # 20 requests while 80 connections hang
            for _ in range(5):
                for s in loris:
                    try:
                        s.send(b"y")                        # a byte every 0.3 s must NOT extend the deadline
                    except OSError:
                        pass
                time.sleep(0.3)
            time.sleep(1.0)
            answers = [recv_until_close(s, 5) for s in loris]
            self.assertTrue(all(a.startswith(b"HTTP/1.1 408") or a == b"" for a in answers), [a[:40] for a in answers if not a.startswith(b"HTTP/1.1 408")][:3])
            self.assertGreaterEqual(sum(a.startswith(b"HTTP/1.1 408") for a in answers), 30)
            for s in silent:
                self.assertEqual(recv_until_close(s, 5), b"")       # closed without an answer
                s.close()
            for s in loris:
                s.close()
            time.sleep(0.2)
            st, data, _ = get_json(srv.port, "GET", "/conns")
            self.assertEqual((st, data), (200, b"1"))       # only this request's own connection is left

    def test_big_uploads_fixed_and_chunked_while_others_are_served(self):
        n = 3 * 1024 * 1024
        payload = bytes((i * 7) % 251 for i in range(n))
        want_sum = sum(payload) % 1000003
        with self.server("timeout_ms=20000", "max_body=%d" % (8 * 1024 * 1024)) as srv:
            out = {}

            def upload_fixed():
                st, data, _ = get_json(srv.port, "POST", "/sum", body=payload, headers={"Content-Type": "application/octet-stream"}, timeout=120)
                out["fixed"] = (st, data)

            def upload_chunked():
                c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=120)
                c.request("POST", "/sum", body=(payload[i:i + 65536] for i in range(0, n, 65536)), headers={"Transfer-Encoding": "chunked"}, encode_chunked=True)
                r = c.getresponse()
                out["chunked"] = (r.status, r.read())
                c.close()

            ts = [threading.Thread(target=upload_fixed), threading.Thread(target=upload_chunked)]
            for t in ts:
                t.start()
            quick = []
            while any(t.is_alive() for t in ts):
                t0 = time.time()
                st, data, _ = get_json(srv.port, "GET", "/ok")
                quick.append((st, time.time() - t0))
                time.sleep(0.05)
            for t in ts:
                t.join(120)
            import json
            for k in ("fixed", "chunked"):
                self.assertEqual(out[k][0], 200, (k, out[k]))
                d = json.loads(out[k][1])
                self.assertEqual((d["len"], d["sum"], d["first"], d["last"]), (n, want_sum, payload[0], payload[-1]), k)
            self.assertTrue(all(q[0] == 200 for q in quick))

    def test_body_limits_hold_with_slow_dribbled_input(self):
        with self.server("max_body=1000") as srv:
            s = socket.create_connection(("127.0.0.1", srv.port))
            s.send(b"POST /sum HTTP/1.1\r\nHost: x\r\nContent-Length: 5000\r\n\r\n")
            out = recv_until_close(s, 5)
            self.assertTrue(out.startswith(b"HTTP/1.1 413"), out[:60])
            s.close()
            s = socket.create_connection(("127.0.0.1", srv.port))
            s.send(b"POST /sum HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n")
            for _ in range(3):
                s.send(b"400\r\n" + b"a" * 1024 + b"\r\n")
                time.sleep(0.05)
            out = recv_until_close(s, 5)
            self.assertTrue(out.startswith(b"HTTP/1.1 413"), out[:60])
            s.close()

    def test_header_limits_with_byte_by_byte_input(self):
        with self.server("max_head=2000", "max_line=300") as srv:
            for name, data, status in (("long request line", b"GET /" + b"a" * 400 + b" HTTP/1.1\r\nHost: x\r\n\r\n", 414),
                                       ("big head", b"GET /ok HTTP/1.1\r\nHost: x\r\n" + b"".join(b"X-%d: %s\r\n" % (i, b"v" * 50) for i in range(60)) + b"\r\n", 431),
                                       ("bad request", b"BREW /ok HTTP/9\r\nHost: x\r\n\r\n", 505)):
                s = socket.create_connection(("127.0.0.1", srv.port))
                try:
                    for k in range(0, len(data), 7):
                        s.send(data[k:k + 7])
                except OSError:
                    pass
                out = recv_until_close(s, 5)
                self.assertTrue(out.startswith(b"HTTP/1.1 %d" % status), (name, out[:60]))
                s.close()
            self.assertEqual(get_json(srv.port, "GET", "/ok")[0], 200)

    def test_slow_reader_is_dropped_and_does_not_block(self):
        with self.server("timeout_ms=1500", "max_out=1000000") as srv:
            s = socket.create_connection(("127.0.0.1", srv.port))
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            s.send(b"GET /big?n=30000000 HTTP/1.1\r\nHost: x\r\n\r\n")      # 30 MB response, the client never reads
            time.sleep(0.5)
            t0 = time.time()
            for _ in range(10):
                self.assertEqual(get_json(srv.port, "GET", "/ok")[1], b"ok")
            self.assertLess(time.time() - t0, 3)
            deadline = time.time() + 15
            while time.time() < deadline:
                st, data, _ = get_json(srv.port, "GET", "/conns")
                if data == b"1":
                    break
                time.sleep(0.3)
            self.assertEqual(data, b"1", "the stalled connection was not dropped")
            s.close()

    def test_connection_limit_answers_503_and_recovers(self):
        with self.server("max_conns=20", "timeout_ms=10000", "idle_ms=10000") as srv:
            held = [socket.create_connection(("127.0.0.1", srv.port)) for _ in range(20)]
            time.sleep(0.3)
            extra = []
            for _ in range(10):
                s = socket.create_connection(("127.0.0.1", srv.port))
                extra.append(recv_until_close(s, 5))
                s.close()
            self.assertTrue(all(e.startswith(b"HTTP/1.1 503") for e in extra), [e[:30] for e in extra][:3])
            for s in held:
                s.close()
            time.sleep(0.5)
            self.assertEqual(get_json(srv.port, "GET", "/ok")[1], b"ok")

    def test_no_descriptor_leak_after_churn(self):
        with self.server("timeout_ms=1000", "idle_ms=1000") as srv:
            base = fd_count(srv.proc.pid)
            for round_ in range(3):
                socks = []
                for i in range(60):
                    s = socket.create_connection(("127.0.0.1", srv.port))
                    kind = i % 4
                    if kind == 0:
                        s.send(b"GET /ok HTTP/1.1\r\nHost: x\r\n\r\n")
                    elif kind == 1:
                        s.send(b"GET /ok HT")
                    elif kind == 2:
                        s.send(b"\xff\xfe garbage\r\n\r\n")
                    socks.append(s)
                for s in socks[::2]:
                    s.close()
                time.sleep(2.5)
                for s in socks[1::2]:
                    s.close()
            time.sleep(1.5)
            self.assertEqual(get_json(srv.port, "GET", "/conns")[1], b"1")
            self.assertLessEqual(fd_count(srv.proc.pid), base + 1)


class TestKeepAlive(Base):
    def test_many_requests_on_one_connection(self):
        with self.server() as srv:
            c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=20)
            for i in range(120):
                c.request("POST", "/sum", body=bytes([i]) * 10)
                r = c.getresponse()
                self.assertEqual(r.status, 200)
                if i < 50:
                    self.assertEqual(r.getheader("Connection"), "keep-alive")
                r.read()
            c.close()
            self.assertEqual(get_json(srv.port, "GET", "/count")[1], b"120")

    def test_connection_close_http10_and_max_requests(self):
        with self.server("max_requests=3") as srv:
            for req, want_keep in ((b"GET /ok HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n", False),
                                   (b"GET /ok HTTP/1.0\r\n\r\n", False),
                                   (b"GET /ok HTTP/1.0\r\nConnection: keep-alive\r\n\r\n", True)):
                s = socket.create_connection(("127.0.0.1", srv.port))
                s.send(req)
                s.settimeout(1.0)
                buf = b""
                while b"ok" not in buf.split(b"\r\n\r\n", 1)[-1]:
                    buf += s.recv(4096)
                self.assertIn(b"Connection: keep-alive" if want_keep else b"Connection: close", buf)
                if not want_keep:
                    self.assertEqual(s.recv(10), b"")
                s.close()
            c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
            conns = []
            for i in range(3):
                c.request("GET", "/ok")
                r = c.getresponse()
                conns.append(r.getheader("Connection"))
                r.read()
            self.assertEqual(conns, ["keep-alive", "keep-alive", "close"])      # the third request is the last one allowed
            c.close()

    def test_pipelined_requests_are_answered_in_order(self):
        with self.server() as srv:
            s = socket.create_connection(("127.0.0.1", srv.port))
            body = b"abc"
            s.send(b"GET /ok HTTP/1.1\r\nHost: x\r\n\r\n" + b"POST /sum HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\n\r\n" + body + b"GET /hdr?v=3 HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            out = recv_until_close(s, 10)
            s.close()
            self.assertEqual(out.count(b"HTTP/1.1 200"), 3)
            i1, i2, i3 = out.index(b"\r\nok"), out.index(b'"len":3'), out.index(b"X-Test: 3")
            self.assertLess(i1, i2)
            self.assertLess(i2, i3)

    def test_idle_keep_alive_connection_is_closed(self):
        with self.server("idle_ms=800", "timeout_ms=5000") as srv:
            s = socket.create_connection(("127.0.0.1", srv.port))
            s.send(b"GET /ok HTTP/1.1\r\nHost: x\r\n\r\n")
            s.settimeout(5)
            self.assertIn(b"ok", s.recv(4096))
            t0 = time.time()
            self.assertEqual(s.recv(10), b"")          # closed silently by the idle timeout
            self.assertLess(time.time() - t0, 3)
            s.close()

    def test_keep_alive_clients_share_the_loop(self):
        with self.server() as srv:
            errors = []

            def worker(i):
                try:
                    c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
                    for k in range(20):
                        c.request("GET", "/ok")
                        r = c.getresponse()
                        if r.read() != b"ok":
                            errors.append((i, k))
                    c.close()
                except Exception as e:
                    errors.append((i, repr(e)))

            ts = [threading.Thread(target=worker, args=(i,)) for i in range(50)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(120)
            self.assertEqual(errors, [])
            self.assertEqual(get_json(srv.port, "GET", "/count")[1], b"1000")

    def test_a_blocking_handler_delays_but_does_not_break_others(self):
        # the loop is one thread: a handler that sleeps stalls everybody for its duration (documented), nothing is lost
        with self.server() as srv:
            out = []

            def slow():
                out.append(get_json(srv.port, "GET", "/sleep?ms=800")[1])

            t = threading.Thread(target=slow)
            t.start()
            time.sleep(0.2)
            t0 = time.time()
            self.assertEqual(get_json(srv.port, "GET", "/ok")[1], b"ok")
            self.assertGreater(time.time() - t0, 0.4)
            t.join(10)
            self.assertEqual(out, [b"slept"])

    # ---- time that a visitor waits for the server is not the visitor's: nobody loses a request because the server was slow
    def visitors(self, srv, n):
        """n connections, each has had one answer and may send the next request"""
        out = []
        for _ in range(n):
            s = socket.create_connection(("127.0.0.1", srv.port), timeout=30)
            s.sendall(b"GET /ok HTTP/1.1\r\nHost: x\r\n\r\n")
            self.assertIn(b"200 OK", s.recv(4096))
            out.append(s)
        return out

    def all_answered(self, held, half, new):
        for s in new:
            s.sendall(b"GET /ok HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        for s in held:
            s.sendall(b"POST /sum HTTP/1.1\r\nHost: x\r\nContent-Length: 300000\r\nConnection: close\r\n\r\n")
            threading.Thread(target=s.sendall, args=(b"\1" * 300000,), daemon=True).start()
        for s in half:
            s.sendall(b"23")
        return lambda: ([recv_until_close(s, 30)[:15] for s in new], [recv_until_close(s, 30)[:15] for s in held], [recv_until_close(s, 30)[:15] for s in half])

    def check_busy(self, freeze, wake):
        with self.server("timeout_ms=1000", "idle_ms=1000", "max_conns=100") as srv:
            held, new = self.visitors(srv, 20), [socket.create_connection(("127.0.0.1", srv.port), timeout=30) for _ in range(20)]
            half = [socket.create_connection(("127.0.0.1", srv.port), timeout=30) for _ in range(20)]
            for s in half:
                s.sendall(b"POST /sum HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 3\r\n\r\n1")
            time.sleep(0.2)
            freeze(srv)
            time.sleep(0.2)
            answers = self.all_answered(held, half, new)
            wake(srv)
            self.assertEqual(answers(), ([b"HTTP/1.1 200 OK"] * 20,) * 3)
            for s in held + half + new:
                s.close()

    def test_requests_that_waited_for_a_busy_server_are_answered(self):
        self.check_busy(lambda srv: threading.Thread(target=get_json, args=(srv.port, "GET", "/sleep?ms=3000")).start(), lambda srv: None)

    def test_requests_that_waited_for_a_machine_without_time_are_answered(self):
        def wake(srv):
            time.sleep(3)
            srv.proc.send_signal(signal.SIGCONT)
        self.check_busy(lambda srv: srv.proc.send_signal(signal.SIGSTOP), wake)

    def test_a_busy_server_still_drops_clients_that_send_in_drops(self):
        with self.server("timeout_ms=1000", "idle_ms=1000") as srv:
            stop = threading.Event()

            def work():
                while not stop.is_set():
                    get_json(srv.port, "GET", "/sleep?ms=60")
            crowd = [threading.Thread(target=work) for _ in range(3)]
            loris = [socket.create_connection(("127.0.0.1", srv.port), timeout=30) for _ in range(20)]
            for s in loris:
                s.sendall(b"GET /ok HTTP/1.1\r\nHost: x\r\nX-A: ")
            for t in crowd:
                t.start()
            begin, alive = time.time(), list(loris)
            try:
                while alive and time.time() - begin < 15:
                    for s in list(alive):
                        try:
                            s.send(b"y")
                            s.setblocking(False)
                            if s.recv(100) is not None:
                                alive.remove(s)
                        except BlockingIOError:
                            pass
                        except OSError:
                            alive.remove(s)
                    time.sleep(0.02)
            finally:
                stop.set()
                for t in crowd:
                    t.join(30)
            self.assertEqual(len(alive), 0)
            self.assertLess(time.time() - begin, 8)

    def test_one_too_many_gets_its_503_also_when_it_has_sent_its_request_already(self):
        with self.server("max_conns=5", "timeout_ms=20000", "idle_ms=20000") as srv:
            held = self.visitors(srv, 5)
            srv.proc.send_signal(signal.SIGSTOP)
            extra = [socket.create_connection(("127.0.0.1", srv.port), timeout=30) for _ in range(20)]
            for s in extra:
                s.sendall(b"POST /sum HTTP/1.1\r\nHost: x\r\nContent-Length: 20000\r\n\r\n" + b"1" * 20000)
            srv.proc.send_signal(signal.SIGCONT)
            self.assertEqual({recv_until_close(s, 10)[:12] for s in extra}, {b"HTTP/1.1 503"})
            for s in held + extra:
                s.close()


class TestHelpers(unittest.TestCase):
    """200 visitors at one moment on a slow machine: the requests to the database helper stood in its queue longer than their limit, the helper was ended, and the site with it"""
    HELPER = "import sys, time\nprint('hello', flush=True)\nfor line in sys.stdin:\n    i = line.split('\\t')[0]\n    time.sleep(%s)\n    print(i + '\\tok', flush=True)\n"

    def run_with(self, pause):
        r = subprocess.run([str(A.build("tests/apps/yus/slow_helper.yus")), sys.executable, "-c", self.HELPER % pause], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout.splitlines()

    def test_a_queue_longer_than_the_limit_is_served(self):
        self.assertEqual(sorted(self.run_with("0.4")), ["ok %d" % i for i in range(8)])

    def test_a_helper_that_says_nothing_is_ended(self):
        self.assertEqual(sorted(self.run_with("0.1 if int(i) < 3 else 60")), ["closed timed out"] + ["failed %d timed out" % i for i in range(3, 8)] + ["ok 0", "ok 1", "ok 2"])


if __name__ == "__main__":
    unittest.main()
