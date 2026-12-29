"""docs/FROM_JAVASCRIPT.md, FROM_CSHARP.md, FROM_CPP.md: both programs of every pair are run and print the text below them.

Wants node, g++ or clang++, and dotnet 10 (YUMI_TEST_NODE, YUMI_TEST_CXX, YUMI_TEST_DOTNET name them); a language that is not here is NOT MEASURED, the YumiScript side always is.
Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest -v test_from_other_languages"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

PAIR = re.compile(r"(?ms)^## (\d+)\. ([^\n]*)\n(?:(?!^## ).)*?```(javascript|csharp|cpp)\n(.*?)```\n\n```yumiscript\n(.*?)```\n\n```text\n(.*?)```")
NODE = os.environ.get("YUMI_TEST_NODE") or shutil.which("node")
CXX = os.environ.get("YUMI_TEST_CXX") or shutil.which("g++") or shutil.which("clang++")
DOTNET = os.environ.get("YUMI_TEST_DOTNET") or shutil.which("dotnet")


class Pages(unittest.TestCase):
    def pairs(self, page):
        text = (ROOT / "docs" / page).read_text(encoding="utf-8")
        found = PAIR.findall(text)
        self.assertEqual([int(p[0]) for p in found], list(range(1, len(re.findall(r"(?m)^## \d+\. ", text)) + 1)))
        self.assertGreaterEqual(len(found), 9)
        self.assertLess(len(text.split("\n")), 330, "one page")
        return found

    def run_pairs(self, page, other):
        with tempfile.TemporaryDirectory(prefix="from_") as folder:
            for number, title, _, theirs, ours, wanted in self.pairs(page):
                with self.subTest(pair=number + ". " + title):
                    (Path(folder) / "a.yus").write_text(ours, encoding="utf-8")
                    done = subprocess.run([*native_cli.native(), "run", "a.yus"], cwd=folder, capture_output=True, text=True, timeout=60)
                    self.assertEqual((done.stdout, done.stderr), (wanted, ""), "YumiScript")
                    if other:
                        self.assertEqual(other(Path(folder), theirs), wanted, "the other language")
        if not other:
            self.skipTest("NOT MEASURED: the other language is not on this computer; the YumiScript programs are right")

    @staticmethod
    def output(*command, **more):
        done = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=200, **more)
        return done.stdout if done.returncode == 0 else done.stdout + done.stderr

    def test_javascript(self):
        def other(folder, text):
            (folder / "a.js").write_text(text, encoding="utf-8")
            return self.output(NODE, "a.js", cwd=folder)
        self.run_pairs("FROM_JAVASCRIPT.md", other if NODE else None)

    def test_cpp(self):
        def other(folder, text):
            (folder / "a.cpp").write_text(text, encoding="utf-8")
            said = self.output(CXX, "-std=c++20", "a.cpp", "-o", "a", cwd=folder)
            return said + self.output("./a", cwd=folder)
        self.run_pairs("FROM_CPP.md", other if CXX else None)

    def test_csharp(self):
        def other(folder, text):
            (folder / "a.cs").write_text(text, encoding="utf-8")
            return self.output(DOTNET, "run", "a.cs", cwd=folder, env={"PATH": "/usr/bin:/bin", "HOME": str(folder), "DOTNET_ROOT": str(Path(DOTNET).parent), "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1",
                                                                      "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1", "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1"})
        self.run_pairs("FROM_CSHARP.md", other if DOTNET else None)


if __name__ == "__main__":
    unittest.main()
