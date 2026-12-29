"""ChaCha20-Poly1305 of the native runtime (selfhost/native/rt/aead.yus) and what stands on it: std.crypto.seal, open, hash_password, check_password.

Vectors: every one of RFC 8439 for the block function, the cipher, Poly1305, the key generation and the AEAD (2.3.2 - 2.8.2, A.1 - A.5); tests/manifests/rfc8439.json was
extracted from the text of the RFC by a program, not typed.  The parts inside (block function, Poly1305 alone) are reached with a copy of the runtime directory
whose two exported functions are replaced; everything below them is the shipped text.  Random messages are compared with an implementation of the RFC in Python's
big integers (below) and with the `cryptography` package where it is installed.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_aead
"""
import base64
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
VECTORS = json.loads((ROOT / "tests" / "manifests" / "rfc8439.json").read_text())

PARTS = '''
fn rt_ae_seal(key, nonce, data, extra) {
    let k = rt_ae_bytes(key, "t")
    let p = rt_ae_bytes(data, "t")
    let n = ae_len
    let x = rt_ae_bytes(extra, "t")
    if ldb(x, 0) == 0 {
        let s = rt_blk_alloc_raw(128, 1)
        rt_ae_state(s, k, ldb(x, 1), rt_ae_bytes(nonce, "t"))
        rt_ae_xor(s, p, p, n)
        return rt_ae_list(p, n)
    }
    let m = rt_blk_alloc_raw(144, 1)
    let whole = band(n, 0 - 16)
    rt_ae_poly_start(m, k)
    rt_ae_poly_blocks(m, p, whole, 16777216)
    if whole < n {      // Poly1305 alone ends a short last block with a 1; the AEAD never has one
        stb(p, n, 1)
        rt_ae_poly_blocks(m, p + whole, 16, 0)
    }
    let out = rt_blk_alloc_raw(16, 1)
    rt_ae_poly_end(m, out)
    return rt_ae_list(out, 16)
}
'''

# lines "seal|open KEY NONCE EXTRA DATA" (hex, "-" for none) -> the result in hex, or "null"
PROBE = '''import std.crypto as crypto
import std.files as files
import std.string as string
import std.cli as cli
import std.encoding as encoding
import std.collections as collections
let DIGITS = "0123456789abcdef"
fn bytes(hex) {
    if hex == "-" { return [] }
    let out = collections.list_builder()
    let codes = encoding.utf8(hex)
    var i = 0
    while i < len(codes) {
        out.push(value(codes[i]) * 16 + value(codes[i + 1]))
        i = i + 2
    }
    return out.to_list()
}
fn value(c) { if c > 96 { return c - 87 }
    return c - 48 }
fn hex(items) {
    if items == null { return "null" }
    let out = collections.string_builder()
    for b in items { out.push(DIGITS[int(b / 16)] + DIGITS[b % 16]) }
    return out.to_string()
}
for line in string.split(string.trim(files.read_text(cli.args()[0])), "\\n") {
    let p = string.split(line, " ")
    try {
        if p[0] == "seal" and p[3] == "-" { print("=" + hex(crypto.chacha20_poly1305_seal(bytes(p[1]), bytes(p[2]), bytes(p[4])))) }
        else if p[0] == "seal" { print("=" + hex(crypto.chacha20_poly1305_seal(bytes(p[1]), bytes(p[2]), bytes(p[4]), bytes(p[3])))) }
        else { print("=" + hex(crypto.chacha20_poly1305_open(bytes(p[1]), bytes(p[2]), bytes(p[4]), bytes(p[3])))) }
    } catch e { print(e) }
}
'''

USE = '''import std.crypto as crypto
import std.files as files
import std.json as json
import std.cli as cli
let results = []
for step in json.parse(files.read_text(cli.args()[0])) {
    try {
        if step[0] == "seal" { print(json.encode(crypto.seal(step[1], step[2]))) }
        if step[0] == "open" { print(json.encode(crypto.open(step[1], step[2]))) }
        if step[0] == "hash" { print(json.encode(crypto.hash_password(step[1]))) }
        if step[0] == "check" { print(json.encode(crypto.check_password(step[1], step[2]))) }
    } catch e { print(json.encode({"error": e})) }
}
'''


def rfc_block(key, counter, nonce):
    s = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574] + [int.from_bytes(key[i:i + 4], "little") for i in range(0, 32, 4)] + [counter] + [int.from_bytes(nonce[i:i + 4], "little") for i in range(0, 12, 4)]
    w = list(s)

    def quarter(a, b, c, d):
        for x, y, z, n in ((a, b, d, 16), (c, d, b, 12), (a, b, d, 8), (c, d, b, 7)):
            w[x] = (w[x] + w[y]) % 2**32
            v = w[z] ^ w[x]
            w[z] = (v << n | v >> (32 - n)) % 2**32
    for _ in range(10):
        for q in ((0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15), (0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14)):
            quarter(*q)
    return b"".join(((a + b) % 2**32).to_bytes(4, "little") for a, b in zip(w, s))


def rfc_poly(key, data):
    r, s, h = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF, int.from_bytes(key[16:], "little"), 0
    for i in range(0, len(data), 16):
        h = (h + int.from_bytes(data[i:i + 16] + b"\1", "little")) * r % (2**130 - 5)
    return ((h + s) % 2**128).to_bytes(16, "little")


def rfc_seal(key, nonce, extra, data):
    out = b"".join(bytes(a ^ b for a, b in zip(data[i:i + 64], rfc_block(key, i // 64 + 1, nonce))) for i in range(0, len(data), 64))
    pad = lambda x: x + bytes(-len(x) % 16)
    return out + rfc_poly(rfc_block(key, 0, nonce)[:32], pad(extra) + pad(out) + len(extra).to_bytes(8, "little") + len(out).to_bytes(8, "little"))


class Case(unittest.TestCase):
    maxDiff = 2000

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="yumiscript-aead-")
        cls.dir = Path(cls.tmp.name)
        cls.built = {}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def build(self, name, text, *options):
        if name not in self.built:
            source = self.dir / (name + ".yus")
            source.write_text(text, encoding="utf-8")
            done = subprocess.run([str(SEED), "build", str(source), "-o", str(self.dir / name), "--profile=v3", *options], capture_output=True, text=True, timeout=600)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.built[name] = str(self.dir / name)
        return self.built[name]

    def ask(self, command, lines, env=None):
        given = self.dir / "given.txt"
        given.write_text("\n".join(" ".join(p if isinstance(p, str) else p.hex() or "-" for p in line) for line in lines) + "\n")
        done = subprocess.run([*command, str(given)], capture_output=True, text=True, timeout=600, env={"PATH": os.environ["PATH"], **(env or {})})
        self.assertEqual(done.returncode, 0, done.stderr[-1000:])
        out = done.stdout.splitlines()
        self.assertEqual(len(out), len(lines))
        return out


class RfcTests(Case):
    def parts(self):
        folder = self.dir / "rt"
        if not folder.exists():
            shutil.copytree(ROOT / "selfhost" / "native" / "rt", folder)
            text = (folder / "aead.yus").read_text()
            changed = re.sub(r"(?m)^fn rt_ae_seal\(.*\n", "", text)
            self.assertEqual(len(text.splitlines()) - 1, len(changed.splitlines()))
            (folder / "aead.yus").write_text(changed + PARTS)
        return self.build("parts", PROBE, "--runtime-dir=" + str(folder))

    def test_block_function_cipher_and_key_generation(self):
        v = VECTORS["stream"]
        self.assertEqual([x["name"] for x in v], ["2.3.2", "2.4.2", "2.6.2"] + ["A.1 #%d" % n for n in range(1, 6)] + ["A.2 #%d" % n for n in range(1, 4)] + ["A.4 #%d" % n for n in range(1, 4)])
        got = self.ask([self.parts()], [("seal", x["key"], x["nonce"], bytes([0, x["counter"]]), x["data"]) for x in v])
        for x, out in zip(v, got):
            self.assertEqual(out, "=" + x["out"], x["name"])
            self.assertEqual(rfc_block(bytes.fromhex(x["key"]), x["counter"], bytes.fromhex(x["nonce"]))[:16], bytes(a ^ b for a, b in zip(bytes.fromhex(x["data"]), bytes.fromhex(x["out"])))[:16], x["name"])

    def test_poly1305_with_all_edge_values(self):
        v = VECTORS["poly"]
        self.assertEqual([x["name"] for x in v], ["2.5.2"] + ["A.3 #%d" % n for n in range(1, 12)])
        got = self.ask([self.parts()], [("seal", x["key"], "00" * 12, b"\1", x["data"]) for x in v])
        for x, out in zip(v, got):
            self.assertEqual(out, "=" + x["tag"], x["name"])
        # sums at the edge of the prime and limbs of ones, against big integers
        rng = random.Random(1305)
        edge = [b"\xff" * 16, b"\xfb" + b"\xff" * 15, b"\xfa" + b"\xff" * 15, b"\0" * 16, b"\1" + b"\0" * 15, b"\xff" * 3 + b"\0" * 13, b"\0" * 13 + b"\xff" * 3]
        cases = [(rng.choice(edge + [rng.randbytes(16)]) + rng.choice(edge), b"".join(rng.choice(edge) for _ in range(rng.randrange(1, 9))) + rng.randbytes(rng.choice((0, 0, 0, 1, 15)))) for _ in range(400)]
        for (key, data), out in zip(cases, self.ask([self.parts()], [("seal", k, "00" * 12, b"\1", d) for k, d in cases]), strict=True):
            self.assertEqual(out, "=" + rfc_poly(key, data).hex(), (key.hex(), data.hex()))

    def test_aead_vectors(self):
        self.aead_vectors([self.build("probe", PROBE)])

    def aead_vectors(self, command):
        v = VECTORS["aead"]
        self.assertEqual([x["name"] for x in v], ["2.8.2", "A.5"])
        got = self.ask(command, [("seal", x["key"], x["nonce"], x["extra"], x["data"]) for x in v] + [("open", x["key"], x["nonce"], x["extra"], x["out"]) for x in v])
        self.assertEqual(got, ["=" + x["out"] for x in v] + ["=" + x["data"] for x in v])

    def test_arm64(self):
        qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        if not qemu:
            self.skipTest("no qemu-aarch64")
        self.aead_vectors([qemu, self.build("probe.a64", PROBE, "--target=aarch64-linux")])

    def test_webassembly(self):
        node = os.environ.get("YUMI_NODE") or shutil.which("node")
        if not node:
            self.skipTest("no node")
        v = VECTORS["aead"]
        numbers = lambda x: json.dumps(list(bytes.fromhex(x)))      # a module in the browser has no files: the vectors stand in the program
        text = "import std.crypto as crypto\n" + "".join("print(crypto.chacha20_poly1305_seal(%s, %s, %s, %s))\nprint(crypto.chacha20_poly1305_open(%s, %s, %s, %s))\n" % (
            *(numbers(x[k]) for k in ("key", "nonce", "data", "extra")), *(numbers(x[k]) for k in ("key", "nonce", "out", "extra"))) for x in v)
        done = subprocess.run([node, str(ROOT / "selfhost/native/targets/wasm/host/run_node.js"), self.build("vectors.wasm", text, "--target=wasm32")], capture_output=True, text=True, timeout=300)
        self.assertEqual([json.loads(line) for line in done.stdout.splitlines()], [list(bytes.fromhex(x[k])) for x in v for k in ("out", "data")], done.stderr[-500:])

    def test_windows(self):
        binary = self.build("probe.exe", PROBE, "--target=x86_64-windows")
        self.assertEqual(Path(binary).read_bytes()[:2], b"MZ")
        wine = os.environ.get("YUMI_WINE_DIR") or str(Path(os.environ.get("YUMI_PLATFORM_TOOLS") or "/nonexistent") / "wine")
        if not (Path(wine) / "layout").is_file():
            self.skipTest("built, not run: Wine is not prepared (sh platform/fetch_wine.sh; YUMI_WINE_DIR)")
        self.aead_vectors(["env", "YUMI_WINE_DIR=" + wine, "YUMI_WINE_PREFIX=" + str(self.dir / "prefix"), "sh", str(ROOT / "platform" / "wine_run.sh"), binary])


class RandomTests(Case):
    def test_against_an_independent_implementation(self):
        rng = random.Random(8439)
        sizes = list(range(0, 301)) + [k * 64 + d for k in range(5, 20) for d in (-1, 0, 1)] + [2**20]
        cases = [(rng.randbytes(32), rng.randbytes(12), b"" if n % 3 == 0 else rng.randbytes(rng.randrange(1, 70)), rng.randbytes(n)) for n in sizes]
        command = [self.build("probe", PROBE)]
        got = self.ask(command, [("seal", *c) for c in cases])
        try:
            from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
        except ImportError:
            ChaCha20Poly1305 = None
        for c, out in zip(cases, got, strict=True):
            self.assertTrue(out == "=" + rfc_seal(*c).hex(), (len(c[2]), len(c[3])))
            if ChaCha20Poly1305:
                self.assertTrue(out == "=" + ChaCha20Poly1305(c[0]).encrypt(c[1], c[3], c[2]).hex(), (len(c[2]), len(c[3])))
        back = self.ask(command, [("open", k, n, x, bytes.fromhex(out[1:])) for (k, n, x, _), out in zip(cases, got)])
        for c, out in zip(cases, back, strict=True):
            self.assertTrue(out == "=" + c[3].hex(), (len(c[2]), len(c[3])))
        small = [("seal", *c) for c in cases[60:140]]
        self.assertEqual(self.ask(command, small, {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}), got[60:140])

    def test_nothing_changed_is_opened(self):
        rng = random.Random(5)
        key, nonce, extra, data = rng.randbytes(32), rng.randbytes(12), rng.randbytes(20), rng.randbytes(70)
        sealed = rfc_seal(key, nonce, extra, data)
        flip = lambda b, i: b[:i] + bytes([b[i] ^ 1 << rng.randrange(8)]) + b[i + 1:]
        lines = [("open", flip(key, i), nonce, extra, sealed) for i in range(32)] + [("open", key, flip(nonce, i), extra, sealed) for i in range(12)] + [("open", key, nonce, flip(extra, i), sealed) for i in range(20)] + \
            [("open", key, nonce, extra, flip(sealed, i)) for i in range(len(sealed))] + [("open", key, nonce, extra, sealed[:i]) for i in range(len(sealed))] + [("open", key, nonce, extra + b"\0", sealed), ("open", key, nonce, extra[:-1], sealed), ("open", key, nonce, extra, sealed + b"\0")]
        self.assertEqual(set(self.ask([self.build("probe", PROBE)], lines)), {"=null"})
        wrong = self.ask([self.build("probe", PROBE)], [("seal", key[:-1], nonce, b"", data), ("seal", key, nonce + b"\0", b"", data), ("open", key + b"\0", nonce, b"", sealed)])
        for line in wrong:
            self.assertRegex(line, r"chacha20_poly1305_(seal|open): the key must have 32 bytes and the nonce 12$")


class PasswordTests(Case):
    def use(self, steps):
        path = self.dir / "steps.json"
        path.write_text(json.dumps(steps), encoding="utf-8")
        done = subprocess.run([self.build("use", USE), str(path)], capture_output=True, text=True, timeout=600)
        self.assertEqual(done.returncode, 0, done.stderr[-1000:])
        return [json.loads(line) for line in done.stdout.splitlines()]

    def test_seal_and_open(self):
        a, b, c, d = self.use([["seal", "Привет, мир", "correct horse"], ["seal", "Привет, мир", "correct horse"], ["seal", [0, 255, 7], "p"], ["seal", "", ""]])
        raw = base64.b64decode(a, validate=True)
        self.assertEqual((raw[0], raw[1], int.from_bytes(raw[2:6], "big")), (1, 0, 600000))
        other = base64.b64decode(b)
        self.assertNotEqual(raw[6:22], other[6:22], "the salt is new")
        self.assertNotEqual(raw[22:34], other[22:34], "the nonce is new")
        key = hashlib.pbkdf2_hmac("sha256", b"correct horse", raw[6:22], 600000)
        self.assertEqual(rfc_seal(key, raw[22:34], raw[:34], "Привет, мир".encode()), raw[34:], "the format is what the module says")
        self.assertEqual(self.use([["open", a, "correct horse"], ["open", c, "p"], ["open", d, ""]]), ["Привет, мир", [0, 255, 7], ""])
        # every kind of damage gives one and the same answer
        flip = lambda i: base64.b64encode(raw[:i] + bytes([raw[i] ^ 1]) + raw[i + 1:]).decode()
        many = lambda rounds: base64.b64encode(raw[:2] + rounds.to_bytes(4, "big") + raw[6:]).decode()
        bad = [["open", a, "Correct horse"], *(["open", flip(i), "correct horse"] for i in (0, 1, 5, 6, 21, 22, 33, 34, 40, len(raw) - 16, len(raw) - 1)), ["open", many(0), "correct horse"], ["open", many(2**32 - 1), "correct horse"], ["open", many(2000001), "correct horse"],
               ["open", "", "correct horse"], ["open", a[:-4], "correct horse"], ["open", a[:40], "correct horse"], ["open", a + "AAAA", "correct horse"], ["open", "?" + a[1:], "correct horse"], ["open", a + "\n", "correct horse"]]
        answers = self.use(bad)
        self.assertEqual(len(answers), len(bad))
        self.assertEqual({re.sub(r"^\S+: ", "", x["error"]) if isinstance(x, dict) else x for x in answers}, {"std.crypto.open: the password is wrong or the data was changed"})

    def test_passwords(self):
        a, b = self.use([["hash", "пароль 1"], ["hash", "пароль 1"]])
        self.assertNotEqual(a, b)
        name, rounds, salt, digest = a.split("$")
        self.assertEqual((name, rounds, len(salt)), ("pbkdf2_sha256", "600000", 32))
        self.assertEqual(base64.b64decode(digest), hashlib.pbkdf2_hmac("sha256", "пароль 1".encode(), salt.encode(), 600000))
        old = "pbkdf2_sha256$1000$salt$" + base64.b64encode(hashlib.pbkdf2_hmac("sha256", b"x", b"salt", 1000)).decode()
        self.assertEqual(self.use([["check", "пароль 1", a], ["check", "пароль 2", a], ["check", "", a], ["check", "x", old], ["check", "X", old], ["check", "x", old[:-3] + "AA="]]), [True, False, False, True, False, False])
        for wrong in ("", "x", a.replace("sha256", "sha1"), "pbkdf2_sha256$999999999$s$h", "pbkdf2_sha256$0$s$h", "pbkdf2_sha256$-1$s$h", "pbkdf2_sha256$1$s", None, 5):
            self.assertRegex(self.use([["check", "x", wrong]])[0]["error"], r"std\.crypto\.check_password: the second argument must be a text made by hash_password$")
        self.assertRegex(self.use([["hash", 5]])[0]["error"], r"std\.crypto\.hash_password: the password must be text$")

    def test_a_program_without_them_is_not_larger(self):
        plain = Path(self.build("plain", 'import std.crypto as crypto\nprint(crypto.sha256("x"))\n')).read_bytes()
        used = Path(self.build("used", 'import std.crypto as crypto\nprint(crypto.seal("x", "y"))\n')).read_bytes()
        self.assertLess(len(plain) + 5000, len(used))
        self.assertNotIn(b"chacha20", plain)


if __name__ == "__main__":
    unittest.main()
