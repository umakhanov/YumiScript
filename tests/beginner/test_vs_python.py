"""docs/LEARN_VS_PYTHON_RU.md: every example of both languages prints what stands below it, and the words "simpler", "equal", "harder" follow from the lists that the page itself shows.

What the lists hold is a judgement of the authors; that YumiScript is easier for PEOPLE is not shown by this test or by the page.
Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_vs_python"""
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

PAGE = (ROOT / "docs" / "LEARN_VS_PYTHON_RU.md").read_text(encoding="utf-8")
ROW = re.compile(r"(?m)^\| (\d+) \| (.*?) \| (\d+): (.*?) \| (\d+): (.*?) \| (\S+) \|$")
EXAMPLE = re.compile(r"(?ms)^### (\d+)\. (.*?): (\S+)\n.*?```python\n(.*?)```\n\n```text\n(.*?)```.*?```yumiscript[^\n]*\n(.*?)```\n\n```text\n(.*?)```")


class Page(unittest.TestCase):
    def test_every_example_prints_what_stands_below_it(self):
        examples = EXAMPLE.findall(PAGE)
        self.assertGreaterEqual(len(examples), 25)
        with tempfile.TemporaryDirectory(prefix="vs_python_") as folder:
            for number, title, _, python, python_out, yumiscript, yumiscript_out in examples:
                for command, name, text, wanted in (([sys.executable], "a.py", python, python_out), ([*native_cli.native(), "run"], "a.yus", yumiscript, yumiscript_out)):
                    with self.subTest(topic=number + ". " + title, file=name):
                        (Path(folder) / name).write_text(text, encoding="utf-8")
                        done = subprocess.run([*command, name], cwd=folder, capture_output=True, text=True, timeout=120)
                        self.assertEqual((done.stdout, done.stderr), (wanted, ""))

    def test_the_verdicts_follow_from_the_lists(self):
        rows, found = ROW.findall(PAGE), Counter()
        self.assertEqual([int(r[0]) for r in rows], list(range(1, len(rows) + 1)))
        titles = {number: verdict for number, _, verdict, *_ in EXAMPLE.findall(PAGE)}
        for number, topic, a, python, b, yumiscript, verdict in rows:
            with self.subTest(topic=topic):
                self.assertEqual(int(a), len(python.split("; ")))
                self.assertEqual(int(b), 0 if yumiscript == "ничего" else len(yumiscript.split("; ")))
                self.assertEqual(verdict, "проще" if int(b) < int(a) else "сложнее" if int(b) > int(a) else "одинаково")
                self.assertEqual(titles.get(number, verdict), verdict)
            found[verdict] += 1
        self.assertIn(f"из {len(rows)} тем проще {found['проще']}, одинаково {found['одинаково']}, сложнее {found['сложнее']}", PAGE)
        self.assertGreater(found["сложнее"], 0, "a comparison without one weak place is an advertisement")

    def test_the_steps_are_counted(self):
        blocks = [len(b.strip().splitlines()) for b in re.findall(r"```sh\n(.*?)```", PAGE, re.S)]
        self.assertEqual(blocks, [1, 2, 4, 1])
        for line in ("| до первой программы | 1 | 2 | сложнее |", "| от неё до сайта | 4 | 1 | проще |", "| всего | 5 | 3 | проще |"):
            self.assertIn(line, PAGE)

    def test_it_does_not_claim_what_was_not_measured(self):
        self.assertIn("проще ли YumiScript для людей, пока не проверено", PAGE)


if __name__ == "__main__":
    unittest.main()
