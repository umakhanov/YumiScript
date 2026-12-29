"""std.grpc: client and server (tests/apps/yus/grpc_client.yus, grpc_server.yus) over http:// and https://, HPACK against the examples of RFC 7541, the numbers of Protocol Buffers against
Python's struct, broken HTTP/2 from a raw socket, the generator of `yumiscript api generate FILE.proto`.

Against an independent implementation: YUMI_GRPC_PYTHON names a Python that has grpcio and grpcio-tools (its own venv, never a dependency of YumiScript).  Without it these tests are skipped,
and a skip means NOT MEASURED.

Run: python3 -m unittest discover -s tests/apps -p test_grpc.py -v"""
import json
import os
import random
import re
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import appsupport as A

ROOT = A.ROOT
sys.path.insert(0, str(ROOT / "tests"))
import syshelpers  # noqa: E402

PROGRAMS = ROOT / "tests/apps/yus"
FIXTURES = ROOT / "tests/fixtures/grpc"
PEER_PYTHON = os.environ.get("YUMI_GRPC_PYTHON")
PLAIN = {"PATH": "/usr/bin:/bin"}
PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
DATA, HEADERS, PRIORITY, RST, SETTINGS, PUSH, PING, GOAWAY, WINDOW, CONTINUATION = range(10)


def frame(kind, flags, stream, payload=b""):
    return struct.pack(">I", len(payload))[1:] + bytes([kind, flags]) + struct.pack(">I", stream) + payload


def literal(pairs):
    """header fields without Huffman and without the table: the simplest legal encoding"""
    out = b""
    for name, value in pairs:
        assert len(name) < 127 and len(value) < 127
        out += b"\0" + bytes([len(name)]) + name.encode() + bytes([len(value)]) + value.encode()
    return out


def request(path, more=(), method="POST", type_="application/grpc"):
    return literal([(":method", method), (":scheme", "http"), (":path", path), (":authority", "x"), ("te", "trailers"), ("content-type", type_), *more])


def message(data=b""):
    return b"\0" + struct.pack(">I", len(data)) + data


class Raw:
    """an HTTP/2 connection made of bytes"""
    def __init__(self, port, greet=True):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.data = b""
        if greet:
            self.send(PREFACE + frame(SETTINGS, 0, 0))

    def send(self, data):
        try:
            self.sock.sendall(data)
        except OSError:
            pass            # the server may have ended the connection already: read() tells why

    def read(self):
        """the next frame (kind, flags, stream, payload), None at the end of the connection"""
        while len(self.data) < 9 or len(self.data) < 9 + int.from_bytes(self.data[:3], "big"):
            try:
                more = self.sock.recv(65536)
            except ConnectionResetError:
                more = b""
            if not more:
                return None
            self.data += more
        n = int.from_bytes(self.data[:3], "big")
        head, payload, self.data = self.data[:9], self.data[9:9 + n], self.data[9 + n:]
        return head[3], head[4], int.from_bytes(head[5:], "big"), payload

    def until(self, kind, stream=None):
        while True:
            got = self.read()
            if got is None or (got[0] == kind and stream in (None, got[2])):
                return got

    def close(self):
        self.sock.close()


def children(pid):
    try:
        return list(map(int, Path("/proc/%d/task/%d/children" % (pid, pid)).read_text().split()))
    except FileNotFoundError:
        return []


def ended(pid):
    try:
        return Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0] in "ZX"
    except (FileNotFoundError, ProcessLookupError):
        return True


class GrpcTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="std_grpc_")
        cls.dir = Path(cls.tmp.name)
        cls.build(ROOT / "selfhost/cli/edit.yus", "yumiscript-edit")
        done = cls.generate(FIXTURES / "shop.proto", "-o", cls.dir / "shop.yus")
        assert (done.returncode, done.stderr) == (0, ""), done.stderr
        for name in ("grpc_server", "grpc_client", "grpc_stop", "grpc_killed"):
            shutil.copy(PROGRAMS / (name + ".yus"), cls.dir)
            cls.build(cls.dir / (name + ".yus"), name)
        for name in ("grpc_hpack", "grpc_floats"):
            cls.build(PROGRAMS / (name + ".yus"), name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def build(cls, source, name):
        done = subprocess.run(A.compiler_command(source, cls.dir / name), capture_output=True, text=True, cwd=ROOT, timeout=900)
        if done.returncode:
            raise AssertionError("build of %s failed: %s" % (source, done.stdout[-1500:] + done.stderr[-1500:]))
        return cls.dir / name

    @classmethod
    def generate(cls, *args):
        return subprocess.run([str(cls.dir / "yumiscript-edit"), "api", "generate", *map(str, args)], capture_output=True, text=True, timeout=60, cwd=cls.dir, env=PLAIN)

    def start(self, command, env):
        """a server that prints its address -> (process, address); its standard error goes to self.errors"""
        self.errors = self.dir / "server.err"
        with open(self.errors, "wb") as err:
            proc = subprocess.Popen(list(map(str, command)), stdout=subprocess.PIPE, stderr=err, env=env)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close()))
        address = proc.stdout.readline().decode().strip()
        self.assertRegex(address, r"^https?://127\.0\.0\.1:\d+$", self.errors.read_text()[-800:])
        return proc, address

    def server(self, **env):
        return self.start([self.dir / "grpc_server"], dict(PLAIN, **env))

    def client(self, *args, env=PLAIN, refused=False):
        """refused: every call fails, also those in tasks, which say so on standard error"""
        done = subprocess.run([str(self.dir / "grpc_client"), *args], capture_output=True, text=True, timeout=150, env=env)
        self.assertEqual(done.returncode, 0)
        if refused:
            for secret in args[1:]:
                self.assertNotIn(secret, done.stderr)
        else:
            self.assertEqual(done.stderr, "")
        return re.sub(r"[^\s\"]*\.yus:\d+:\d+: ", "", done.stdout)

    def expected(self):
        return (FIXTURES / "client.txt").read_text(encoding="utf-8")

    def certificate(self):
        cert, key = self.dir / "cert.pem", self.dir / "key.pem"
        if not cert.exists():
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "30", "-subj",
                            "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"], check=True, capture_output=True, timeout=60)
        return cert, key

    def tls(self):
        helpers, reason = syshelpers.build_dir()
        if helpers is None:
            self.skipTest(reason)
        cert, key = self.certificate()
        env = dict(PLAIN, YUMI_HELPER_DIR=str(helpers))
        _, address = self.server(YUMI_HELPER_DIR=str(helpers), GRPC_CERT=str(cert), GRPC_KEY=str(key))
        self.assertTrue(address.startswith("https://"))
        return address, cert, env

    # ---------------------------------------------------------------- the parts
    def test_hpack_examples_of_the_rfc(self):
        done = subprocess.run([str(self.dir / "grpc_hpack"), str(FIXTURES / "hpack_rfc7541.json")], capture_output=True, text=True, timeout=60)
        names = [x["example"] for x in json.loads((FIXTURES / "hpack_rfc7541.json").read_text())]
        self.assertEqual(len(names), 16)
        self.assertEqual(done.stdout.splitlines(), [n + " true true" for n in names] + ["back true"] + ["refused"] * 6, done.stderr)

    def test_numbers_match_struct(self):
        rng = random.Random(7541)
        values = [0.0, -0.0, 1.0, -1.0, 0.1, 1.5, 1e308, 1.7976931348623157e308, 5e-324, 2.2250738585072014e-308, 2.225073858507201e-308, 3.4028234663852886e38, 1e-45, 1.401298464324817e-45,
                  7.006492321624085e-46, 1.1754943508222875e-38, 1.1754942106924411e-38, 16777217.0, 16777219.0, 9007199254740993.0]
        values += [struct.unpack("<d", struct.pack("<Q", rng.getrandbits(64)))[0] for _ in range(1500)] + [struct.unpack("<f", struct.pack("<I", rng.getrandbits(32)))[0] for _ in range(1500)]
        rows = []
        for v in values:
            if v != v or v in (float("inf"), float("-inf")):
                continue
            wide = struct.unpack("<Q", struct.pack("<d", v))[0]
            try:
                narrow = struct.unpack("<I", struct.pack("<f", v))[0]
            except OverflowError:       # Python refuses, C and YumiScript round to infinity
                narrow = 0xFF800000 if v < 0 else 0x7F800000
            back = struct.unpack("<Q", struct.pack("<d", struct.unpack("<f", struct.pack("<I", narrow))[0]))[0]
            rows.append([repr(v), str(wide), str(narrow), str(back)])
        (self.dir / "floats.json").write_text(json.dumps(rows))
        done = subprocess.run([str(self.dir / "grpc_floats"), str(self.dir / "floats.json")], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (0, "checked %d\n" % len(rows)), done.stderr)
        self.assertGreater(len(rows), 2900)

    # ---------------------------------------------------------------- YumiScript and YumiScript
    def test_every_kind_of_call(self):
        _, address = self.server()
        self.assertEqual(self.client(address), self.expected())
        self.assertEqual(self.errors.read_text().replace("slow: cancelled\n", ""), "std.grpc: /shop.v1.Orders/Fail: secret internals\n")

    def test_over_tls(self):
        address, cert, env = self.tls()
        self.assertEqual(self.client(address, env=dict(env, SSL_CERT_FILE=str(cert))), self.expected())
        # a certificate that nobody vouches for is refused
        self.assertRegex(self.client(address, env=env, refused=True), r"\nnothing ERR std\.grpc: UNAVAILABLE \(14\): TLS to 127\.0\.0\.1")
        # the protocol is agreed on in the handshake
        context = ssl.create_default_context(cafile=str(cert))
        context.set_alpn_protocols(["http/1.1", "h2"])
        with socket.create_connection(("127.0.0.1", int(address.rsplit(":", 1)[1])), timeout=10) as plain, context.wrap_socket(plain, server_hostname="localhost") as secure:
            self.assertEqual(secure.selected_alpn_protocol(), "h2")

    def test_the_tls_helper_is_killed_200_times(self):
        """on one busy processor; the call after it goes over a new connection, whether the client has noticed the end or not"""
        address, cert, env = self.tls()
        cpu = str(max(os.sched_getaffinity(0)))
        busy = [subprocess.Popen(["taskset", "-c", cpu, sys.executable, "-c", "while True: pass"]) for _ in range(2)]
        self.addCleanup(lambda: [(b.kill(), b.wait()) for b in busy])
        p = subprocess.Popen(["taskset", "-c", cpu, str(self.dir / "grpc_killed"), address, "201"], env=dict(env, SSL_CERT_FILE=str(cert)), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close(), p.stdout.close()))
        said, killed = [], 0
        for line in p.stdout:
            said.append(line)
            helpers = children(p.pid) if killed < 200 else []
            if helpers:
                # the helper and its openssl, which reads the bytes: while openssl still lives it may take a call with it
                waiting = helpers + [x for pid in helpers for x in children(pid)]
                os.kill(helpers[0], signal.SIGKILL)
                killed += 1
                while not all(map(ended, waiting)):
                    time.sleep(0.0005)
            p.stdin.write("\n")
            p.stdin.flush()
        self.assertEqual((p.wait(30), killed, set(said), len(said)), (0, 200, {"ok\n"}, 201))

    def test_sign_in_and_its_secret(self):
        _, address = self.server(GRPC_TOKEN="tok-right-12345")
        self.assertEqual(self.client(address, "tok-right-12345"), self.expected())
        wrong = self.client(address, "tok-wrong-67890", refused=True)
        self.assertIn("nothing ERR std.grpc: UNAUTHENTICATED (16): unknown: ***", wrong)
        self.assertNotIn("tok-wrong-67890", wrong)
        self.assertIn("nothing ERR std.grpc: UNAUTHENTICATED (16): who are you?", self.client(address, refused=True))

    def test_stop(self):
        done = subprocess.run([str(self.dir / "grpc_stop")], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.splitlines()), (0, ["finished 400", "after the stop UNAVAILABLE", "again 1", "ended UNAVAILABLE true", "twice refused", "unknown name refused",
                                                                         "not a function refused"]), done.stderr)

    # ---------------------------------------------------------------- broken and hostile peers
    def test_violations_end_the_connection(self):
        _, address = self.server()
        port = int(address.rsplit(":", 1)[1])
        slow = request("/shop.v1.Orders/Slow")
        cases = {
            "a frame of 16385 bytes": (6, frame(DATA, 0, 1, bytes(16385))),
            "DATA on stream 0": (1, frame(DATA, 0, 0, b"x")),
            "DATA on an idle stream": (1, frame(DATA, 0, 7, b"x")),
            "a header block that is interrupted": (1, frame(HEADERS, 0, 1, slow) + frame(PING, 0, 0, bytes(8))),
            "a header block of another stream": (1, frame(HEADERS, 0, 1, slow) + frame(CONTINUATION, 4, 3)),
            "CONTINUATION alone": (1, frame(CONTINUATION, 4, 1)),
            "a header block without an end": (11, frame(HEADERS, 0, 1, slow) + frame(CONTINUATION, 0, 1, bytes(16384)) * 5),
            "many empty CONTINUATIONs": (11, frame(HEADERS, 0, 1, slow) + frame(CONTINUATION, 0, 1) * 1100),
            "a header block that is not HPACK": (9, frame(HEADERS, 5, 1, b"\xff\xff\xff\xff\xff\xff\xff")),
            "an even stream": (1, frame(HEADERS, 5, 2, slow)),
            "HEADERS on stream 0": (1, frame(HEADERS, 5, 0, slow)),
            "padding longer than the frame": (1, frame(HEADERS, 13, 1, b"\x09abc")),
            "SETTINGS of 5 bytes": (6, frame(SETTINGS, 0, 0, bytes(5))),
            "SETTINGS on a stream": (1, frame(SETTINGS, 0, 1)),
            "a window of 2^31": (3, frame(SETTINGS, 0, 0, b"\0\x04\x80\0\0\0")),
            "a frame size of 1": (1, frame(SETTINGS, 0, 0, b"\0\x05\0\0\0\1")),
            "a window update of 0": (1, frame(WINDOW, 0, 0, bytes(4))),
            "a window that overflows": (3, frame(WINDOW, 0, 0, b"\x7f\xff\xff\xff")),
            "PUSH_PROMISE": (1, frame(PUSH, 4, 1, bytes(4))),
            "PING of 7 bytes": (6, frame(PING, 0, 0, bytes(7))),
            "RST_STREAM on an idle stream": (1, frame(RST, 0, 9, bytes(4))),
            "a flood of PING": (11, frame(PING, 0, 0, bytes(8)) * 1100),
            "a flood of SETTINGS": (11, frame(SETTINGS, 0, 0) * 1100),
            "rapid reset": (11, b"".join(frame(HEADERS, 4, 2 * i + 1, slow) + frame(RST, 0, 2 * i + 1, b"\0\0\0\x08") for i in range(1100))),
        }
        for name, (code, data) in cases.items():
            with self.subTest(case=name):
                raw = Raw(port)
                self.addCleanup(raw.close)
                raw.send(data)
                got = raw.until(GOAWAY)
                self.assertIsNotNone(got, "the connection ended without GOAWAY")
                self.assertEqual(int.from_bytes(got[3][4:8], "big"), code, got[3][8:])
                self.assertIsNone(raw.until(GOAWAY))       # and then it is closed
        for name, data in (("another protocol", b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"), ("no SETTINGS first", PREFACE + frame(PING, 0, 0, bytes(8)))):
            with self.subTest(case=name):
                raw = Raw(port, greet=False)
                self.addCleanup(raw.close)
                raw.send(data)
                self.assertEqual(int.from_bytes(raw.until(GOAWAY)[3][4:8], "big"), 1)
        self.assertEqual(self.client(address), self.expected())     # nobody else has noticed

    def test_violations_end_the_stream_only(self):
        _, address = self.server()
        raw = Raw(int(address.rsplit(":", 1)[1]))
        self.addCleanup(raw.close)
        nothing = "/shop.v1.Orders/Nothing"
        cases = [
            ("a name in upper case", 1, lambda i: frame(HEADERS, 5, i, request(nothing, [("X-Big", "1")]))),
            ("a connection header", 1, lambda i: frame(HEADERS, 5, i, request(nothing, [("connection", "close")]))),
            ("a pseudo-header after the others", 1, lambda i: frame(HEADERS, 5, i, request(nothing, [(":path", "/x")]))),
            ("an unknown pseudo-header", 1, lambda i: frame(HEADERS, 5, i, literal([(":status", "200")]))),
            ("no path", 1, lambda i: frame(HEADERS, 5, i, literal([(":method", "POST"), (":scheme", "http")]))),
            ("a line break in a value", 1, lambda i: frame(HEADERS, 5, i, request(nothing, [("x", "a\r\nb: c")]))),
            ("a second header block", 1, lambda i: frame(HEADERS, 4, i, request("/shop.v1.Orders/Slow")) + frame(HEADERS, 4, i, literal([("a", "b")]))),
            ("data after the end", 5, lambda i: frame(HEADERS, 4, i, request("/shop.v1.Orders/Slow")) + frame(DATA, 1, i, message(b"\x08\xe8\x07")) + frame(DATA, 0, i, b"x")),
            ("a window update of 0", 1, lambda i: frame(HEADERS, 4, i, request("/shop.v1.Orders/Slow")) + frame(WINDOW, 0, i, bytes(4))),
            ("more than the window", 3, lambda i: frame(HEADERS, 4, i, request("/shop.v1.Orders/Chat", [("x-wait", "1")])) + frame(DATA, 0, i, bytes(16384)) * 65),
        ]
        stream = 1
        for name, code, data in cases:
            with self.subTest(case=name):
                raw.send(data(stream))
                got = raw.until(RST, stream)
                self.assertIsNotNone(got, "the whole connection ended")
                self.assertEqual(int.from_bytes(got[3], "big"), code)
            stream += 2
        # the same connection still works; an unknown kind of frame is ignored, PING is answered, SETTINGS was
        raw.send(frame(77, 0, 0, b"?") + frame(PRIORITY, 0, stream, bytes(5)) + frame(PING, 0, 0, b"12345678"))
        self.assertEqual(raw.until(PING), (PING, 1, 0, b"12345678"))
        raw.send(frame(HEADERS, 4, stream, request(nothing)) + frame(DATA, 9, stream, b"\x03" + message() + bytes(3)))
        head, data, last = raw.until(HEADERS, stream), raw.until(DATA, stream), raw.until(HEADERS, stream)
        self.assertEqual((head[1], data[1:], last[1]), (4, (0, stream, message()), 5))
        self.assertIn(b"grpc-status\x010", last[3])

    def test_other_answers_and_limits(self):
        _, address = self.server()
        raw = Raw(int(address.rsplit(":", 1)[1]))
        self.addCleanup(raw.close)
        raw.send(frame(HEADERS, 5, 1, request("/shop.v1.Orders/Nothing", method="GET")) + frame(HEADERS, 5, 3, request("/shop.v1.Orders/Nothing", type_="text/plain")))
        self.assertIn(b"405", raw.until(HEADERS, 1)[3])
        self.assertIn(b"415", raw.until(HEADERS, 3)[3])
        # the client leaves a call whose request is complete: the handler learns it
        raw.send(frame(HEADERS, 4, 5, request("/shop.v1.Orders/Slow")) + frame(DATA, 1, 5, message(b"\x08\xe0\xd4\x03")))     # 60 seconds
        time.sleep(0.3)
        self.assertEqual(self.errors.read_text(), "")
        raw.send(frame(RST, 0, 5, b"\0\0\0\x08"))
        end = time.time() + 5
        while time.time() < end and self.errors.read_text() == "":
            time.sleep(0.02)
        self.assertEqual(self.errors.read_text(), "slow: cancelled\n")
        # 100 calls at a time, the next one is refused and may be tried again
        for i in range(101):
            raw.send(frame(HEADERS, 4, 7 + 2 * i, request("/shop.v1.Orders/Slow")))
        self.assertEqual(raw.until(RST), (RST, 0, 207, b"\0\0\0\x07"))

    # ---------------------------------------------------------------- the generator
    def test_generated_programs(self):
        for name, functions, notes in (("shop", 7, []), ("legacy", 3, ["extensions are not supported (message old.api.Settings)", "extensions are not supported (extend Settings)"])):
            with self.subTest(proto=name):
                out = self.dir / (name + "_made.yus")
                done = self.generate(FIXTURES / (name + ".proto"), "-o", out)
                self.assertEqual((done.returncode, done.stdout), (0, "%s: %d functions, %d notes\n" % (out, functions, len(notes))), done.stderr)
                self.assertEqual(done.stderr.splitlines(), ["yumiscript api: " + n for n in notes])
                self.assertEqual(out.read_text(encoding="utf-8"), (FIXTURES / (name + ".yus")).read_text(encoding="utf-8"))
                for command in (["fmt", "--check"], ["lint"]):
                    checked = subprocess.run([str(self.dir / "yumiscript-edit"), *command, str(out)], capture_output=True, text=True, timeout=60)
                    self.assertEqual((checked.returncode, checked.stdout + checked.stderr), (0, ""))
                use = self.dir / ("use_%s.yus" % name)
                use.write_text('import "%s" as x\nprint(len(x.TYPES) > 0)\n' % out.name)
                done = subprocess.run([str(self.build(use, "use_" + name))], capture_output=True, text=True, timeout=60)
                self.assertEqual((done.returncode, done.stdout), (0, "true\n"), done.stderr)

    def test_the_generator_refuses(self):
        head = 'syntax = "proto3";\n'
        cases = {
            "no_type": (head + "message A { B b = 1; }", "A.b: the type B is not defined"),
            "no_import": (head + 'import "none.proto";', "no such file: none.proto"),
            "outside": (head + 'import "../x.proto";', "an import with .. or an absolute path"),
            "twice": (head + "message A { int32 a = 1; int32 b = 1; }", "repeats a name or a number"),
            "number": (head + "message A { int32 a = 19000; }", "the field number 19000 is not allowed"),
            "group": ('syntax = "proto2"; message A { optional group G = 1 { } }', "groups are not supported"),
            "edition": ('edition = "2024";', "only proto2, proto3 and edition 2023"),
            "not_message": (head + "enum E { A = 0; } service S { rpc M(E) returns (E); }", "S.M: E is not a message"),
            "open": (head + "message A { int32 a = 1;", ":2: expected"),
            "comment": (head + "/* message A {}", "a comment without an end"),
            "nothing": (head, "defines nothing"),
        }
        for name, (text, words) in cases.items():
            with self.subTest(case=name):
                (self.dir / (name + ".proto")).write_text(text)
                done = self.generate(name + ".proto", "-o", name + "_out.yus")
                self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
                self.assertIn(words, done.stderr)
                self.assertFalse((self.dir / (name + "_out.yus")).exists())
        # -I: another place for imports
        (self.dir / "far").mkdir()
        (self.dir / "far" / "b.proto").write_text(head + "message B { int32 n = 1; }")
        (self.dir / "a.proto").write_text(head + 'import "b.proto"; message A { B b = 1; }')
        self.assertIn("no such file: b.proto", self.generate("a.proto").stderr)
        self.assertIn('"msg:B"', self.generate("a.proto", "-I", "far").stdout)

    # ---------------------------------------------------------------- an independent implementation
    def peer(self):
        if not PEER_PYTHON:
            self.skipTest("NOT MEASURED: YUMI_GRPC_PYTHON does not name a Python with grpcio and grpcio-tools")
        return [PEER_PYTHON, "-I", str(ROOT / "tests/apps/grpc_peer.py")]

    def grpcio_client(self, address, *more):
        done = subprocess.run(self.peer() + ["client", str(FIXTURES), address, *map(str, more)], capture_output=True, text=True, timeout=150, env=PLAIN)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertEqual(done.stdout, (FIXTURES / "grpcio_client.txt").read_text(encoding="utf-8"))

    def test_client_against_grpcio(self):
        _, address = self.start(self.peer() + ["server", FIXTURES], PLAIN)
        self.assertEqual(self.client(address), self.expected())

    def test_server_against_grpcio(self):
        self.peer()
        _, address = self.server()
        self.grpcio_client(address)

    def test_messages_in_parts_against_protobuf(self):
        """a message may come in several parts (SEC-36): what they mean together is said by protobuf itself, for 400 random orders"""
        command = self.peer()
        _, address = self.server()
        done = subprocess.run(command + ["parts", str(FIXTURES), address], capture_output=True, text=True, timeout=150, env=PLAIN)
        self.assertEqual((done.returncode, done.stdout), (0, "400 right\n"), done.stderr[-1500:])

    def test_server_against_grpcio_over_tls(self):
        self.peer()
        address, cert, _ = self.tls()
        self.grpcio_client(address, cert)


if __name__ == "__main__":
    unittest.main()
