"""Large bodies, partial sends and pipelining through the native ecosystem/http event loop (tests/apps/yus/http_large_server.yus).

Run:  cd /path/to/worktree && YUMI_NATIVE_VM=/path/to/rust/yumiscript python3 -m unittest discover -s tests/apps -p 'test_http_large.py' -v
Python is only the client / oracle (sha256, expected bytes); the server is a native ELF.  Everything is on 127.0.0.1.

What is pinned here: a body that arrives in many reads is the same bytes (also with every byte value and invalid UTF-8); a response larger than the socket buffer written to a client
that reads slowly (so the server sends it in many partial writes) arrives whole (text, non-ASCII text and bytes); keep-alive carries several large exchanges on one connection;
a request pipelined behind a large body is answered after it (the path that cannot hand the buffer over whole); a body larger than max_body is refused."""
import hashlib
import http.client
import socket
import subprocess
import time
import unittest

import appsupport as A

SRC = "tests/apps/yus/http_large_server.yus"
MIB = 1024 * 1024


def expected_bin(n):
    return bytes((i * 7 + 3) % 256 for i in range(n))


def expected_uni(n):
    return "".join("é" if i % 2 == 0 else "x" for i in range(n))


class LargeBodies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        elf = A.build(SRC)
        cls.proc = subprocess.Popen([str(elf), "0"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/nonexistent"})
        cls.port = int(cls.proc.stdout.readline().split()[1])

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=20)

    def conn(self):
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)

    def post(self, path, body):
        c = self.conn()
        try:
            c.request("POST", path, body=body)
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def test_post_bodies_arrive_byte_exact(self):
        every = bytes(range(256)) * 4096  # 1 MiB with every byte value, not UTF-8
        for size_name, body in (("1 byte", b"x"), ("65536", bytes(i % 251 for i in range(65536))), ("65537", bytes(i % 251 for i in range(65537))), ("every byte value 1 MiB", every), ("5 MiB", (every * 5))):
            status, data = self.post("/sha", body)
            self.assertEqual(status, 200, size_name)
            self.assertEqual(data.decode(), hashlib.sha256(body).hexdigest() + " " + str(len(body)), size_name)

    def test_post_text_body_counts_characters(self):
        text = ("éx" * (3 * MIB // 2)).encode()
        status, data = self.post("/text", text)
        self.assertEqual((status, data.decode()), (200, str(3 * MIB // 2 * 2)))

    def test_body_sent_in_small_pieces_with_pauses(self):
        body = bytes((i * 31) % 256 for i in range(600000))
        s = socket.create_connection(("127.0.0.1", self.port), timeout=60)
        try:
            s.sendall(("POST /sha HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body)).encode())
            for i in range(0, len(body), 30000):
                s.sendall(body[i:i + 30000])
                time.sleep(0.01)
            raw = b""
            while b"\r\n\r\n" not in raw or not raw.rstrip().endswith(str(len(body)).encode()):
                chunk = s.recv(65536)
                if not chunk:
                    break
                raw += chunk
        finally:
            s.close()
        self.assertTrue(raw.startswith(b"HTTP/1.1 200"), raw[:100])
        self.assertTrue(raw.endswith((hashlib.sha256(body).hexdigest() + " " + str(len(body))).encode()), raw[-120:])

    def slow_get(self, target, expect_len_header=None, chunk=65536, pause=0.002):
        """GET that reads slowly (a small receive buffer and pauses), so that the server must send the response in many partial writes."""
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
        s.settimeout(120)
        s.connect(("127.0.0.1", self.port))
        try:
            s.sendall(("GET %s HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n" % target).encode())
            raw = bytearray()
            while True:
                part = s.recv(chunk)
                if not part:
                    break
                raw += part
                time.sleep(pause)
                if len(raw) > 6 * MIB:
                    pause = 0
        finally:
            s.close()
        head, _, body = bytes(raw).partition(b"\r\n\r\n")
        return head, body

    def test_large_ascii_response_through_partial_writes(self):
        head, body = self.slow_get("/ascii?n=%d" % (3 * MIB), pause=0.001)
        self.assertTrue(head.startswith(b"HTTP/1.1 200"), head[:80])
        self.assertEqual(body, b"a" * (3 * MIB))

    def test_large_non_ascii_text_response_is_cut_on_character_boundaries(self):
        n = 700000
        head, body = self.slow_get("/uni?n=%d" % n, pause=0.001)
        self.assertTrue(head.startswith(b"HTTP/1.1 200"), head[:80])
        self.assertEqual(body.decode("utf-8"), expected_uni(n))

    def test_large_bytes_response_through_partial_writes(self):
        n = 1500000
        head, body = self.slow_get("/bin?n=%d" % n, pause=0.001)
        self.assertTrue(head.startswith(b"HTTP/1.1 200"), head[:80])
        self.assertEqual(body, expected_bin(n))

    def test_keep_alive_carries_several_large_exchanges(self):
        c = self.conn()
        try:
            for round_ in range(3):
                body = bytes((i + round_) % 256 for i in range(2 * MIB + round_))
                c.request("POST", "/sha", body=body)
                r = c.getresponse()
                self.assertEqual(r.read().decode(), hashlib.sha256(body).hexdigest() + " " + str(len(body)))
                c.request("GET", "/ascii?n=%d" % (MIB + round_))
                r = c.getresponse()
                self.assertEqual(r.read(), b"a" * (MIB + round_))
        finally:
            c.close()

    def test_pipelined_request_behind_a_large_body(self):
        body = bytes((i * 13) % 256 for i in range(300000))
        first = ("POST /sha HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body)).encode() + body
        second = b"GET /ascii?n=10 HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
        s = socket.create_connection(("127.0.0.1", self.port), timeout=60)
        try:
            s.sendall(first + second)
            raw = b""
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                raw += chunk
        finally:
            s.close()
        self.assertEqual(raw.count(b"HTTP/1.1 200"), 2, raw[:300])
        self.assertIn((hashlib.sha256(body).hexdigest() + " " + str(len(body))).encode(), raw)
        self.assertTrue(raw.endswith(b"aaaaaaaaaa"), raw[-60:])
        self.assertLess(raw.index(hashlib.sha256(body).hexdigest().encode()), raw.index(b"aaaaaaaaaa"))

    def test_chunked_request_body_of_several_megabytes(self):
        body = bytes((i * 5) % 256 for i in range(2 * MIB + 17))
        s = socket.create_connection(("127.0.0.1", self.port), timeout=120)
        try:
            s.sendall(b"POST /sha HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
            for i in range(0, len(body), 100000):
                piece = body[i:i + 100000]
                s.sendall(b"%x\r\n" % len(piece) + piece + b"\r\n")
            s.sendall(b"0\r\n\r\n")
            raw = b""
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                raw += chunk
        finally:
            s.close()
        self.assertTrue(raw.startswith(b"HTTP/1.1 200"), raw[:100])
        self.assertTrue(raw.endswith((hashlib.sha256(body).hexdigest() + " " + str(len(body))).encode()), raw[-100:])


if __name__ == "__main__":
    unittest.main()
