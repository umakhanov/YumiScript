"""Every hint and note of selfhost/hints.yus and selfhost/notes.yus has a Russian text in selfhost/hints_ru.yus, and the language is chosen by YUMI_LANG, else by the system.

A new hint without a Russian text fails here and is named.   Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_russian"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402
from hint_texts import patterns  # noqa: E402
from test_mistakes import JARGON_RU  # noqa: E402

# texts of hints.yus that are compared with a message of the compiler and never shown
NOT_SHOWN = {"return outside a function", "loop control outside a loop", "division by zero", "list assignment index out of range", "index assignment requires list or map", "value is not callable",
             "a comment cannot stand inside ${ }", "list index out of range", "string index out of range", ": unknown public module member: ", "in xs",
             "unknown name: ", "unknown member", "unknown public module member: ", "unknown type: ", "`is` asks", "if len("}
# the words of other languages stand in tables and are shown inside `write ...`: those that are only code need no translation
TABLES = ("METHOD_WORDS", "MEMBER_WORDS", "AROUND", "FOREIGN")
ASK = """import "%s" as russian
import std.files as files
import std.json as json
var out = []
for text in json.parse(files.read_text("texts.json")) { out.add(russian.translate(text)) }
files.write_text("out.json", json.encode(out))
"""


def hint_source():
    return "\n".join((ROOT / "selfhost" / name).read_text(encoding="utf-8") for name in ("hints.yus", "notes.yus"))


class Russian(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="russian_")
        cls.addClassCleanup(folder.cleanup)
        cls.home, cls.yumiscript = Path(folder.name), native_cli.native()

    def run_it(self, *command, **env):
        return subprocess.run([*self.yumiscript, *command], cwd=self.home, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, env={"PATH": "/usr/bin:/bin", "TMPDIR": str(self.home), **env})

    def translated(self, texts):
        (self.home / "texts.json").write_text(json.dumps(texts), encoding="utf-8")
        (self.home / "ask.yus").write_text(ASK % os.path.relpath(ROOT / "selfhost" / "hints_ru.yus", self.home), encoding="utf-8")
        built = self.run_it("build", "ask.yus", "-o", "ask")
        self.assertEqual(built.returncode, 0, built.stderr)
        done = subprocess.run([str(self.home / "ask")], cwd=self.home, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads((self.home / "out.json").read_text(encoding="utf-8"))

    def test_every_text_has_a_russian_one(self):
        source = hint_source()
        tables = "\n".join(re.search(rf"(?s)\nlet {name} = \{{.*?\}}\n", source)[0] for name in TABLES)
        inside = {p for _, p in patterns(tables)}
        texts = {p: line for line, p in patterns(source) if p not in NOT_SHOWN and p not in inside and not re.match("expected .+, got", p)}
        self.assertGreaterEqual(len(texts), 170)
        filled = [re.sub(r"@(\d)", r"ZZ\1", t) for t in texts]
        for (pattern, line), given, said in zip(texts.items(), filled, self.translated(filled), strict=True):
            with self.subTest(line=line, text=pattern):
                self.assertRegex(said, "[а-яё]{2}", "no Russian text in selfhost/hints_ru.yus")
                self.assertLessEqual(set(re.findall(r"ZZ\d", said)), set(re.findall(r"ZZ\d", given)))
                self.assertIsNone(JARGON_RU.search(said), said)
        words = [f"write {p}" for p in inside]
        for given, said in zip(words, self.translated(words), strict=True):
            with self.subTest(inside=given):
                self.assertTrue(said.startswith("напишите "), said)
                self.assertNotRegex(said, r"\b(or|for the|a text|a number|both)\b")

    def test_the_table_has_no_dead_line(self):
        shown = {p for _, p in patterns(hint_source())}
        elsewhere = "\n".join((ROOT / "selfhost" / f).read_text(encoding="utf-8") for f in ("cli/yumiscript.yus", "vm/yumiscript_vm.yus", "hints.yus", "../editors/lsp/lsp_core.yus", "../editors/lsp/project.yus", "../editors/dap/dap_core.yus"))
        table = (ROOT / "selfhost" / "hints_ru.yus").read_text(encoding="utf-8").split("let TEXTS = ", 1)[1].split("\n\nfn ", 1)[0]
        for english, _ in json.loads(table):
            with self.subTest(text=english):
                self.assertTrue(english in shown or json.dumps(re.split(r"@\d", english)[0], ensure_ascii=False)[1:-1] in elsewhere, "nobody says this any more")

    def test_the_language(self):
        (self.home / "l.yus").write_text("prnt(1)\n", encoding="utf-8")
        for env, russian in (({}, False), ({"LANG": "C.UTF-8"}, False), ({"LANG": "ru_RU.UTF-8"}, True), ({"LANG": "ru"}, True), ({"LANG": "run_X"}, False), ({"LANG": "ru_RU.UTF-8", "LC_ALL": "en_US.UTF-8"}, False),
                             ({"LANG": "ru_RU.UTF-8", "YUMI_LANG": "en"}, False), ({"YUMI_LANG": "ru"}, True), ({"YUMI_LANG": "RU", "LC_ALL": "C"}, True), ({"LANG": "de_DE", "LC_MESSAGES": "ru_KZ.UTF-8"}, True)):
            with self.subTest(env=env):
                said = self.run_it("run", "l.yus", YUMI_HINTS="1", **env).stderr
                self.assertIn("unknown name: prnt", said, "the message itself is the same in every language")
                self.assertEqual("Подсказка: может быть, вы имели в виду `print`?" in said, russian, said)
                self.assertEqual("Hint: did you mean `print`?" in said, not russian, said)
        self.assertEqual(self.run_it("run", "l.yus", LANG="ru_RU.UTF-8").stderr, self.run_it("run", "l.yus").stderr, "a pipe reads the old text in every language")

    def test_one_hint_when_the_exact_one_is_known(self):
        (self.home / "b.yus").write_text("print(\n    1\nlet a = 2\n", encoding="utf-8")
        for language, general, exact in (("en", "check the matching", "( of line 1"), ("ru", "проверьте, что у каждой", "скобка ( в строке 1")):
            said = self.run_it("run", "b.yus", YUMI_HINTS="1", YUMI_LANG=language).stderr
            self.assertIn(exact, said)
            self.assertNotIn(general, said)
        self.assertIn("Hint: check the matching", self.run_it("run", "b.yus", LANG="ru_RU.UTF-8").stderr)


if __name__ == "__main__":
    unittest.main()
