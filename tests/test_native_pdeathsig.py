"""Stage G, phase 8: `die_with_parent` option of std.process.spawn (native only): the child gets prctl(PR_SET_PDEATHSIG, SIGKILL) between fork and execve (rt/proc.yus),
so it dies when the program that started it dies, however that program ends.  The reference's std.process.spawn does not know the option ("unknown option"), so this is
tested natively only: the same program with and without the option, a child that survives its parent without the option and one that does not with it.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_pdeathsig
"""
import os
import shutil
import signal
import subprocess
import time
import unittest

from test_native_classes import ClassCase
from test_native_backend import EMPTY_ENV

PROGRAM = 'import std.process as process\nlet child = process.spawn(["%s", "60"], {OPTIONS})\nprint(process.pid(child))\n%s'


def state(pid):
    """The kernel's state letter of a process, or None when it is gone."""
    try:
        with open("/proc/%d/stat" % pid) as handle:
            return handle.read().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return None


def gone(pid, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if state(pid) in (None, "Z"):
            return True
        time.sleep(0.05)
    return False


class DieWithParentTests(ClassCase):
    def child_after_parent_exit(self, name, options, tail=""):
        sleep = shutil.which("sleep")
        if sleep is None:
            self.skipTest("no sleep binary")
        source = self.snippet(PROGRAM.replace("{OPTIONS}", options) % (sleep, tail), name)
        binary = self.build_v3(source, name)
        # stderr goes to a null device: a surviving child holds the inherited stderr pipe open and would keep `run` waiting for its end
        done = subprocess.run([str(binary)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=dict(EMPTY_ENV), timeout=60)
        self.assertEqual(done.returncode, 0)
        return int(done.stdout.split()[0]), done

    def test_child_dies_with_the_parent(self):
        pid, _ = self.child_after_parent_exit("pd_on", '{"die_with_parent": true}')
        self.assertTrue(gone(pid), "the child outlived its parent although die_with_parent was set")

    def test_child_survives_the_parent_without_the_option(self):
        pid, _ = self.child_after_parent_exit("pd_off", '{"die_with_parent": false}')
        try:
            time.sleep(0.5)
            self.assertNotIn(state(pid), (None, "Z"), "the control child died with its parent")
        finally:
            os.kill(pid, signal.SIGKILL)
            self.assertTrue(gone(pid))
        pid, _ = self.child_after_parent_exit("pd_default", "{}")
        try:
            time.sleep(0.5)
            self.assertNotIn(state(pid), (None, "Z"))
        finally:
            os.kill(pid, signal.SIGKILL)

    def test_child_dies_when_the_parent_is_killed(self):
        sleep = shutil.which("sleep")
        if sleep is None:
            self.skipTest("no sleep binary")
        text = 'import std.process as process\nlet child = process.spawn(["%s", "60"], {"die_with_parent": true})\nprint(process.pid(child))\nprocess.wait(child)\n' % sleep
        binary = self.build_v3(self.snippet(text, "pd_kill"), "pd_kill")
        parent = subprocess.Popen([str(binary)], stdout=subprocess.PIPE, text=True, env=dict(EMPTY_ENV))
        pid = int(parent.stdout.readline())
        self.assertNotIn(state(pid), (None, "Z"))
        parent.kill()
        parent.wait()
        self.assertTrue(gone(pid), "the child outlived its killed parent")

    def test_option_must_be_a_bool(self):
        text = 'import std.process as process\ntry { process.spawn(["/bin/true"], {"die_with_parent": 1}) } catch e { print(e) }\n'
        binary = self.build_v3(self.snippet(text, "pd_bad"), "pd_bad")
        done = subprocess.run([str(binary)], capture_output=True, text=True, env=dict(EMPTY_ENV), timeout=60)
        self.assertIn("option 'die_with_parent' must be true or false", done.stdout)


if __name__ == "__main__":
    unittest.main()
