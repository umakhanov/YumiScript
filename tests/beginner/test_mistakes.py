"""100 usual mistakes of a beginner (mistakes.txt): what `yumiscript run` says to a person at a terminal has a place, a reason in plain words and an advice.

A head line of mistakes.txt: number | what | where the habit comes from | LINE:COLUMN of the message | a piece that the advice must hold.  A mistake that is no error for the computer (the
program runs and does something else than it seems to) gets a note with the same three things.  before.txt keeps the texts and the grades of before the work on them.
mistakes_2.txt: programs written afterwards, in three sets, to see how the rules do with mistakes that they were not made for (first look: 20 of 35, 18 of 30 and 15 of 25 were right; then the rules were
widened, so these too are only a guard now).  mistakes_3.txt: 40 programs that were committed before their answers were seen, 20 of them with Russian texts or names (15 with names); first look in Russian: 20 of 40
(first_look.txt).  mistakes_4.txt: 50 programs of 2026-12-24, half of them with what came after 0.8.0, committed with the advice that they should get before any answer was seen (098b7e0); first look:
19 of 50, 17 of the 25 usual ones and 2 of the 25 about new things.
mistakes_6.txt: 50 programs of the evening of 2026-12-24 (two were no mistakes and are gone), committed with their advice before any answer was seen (0a9d684); first look: 10 of 48.  THAT is the number to
quote for a mistake nobody prepared for; the full score below only says that what is known stays known.
mistakes_7.txt and mistakes_8.txt: 57 and 38 programs of the night of 2026-12-28, habits of Python, JavaScript and Flask with files, tables, sites, windows and pictures.  Place and advice were right
before the work on them for 36 of 58 and 22 of 38.  The rules were then made with the first set in view; the second one was only counted: 28 of 38, by the same author, so it is no stranger's number.
Its answers were read and repaired afterwards, so both are guards now.
mistakes_9.txt: 64 lines of people who know only Excel or Scratch, written in the night of 2026-12-29.  Right before the work: 7 of the 36 open ones (read by the author) and 1 of the 28 closed
ones (counted by a search for the wanted word).  After rules for the kinds, before the closed ones were opened: 27 of 28 by that search, 28 by reading.  The same author wrote both parts and the rules.
mistakes_5.txt: what the author of examples/kinds typed wrongly himself; guards, not a measurement.

Number 96 was `0 < age < 10` until 2026-12-23, when that began to mean what it says (YEP-0016); a mistake of the same kind stands in its place.
Number 136 was `fn add(a, b) => a + b` and 336 `web.get("/", home)` without the site until 2026-12-30, when both began to mean what they say (YEP-0037, YEP-0035); mistakes of the same kind stand in their places.
Hints are English or Russian (YUMI_LANG, else the system); both are checked here with the same mistakes.

That a text is understood by people is NOT shown here: kits/beginners is for that.   Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_mistakes
YUMI_TEST_EXE names a finished `yumiscript`; without it the tools are built from the seed."""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

HEAD = re.compile(r"(?ms)^### (\d+) \| (.*?) \| (.*?) \| (\d+):(\d+) \| (.*?)\n(.*?)(?=^### |\Z)")
MISTAKES, MORE, BLIND, FIFTH, MET, SIXTH, SEVENTH, EIGHTH, NINTH = [[m.groups() for m in HEAD.finditer((HERE / name).read_text(encoding="utf-8"))] for name in ("mistakes.txt", "mistakes_2.txt", "mistakes_3.txt", "mistakes_4.txt", "mistakes_5.txt", "mistakes_6.txt", "mistakes_7.txt", "mistakes_8.txt", "mistakes_9.txt")]
ALL = MISTAKES + MORE + BLIND + FIFTH + MET + SIXTH + SEVENTH + EIGHTH + NINTH
ADVICE = re.compile(r"(?m)^  (?:Hint|Подсказка): (.*)$|: (?:note|замечание): (.*)$")
# words of people who build languages: the old message may hold them, the advice may not
JARGON = re.compile(r"\b(ID|NL|EOF|token|operand|iterable|callable|instance|NoneType|identifier|scope|expression|parse|syntax|immutable|statement|runtime|bytecode|argument)s?\b")

JARGON_RU = re.compile(r"(?i)\b(синтакси|токен|операнд|итерир|экземпляр|аргумент|параметр|идентификатор|область видимости|иммутаб|инициализ|объявл|байт-?код|рантайм|парс|литерал|конкатен|кортеж|метод|массив)")


def advice(text):
    return "\n".join(a or b for a, b in ADVICE.findall(text))


def code_words(text, program):
    """what an advice must keep in every language: calls, things behind a dot, words in ` ` and the names of the program itself"""
    called = re.findall(r"\b(\w+)\(|\.([a-z_]\w*)|`([^`\s]+)`", re.sub(r"programs that import.*", "", text))
    names = {n for n in re.findall(r"(?:let|var|fn|class) (\w{3,})", program) if re.search(rf"\b{n}\b", text)} - {"list"}      # `list` is an English word of the advice too
    return {a or b or c for a, b, c in called} | names


def stopped(command, folder, env):
    """a program that does not end: the person waits three seconds and presses Ctrl+C.  It stands somewhere in the loop, so the place is told as that of its first line"""
    process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                               preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
    time.sleep(3)
    process.send_signal(signal.SIGINT)
    out, err = process.communicate(timeout=60)
    return process.returncode, out, re.sub(r"(\.yus):[234]:\d+: (?=stopped)", r"\1:2:1: ", err)


class Mistakes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="mistakes_")
        cls.addClassCleanup(folder.cleanup)
        cls.home, yumiscript = Path(folder.name), native_cli.native()

        def ask(mistake):
            file = cls.home / f"m{mistake[0]}.yus"
            file.write_text(mistake[6], encoding="utf-8")
            told = {}
            for hints, language in (("1", "en"), ("0", "ru"), ("ru", "ru")):
                env = {"PATH": "/usr/bin:/bin", "YUMI_HINTS": hints.replace("ru", "1"), "YUMI_LANG": language, "TMPDIR": str(cls.home)}
                if "without an end" in mistake[1]:
                    told[hints] = stopped([*yumiscript, "run", file.name], cls.home, env)
                    continue
                done = subprocess.run([*yumiscript, "run", file.name], cwd=cls.home, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, env=env)
                told[hints] = (done.returncode, done.stdout, done.stderr)
            return mistake[0], told
        with ThreadPoolExecutor(3) as pool:
            cls.told = dict(pool.map(ask, ALL))

    def test_there_are_a_hundred(self):
        self.assertEqual([int(m[0]) for m in MISTAKES], list(range(1, 101)))
        self.assertGreaterEqual(sum(bool(re.search("[а-яА-Я]", m[6])) for m in MISTAKES), 10, "programs with Russian names and texts")

    def test_a_place_a_reason_and_an_advice(self):
        good = 0
        for number, what, _, line, column, piece, _ in ALL:
            with self.subTest(mistake=number, what=what):
                text = self.told[number]["1"][2]
                self.assertIn(f"m{number}.yus:{line}:{column}: ", text)
                said = advice(text)
                self.assertIn(piece, said, text)
                self.assertIsNone(JARGON.search(said), said)
                good += 1
        print(f"\nBEGINNER-MISTAKES {good} of {len(ALL)} have a place, a plain reason and an advice", file=sys.stderr)

    def test_the_same_in_russian(self):
        for number, what, _, line, column, _, program in ALL:
            with self.subTest(mistake=number, what=what):
                text, english = self.told[number]["ru"][2], advice(self.told[number]["1"][2])
                self.assertIn(f"m{number}.yus:{line}:{column}: ", text)
                said = advice(text)
                self.assertEqual(len(said.splitlines()), len(english.splitlines()), text)
                for one in said.splitlines():
                    self.assertRegex(one, "[а-яё]{2}.*[а-яё]", "a Russian sentence")
                self.assertIsNone(JARGON_RU.search(said), said)
                self.assertNotRegex(re.sub(r"`is`|\bis: |\b\w+ is (?:int|str|list)\b", "", said).replace(".has(", ""), r"\b(the|is|are|an|of|has|have|stands?|written|last item)\b", "nothing was left in English")
                self.assertEqual(set(), {w for w in code_words(english, program) if w not in said}, f"{english}\n{said}")

    def test_the_advice_only_adds_lines(self):
        """programs and tests that read the messages get the old text: with YUMI_HINTS=0 only the lines of advice are gone"""
        for number, told in self.told.items():
            with self.subTest(mistake=number):
                self.assertEqual(told["1"][:2], told["0"][:2])
                self.assertEqual(told["ru"][:2], told["0"][:2])
                plain = [line for line in told["0"][2].splitlines() if not line.startswith("  Hint: ")]
                for language in ("1", "ru"):
                    if number in ("337", "357", "358", "359"):          # programs that are built: their own error comes without the line of the program, and a person gets that line with the advice
                        self.assertEqual(told[language][2].splitlines()[0], plain[0])
                        continue
                    self.assertEqual([line for line in told[language][2].splitlines() if not ADVICE.search(line)], plain)

    def test_right_programs_get_no_note(self):
        for file in [*sorted((ROOT / "examples" / "first_day").glob("*.yus"))[:2], *sorted((ROOT / "examples").glob("*.yus"))]:
            with self.subTest(program=file.name):
                done = subprocess.run([*native_cli.native(), "check", str(file)], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "YUMI_HINTS": "1", "TMPDIR": str(self.home)}, cwd=self.home)
                self.assertNotIn("note:", done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
