"""Stage H3: 1000 simultaneous WebSocket clients on a std.web server (native ELF), with a broadcast to all of them, memory and latency numbers.

Server: tests/apps/yus/ws_web_app.yus with web.max_connections(app, 1200); room /room (web.hub), echo /echo.  Clients: ONE Python process, raw sockets and one epoll
loop (no threads), an independent RFC 6455 / RFC 7692 implementation (zlib is the oracle of the compressed variant).  Everything on 127.0.0.1.

What is checked:
  - all 1000 upgrades are answered with 101 and the member count of the room is 1000 (GET /count),
  - a broadcast (web.ws_broadcast over the hub) reaches every one of the 1000 clients exactly once and unchanged; three rounds, the time until the LAST client has the
    message is measured by the client loop (same process, same machine: indicative, the loop itself costs time),
  - an extra client keeps its echo latency while the 1000 are connected (p50 / p99 of 200 round trips),
  - memory of the server process (VmRSS from /proc) before the clients, with 1000 open, and after they went away; descriptors return to the start value,
  - the same with permessage-deflate negotiated by all 1000 clients: ws_broadcast compresses the message once per broadcast and every client inflates the same bytes,
  - the connection limit: with web.max_connections(app, 40) the 41st WebSocket is not upgraded, the 40 open ones keep working.
The numbers are printed as "WS-MANY ..." lines; they come from a shared, busy machine and are indicative only (docs/stages/H3_REPORT.md).  The bounds asserted here are
deliberately generous (they catch a hang or a collapse, not a regression of 20 percent).
Run: python3 -m unittest discover -s tests/apps -p test_ws_many.py -v"""
import base64
import hashlib
import os
import resource
import select
import socket
import struct
import time
import unittest
import urllib.request
import zlib

import appsupport as A
from test_ws_compat import WebServer, WEBAPP

N = 1000
TAIL = b"\x00\x00\xff\xff"
GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def raise_nofile(need):
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft < need:
        if hard != resource.RLIM_INFINITY and hard < need:
            raise unittest.SkipTest("the hard descriptor limit (%d) is below what this test needs (%d)" % (hard, need))
        resource.setrlimit(resource.RLIMIT_NOFILE, (need, hard))


def rss_kb(pid):
    with open("/proc/%d/status" % pid) as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    raise AssertionError("no VmRSS")


def fd_count(pid):
    return len(os.listdir("/proc/%d/fd" % pid))


def percentile(sorted_values, p):
    return sorted_values[max(0, min(len(sorted_values) - 1, int(len(sorted_values) * p) - 1))]


class Peer:
    """A WebSocket client over a raw socket: handshake, frame reader for server frames (unmasked), masked text writer."""

    def __init__(self, port, path, extensions=None, timeout=20):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        key = base64.b64encode(os.urandom(16)).decode()
        lines = ["GET %s HTTP/1.1" % path, "Host: 127.0.0.1:%d" % port, "Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Key: " + key,
                 "Sec-WebSocket-Version: 13"]
        if extensions:
            lines.append("Sec-WebSocket-Extensions: " + extensions)
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                break
            self.buf += chunk
        head, _, self.buf = self.buf.partition(b"\r\n\r\n")
        self.head = head.decode("latin1")
        self.status = int(self.head.split()[1]) if self.head else 0
        self.headers = {}
        for line in self.head.split("\r\n")[1:]:
            k, _, v = line.partition(":")
            self.headers[k.strip().lower()] = v.strip()
        if self.status == 101:
            expect = base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()
            assert self.headers.get("sec-websocket-accept") == expect, "bad Sec-WebSocket-Accept"
        self.sock.setblocking(False)

    def fileno(self):
        return self.sock.fileno()

    def send_text(self, text):
        payload = text.encode()
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n))
        self.sock.setblocking(True)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        self.sock.setblocking(False)

    def pull(self):
        """Read what is available; returns False when the peer closed."""
        try:
            chunk = self.sock.recv(1 << 20)
        except (BlockingIOError, InterruptedError):
            return True
        except OSError:
            return False
        if not chunk:
            return False
        self.buf += chunk
        return True

    def frames(self):
        """Complete frames in the buffer: (opcode, rsv1, payload)."""
        out = []
        while len(self.buf) >= 2:
            b0, b1 = self.buf[0], self.buf[1]
            n, pos = b1 & 0x7F, 2
            if n == 126:
                if len(self.buf) < 4:
                    break
                n, pos = struct.unpack(">H", self.buf[2:4])[0], 4
            elif n == 127:
                if len(self.buf) < 10:
                    break
                n, pos = struct.unpack(">Q", self.buf[2:10])[0], 10
            if len(self.buf) < pos + n:
                break
            out.append((b0 & 0x0F, bool(b0 & 0x40), self.buf[pos:pos + n]))
            self.buf = self.buf[pos + n:]
        return out

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def read_text(peer, deadline):
    """Block until one data frame arrives; returns (text or bytes, rsv1, wire size)."""
    while time.perf_counter() < deadline:
        for op, rsv1, payload in peer.frames():
            if op in (1, 2):
                return payload, rsv1
        ready = select.poll()                    # not select(): with 1000 clients the descriptor number may be above FD_SETSIZE
        ready.register(peer.fileno(), select.POLLIN)
        ready.poll(200)
        if not peer.pull():
            raise AssertionError("connection closed")
    raise AssertionError("timeout")


def collect(peers, rounds_expected, deadline, on_message):
    """One epoll-style loop over all peers until each has received `rounds_expected` data messages; on_message(index, op, rsv1, payload, time)."""
    ep = select.epoll()
    index = {}
    for i, p in enumerate(peers):
        ep.register(p.fileno(), select.EPOLLIN)
        index[p.fileno()] = i
    got = [0] * len(peers)
    pending = len(peers)
    try:
        # frames that arrived together with the handshake or an earlier read
        for i, p in enumerate(peers):
            for op, rsv1, payload in p.frames():
                if op in (1, 2):
                    got[i] += 1
                    on_message(i, op, rsv1, payload, time.perf_counter())
            if got[i] >= rounds_expected:
                pending -= 1
        while pending > 0 and time.perf_counter() < deadline:
            for fd, _ in ep.poll(0.5):
                i = index[fd]
                p = peers[i]
                if not p.pull():
                    raise AssertionError("client %d: connection closed" % i)
                for op, rsv1, payload in p.frames():
                    if op in (1, 2):
                        got[i] += 1
                        on_message(i, op, rsv1, payload, time.perf_counter())
                        if got[i] == rounds_expected:
                            pending -= 1
    finally:
        ep.close()
    return got


def http_get(port, path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=30) as r:
        return r.read().decode()


def inflate_message(wire):
    d = zlib.decompressobj(-15)
    return d.decompress(wire + TAIL)


class ManyWebSockets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(WEBAPP)

    def open_all(self, port, n, extensions=None):
        peers = []
        times = []
        try:
            for _ in range(n):
                t = time.perf_counter()
                p = Peer(port, "/room", extensions)
                times.append((time.perf_counter() - t) * 1000)
                peers.append(p)
                self.assertEqual(p.status, 101, p.head)
        except BaseException:
            for p in peers:
                p.close()
            raise
        return peers, times

    def wait_count(self, port, want, seconds=30):
        end = time.time() + seconds
        got = None
        while time.time() < end:
            got = int(http_get(port, "/count"))
            if got == want:
                return got
            time.sleep(0.2)
        return got

    def test_1000_clients_broadcast_memory_and_latency(self):
        raise_nofile(2 * N + 400)
        srv = WebServer(self.elf, [0, "max_connections=1200"])
        try:
            pid = srv.proc.pid
            self.assertEqual(http_get(srv.port, "/health"), "ok")
            rss0, fd0 = rss_kb(pid), fd_count(pid)
            t0 = time.perf_counter()
            peers, hs = self.open_all(srv.port, N)
            opened = time.perf_counter() - t0
            try:
                # every client gets "joined" first
                seen = []
                collect(peers, 1, time.perf_counter() + 60, lambda i, op, rsv1, payload, t: seen.append((i, payload)))
                self.assertEqual(sorted(i for i, _ in seen), list(range(N)))
                self.assertTrue(all(payload == b"joined" for _, payload in seen))
                self.assertEqual(self.wait_count(srv.port, N), N, "members of the room")
                self.assertTrue(srv.alive())
                rss1, fd1 = rss_kb(pid), fd_count(pid)
                hs.sort()
                # broadcasts: three rounds, every client must get exactly the message of that round
                rounds = []
                for r in range(3):
                    text = "broadcast-%d-" % r + "x" * 50
                    deliveries = [None] * N
                    start = time.perf_counter()
                    reply = http_get(srv.port, "/bcast?text=" + text)
                    self.assertEqual(reply, str(N), "ws_broadcast must report 1000 sockets")
                    done_at = []

                    def on_message(i, op, rsv1, payload, t):
                        deliveries[i] = (payload, t)
                    collect(peers, 1, start + 60, on_message)
                    self.assertTrue(all(d is not None for d in deliveries), "clients without the broadcast: %d" % sum(d is None for d in deliveries))
                    self.assertTrue(all(d[0] == text.encode() for d in deliveries))
                    lat = sorted((d[1] - start) * 1000 for d in deliveries)
                    rounds.append((lat[0], percentile(lat, 0.5), percentile(lat, 0.99), lat[-1]))
                    self.assertLess(lat[-1], 20000, "the last of 1000 clients got the broadcast after %.0f ms" % lat[-1])
                # nobody got a duplicate: nothing more is pending
                time.sleep(0.3)
                for p in peers[:50]:
                    p.pull()
                    self.assertEqual([f for f in p.frames() if f[0] in (1, 2)], [])
                # echo latency of one more client while the 1000 are connected
                echo = Peer(srv.port, "/echo")
                echo.sock.settimeout(10)
                lat = []
                for k in range(200):
                    msg = "ping %d" % k
                    t = time.perf_counter()
                    echo.send_text(msg)
                    payload, _ = read_text(echo, time.perf_counter() + 10)
                    lat.append((time.perf_counter() - t) * 1000)
                    self.assertEqual(payload, msg.encode())
                echo.close()
                lat.sort()
                p50, p99 = percentile(lat, 0.5), percentile(lat, 0.99)
                self.assertLess(p99, 1000, "echo p99 %.1f ms with 1000 clients connected" % p99)
                print("WS-MANY plain: clients=%d opened_in=%.2fs handshake_ms[p50=%.2f p99=%.2f max=%.2f] server_rss_kb[start=%d with_1000=%d per_client=%.1f] fds[start=%d with_1000=%d]"
                      % (N, opened, percentile(hs, 0.5), percentile(hs, 0.99), hs[-1], rss0, rss1, (rss1 - rss0) / N, fd0, fd1))
                for r, (a, b, c, d) in enumerate(rounds):
                    print("WS-MANY plain: broadcast round %d: first=%.1f ms p50=%.1f ms p99=%.1f ms last=%.1f ms" % (r + 1, a, b, c, d))
                print("WS-MANY plain: echo with 1000 connected: p50=%.2f ms p99=%.2f ms max=%.2f ms" % (p50, p99, lat[-1]))
            finally:
                for p in peers:
                    p.close()
            # the clients are gone: the hub empties, descriptors return, the server is alive and serves
            self.assertEqual(self.wait_count(srv.port, 0, 60), 0, "members after the clients closed")
            self.assertTrue(srv.alive())
            time.sleep(0.5)
            rss2, fd2 = rss_kb(pid), fd_count(pid)
            print("WS-MANY plain: after close: server_rss_kb=%d fds=%d (start fds=%d)" % (rss2, fd2, fd0))
            self.assertLessEqual(fd2, fd0 + 4, "descriptors must return to the start value")
            again, _ = self.open_all(srv.port, 20)
            for p in again:
                p.close()
        finally:
            srv.close()

    def test_1000_clients_with_permessage_deflate_share_one_compression(self):
        raise_nofile(2 * N + 400)
        size = 20000
        srv = WebServer(self.elf, [0, "max_connections=1200", "deflate=1"])
        try:
            pid = srv.proc.pid
            rss0 = rss_kb(pid)
            peers, _ = self.open_all(srv.port, N, "permessage-deflate; client_max_window_bits")
            try:
                for p in peers[:5] + peers[-5:]:
                    self.assertEqual(p.headers.get("sec-websocket-extensions"), "permessage-deflate; server_no_context_takeover; client_no_context_takeover")
                collect(peers, 1, time.perf_counter() + 60, lambda i, op, rsv1, payload, t: None)
                self.assertEqual(self.wait_count(srv.port, N), N)
                rss1 = rss_kb(pid)
                got = [None] * N
                start = time.perf_counter()
                self.assertEqual(http_get(srv.port, "/bcastgen?n=%d" % size), str(N))

                def on_message(i, op, rsv1, payload, t):
                    got[i] = (op, rsv1, payload, t)
                collect(peers, 1, start + 60, on_message)
                self.assertTrue(all(g is not None for g in got))
                self.assertTrue(all(g[1] for g in got), "every client must get an RSV1 (compressed) frame")
                wires = {g[2] for g in got}
                self.assertEqual(len(wires), 1, "the same compressed bytes for all clients")
                wire = next(iter(wires))
                text = inflate_message(wire)
                self.assertEqual(len(text), size)
                self.assertTrue(text.startswith(b'{"id":1234567,"name":"user-1234567"'))
                lat = sorted((g[3] - start) * 1000 for g in got)
                rss2 = rss_kb(pid)
                print("WS-MANY deflate: clients=%d message=%d bytes compressed to %d bytes (x%.1f) last_client=%.1f ms p50=%.1f ms server_rss_kb[start=%d with_1000=%d after_broadcast=%d]"
                      % (N, size, len(wire), size / len(wire), lat[-1], percentile(lat, 0.5), rss0, rss1, rss2))
                self.assertLess(len(wire), size // 5)
                self.assertLess(lat[-1], 30000)
            finally:
                for p in peers:
                    p.close()
            self.assertEqual(self.wait_count(srv.port, 0, 60), 0)
            self.assertTrue(srv.alive())
        finally:
            srv.close()

    def test_the_connection_limit_applies_to_websockets(self):
        limit = 40
        srv = WebServer(self.elf, [0, "max_connections=%d" % limit])
        try:
            peers, _ = self.open_all(srv.port, limit)
            try:
                extra = Peer(srv.port, "/room")
                status, head = extra.status, extra.head
                extra.close()
                print("WS-MANY limit: websocket number %d with max_connections=%d is answered: %s" % (limit + 1, limit, head.split("\r\n")[0] if head else "(closed without an answer)"))
                self.assertNotEqual(status, 101, "the connection above the limit must not be upgraded")
                collect(peers, 1, time.perf_counter() + 20, lambda i, op, rsv1, payload, t: None)
                self.assertTrue(srv.alive())
                for p in peers[:5]:
                    p.send_text("!count")
                got = []
                collect(peers[:5], 1, time.perf_counter() + 20, lambda i, op, rsv1, payload, t: got.append(payload))
                self.assertEqual(got, [str(limit).encode()] * 5)
            finally:
                for p in peers:
                    p.close()
        finally:
            srv.close()


if __name__ == "__main__":
    unittest.main()
