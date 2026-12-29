"""Contracts and comparisons with a written text that native code answers without a call (selfhost/native/places.yus, contract_kind and text_test).

tests/fixtures/quick_checks.yus (tests/test_short_forms.py) has every kind of value on every machine; here: decimals, which are texts with a mark, and generated texts of every length
up to ten bytes, against the reference, optimized or not, also with the collector running all the time.

Run:  cd tests && python3 -m unittest test_native_quick_checks
"""
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
DECIMALS = """import std.decimal as decimal
fn text(v: str) { return v }
fn maybe(v: str?) { return v }
for v in ["1.5", decimal.parse("1.5"), decimal.parse("1")] {
    if v == "1.5" { print("same") } else { print("other") }
    if v != "1" { print("not one") } else { print("one") }
    try { print(text(v)) } catch e { print(e.message) }
    try { print(maybe(v)) } catch e { print(e.message) }
}
"""


class QuickChecks(unittest.TestCase):
    def check(self, source):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "p.yus")
            path.write_text(source, encoding="utf-8")
            wanted = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path)], capture_output=True, text=True, timeout=120)
            self.assertEqual(wanted.returncode, 0, wanted.stderr)
            for options in ([], ["--no-opt"]):
                built = subprocess.run([YUMIC, "build", str(path), "-o", str(Path(d, "p")), "--profile=v3", *options], capture_output=True, text=True, timeout=120)
                self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                for env in ({}, {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}):
                    seen = subprocess.run([str(Path(d, "p"))], capture_output=True, text=True, timeout=300, env=env)
                    self.assertEqual((seen.returncode, seen.stdout), (0, wanted.stdout), seen.stderr)

    def test_a_decimal_is_no_text(self):
        self.check(DECIMALS)

    def test_texts_of_every_length(self):
        for seed in range(4):
            pick = random.Random(seed)
            letters = ["a", "b", "\u0436", "\u00ff", "\U0001f600", "\\\\", " ", "0"]
            words = sorted({"".join(pick.choice(letters[:pick.randint(1, 8)]) for _ in range(pick.randint(0, 10))) for _ in range(40)})
            tests = "\n".join('    if x == "%s" { got = got + "=%d" }\n    if "%s" != x { got = got + "!%d" }' % (w, i, w, i) for i, w in enumerate(words))
            values = ", ".join('"%s"' % w for w in words)
            # the values are made while the program runs too: other objects with the same bytes
            self.check('fn f(x) {\n    var got = ""\n%s\n    return got\n}\nlet words = [%s]\nfor w in words { print(f(w), f(w[0:1] + w[1:len(w)])) }\nprint(f(1), f(null), f([]))\n' % (tests, values))


if __name__ == "__main__":
    unittest.main()
