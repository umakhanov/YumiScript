"""Stage G, round 19: concurrent `deploy` is serialised, and the tools leave no stray processes or files behind (after SIGTERM, SIGINT, SIGKILL and after failures).

  selfhost/ypm/lock.yus   a lock directory taken with an atomic rename, owner "pid starttime nonce", stale-lock recovery (dead pid, reused pid)
  selfhost/cli/yumiscript.yus temporary files yumiscript-PID-RANDOM.*: removed on SIGTERM/SIGINT/exit, swept by the next run after SIGKILL
  selfhost/build/testrun.yus  jobs (and the native executables they run) die with the runner

All tools are built from this tree by the seed (through a stage compiler).  Processes are looked for by SESSION (each command runs in its own), never by name.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_hygiene_yumiscript
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
TOOLS = None


def build(compiler, source, output):
    done = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def setUpModule():
    global _tmp, TOOLS
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-hygiene-")
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
    build(stage, ROOT / "selfhost" / "vm" / "yumiscript_vm.yus", TOOLS / "yumiscript-vm")
    build(stage, ROOT / "selfhost" / "ypm" / "main.yus", TOOLS / "yumiscript-ypm")
    build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", TOOLS / "yumiscript")
    build(stage, ROOT / "selfhost" / "build" / "testrun.yus", TOOLS / "testrun")


def tearDownModule():
    _tmp.cleanup()


def environment(tmpdir, **extra):
    env = {"PATH": "/usr/bin:/bin", "TMPDIR": str(tmpdir), "YUMI_HOME": str(TOOLS), "YUMI_YPM": str(TOOLS / "yumiscript-ypm"), "YUMI_VM": str(TOOLS / "yumiscript-vm"),
           "YUMI_YUMIC": str(TOOLS / "yumic")}
    env.update(extra)
    return env


def session_members(sid):
    out = subprocess.run(["ps", "-e", "-o", "pid=,sid=,stat=,args="], capture_output=True, text=True).stdout
    members = []
    for line in out.splitlines():
        fields = line.split(None, 3)
        if len(fields) >= 3 and fields[1] == str(sid) and not fields[2].startswith("Z"):  # a zombie is a dead process nobody has collected yet
            members.append(line.strip())
    return members


def starttime(pid):
    stat = Path("/proc/%d/stat" % pid).read_text()
    return stat.rsplit(") ", 1)[1].split()[19]


class DeployLockTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="dl-", dir=_tmp.name))
        self.dest = self.base / "dest"
        self.tmp = self.base / "tmp"
        self.tmp.mkdir()
        self.procs = []
        self.addCleanup(self.close_pipes)

    def close_pipes(self):
        for p in self.procs:
            for pipe in (p.stdout, p.stderr):
                if pipe is not None:
                    pipe.close()

    def project(self, name, body="print(1)\n"):
        project = self.base / name
        (project / "src").mkdir(parents=True)
        (project / "yumiscript.toml").write_text('[package]\nname = "%s"\nversion = "1.0.0"\nentry = "src/main.yus"\n' % name)
        (project / "src" / "main.yus").write_text(body)
        return project

    def deploy(self, project, *extra_env, wait=None, command="deploy"):
        env = environment(self.tmp)
        if wait is not None:
            env["YUMI_LOCK_WAIT"] = str(wait)
        p = subprocess.Popen([str(TOOLS / "yumiscript"), command, "--to", str(self.dest)], cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        self.procs.append(p)
        return p

    def leftovers(self):
        return sorted(p.name for p in self.dest.iterdir() if p.name not in ("releases", "selection.json", "write.lock"))

    def plant_lock(self, pid, start, since=None):
        lock = self.dest / "write.lock.d"
        lock.mkdir(parents=True)
        (lock / "owner").write_text("%s %s deadbeef0000\n%d\n" % (pid, start, int(since or time.time())))
        return lock

    def test_parallel_deploys_of_one_project_all_succeed_and_leave_one_clean_release(self):
        project = self.project("same")
        procs = [self.deploy(project) for _ in range(10)]
        results = [(p.wait(120), p.stdout.read(), p.stderr.read()) for p in procs]
        self.assertEqual([r[0] for r in results], [0] * 10, results)
        self.assertTrue(all(r[1].startswith("Selected ") for r in results))
        self.assertEqual(len(list((self.dest / "releases").iterdir())), 1)
        self.assertEqual(self.leftovers(), [])
        selection = json.loads((self.dest / "selection.json").read_text())
        self.assertEqual(selection["previous"], None)

    def test_parallel_deploys_of_different_projects_leave_a_consistent_selection(self):
        projects = [self.project("p%d" % i, "print(%d)\n" % i) for i in range(6)]
        procs = [self.deploy(p) for p in projects]
        results = [(p.wait(180), p.stdout.read(), p.stderr.read()) for p in procs]
        self.assertEqual([r[0] for r in results], [0] * 6, results)
        releases = sorted(p.name for p in (self.dest / "releases").iterdir())
        self.assertEqual(len(releases), 6)
        selection = json.loads((self.dest / "selection.json").read_text())
        self.assertIn(selection["current"], releases)
        self.assertIn(selection["previous"], releases)
        self.assertNotEqual(selection["current"], selection["previous"])
        self.assertEqual(self.leftovers(), [])
        # the selected snapshot verifies and its entry file runs
        entry = subprocess.run([str(TOOLS / "yumiscript-ypm"), "release-entry", str(self.dest)], capture_output=True, text=True, env=environment(self.tmp))
        self.assertEqual(entry.returncode, 0, entry.stderr)
        # the serialised order: `Selected X` printed by each deploy are six different revisions
        self.assertEqual(len({r[1] for r in results}), 6)

    def test_a_live_owner_holds_the_lock_and_the_message_names_it(self):
        sleeper = subprocess.Popen(["sleep", "60"], start_new_session=True)
        try:
            lock = self.plant_lock(sleeper.pid, starttime(sleeper.pid))
            project = self.project("held")
            began = time.time()
            p = self.deploy(project, wait=1)
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 1, (out, err))
            self.assertIn("is locked by %d " % sleeper.pid, err)
            self.assertGreaterEqual(time.time() - began, 1)
            self.assertTrue(lock.is_dir(), "a live owner's lock is never broken")
            self.assertFalse((self.dest / "selection.json").exists())
            # rollback waits for it as well
            r = self.deploy(project, wait=1, command="rollback")
            out, err = r.communicate(timeout=60)
            self.assertEqual(r.returncode, 1, (out, err))
            self.assertIn("is locked by", err)
            # released: the deploy goes through
            shutil.rmtree(lock)
            p = self.deploy(project, wait=5)
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, (out, err))
            self.assertFalse((self.dest / "write.lock.d").exists())
        finally:
            sleeper.kill()
            sleeper.wait()

    def test_a_waiting_deploy_proceeds_as_soon_as_the_owner_lets_go(self):
        sleeper = subprocess.Popen(["sleep", "60"], start_new_session=True)
        try:
            lock = self.plant_lock(sleeper.pid, starttime(sleeper.pid))
            p = self.deploy(self.project("waiter"), wait=30)
            time.sleep(1.5)
            self.assertIsNone(p.poll(), "it waits while the owner lives")
            shutil.rmtree(lock)
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, (out, err))
        finally:
            sleeper.kill()
            sleeper.wait()

    def test_a_lock_of_a_dead_process_is_recovered(self):
        dead = subprocess.Popen(["true"])
        dead.wait()
        self.plant_lock(dead.pid, "12345")
        p = self.deploy(self.project("stale"), wait=10)
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, (out, err))
        self.assertFalse((self.dest / "write.lock.d").exists())
        self.assertEqual(self.leftovers(), [])

    def test_a_reused_pid_is_recognised_by_its_start_time(self):
        # our own pid is alive, but this lock was taken by a process that started at another time
        self.plant_lock(os.getpid(), str(int(starttime(os.getpid())) + 99999))
        p = self.deploy(self.project("reused"), wait=10)
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, (out, err))
        self.assertFalse((self.dest / "write.lock.d").exists())

    def test_concurrent_breakers_of_one_stale_lock_do_not_break_a_new_lock(self):
        dead = subprocess.Popen(["true"])
        dead.wait()
        self.plant_lock(dead.pid, "1")
        projects = [self.project("b%d" % i, "print(%d)\n" % i) for i in range(6)]
        procs = [self.deploy(p, wait=60) for p in projects]
        results = [(p.wait(180), p.stderr.read()) for p in procs]
        self.assertEqual([r[0] for r in results], [0] * 6, results)
        self.assertEqual(len(list((self.dest / "releases").iterdir())), 6)
        self.assertEqual(self.leftovers(), [])

    def test_leftovers_of_killed_deployments_are_swept(self):
        (self.dest / "releases" / "tmpdead0001" / "snapshot").mkdir(parents=True)
        (self.dest / "releases" / "tmpdead0001" / "snapshot" / "x").write_text("x")
        old = self.dest / ".lock-old000000"
        old.mkdir()
        (old / "owner").write_text("0 0 x\n1\n")
        os.utime(old, (time.time() - 3600, time.time() - 3600))
        fresh = self.dest / ".lock-fresh0000"
        fresh.mkdir()
        (self.dest / ".stale-half000000").mkdir()
        p = self.deploy(self.project("sweep"))
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, (out, err))
        self.assertFalse((self.dest / "releases" / "tmpdead0001").exists())
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists(), "a scratch directory younger than a minute may be a deployment in progress")
        self.assertFalse((self.dest / ".stale-half000000").exists())

    def test_a_failed_deployment_releases_the_lock(self):
        project = self.project("broken", "let = 1\n")
        p = self.deploy(project)
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 1, (out, err))
        self.assertFalse((self.dest / "write.lock.d").exists())
        good = self.deploy(self.project("good"))
        self.assertEqual(good.wait(60), 0)

    def test_a_killed_deployment_does_not_block_the_next_one(self):
        # kill -9 deploys at many moments; whichever held the lock, the next deploy gets through and the tree is clean afterwards
        project = self.project("killed", "print(1)\n" * 2000)
        for delay in (0.0, 0.02, 0.05, 0.1, 0.2, 0.4):
            p = self.deploy(project, wait=30)
            time.sleep(delay)
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
        (self.dest / "tmpab12cd_9").write_text("{")            # what a deployment leaves that dies while it writes selection.json
        ok = self.deploy(project, wait=30)
        out, err = ok.communicate(timeout=120)
        self.assertEqual(ok.returncode, 0, (out, err))
        self.assertFalse((self.dest / "write.lock.d").exists())
        self.assertEqual([n for n in self.leftovers() if not n.startswith(".lock-")], [])
        self.assertEqual([n.name for n in (self.dest / "releases").iterdir() if n.name.startswith("tmp")], [])


def _default_sigint():
    # a test runner started in the background by a non-interactive shell ("cmd &") inherits SIGINT as ignored, and an ignored signal stays ignored in the child;
    # the test needs the default action, as a user pressing Ctrl-C has it
    signal.signal(signal.SIGINT, signal.SIG_DFL)


class ProcessAndTempHygieneTests(unittest.TestCase):
    LOOP = 'import std.time as time\nprint("started")\nwhile true { time.sleep(0.05) }\n'

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="hy-", dir=_tmp.name))
        self.tmp = self.base / "tmp"
        self.tmp.mkdir()
        (self.base / "loop.yus").write_text(self.LOOP)
        self.started = []

    def tearDown(self):
        for p in self.started:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
            if p.stdout is not None:
                p.stdout.close()

    def start(self, argv, **kw):
        p = subprocess.Popen([str(a) for a in argv], cwd=self.base, env=environment(self.tmp, **kw), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True, preexec_fn=_default_sigint)
        self.started.append(p)
        return p

    def wait_started(self, p):
        deadline = time.time() + 30
        line = ""
        while time.time() < deadline and not line:
            line = p.stdout.readline()
        return line

    def temp_names(self):
        return sorted(x.name for x in self.tmp.iterdir())

    def test_yumiscript_run_cleans_up_on_sigterm_and_sigint(self):
        for sig, where in ((signal.SIGTERM, "files"), (signal.SIGINT, "files"), (signal.SIGTERM, "memory"), (signal.SIGINT, "memory")):
            p = self.start([TOOLS / "yumiscript", "run", "--vm", "loop.yus"], YUMI_SCRATCH=where)
            self.assertEqual(self.wait_started(p).strip(), "started")
            self.assertEqual(len(self.temp_names()), 1 if where == "files" else 0, "the folder with the bytecode exists while the program runs")
            p.send_signal(sig)
            p.wait(30)
            time.sleep(0.5)
            self.assertEqual(self.temp_names(), [], sig.name)
            self.assertEqual(session_members(p.pid), [], sig.name)

    def test_sigkill_leaves_no_process_and_the_next_run_sweeps_the_file(self):
        p = self.start([TOOLS / "yumiscript", "run", "--vm", "loop.yus"], YUMI_SCRATCH="files")
        self.assertEqual(self.wait_started(p).strip(), "started")
        p.kill()
        p.wait(30)
        time.sleep(0.5)
        self.assertEqual(session_members(p.pid), [], "die_with_parent: the VM is gone with its parent")
        left = self.temp_names()
        self.assertEqual(len(left), 1)  # a folder nobody could remove
        self.assertRegex(left[0], r"^yumiscript-%d-[0-9a-f]{16}\.run$" % p.pid)
        # young: kept (its owner may be a process we cannot see); old and with a dead pid: swept by the next command, kept when the pid lives
        live = self.tmp / ("yumiscript-%d-aaaaaaaaaaaaaaaa.ybc" % os.getpid())
        live.write_text("x")
        old = time.time() - 3600
        os.utime(live, (old, old))
        done = subprocess.run([str(TOOLS / "yumiscript"), "run", str(self.base / "hello.yus")], cwd=self.base, env=environment(self.tmp), capture_output=True, text=True)
        (self.base / "hello.yus").write_text('print("hi")\n')
        self.assertIn(left[0], self.temp_names(), "younger than a minute: kept")
        os.utime(self.tmp / left[0], (old, old))
        done = subprocess.run([str(TOOLS / "yumiscript"), "run", str(self.base / "hello.yus")], cwd=self.base, env=environment(self.tmp), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.temp_names(), [live.name], "the dead owner's file is swept, the live owner's is not")

    def test_failures_leave_nothing_behind(self):
        (self.base / "syntax.yus").write_text("let = 1\n")
        (self.base / "boom.yus").write_text("let xs = [1]\nprint(xs[5])\n")
        project = self.base / "proj"
        (project / "tests").mkdir(parents=True)
        (project / "yumiscript.toml").write_text('[package]\nname = "proj"\nversion = "1.0.0"\nentry = "src/main.yus"\n')
        (project / "tests" / "test_bad.yus").write_text("import std.testing as test\ntest.equal(1, 2)\n")
        (project / "tests" / "test_csv.yus").write_text('import std.csv as csv\nimport std.testing as test\ntest.equal(len(csv.parse("a,1")), 2)\n')
        commands = [["run", "syntax.yus"], ["run", "boom.yus"], ["run", "missing.yus"], ["check", "syntax.yus"], ["build", "syntax.yus", "-o", "x"], ["compile", "syntax.yus"],
                    ["test", str(project / "tests")], ["run", "--help"]]
        for argv in commands:
            before = self.temp_names()
            done = subprocess.run([str(TOOLS / "yumiscript")] + argv, cwd=self.base, env=environment(self.tmp), capture_output=True, text=True, timeout=300)
            self.assertEqual(self.temp_names(), before, (argv, done.stdout, done.stderr))

    def test_testrun_dies_with_its_children_even_on_sigkill(self):
        specs = self.base / "spec.json"
        specs.write_text(json.dumps([{"name": "sleeper%d" % i, "argv": ["sleep", "120"]} for i in range(3)]))
        (self.base / "csv_loop.yus").write_text('import std.csv as csv\nimport std.time as time\nprint(len(csv.parse("a,1")))\nwhile true { time.sleep(0.05) }\n')
        # a native job (std.csv is refused by the VM path): the executable it runs must die too
        yus = self.base / "tests"
        yus.mkdir()
        (yus / "test_csv_loop.yus").write_text((self.base / "csv_loop.yus").read_text())
        p = self.start([TOOLS / "testrun", "--yumiscript", TOOLS / "yumiscript", "--out", self.base / "out", "--spec", specs, "--yus", yus, "--jobs", "4"])
        deadline = time.time() + 60
        while time.time() < deadline and len(session_members(p.pid)) < 5:
            time.sleep(0.2)
        members = session_members(p.pid)
        self.assertGreaterEqual(len(members), 5, members)
        self.assertTrue(any("native/" in m for m in members), "the native executable runs as a job: %s" % members)
        p.kill()
        p.wait(30)
        time.sleep(1)
        self.assertEqual(session_members(p.pid), [])

    def test_testrun_leaves_nothing_in_the_temporary_directory(self):
        tests = self.base / "tests"
        tests.mkdir()
        (tests / "test_a.yus").write_text("print(1)\n")
        (tests / "test_b.yus").write_text("import std.testing as test\ntest.equal(1, 2)\n")
        (tests / "test_c.yus").write_text('import std.csv as csv\nprint(len(csv.parse("a,1")))\n')
        done = subprocess.run([str(TOOLS / "testrun"), "--yumiscript", str(TOOLS / "yumiscript"), "--out", str(self.base / "out"), "--yus", str(tests)], cwd=self.base, env=environment(self.tmp),
                              capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(self.temp_names(), [])
        self.assertEqual(sorted(p.name for p in (self.base / "out").iterdir()), ["SUMMARY", "logs", "native"])


if __name__ == "__main__":
    unittest.main()
