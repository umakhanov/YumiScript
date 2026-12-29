"""The SQLite helper over the library of the system (selfhost/helpers/yhp_sqlite_lib.yus): the same answers as the sqlite3 of Python, and what it does when something is
missing, broken, foreign or killed.

Run:  cd tests/apps && python3 -m unittest -v test_sqlite_library"""
import hashlib
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import appsupport as A

PROGRAM = "tests/apps/yus/sqlite_library.yus"
LIB = "yhp-sqlite-lib"


def children(pid):
    said = subprocess.run(["ps", "-eo", "pid=,ppid=,args="], capture_output=True, text=True).stdout.split("\n")
    return [(int(l.split(None, 2)[0]), l.split(None, 2)[2]) for l in said if len(l.split(None, 2)) == 3 and int(l.split(None, 2)[1]) == pid]


class Library(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shipped = Path(A.helper_dir())
        if not (cls.shipped / LIB).exists():
            raise unittest.SkipTest("NOT MEASURED: no " + LIB)
        said = subprocess.run([str(cls.shipped / LIB)], stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout
        if "library" not in said:
            raise unittest.SkipTest("NOT MEASURED: no libsqlite3.so.0 on this system")
        cls.program = str(A.build(PROGRAM))

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="sqlite_library_")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "YUMI_HELPER_DIR": str(self.shipped)}

    def own_helpers(self, name="own"):
        folder = self.dir / name
        folder.mkdir()
        for n in ("yhp-sqlite", LIB):
            shutil.copy(self.shipped / n, folder / n)
        self.env["YUMI_HELPER_DIR"] = str(folder)
        return folder

    def ask(self, *what, **env):
        done = subprocess.run([self.program, *map(str, what)], env={**self.env, **env}, cwd=self.dir, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return re.sub(r"ERROR \S+?:\d+:\d+: std\.database\.\w+: ", "ERROR ", done.stdout).splitlines()

    def test_the_same_answers_as_python(self):
        script = str(A.ROOT / "scripts/dev/two_sqlite_helpers.py")
        # the same library on both sides, so that no version makes a difference: the Python of the system
        version = subprocess.run(["/usr/bin/python3", "-c", "import sqlite3; print(sqlite3.sqlite_version)"], capture_output=True, text=True).stdout.strip()
        said = subprocess.run([str(self.shipped / LIB)], stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout
        if version not in said:
            self.skipTest("NOT MEASURED: the Python of the system has another SQLite: " + version)
        done = subprocess.run(["/usr/bin/python3", script, "11", "60", str(self.shipped / LIB), "python"], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.stdout, "3600 requests 0 kinds of difference\n", done.stderr[-500:])

    def test_which_way_is_taken(self):
        self.assertEqual(self.ask("way"), ["library"])
        self.assertEqual(self.ask("way", YUMI_SQLITE="/usr/bin/sqlite3"), ["program"])
        # no library, a text instead of one, a library without SQLite: the program does it
        (self.dir / "text.so").write_text("this is no library")
        for name in ("/nowhere/libsqlite3.so", str(self.dir / "text.so"), "libm.so.6"):
            self.assertEqual(self.ask("way", YUMI_SQLITE_LIBRARY=name), ["program"], name)

    def test_a_changed_helper_is_not_started_when_asked_to_look(self):
        folder = self.own_helpers()
        sums = "".join("%s  %s\n" % (hashlib.sha256((folder / n).read_bytes()).hexdigest(), n) for n in ("yhp-sqlite", LIB))
        (folder / "SHA256SUMS").write_text(sums)
        self.assertEqual(self.ask("way", YUMI_HELPER_VERIFY="1"), ["library"])
        with open(folder / LIB, "ab") as f:
            f.write(b"\0")
        said = self.ask("way", YUMI_HELPER_VERIFY="1")
        self.assertIn(LIB + " does not match", said[0])

    def test_a_helper_that_says_nonsense(self):
        folder = self.own_helpers()
        for number, words in enumerate(("echo nonsense", "exit 3", "printf 'HELLO\\tyhp-sqlite\\tYHP9\\tsqlite 3.50\\n'", "printf '\\377\\376\\n'")):
            (folder / LIB).write_text("#!/bin/sh\n" + words + "\n")
            (folder / LIB).chmod(0o755)
            self.assertEqual(self.ask("way", self.dir / ("n%d.db" % number)), ["program"], words)
        # the greeting is right, the answers are not: an error of the call, never a wrong value
        hello = "printf 'HELLO\\tyhp-sqlite\\tYHP1\\tsqlite 3.50.0 (system library)\\n'\nread a\nprintf '1\\tok\\n'\nwhile read a; do %s; done\n"
        for answer in ("printf '1\\trow\\ti1\\n1\\tok\\t1\\n'", "printf 'x\\n'", "printf '2\\tcols\\ta\\n2\\trow'; exit 0", "printf '\\n'"):
            (folder / LIB).write_text("#!/bin/sh\n" + hello % answer)
            said = self.ask("one")
            self.assertTrue(said[0].startswith("ERROR "), (answer, said))

    def test_a_helper_that_is_killed(self):
        p = subprocess.Popen([self.program, "killed"], env=self.env, cwd=self.dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close(), p.stdout.close()))
        said = []
        while True:
            line = p.stdout.readline()
            if not line:
                break
            said.append(re.sub(r"ERROR \S+?:\d+:\d+: std\.database\.\w+: ", "ERROR ", line.rstrip("\n")))
            if line in ("kill it\n", "while it answers\n"):
                if line != "kill it\n":
                    time.sleep(0.3)              # 200 MB are on their way
                mine = [pid for pid, args in children(p.pid) if LIB in args]
                self.assertEqual(len(mine), 1)
                os.kill(mine[0], signal.SIGKILL)
                while Path("/proc/%d/stat" % mine[0]).exists() and Path("/proc/%d/stat" % mine[0]).read_text().rsplit(")", 1)[1].split()[0] != "Z":
                    time.sleep(0.01)
                if line == "kill it\n":           # behind "while it answers" the program reads no line: it may have ended, and the pipe with it
                    p.stdin.write("\n")
                    p.stdin.flush()
        self.assertEqual(p.wait(30), 0)
        self.assertEqual(said, [
            "kill it", "between: 3", "inside a transaction", "kill it",
            "lost: ERROR database error: the SQLite helper process ended during the transaction; the transaction is lost", "rows: 3",
            "while it answers", "answer: ERROR database error: the helper process ended", "rows: 3"])
        with sqlite3.connect(self.dir / "killed.db") as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        db.close()

    def killed_again_and_again(self, name):
        """200 times on one processor that is busy with other work: the system is slow to notice the end of the helper then"""
        cpu = str(max(os.sched_getaffinity(0)))
        busy = [subprocess.Popen(["taskset", "-c", cpu, sys.executable, "-c", "while True: pass"]) for _ in range(2)]
        self.addCleanup(lambda: [(b.kill(), b.wait()) for b in busy])
        p = subprocess.Popen(["taskset", "-c", cpu, self.program, "again", "200"], env=self.env, cwd=self.dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        said, killed = [], 0
        for line in p.stdout:
            said.append(re.sub(r"ERROR \S+?:\d+:\d+: std\.database\.\w+: ", "ERROR ", line.rstrip("\n")))
            if line == "go\n":
                time.sleep(killed % 20 * 0.002)
                for pid in map(int, Path("/proc/%d/task/%d/children" % (p.pid, p.pid)).read_text().split()):
                    try:
                        if name in Path("/proc/%d/cmdline" % pid).read_text().split("\0")[0].split("/"):
                            os.kill(pid, signal.SIGKILL)
                            killed += 1
                    except (FileNotFoundError, ProcessLookupError):
                        pass
        self.assertEqual(p.wait(60), 0)
        self.assertGreaterEqual(killed, 200)
        self.assertEqual({x for x in said if x.startswith("answer: ")} - {"answer: 9000"}, {"answer: ERROR database error: the helper process ended"})
        self.assertEqual([x for x in said if x.startswith("next: ")], ["next: 1"] * 200)
        self.assertEqual(said[-1], "rows: {n: 200, d: 200}")

    def test_the_library_helper_killed_200_times(self):
        self.killed_again_and_again(LIB)

    def test_the_helper_of_the_program_killed_200_times(self):
        if shutil.which("sqlite3", path=self.env["PATH"]) is None:
            self.skipTest("NOT MEASURED: no program sqlite3")
        (self.own_helpers() / LIB).unlink()
        self.killed_again_and_again("yhp-sqlite")

    def test_a_helper_that_is_gone_and_looks_alive(self):
        """what the race looks like, every time: the process is there and takes nothing"""
        folder = self.own_helpers()
        (folder / LIB).unlink()
        (folder / "yhp-sqlite").write_text("""#!%s -I
import os, subprocess, sys, time
p = subprocess.Popen([%r], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
def answer():
    while True:
        line = p.stdout.readline()
        sys.stdout.buffer.write(line); sys.stdout.buffer.flush()
        if line[:5] == b"HELLO" or line.strip().split(b"\\t")[1:2] in ([b"ok"], [b"err"]): return
answer()
while True:
    line = b""
    while not line.endswith(b"\\n"):
        part = os.read(0, 65536)
        if not part: sys.exit(0)
        line += part
    p.stdin.write(line); p.stdin.flush()
    answer()
    if b"SELECT 1" in line and os.path.exists("deaf"):       # not after the statement before it: the next one could stand in the pipe already, and nobody would answer it
        os.close(0); p.kill(); p.wait(); os.remove("deaf"); time.sleep(600)
""" % (sys.executable, str(self.shipped / "yhp-sqlite")))
        lost = "ERROR database error: the SQLite helper process ended during the transaction; the transaction is lost"
        self.assertEqual(self.ask("deaf"), ["short: 1", "long: 1", "query: 2", "lost: " + lost, "rows: 2", "lost at the end: " + lost, "rows: 2"])

    def test_the_store_of_ended_sessions_gets_a_new_helper(self):
        p = subprocess.Popen([self.program, "store"], env=self.env, cwd=self.dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close(), p.stdout.close()))
        said = []
        for line in p.stdout:
            said.append(line)
            if line == "kill it\n":
                for pid, args in children(p.pid):
                    if LIB in args:
                        os.kill(pid, signal.SIGKILL)
                        while Path("/proc/%d/stat" % pid).exists() and Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0] not in "ZX":
                            time.sleep(0.001)
                p.stdin.write("\n")
                p.stdin.flush()
        self.assertEqual((p.wait(30), "".join(said).count("ERROR"), said.count("kill it\n")), (0, 0, 3), said)

    def test_files_that_are_none(self):
        (self.dir / "folder").mkdir()
        (self.dir / "text.db").write_text("no database, but a text that is long enough to be read as the beginning of one, and then some more of it, up to a hundred bytes")
        said = self.ask("open", "folder", "text.db", "file:a.db?mode=ro", "new/b.db")
        self.assertEqual(said, ["ERROR database error SQLITE_CANTOPEN: unable to open database file", "ERROR database error SQLITE_NOTADB: file is not a database", "1", "1"])
        # a name is a name, not an address with settings
        self.assertTrue((self.dir / "file:a.db?mode=ro").is_file())

    def test_sql_reaches_no_files_and_no_libraries(self):
        said = self.ask("reach")
        self.assertEqual(said, ["ERROR database error SQLITE_ERROR: no such function: writefile", "ERROR database error SQLITE_ERROR: no such function: readfile",
                                "ERROR database error SQLITE_ERROR: not authorized", "ERROR database error SQLITE_ERROR: the query contains a null character",
                                "ERROR database error SQLITE_ERROR: the query contains a null character"])
        self.assertFalse((self.dir / "written").exists())

    def test_a_new_column_is_seen_by_a_kept_statement(self):
        self.assertEqual(self.ask("column"), ["{a: 1}", "{a: 1, b: new}"])

    def test_not_enough_memory(self):
        # the limit holds for the helper only: a value is refused, the next query is answered
        folder = self.own_helpers()
        (folder / LIB).rename(folder / "real")
        (folder / LIB).write_text("#!/bin/sh\nulimit -v 150000\nexec '%s'\n" % (folder / "real"))
        (folder / LIB).chmod(0o755)
        said = self.ask("memory")
        self.assertEqual(said[0], "library")
        self.assertRegex(said[1], "^ERROR database error( SQLITE_NOMEM)?: .*(out of memory|helper process ended)")
        self.assertEqual(said[2], "after: 1")


if __name__ == "__main__":
    unittest.main()
