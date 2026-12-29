"""Every operation on every form that the runtime keeps a list, a map or a set in, with every kind of value (scripts/dev/every_list_way.py): a part of the table, the same as in the reference.
The whole table takes about an hour: `python3 scripts/dev/every_list_way.py`."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = Path(os.environ.get("YUMIC", ROOT / "bootstrap" / "yumic-seed"))


@unittest.skipUnless(SEED.is_file(), "NOT MEASURED: no compiler")
class EveryListWay(unittest.TestCase):
    def test_a_part_of_the_table(self):
        for ways in ("any", "known", "more", "more known", "copies"):
            with self.subTest(ways):
                done = subprocess.run([sys.executable, ROOT / "scripts/dev/every_list_way.py", "--quick", "--ways", ways], capture_output=True, text=True, timeout=1700, env=dict(os.environ, YUMI_SEED=str(SEED)))
                self.assertEqual(done.returncode, 0, done.stdout[-4000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
