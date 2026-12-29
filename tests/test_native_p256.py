"""P-256 (keys, ECDH, ECDSA) and AES-GCM of the native runtime (selfhost/native/rt/ec.yus, aes.yus) and of selfhost/std/_p256.yus.

Judges: the published vectors that are written out below (RFC 6979 A.2.5, NIST CAVS for ECDH, SP 800-38D test cases) and pyca/cryptography (OpenSSL) for many random values; the edge cases
(points off the curve, numbers at the borders, equal and opposite points inside a check, an x between n and p) are made here with plain Python numbers.
Without the package `cryptography` that comparison is SKIPPED, not measured."""
import hashlib
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
P = 2 ** 256 - 2 ** 224 + 2 ** 192 + 2 ** 96 - 1
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296, 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)
try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import Prehashed, decode_dss_signature, encode_dss_signature
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    ec = None

ANSWERS = r'''
import std._ec as ec
import std.io as io
fn bytes(s) { return if s == "-" { [] } else { range(len(s) div 2).map(fn(i) => DIGITS.find(s[2 * i]) * 16 + DIGITS.find(s[2 * i + 1])) } }
let DIGITS = "0123456789abcdef"
fn hex(b) { return if b == null { "null" } else { b.map(fn(x) => DIGITS[x div 16] + DIGITS[x % 16]).join("") } }
while true {
    let line = io.read_line()
    if line == null or line.trim() == "" { break }
    let p = line.trim().split(" ")
    let a = p[1:].map(bytes)
    match p[0] {
        case "public" { print(hex(ec.public(a[0]))) }
        case "shared" { print(hex(ec.shared(a[0], a[1]))) }
        case "reduce" { print(hex(ec.reduce(a[0]))) }
        case "sign" { print(hex(ec.sign(a[0], a[1], a[2]))) }
        case "check" { print(ec.check(a[0], a[1], a[2])) }
        case "seal" { print(hex(ec.seal(a[0], a[1], a[2], a[3]))) }
        case "open" { print(hex(ec.open(a[0], a[1], a[2], a[3])) + ".") }
    }
}
'''


def b32(n):
    return n.to_bytes(32, "big")


def add(p, q):
    if p is None or q is None:
        return p or q
    if p[0] == q[0] and (p[1] + q[1]) % P == 0:
        return None
    k = (3 * p[0] ** 2 - 3) * pow(2 * p[1], -1, P) if p == q else (q[1] - p[1]) * pow(q[0] - p[0], -1, P)
    x = (k * k - p[0] - q[0]) % P
    return x, (k * (p[0] - x) - p[1]) % P


def times(k, p):
    out = None
    while k:
        if k & 1:
            out = add(out, p)
        p, k = add(p, p), k >> 1
    return out


def point(p):
    return b"\x04" + b32(p[0]) + b32(p[1])


class Numbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-p256-")
        cls.addClassCleanup(held.cleanup)
        cls.dir = Path(held.name)
        cls.program = [cls.build("answers", ANSWERS)]
        cls.random = random.Random(256)

    @classmethod
    def build(cls, name, text, *more):
        (cls.dir / f"{name}.yus").write_text(text, encoding="utf-8")
        made = subprocess.run([SEED, "build", cls.dir / f"{name}.yus", "-o", cls.dir / name, "--profile=v3", *more], capture_output=True, text=True)
        assert made.returncode == 0, made.stdout + made.stderr
        return cls.dir / name

    def ask(self, *questions):
        lines = "".join(q[0] + " " + " ".join(bytes(a).hex() or "-" for a in q[1:]) + "\n" for q in questions) + "\n"
        done = subprocess.run(self.program, input=lines, capture_output=True, text=True, timeout=200)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        said = done.stdout.splitlines()
        self.assertEqual(len(said), len(questions))
        return said

    def bytes(self, n):
        return self.random.randbytes(n)

    def test_published_vectors(self):
        secret = bytes.fromhex("C9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721")
        for words, k, r, s in (("sample", "A6E3C57DD01ABE90086538398355DD4C3B17AA873382B0F24D6129493D8AAD60", "EFD48B2AACB6A8FD1140DD9CD45E81D69D2C877B56AAF991C34D0EA84EAF3716", "F7CB1C942D657C41D436C7A1B6E29F65F3E900DBB9AFF4064DC4AB2F843ACDA8"),
                               ("test", "D16B6AE827F17175E040871A1C7EC3500192C4C92677336EC2537ACAEE0008E0", "F1ABB023518351CD71D881567B1EA663ED3EFCF6C5132B354F28D3B0B7D38367", "019F4113742A2B14BD25926B49C649155F267E60D3814B4C0CC84250E46F0083")):
            digest = hashlib.sha256(words.encode()).digest()
            self.assertEqual(self.ask(("sign", secret, digest, bytes(16) + bytes.fromhex(k))), [(r + s).lower()])
        self.assertEqual(self.ask(("public", secret)), ["0460fed4ba255a9d31c961eb74c6356d68c049b8923b61fa6ce669622e60f29fb67903fe1008b8bc99a41ae9e95628bc64f2f1b20c2d7e9f5177a3c294d4462299"])
        other = bytes.fromhex("04700c48f77f56584c5cc632ca65640db91b6bacce3a4df6b42ce7cc838833d287db71e509e3fd9b060ddb20ba5c51dcc5948d46fbf640dfe0441782cab85fa4ac")
        self.assertEqual(self.ask(("shared", bytes.fromhex("7d7dc5f71eb29ddaf80d6214632eeae03d9058af1fb6d22ed80badb62bc1a534"), other)), ["46fc62106420ff012e54a434fbdd2d25ccc5852060561e68040dd7778997bd7b"])

    def test_aes_gcm_vectors(self):
        key, nonce = bytes.fromhex("feffe9928665731c6d6a8f9467308308"), bytes.fromhex("cafebabefacedbaddecaf888")
        data = bytes.fromhex("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39")
        more = bytes.fromhex("feedfacedeadbeeffeedfacedeadbeefabaddad2")
        sealed = "42831ec2217774244b7221b784d0d49ce3aa212f2c02a4e035c17e2329aca12e21d514b25466931c7d8f6a5aac84aa051ba30b396a0aac973d58e091" + "5bc94fbc3221a5db94fae95ae7121a47"
        self.assertEqual(self.ask(("seal", key, nonce, data, more), ("seal", bytes(16), bytes(12), b"", b""), ("seal", bytes(32), bytes(12), bytes(16), b"")),
                         [sealed, "58e2fccefa7e3061367f1d57a4e7455a", "cea7403d4d606b6e074ec5d3baf39d18d0d1c8a799996bf0265b98b5d48ab919"])
        for at in (0, 59, 60, 75):
            wrong = bytearray.fromhex(sealed)
            wrong[at] ^= 1
            self.assertEqual(self.ask(("open", key, nonce, wrong, more)), ["null."])
        self.assertEqual(self.ask(("open", key, nonce, bytes.fromhex(sealed), more), ("open", key, nonce, bytes.fromhex(sealed), more[:-1]), ("open", key, nonce, bytes(15), b"")), [data.hex() + ".", "null.", "null."])

    def test_secrets_at_the_borders(self):
        for k in (1, 2, 3, 15, 16, 17, 2 ** 32, 2 ** 224, 2 ** 255, (N - 1) // 2, (N + 1) // 2, N - 2, N - 1):
            with self.subTest(k):
                self.assertEqual(self.ask(("public", b32(k))), [point(times(k, G)).hex()])
        self.assertEqual(self.ask(*[("public", x) for x in (b32(0), b32(N), b32(N + 1), b"\xff" * 32, b"\1" * 31, b"\1" * 33)]), ["null"] * 6)
        for wide in (0, 1, N - 1, N, N + 1, 2 ** 256 - 1, 2 ** 256, 2 ** 384 - 1, 7 * N + 5):
            self.assertEqual(self.ask(("reduce", wide.to_bytes(48, "big"))), [b32(wide % N).hex() if wide % N else "null"])

    def test_points_from_outside(self):
        q = times(77, G)
        self.assertEqual(self.ask(("shared", b32(5), point(q)), ("shared", b32(N - 1), point(q)), ("shared", b32(5), point((q[0], P - q[1])))), [b32(times(385, G)[0]).hex(), b32(q[0]).hex(), b32(times(385, G)[0]).hex()])
        wrong = [bytes(65), b"\x04" + bytes(64), point((q[0], q[1] ^ 1)), point((q[0] ^ 1, q[1])), point((q[1], q[0])), b"\x04" + b32(P) + b32(q[1]), b"\x04" + b"\xff" * 64, b"\x05" + point(q)[1:], bytes([2 + q[1] % 2]) + b32(q[0]), point(q)[:-1],
                 point(q) + b"\0", b"\x04" + b32(0) + b32(1), b""]
        small = next(x for x in range(1, 2 ** 20) if pow(x ** 3 - 3 * x + B, (P - 1) // 2, P) == 1)      # x + p has 32 bytes too: only one way to write a point is taken
        y = pow(small ** 3 - 3 * small + B, (P + 1) // 4, P)
        self.assertEqual(self.ask(("shared", b32(1), point((small, y)))), [b32(small).hex()])
        wrong.append(b"\x04" + b32(small + P) + b32(y))
        self.assertEqual(self.ask(*[("shared", b32(5), one) for one in wrong]), ["null"] * len(wrong))
        self.assertEqual(self.ask(*[("check", one, bytes(32), b32(1) + b32(1)) for one in wrong]), ["false"] * len(wrong))

    def made(self, z, u, v, q_secret):
        """a signature whose check adds u G and v Q: r = x of that point, s = r / v, and the digest that belongs to it"""
        spot = add(times(u, G), times(v * q_secret % N, G))
        r = spot[0] % N
        s = r * pow(v, -1, N) % N
        return b32(u * s % N), b32(r) + b32(s)

    def test_the_check_of_strange_signatures(self):
        d = 123456789
        q = point(times(d, G))
        asks, want = [], []
        for u, v, secret in ((5, 7, d), (d, 1, d), (2 * d, 2, d), (1, 1, 1), (N - 1, 2, 1), (3, N - 1, 1), (1, pow(d, -1, N), d), (0, 9, d), (N - 5, 3, d)):         # also equal points, opposite halves, no G at all
            digest, sign = self.made(0, u, v, secret)
            asks.append(("check", point(times(secret, G)), digest, sign))
            want.append("true")
            asks.append(("check", point(times(secret, G)), digest, sign[:32] + b32(N - int.from_bytes(sign[32:], "big"))))                                           # -s is as good for the same x
            want.append("true")
            asks.append(("check", point(times(secret, G)), bytes([digest[0] ^ 1]) + digest[1:], sign))
            want.append("false")
        # the sum is the point at infinity: u G = - v Q
        r = 99
        s = r * pow(4, -1, N) % N
        asks.append(("check", q, b32((N - 4 * d) * s % N), b32(r) + b32(s)))
        want.append("false")
        digest, sign = self.made(0, 5, 7, d)
        r, s = sign[:32], sign[32:]
        for bad in (b32(0) + s, r + b32(0), bytes(64), b32(N) + s, r + b32(N), b32(int.from_bytes(r, "big") + 1) + s, s + r, b"\xff" * 64, sign[:-1], sign + b"\0", b""):
            asks.append(("check", q, digest, bad))
            want.append("false")
        # x of the point is between n and p: r is x - n, and r + n is refused
        x = next(x for x in range(N, N + 10000) if pow(x ** 3 - 3 * x + B, (P - 1) // 2, P) == 1)
        spot = (x, pow(x ** 3 - 3 * x + B, (P + 1) // 4, P))
        r, s = x - N, 1234567
        key = times(pow(r, -1, N), add(times(s, spot), times(N - 42, G)))
        asks += [("check", point(key), b32(42), b32(r) + b32(s)), ("check", point(key), b32(42), b32(x) + b32(s))]
        want += ["true", "false"]
        self.assertEqual(self.ask(*asks), want)

    @unittest.skipUnless(ec, "needs the package cryptography")
    def test_beside_openssl(self):
        asks, checks = [], []
        for i in range(60):
            mine, theirs = [ec.derive_private_key(self.random.randrange(1, N), ec.SECP256R1()) for _ in range(2)]
            d = b32(mine.private_numbers().private_value)
            out = theirs.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
            digest = [bytes(32), b"\xff" * 32, b32(N), self.bytes(32)][min(i, 3)]
            r, s = decode_dss_signature(theirs.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256()))))
            asks += [("public", d), ("shared", d, out), ("check", out, digest, b32(r) + b32(s)), ("sign", d, digest, self.bytes(48))]
            checks.append((mine, theirs, digest))
        said = self.ask(*asks)
        for i, (mine, theirs, digest) in enumerate(checks):
            public, shared, good, sign = said[4 * i:4 * i + 4]
            self.assertEqual(public, mine.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex())
            self.assertEqual((shared, good), (mine.exchange(ec.ECDH(), theirs.public_key()).hex(), "true"))
            mine.public_key().verify(encode_dss_signature(int(sign[:64], 16), int(sign[64:], 16)), digest, ec.ECDSA(Prehashed(hashes.SHA256())))
        asks, want = [], []
        for n in list(range(40)) + [255, 256, 1000, 4096]:
            key, nonce, data, more = self.bytes(16 if n % 2 else 32), self.bytes(12), self.bytes(n), self.bytes(self.random.randrange(40))
            asks.append(("seal", key, nonce, data, more))
            want.append(AESGCM(key).encrypt(nonce, data, more).hex())
        self.assertEqual(self.ask(*asks), want)

    def test_on_arm64(self):
        qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        if not qemu:
            self.skipTest("no qemu-aarch64")
        before, self.program = self.program, [qemu, self.build("answers.a64", ANSWERS, "--target=aarch64-linux")]
        self.addCleanup(setattr, self, "program", before)
        self.test_published_vectors()
        self.test_aes_gcm_vectors()
        self.test_the_check_of_strange_signatures()

    def test_in_a_browser_program(self):
        node = os.environ.get("YUMI_TEST_NODE") or shutil.which("node")
        if not node:
            self.skipTest("no node")
        secret, seed = list(b32(12345)), list(range(48))
        text = f"import std._ec as ec\nprint(ec.public({secret}))\nprint(ec.sign({secret}, {[7] * 32}, {seed}))\nprint(ec.seal({[1] * 16}, {[2] * 12}, {[3] * 40}))\n"
        done = subprocess.run([node, ROOT / "selfhost/native/targets/wasm/host/run_node.js", self.build("answers.wasm", text, "--target=wasm32")], capture_output=True, text=True, timeout=100)
        self.assertEqual(done.stderr, "")
        self.assertEqual(done.stdout, subprocess.run([self.build("same", text)], capture_output=True, text=True).stdout)

    def test_the_side_of_the_library(self):
        # a file beside the library: std._p256 is not a name for programs
        library = self.dir / "library"
        library.mkdir()
        for file in (ROOT / "selfhost/std").glob("_*.yus"):
            (library / file.name).write_bytes(file.read_bytes())
        pem = "-----BEGIN PRIVATE KEY-----\nMIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgyatmTd+XSd0jd6YB\n-----END PRIVATE KEY-----"
        text = '''import "library/_p256.yus" as p256
let pair = p256.key_pair()
let signed = p256.sign(pair["secret"], "hello")
print(p256.verify(pair["public"], "hello", signed), p256.verify(pair["public"], "hallo", signed), signed != p256.sign(pair["secret"], "hello"))
let other = p256.key_pair()
print(p256.shared(pair["secret"], other["public"]) == p256.shared(other["secret"], pair["public"]), pair != other)
for f in [fn() => p256.shared(pair["secret"], [4] * 65), fn() => p256.sign([0] * 32, "a"), fn() => p256.from_pem("%s")] { try { print(f()) } catch problem { print(problem.message) } }
print(p256.token(pair["secret"], {"typ": "JWT"}, {"a": 1}))
print(pair["public"].map(str).join(","))
let key = p256.from_pem(files.read_text("key.pem"))
print(key.map(str).join(","))
''' % pem.replace("\n", "\\\\n")
        want = None
        if ec:
            key = ec.generate_private_key(ec.SECP256R1())
            (self.dir / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            want = list(b32(key.private_numbers().private_value))
        else:
            text = text[:text.index("let key")]
        done = subprocess.run([self.build("library_test", text)], cwd=self.dir, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        lines = done.stdout.splitlines()
        self.assertEqual(lines[:2], ["true false true", "true true"])
        self.assertEqual([("not a point" in lines[2]), ("not a secret key" in lines[3]), ("not a" in lines[4])], [True] * 3)
        if ec:
            import base64
            head, body, sign = [base64.urlsafe_b64decode(x + "=" * (-len(x) % 4)) for x in lines[5].split(".")]
            self.assertIn(b'"alg":"ES256"', head.replace(b" ", b""))
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bytes(map(int, lines[6].split(",")))).verify(
                encode_dss_signature(int.from_bytes(sign[:32], "big"), int.from_bytes(sign[32:], "big")), lines[5].rsplit(".", 1)[0].encode(), ec.ECDSA(hashes.SHA256()))
            self.assertEqual(list(map(int, lines[7].split(","))), want)


if __name__ == "__main__":
    unittest.main()
