"""Stage J: the browser-app path (`yumiscript compile --web`) executed in a real headless Chrome.

What exists today (selfhost/cli/webtarget.yus, yumiscript_core/native.py): a standalone HTML page whose script runs the program in a Web Worker and appends every `print` line to a
<pre> element.  The language subset is the checked integer / boolean one (tests/test_cli_web.py lists what is refused).  There is no DOM access, no events and no strings: a program
cannot render a view other than lines of integers and booleans.  This test does what test_cli_web cannot, EXECUTE the generated page: the text the browser shows must equal what the
reference interpreter prints for the same program.

Needs Chrome or Chromium (YUMI_TEST_CHROME or the usual names); without it every test is SKIPPED with that reason (a skip is not a pass).

Run: cd tests && PYTHONPATH=$PWD/.. python3 -W error::ResourceWarning -m unittest test_web_headless -v
"""
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def chrome():
    for name in (os.environ.get("YUMI_TEST_CHROME", ""), "google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name) if name else None
        if found:
            return found
    return None


CHROME = chrome()
PROGRAMS = {
    "bounce": (ROOT / "examples" / "browser" / "bounce.yus").read_text(),
    "loop": "var n = 1\nvar total = 0\nwhile n < 6 {\n    if n == 3 { n = n + 1\n        continue }\n    total = total + n * n\n    print(n * n)\n    n = n + 1\n}\nprint(total > 20 and not (total == 7))\n",
    "big": "let big = 9223372036854775807\nlet t: int = 5\nvar flag = true\nvar i = 0\nwhile i < 3 {\n    if i == 1 { print(-big) } else if i == 2 { print(big - 1) } else { print(flag or false) }\n    i = i + 1\n    if i > 100 { break }\n}\nprint(not flag or i >= t)\nprint(-(i - 5) * 3 + 2)\n",
    "scopes": "var a = 1\nif a == 1 {\n    let a = 2\n    print(a)\n} else {\n    print(0)\n}\nprint(a)\n",
    "compare_bool": "print(true == false)\nprint(true != false)\nprint(1 <= 2)\nprint(2 >= 3)\n",
    "empty": "",
    "many": "var i = 0\nwhile i < 3000 {\n    print(i * i)\n    i = i + 1\n}\n",
    "negative": "print(0 - 7)\nprint(-9223372036854775807 - 1)\n",
}


def page_text(tmp, name, source):
    program = Path(tmp) / (name + ".yus")
    program.write_text(source)
    done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "compile", "--web", str(program)], capture_output=True, text=True, cwd=tmp, timeout=120)
    if done.returncode:
        raise AssertionError("compile --web failed: " + done.stderr)
    page = Path(tmp) / (name + ".html")
    profile = Path(tmp) / ("profile-" + name)
    shown = subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run", "--user-data-dir=" + str(profile),
                            "--virtual-time-budget=8000", "--dump-dom", page.as_uri()], capture_output=True, text=True, timeout=90)
    shutil.rmtree(profile, ignore_errors=True)
    found = re.search(r"<pre>(.*?)</pre>", shown.stdout, re.S)
    if not found:
        raise AssertionError("no <pre> in the dumped page: " + shown.stdout[:300] + shown.stderr[-300:])
    return html.unescape(found.group(1))


@unittest.skipIf(CHROME is None, "no Chrome/Chromium found (set YUMI_TEST_CHROME)")
class HeadlessPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="j_web_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_pages_show_what_the_interpreter_prints(self):
        for name, source in PROGRAMS.items():
            with self.subTest(name):
                program = Path(self.tmp) / ("ref_" + name + ".yus")
                program.write_text(source)
                ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(program)], capture_output=True, text=True, timeout=120)
                self.assertEqual(ref.returncode, 0, ref.stderr)
                # the page shows booleans as JavaScript does ("true"), the interpreter as "true" too; integers are decimal in both
                self.assertEqual(page_text(self.tmp, name, source), ref.stdout)

    def test_integer_overflow_is_reported_in_the_page(self):
        text = page_text(self.tmp, "overflow", "var x = 9223372036854775807\nprint(x - 1)\nprint(x + 1)\nprint(2)\n")
        self.assertTrue(text.startswith("9223372036854775806\n"), text)
        self.assertIn("integer overflow", text)
        self.assertNotIn("\n2\n", text)

    def test_output_limit(self):
        text = page_text(self.tmp, "limit", "var i = 0\nwhile i < 6000 {\n    print(i)\n    i = i + 1\n}\n")
        lines = text.splitlines()
        self.assertEqual(lines[:3], ["0", "1", "2"])
        self.assertEqual(lines[4999], "4999")
        self.assertIn("output limit reached", text)
        self.assertNotIn("5000\n", text.replace("output limit reached", ""))


if __name__ == "__main__":
    unittest.main()
