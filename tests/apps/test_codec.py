"""ecosystem/codec.yus (hex, base64, base64url, xor) and the native std.crypto functions used with BINARY keys, against Python binascii / base64 / hmac / hashlib.
Run: python3 -m unittest discover -s tests/apps -p test_codec.py -v"""
import base64
import binascii
import hashlib
import hmac
import random
import subprocess
import unittest

import appsupport as A

TOOL = "tests/apps/yus/codec_tool.yus"


class TestCodec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = A.build(TOOL)

    def run_tool(self, *args):
        r = subprocess.run([str(self.tool), *map(str, args)], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip()

    def test_base64_round_trips(self):
        rng = random.Random(11)
        for n in (0, 1, 2, 3, 4, 5, 16, 17, 31, 32, 33, 100):
            data = bytes(rng.randrange(256) for _ in range(n))
            std = base64.b64encode(data).decode()
            url = base64.urlsafe_b64encode(data).decode().rstrip("=")
            self.assertEqual(self.run_tool("b64", data.hex()), std, n)
            self.assertEqual(self.run_tool("b64u", data.hex()), url, n)
            self.assertEqual(self.run_tool("b64d", std) if std else "", data.hex(), n)
            if url:
                self.assertEqual(self.run_tool("b64ud", url), data.hex(), n)

    def test_base64_rejects_bad_input(self):
        for bad in ("abc", "ab=c", "a===", "ab!d", "=abc"):
            self.assertEqual(self.run_tool("b64d", bad), "null", bad)
        for bad in ("a", "abcde", "ab=d", "ab+/", "a b "):
            self.assertEqual(self.run_tool("b64ud", bad), "null", bad)

    def test_hex_and_xor(self):
        rng = random.Random(12)
        a = bytes(rng.randrange(256) for _ in range(40))
        b = bytes(rng.randrange(256) for _ in range(40))
        self.assertEqual(self.run_tool("hex", a.hex()), a.hex())
        self.assertEqual(self.run_tool("xor", a.hex(), b.hex()), bytes(x ^ y for x, y in zip(a, b)).hex())
        self.assertEqual(self.run_tool("fromhex", "abc"), "null")
        self.assertEqual(self.run_tool("fromhex", "zz"), "null")
        self.assertEqual(self.run_tool("fromhex", "00FfA0"), "00ffa0")

    def test_native_hmac_with_binary_keys_and_messages(self):
        rng = random.Random(13)
        cases = [(b"\x00" * 32, b"msg"), (bytes([255, 254, 128, 129, 5]), b"abc"), (b"k" * 100, bytes(range(1, 255)))]
        for _ in range(20):
            cases.append((bytes(rng.randrange(256) for _ in range(rng.choice((1, 32, 64, 65)))), bytes(rng.randrange(256) for _ in range(rng.randrange(1, 200)))))
        for key, msg in cases:
            self.assertEqual(self.run_tool("rawhmac", key.hex(), msg.hex()), hmac.new(key, msg, hashlib.sha256).hexdigest(), (key, msg))

    def test_native_pbkdf2_with_binary_inputs(self):
        rng = random.Random(14)
        for _ in range(5):
            pw = bytes(rng.randrange(1, 256) for _ in range(rng.randrange(1, 40)))
            salt = bytes(rng.randrange(256) for _ in range(16))
            self.assertEqual(self.run_tool("rawpbkdf2", pw.hex(), salt.hex(), 50), hashlib.pbkdf2_hmac("sha256", pw, salt, 50).hex())

    def test_xor8_all_byte_pairs(self):
        for hi in range(0, 256, 64):
            a = bytes(i for i in range(hi, hi + 64) for _ in range(256))
            b = bytes(range(256)) * 64
            self.assertEqual(self.run_tool("xor", a.hex(), b.hex()), bytes(x ^ y for x, y in zip(a, b)).hex(), hi)


def lossy_oracle(data):
    """one U+FFFD per byte that starts no valid UTF-8 sequence, judged by CPython's strict decoder"""
    out = bytearray()
    i = 0
    while i < len(data):
        for n in (1, 2, 3, 4):
            try:
                data[i:i + n].decode("utf-8")
            except UnicodeDecodeError:
                continue
            out += data[i:i + n]
            i += n
            break
        else:
            out += "\ufffd".encode()
            i += 1
    return bytes(out)


class TestSafeDecoding(unittest.TestCase):
    """codec.valid_utf8 / text_strict / text_lossy / ascii_char: std.encoding.text raises on invalid UTF-8, these never do"""

    @classmethod
    def setUpClass(cls):
        cls.tool = A.build(TOOL)

    def run_tool(self, *args):
        r = subprocess.run([str(self.tool), *map(str, args)], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip()

    def samples(self):
        fixed = [b"", b"abc", "aé日\U0001f600".encode(), b"\xff\xfe garbage", b"\xc0\x80", b"\xe0\x80\x80", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\xf8\x88\x80\x80\x80",
                 b"\xe2\x82", b"\xf0\x9f\x98", b"a\x80b", b"\xc3", b"\xc3(", b"\xef\xbf\xbd", b"\x00\x01\x7f", bytes(range(256))]
        rng = random.Random(77)
        for _ in range(40):
            fixed.append(bytes(rng.choice((rng.randrange(256), rng.randrange(128), 0xC3, 0xA9, 0xE2, 0x82, 0xAC, 0xF0)) for _ in range(rng.randrange(1, 40))))
        return fixed

    def test_valid_strict_and_lossy_match_python(self):
        for data in self.samples():
            try:
                data.decode("utf-8")
                ok = True
            except UnicodeDecodeError:
                ok = False
            self.assertEqual(self.run_tool("valid", data.hex()) if data else "true", "true" if ok else "false", data)
            if data:
                self.assertEqual(self.run_tool("strict", data.hex()), data.hex() if ok else "null", data)
                lossy = bytes.fromhex(self.run_tool("lossy", data.hex()))
                self.assertEqual(lossy, lossy_oracle(data), data)
                lossy.decode("utf-8")
                if ok:
                    self.assertEqual(lossy, data)

    def test_lossy_agrees_with_cpython_replace_on_whole_invalid_bytes(self):
        for data in (b"\xff\xfe garbage", b"a\x80b\xffc", b"\xc0\x80", b"\xf8\x88"):
            self.assertEqual(bytes.fromhex(self.run_tool("lossy", data.hex())), data.decode("utf-8", "replace").encode(), data)

    def test_ascii_char(self):
        self.assertEqual(self.run_tool("ascii", 65), "A")
        self.assertEqual(self.run_tool("ascii", 82), "R")
        for b in (128, 200, 255, 300, -1):
            self.assertEqual(self.run_tool("ascii", b), "?", b)


if __name__ == "__main__":
    unittest.main()
