"""No error without an advice.  Every text of an error in the sources (every_error.py takes them out: parser, checker, compiler, runtime, library, tools) has a row in selfhost/hints_general.yus,
in English and in Russian; every place where the parser waits for something says what it waited for, what it found and how such a line looks; every word of another language that hints_foreign.yus
knows is met by a line of a program here.  A new error, or a new row, without its advice makes this red.
Whether the advice HELPS is not shown here: that is what the blind sets are for (first_look.txt).   Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_every_error"""
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import every_error

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC", ROOT / "bootstrap" / "yumic-seed"))
PROBE = '''
import "%s/selfhost/hints_general.yus" as general
import "%s/selfhost/hints_foreign.yus" as foreign
let asked = json.load(cli.args()[0])
var out = {"rows": general.ROWS.map(fn(row) => [row[1], row[2]]), "table": foreign.ROWS.map(fn(row) => [row[1], row[2]]), "errors": [], "forms": [], "foreign": []}
for text in asked["errors"] { out["errors"].add([general.row_of(text), general.meaning(text, false), general.meaning(text, true)]) }
for one in asked["forms"] { out["forms"].add([general.form(one[0], one[1], one[2], one[3], false), general.form(one[0], one[1], one[2], one[3], true)]) }
for line in asked["foreign"] {
    var at = -1
    for i, row in foreign.ROWS { if at < 0 and regex.has(row[0], foreign.bare(line)) { at = i } }
    out["foreign"].add([at, foreign.known(line)])
}
json.save(cli.args()[1], out)
'''
# lines as somebody writes them who comes from another language, one or more for every row of hints_foreign.yus, with a piece of the advice
FOREIGN = [line.split(" ### ") for line in (Path(__file__).parent / "foreign_lines.txt").read_text(encoding="utf-8").splitlines() if " ### " in line]
JARGON = re.compile(r"\b(ID|NL|EOF|token|operand|iterable|callable|instance|NoneType|identifier|scope|statement|bytecode)s?\b")
THINGS = ["ID", "NL", "EOF", "STRING", "FSTRING", "NUMBER", "(", ")", "[", "]", "{", "}", ",", ":", "=", "=>", ".", "in", "as", "fn", "else", "expression", "newline or semicolon", "catch or finally"]
LINES = {"let": "let x 5", "if": "if x 5", "for": "for x y", "while": "while x y", "fn": "fn f x", "match": "match x y", "case": "    case 1 2", "class": "class A 1", "enum": "enum A 1", "import": "import x y", "try": "try x",
         "return": "    return 1 2", "": "x y"}


@unittest.skipUnless(SEED.is_file(), "NOT MEASURED: no compiler")
class EveryError(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.texts = every_error.all_texts()
        cls.forms = [[f"expected {thing}, got ID" if " or " not in thing else f"expected {thing}", ["let a = 1", line], 2, line.index(line.split()[-1]) + 1] for thing in THINGS for line in LINES.values()]
        cls.forms += [["unexpected character '§'", ["let a = 1", "let b = §"], 2, 9]]
        with tempfile.TemporaryDirectory(prefix="every_error_") as folder:
            home = Path(folder)
            (home / "probe.yus").write_text(PROBE % (os.path.relpath(ROOT, home), os.path.relpath(ROOT, home)), encoding="utf-8")
            (home / "asked.json").write_text(json.dumps({"errors": [t.lstrip("*").replace("*", "x") for t in cls.texts], "forms": cls.forms, "foreign": [line for line, _ in FOREIGN]}), encoding="utf-8")
            subprocess.run([SEED, "build", home / "probe.yus", "-o", home / "probe", "--profile=v3"], check=True, capture_output=True, text=True)
            subprocess.run([home / "probe", home / "asked.json", home / "out.json"], check=True)
            cls.said = json.loads((home / "out.json").read_text(encoding="utf-8"))

    def test_there_are_many(self):
        """the net has no hole: as many texts as on the day it was made, from every part"""
        self.assertGreater(len(self.texts), 850)
        self.assertEqual({"syntax", "build", "run", "library", "tools", "check"}, {where.split(":")[0] for where in self.texts.values()})

    def test_every_text_has_an_advice(self):
        missing = [f"{where}: {text}" for (text, where), (row, english, russian) in zip(self.texts.items(), self.said["errors"]) if row < 0 or not english or not russian]
        self.assertEqual([], missing, "write a row for it in ROWS of selfhost/hints_general.yus")

    def test_two_languages_in_plain_words(self):
        for english, russian in self.said["rows"] + self.said["table"]:
            with self.subTest(english):
                self.assertRegex(russian, "[а-яё]{2}")
                self.assertNotRegex(english, "[а-яё]")
                self.assertIsNone(JARGON.search(english), english)
                self.assertEqual(set(re.findall(r"\$\d", english)), set(re.findall(r"\$\d", russian)))

    def test_what_the_parser_waits_for(self):
        for (code, lines, _, _), (english, russian) in zip(self.forms, self.said["forms"]):
            with self.subTest(code=code, line=lines[-1]):
                self.assertTrue(english and russian)
                self.assertIsNone(JARGON.search(english), english)
                self.assertRegex(russian, "[а-яё]{2}")

    def test_words_of_other_languages(self):
        met = set()
        for (line, piece), (row, told) in zip(FOREIGN, self.said["foreign"]):
            with self.subTest(line):
                self.assertGreaterEqual(row, 0)
                self.assertIn(piece, told[0])
                met.add(row)
        self.assertEqual([], [self.said["table"][i][0] for i in range(len(self.said["table"])) if i not in met], "a row of hints_foreign.yus without a line in foreign_lines.txt")


if __name__ == "__main__":
    unittest.main()
