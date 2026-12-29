"""Fast regression of the formatter fuzzer (scripts/fuzz_fmt.py): the native `yumiscript-edit fmt` against the Python reference.

Run:  cd tests/fuzz && python3 -m unittest test_fmt_fuzz -v        (the formatter is built from this tree by the bootstrap seed)

* fixed seeds of every input kind pass the properties P1..P5 (agreement with the reference, idempotence, the formatted program
  prints the same, flat input formats like the original, no crash or hang);
* every examples/**/*.yus formats like the reference and is stable;
* stress inputs (deep nesting, a 1 MB line, NUL, BOM, bare CR, unterminated strings) end with status 0 or 1, like the reference.
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(HERE))
import fuzz_fmt  # noqa: E402


class FmtFuzz(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fm = fuzz_fmt.Formatters()

    @classmethod
    def tearDownClass(cls):
        cls.fm.close()

    def test_fixed_seeds(self):
        bad = []
        for kind in ("gen", "oop", "flat", "messy", "mut"):
            for seed in range(100, 108):
                bad += [(kind, seed, p, d) for p, d in fuzz_fmt.check(self.fm, kind, seed)]
        self.assertEqual(bad, [], "reproduce with: python3 scripts/fuzz_fmt.py one KIND SEED")

    def test_examples_format_like_the_reference_and_are_stable(self):
        files = sorted((ROOT / "examples").rglob("*.yus"))
        self.assertGreater(len(files), 40)
        bad = []
        for f in files:
            data = f.read_bytes()
            nrc, nout, ntext = self.fm.native(data)
            prc, pout, ptext = self.fm.python(data)
            if (nrc, nout, ntext) != (prc, pout, ptext):
                bad.append((f.name, "differs from the reference"))
            elif nrc == 0:
                rc2, out2, _ = self.fm.native(nout)
                if rc2 != 0 or out2 != nout:
                    bad.append((f.name, "not idempotent"))
        self.assertEqual(bad, [])

    def test_one_step_for_a_line_that_opens_several_brackets(self):
        text = """fn page() {
    return web.page(ui.html("A", [
        ui.title("A"),
        ui.form("/n", [
            ui.field("x"),
            ui.submit("y")
        ])
    ]))
}
let x = f({
    "a": 1
}, {
    "d": 3
})
if a and
    b {
    print(1)
}
let y = a +
    g(
        1,
        2
    ) +
    3
xs.map(fn(x) {
    return x
}).keep(fn(x) {
    return true
})
"""
        flat = "\n".join(line.strip() for line in text.split("\n"))
        for given in (text, flat):
            code, out, said = self.fm.native(given.encode())
            self.assertEqual((code, out.decode(), said), (0, text, ""))
            self.assertEqual(self.fm.python(given.encode())[1].decode(), text)

    def test_stress_inputs_end_cleanly_and_agree(self):
        cases = {
            "deep-parens": "print(" + "(" * 100000 + "1" + ")" * 100000 + ")\n",
            "deep-brackets": "print(" + "[" * 20000 + "]" * 20000 + ")\n",
            "line-1MB": 'print("' + "a" * 1000000 + '")\n',
            "nul": "print(1)\x00print(2)\n", "bom": "﻿print(1)\n", "blank-only": "\n\n   \n\t\n", "cr-only": "print(1)\rprint(2)\r",
            "unterminated": 'print("abc', "unbalanced-close": "}\n", "closers-first": "}}}}\nprint(1)\n",
            "chain-2000": "let x = " + " + ".join(["1"] * 2000) + "\nprint(x)\n",
            "invalid-utf8": None,
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                data = text.encode("utf-8") if text is not None else b"print(1)\n\xff\xfe\n"
                nrc, nout, ntext = self.fm.native(data)
                self.assertIn(nrc, (0, 1), (nrc, ntext))
                if text is None:
                    continue
                prc, pout, ptext = self.fm.python(data)
                self.assertEqual(nrc, prc, (ntext, ptext))
                if nrc == 0:
                    self.assertEqual(nout, pout)
                elif "recursion depth" not in ntext + ptext:
                    self.assertEqual(ntext, ptext)


if __name__ == "__main__":
    unittest.main()
