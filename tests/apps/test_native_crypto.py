"""The native std.crypto (sha1, md5, sha256_bytes, hmac_sha256, pbkdf2, random_bytes) and std.encoding.base64 over byte lists, the way the ecosystem uses them (they replace the former
ecosystem/crypto_tmp.yus), against Python hashlib / hmac / base64 as oracle.
Run: python3 -m unittest discover -s tests/apps -p test_native_crypto.py -v   (compiler lookup: see appsupport.py)"""
import base64
import hashlib
import hmac
import random
import subprocess
import unittest

import appsupport as A

TOOL = "tests/apps/yus/native_crypto_tool.yus"


class TestNativeCrypto(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = A.build(TOOL)

    def run_tool(self, *args):
        r = subprocess.run([str(self.tool), *map(str, args)], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip()

    def test_hashes_over_block_boundaries(self):
        rng = random.Random(6)
        for n in (0, 1, 3, 55, 56, 57, 63, 64, 65, 119, 120, 127, 128, 129, 1000):
            data = bytes(rng.randrange(256) for _ in range(n))
            self.assertEqual(self.run_tool("sha1", data.hex()), hashlib.sha1(data).hexdigest(), n)
            self.assertEqual(self.run_tool("md5", data.hex()), hashlib.md5(data).hexdigest(), n)
            self.assertEqual(self.run_tool("sha256", data.hex()), hashlib.sha256(data).hexdigest(), n)

    def test_known_vectors(self):
        self.assertEqual(self.run_tool("sha1", b"abc".hex()), "a9993e364706816aba3e25717850c26c9cd0d89d")
        # the RFC 6455 section 1.3 example: accept key of "dGhlIHNhbXBsZSBub25jZQ=="
        digest = bytes.fromhex(self.run_tool("sha1", (b"dGhlIHNhbXBsZSBub25jZQ==" + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").hex()))
        self.assertEqual(base64.b64encode(digest), b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        # RFC 4231 test case 1
        self.assertEqual(self.run_tool("hmac", (b"\x0b" * 20).hex(), b"Hi There".hex()), "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7")

    def test_hmac_key_lengths(self):
        rng = random.Random(7)
        for klen in (0, 1, 10, 63, 64, 65, 131, 200):
            key = bytes(rng.randrange(256) for _ in range(klen))
            for mlen in (0, 5, 64, 100):
                msg = bytes(rng.randrange(256) for _ in range(mlen))
                self.assertEqual(self.run_tool("hmac", key.hex(), msg.hex()), hmac.new(key, msg, "sha256").hexdigest(), (klen, mlen))

    def test_pbkdf2(self):
        for pw, salt, it in ((b"password", b"salt", 1), (b"password", b"salt", 2), (b"", b"\x00\xff", 3), (b"p" * 100, b"s" * 40, 50), (b"pass", b"salt", 4096)):
            self.assertEqual(self.run_tool("pbkdf2", pw.hex(), salt.hex(), it), hashlib.pbkdf2_hmac("sha256", pw, salt, it).hex(), (pw, it))

    def test_random_bytes(self):
        seen = set()
        for n in (1, 16, 33, 1000):
            out = self.run_tool("random", n)
            self.assertEqual(len(out), 2 * n)
            seen.add(out)
        self.assertEqual(len(seen), 4)
        self.assertNotEqual(self.run_tool("random", 16), self.run_tool("random", 16))

    def test_base64(self):
        rng = random.Random(8)
        for n in (0, 1, 2, 3, 4, 5, 20, 33):
            data = bytes(rng.randrange(256) for _ in range(n))
            enc = self.run_tool("b64enc", data.hex()) if n else ""
            self.assertEqual(enc, base64.b64encode(data).decode())
            if n:
                self.assertEqual(self.run_tool("b64dec", enc), data.hex())
        for bad in ("Zg=", "Zg==Zg==", "Z===", "Zm9v!A==", "Zm9", "=Zg=", "Zh=="[:3]):
            self.assertEqual(self.run_tool("b64dec", bad), "null", bad)
        self.assertEqual(self.run_tool("b64dec", "Zm9vYg=="), b"foob".hex())


if __name__ == "__main__":
    unittest.main()
