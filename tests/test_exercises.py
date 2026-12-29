"""The ten exercises of docs/EXERCISES.md: each solution file in examples/exercises/ is the block of the page, prints the documented output with the
Python reference, and builds with the native compiler (the bootstrap seed) to a program that prints the same.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_exercises
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
DIR = ROOT / "examples" / "exercises"
EXPECTED = {
    "01_sum": "5050\n",
    "02_even": "".join("%d\n" % n for n in range(0, 20, 2)),
    "03_function": "49\n144\n",
    "04_max": "41\n",
    "05_fizzbuzz": "1\n2\nFizz\n4\nBuzz\nFizz\n7\n8\nFizz\nBuzz\n11\nFizz\n13\n14\nFizzBuzz\n",
    "06_count_words": "3\n2\n1\n",
    "07_reverse": "[4, 3, 2, 1]\n",
    "08_class": "15\n16\n",
    "09_errors": "42\n-1\n",
    "10_file": "23\ntrue\n",
}


class Exercises(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="exercises-")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_solutions_are_exactly_the_ten_expected_files(self):
        self.assertEqual(sorted(p.stem for p in DIR.glob("*.yus")), sorted(EXPECTED))

    def test_the_page_shows_the_solution_files(self):
        page = (ROOT / "docs" / "EXERCISES.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```yumiscript\n(.*?)```", page, re.S)
        files = sorted(DIR.glob("*.yus"))
        self.assertEqual(len(blocks), len(files))
        for block, path in zip(blocks, files):
            body = "".join(line for line in path.read_text(encoding="utf-8").splitlines(True) if not line.startswith("//"))
            self.assertEqual(block, body, path.name)

    def test_the_reference_prints_the_documented_output(self):
        env = dict(os.environ, TMPDIR=self.tmp.name, PYTHONDONTWRITEBYTECODE="1")
        for name, expected in EXPECTED.items():
            with self.subTest(name):
                r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), str(DIR / (name + ".yus"))], capture_output=True, text=True, env=env, timeout=60)
                self.assertEqual((r.returncode, r.stdout), (0, expected), r.stderr)

    def test_the_native_programs_print_the_same(self):
        if not SEED.exists():
            self.skipTest("no bootstrap seed")
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": self.tmp.name}
        for name, expected in EXPECTED.items():
            with self.subTest(name):
                exe = Path(self.tmp.name) / name
                b = subprocess.run([str(SEED), "build", str(DIR / (name + ".yus")), "-o", str(exe), "--profile=v3"], capture_output=True, text=True, timeout=120)
                self.assertEqual(b.returncode, 0, b.stdout + b.stderr)
                r = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=60)
                self.assertEqual((r.returncode, r.stdout), (0, expected), r.stderr)


if __name__ == "__main__":
    unittest.main()
