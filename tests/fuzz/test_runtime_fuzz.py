"""Differential fuzz of the native runtime pieces of G2's rounds 5 and 6 (crypto, base64, encoding.text, files.rename, io.read_line/read_exact on pipes,
poll/read_some/send_some against hostile peers): the Python reference, the native executable and an independent Python oracle (hashlib, hmac, base64,
binascii, os.replace, bytes.decode) must agree.  The fuzzer is scripts/fuzz_runtime.py; this module runs fixed seeds.

Run:  cd tests/fuzz && PYTHONPATH=$PWD/../.. python3 -W error::ResourceWarning -m unittest test_runtime_fuzz
More seeds:  python3 scripts/fuzz_runtime.py all --seeds 0:200
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import fuzz_runtime  # noqa: E402


class RuntimeFuzz(unittest.TestCase):
    def run_kind(self, name, seeds):
        found = []
        checks = fuzz_runtime.KINDS[name](seeds, found)
        self.assertEqual(found, [], "\n".join(found[:10]))
        self.assertGreater(checks, 0)

    def test_digests_and_base64(self):
        self.run_kind("digest", range(100, 106))

    def test_text_decoding(self):
        self.run_kind("text", range(100, 104))

    def test_rename_on_random_trees(self):
        self.run_kind("rename", range(100, 116))

    def test_pipe_reading(self):
        self.run_kind("stdio", range(100, 116))

    def test_hostile_peers_of_the_poll_server(self):
        self.run_kind("poll", range(100, 104))


if __name__ == "__main__":
    unittest.main()
