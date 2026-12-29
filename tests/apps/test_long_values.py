"""Values of many kilobytes in a database, both ways of SQLite.  A row of more than 64 KB could be written and not read, and every later query of that connection
answered with an error too ("out of step"); the same held for a bot that got more than 4 MB of updates at once.

Run:  cd tests/apps && python3 -m unittest -v test_long_values"""
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import appsupport as A
from fake_telegram import FakeTelegram

sys.path.insert(0, str(A.ROOT / "tests"))
import native_cli  # noqa: E402

PROGRAM = "tests/apps/yus/long_values.yus"
ROW = "database error SQLITE_TOOBIG: a row of the answer is larger than 64 MB (a BLOB counts twice): ask for fewer columns, or for parts with substr()"
VALUE = "database error SQLITE_TOOBIG: a value is larger than SQLite in YumiScript keeps: a text up to 67 million bytes, a BLOB up to 33.5 million; keep it in a file and its name in the database"
BOT = '''import std.telegram as tg
var seen = 0
fn got(ctx) {
    seen += 1
    if ctx["text"].starts("last") {
        print("seen", seen)
        tg.stop(ctx["bot"])
    }
}
let b = tg.bot("%s", "%s", null, null)
tg.text(b, got)
tg.run(b, 1)
'''


class LongValues(unittest.TestCase):
    HELPERS = None

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="long_values_")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.db = self.dir / "long.db"
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "TMPDIR": str(self.dir), "YUMI_HELPER_DIR": str(A.helper_dir())}

    def ask(self, *what, run=False):
        command = [*native_cli.native(), "run", str(A.ROOT / PROGRAM)] if run else [str(A.build(PROGRAM))]
        done = subprocess.run([*command, str(self.db), *map(str, what)], env=self.env, cwd=self.dir, capture_output=True, text=True, timeout=300)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        # the place in the program is not what is asked here
        return [re.sub(r"(ERROR |not read: )\S+?:\d+:\d+: std\.database\.\w+: ", r"\1", line) for line in done.stdout.splitlines()]

    def sizes(self, *sizes, run=False):
        said = self.ask("sizes", *sizes, run=run)
        self.assertEqual(said, [f"{kind} {n}: true" for n in sizes for kind in ("text", "lines", "russian", "blob")] + ["text with 0: true"])

    def test_around_the_old_limits(self):
        self.sizes(16384, 32760, 32768, 32776, 65528, 65536, 65544, 131072, 1000000)

    def test_yumiscript_run(self):
        self.sizes(32768, 65536, 1000000, run=True)

    def test_twenty_megabytes(self):
        self.sizes(20000000)

    def test_many_middling_columns(self):
        self.assertEqual(self.ask("wide", 100000, 30), ["wide: 3000000", "after: 1"])
        self.assertEqual(self.ask("wide", 700000, 100), ["wide: ERROR " + ROW, "after: 1"])

    def test_the_limit_and_one_more(self):
        self.assertEqual(self.ask("limit"), [
            "largest text: true", "text +1: ERROR " + VALUE, "after: 1", "russian +1: ERROR " + VALUE, "row + 1: ERROR " + ROW, "after: 1", "kept: [{n: 40000000, part: yyy}]",
            "whole row: ERROR " + ROW, "after: 1", "one column: 40000000"])
        # Python reads what was written
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT a = ?, b = ? FROM t", ("x" * 40000000, "y" * 40000000)).fetchall(), [(1, 1)])
        db.close()

    def test_inside_a_transaction(self):
        self.assertEqual(self.ask("atomic"), ["refused", "caught inside: done", "rows: [kept, first, second]", "not read: " + ROW, "not read inside: null", "rows: [kept, first, second, third, fourth]"])

    def test_two_tasks(self):
        self.assertEqual(self.ask("tasks"), ["tasks: [6, 6]"])

    def test_a_list(self):
        self.assertEqual(self.ask("list"), ["inserted: 6", "same: true", "too large: ERROR " + VALUE, "count: [{n: 6}]"])

    def test_a_bot_with_megabytes_of_updates(self):
        fake = FakeTelegram()
        self.addCleanup(fake.close)
        for k in range(12):
            fake.push_text(5, ("last" if k == 11 else "long") + "я" * 100000)       # 600 KB each on the way: more than 4 MB together
        source = self.dir / "bot.yus"
        source.write_text(BOT % (fake.token, fake.base))
        done = subprocess.run([*native_cli.native(), "run", str(source)], env=self.env, cwd=self.dir, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (0, "seen 12\n"), done.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
