"""A hundred small tasks in YumiScript and in Python (tasks/): both programs print the same, and the counts in docs/TASKS_100.md are those of tasks/compare.py.

Run:  cd tests/beginner && python3 -m unittest -v test_tasks"""
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
sys.path.insert(0, str(HERE / "tasks"))
import compare  # noqa: E402


class Tasks(unittest.TestCase):
    def one(self, n, code):
        with tempfile.TemporaryDirectory(prefix="yumiscript-task-") as tmp:
            ours, python = Path(tmp) / "ours", Path(tmp) / "python"
            ours.mkdir()
            python.mkdir()
            (ours / "main.yus").write_text(code.replace("PORT", "8000"), encoding="utf-8")
            made = subprocess.run([str(SEED), "build", "main.yus", "-o", "main", "--profile=v3"], cwd=ours, capture_output=True, text=True)
            if made.returncode or n >= 95:         # (the sites are built only: their answers are looked at in test_parts.py, test_sites.py and docs/test_course.py)
                return made.returncode, made.stdout + made.stderr, ""
            a = subprocess.run([ours / "main"], cwd=ours, capture_output=True, text=True, timeout=60)
            b = subprocess.run([sys.executable, HERE / "tasks/python" / ("%03d.py" % n)], cwd=python, capture_output=True, text=True, timeout=60)
            return a.returncode or b.returncode, (a.stdout + a.stderr).strip(), (b.stdout + b.stderr).strip().replace("True", "true").replace("False", "false")

    def test_both_print_the_same(self):
        tasks = compare.ours()
        self.assertEqual(sorted(tasks), list(range(1, 101)))
        with ThreadPoolExecutor(4) as pool:
            for n, (code, ours, python) in zip(tasks, pool.map(lambda n: self.one(n, tasks[n][1]), tasks)):
                with self.subTest(task=n, title=tasks[n][0]):
                    self.assertEqual((code, ours), (0, python))

    def test_the_table_is_the_counted_one(self):
        counted = subprocess.run([sys.executable, str(HERE / "tasks/compare.py")], capture_output=True, text=True)
        self.assertEqual(counted.returncode, 0, counted.stderr)
        document = (ROOT / "docs/TASKS_100.md").read_text(encoding="utf-8")
        for line in counted.stdout.splitlines():
            if line.startswith("|"):
                self.assertIn(line, document)


if __name__ == "__main__":
    unittest.main()
