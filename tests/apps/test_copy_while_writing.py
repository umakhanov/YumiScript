"""A copy of a SQLite file while a program writes into it, and the way back beside what a killed program left (docs: DEPLOYMENT.md, section 6).
Run:  cd tests/apps && python3 -m unittest -v test_copy_while_writing"""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import appsupport as A

PROGRAM = """
let mode = cli.args()[0]
if mode == "write" {
    let db = database.open("w.sqlite")
    database.model(db, "a", {"n": "int"})
    database.model(db, "b", {"n": "int"})
    print("ready")
    while true { database.atomic(db, fn(tx) { database.insert(tx, "a", {"n": 1}); database.insert(tx, "b", {"n": 1}) }) }
}
if mode == "copy" { database.backup("w.sqlite", cli.args()[1]) }
if mode == "back" { database.restore("w.sqlite", cli.args()[1], replace = true) }
if mode == "look" {
    let db = database.open(cli.args()[1])
    print(database.query(db, "PRAGMA integrity_check")[0]["integrity_check"], database.count(db, "a"), database.count(db, "b"))
}
"""


class Copy(unittest.TestCase):
    def test_a_copy_is_whole_and_comes_back(self):
        folder = Path(tempfile.mkdtemp(prefix="yumiscript-copy-"))
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "p.yus").write_text(PROGRAM)
        done = subprocess.run(A.compiler_command(folder / "p.yus", folder / "p"), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        env = {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(A.helper_dir())}

        def do(*words):
            r = subprocess.run([folder / "p", *words], cwd=folder, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            return r.stdout.split()

        def writer():
            p = subprocess.Popen([folder / "p", "write"], cwd=folder, env=env, stdout=subprocess.PIPE, text=True)
            self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
            p.stdout.readline()
            time.sleep(0.5)
            return p
        p, last = writer(), 0
        for n in range(6):
            do("copy", f"c{n}.sqlite")
            whole, a, b = do("look", f"c{n}.sqlite")
            self.assertEqual((whole, a), ("ok", b), "both or none of a transaction")
            self.assertGreaterEqual(int(a), last)
            last = int(a)
        time.sleep(0.5)
        p.kill()
        p.wait()
        self.assertTrue((folder / "w.sqlite-wal").exists(), "a killed program leaves it, and a plain cp would be written over from it")
        do("back", "c0.sqlite")
        self.assertEqual(do("look", "w.sqlite"), do("look", "c0.sqlite"))


if __name__ == "__main__":
    unittest.main()
