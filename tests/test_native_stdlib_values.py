"""Stage G (test harness on YumiScript): tests/g2_programs/test_stdlib_values.yus is a port of tests/test_stdlib.py::ValueTests to selfhost/build/mtest.yus and runs natively.

Equivalence of verdicts: the Python unittest of the same name and the YumiScript test must both pass, name by name; every YumiScript test has a Python counterpart; the list of Python
tests that are NOT ported is fixed here with its reason (a test cannot disappear from the port without this file changing).  A YumiScript test that is skipped is reported, not
counted as a pass.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_stdlib_values
"""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
PROGRAM = ROOT / "tests" / "g2_programs" / "test_stdlib_values.yus"

NOT_PORTED = {
    "test_random": "the native compiler refuses std.random (no native module)",
    "test_network": "the native compiler refuses std.network (no native module)",
    "test_statistics": "the native compiler refuses std.statistics (no native module)",
    "test_compression": "no native std.compression (deflate.yus / gzip.yus are build-tool libraries)",
    "test_xml": "not in this slice",
    "test_datetime": "not in this slice",
    "test_cli": "not in this slice",
    "test_registry": "counts the Python module table",
}


def python_value_tests():
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    import test_stdlib
    # the value tests, plus test_system of HostTests (a pure function of the process: no temporary files, ported with them)
    return [n for n in dir(test_stdlib.ValueTests) if n.startswith("test_")] + ["test_system"], test_stdlib


def python_case(module, name):
    return (module.HostTests if name == "test_system" else module.ValueTests)(name)


class PortedStdlibValueTests(unittest.TestCase):
    def test_verdicts_equal_the_python_tests_name_by_name(self):
        names, module = python_value_tests()
        with tempfile.TemporaryDirectory(prefix="yumiscript-stdvalues-") as tmp:
            exe = Path(tmp) / "t"
            done = subprocess.run([str(SEED), "build", str(PROGRAM), "-o", str(exe), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        results = dict(re.findall(r"^(test_\w+) \.\.\. (\S+)", run.stdout, flags=re.M))
        self.assertTrue(results, run.stdout)
        self.assertRegex(run.stdout, r"Ran %d tests" % len(results))
        self.assertTrue(re.search(r"^OK$", run.stdout, flags=re.M), run.stdout)
        for name, verdict in results.items():
            self.assertEqual(verdict, "ok", name + ": " + run.stdout)
            self.assertIn(name, names, "every YumiScript test has a Python counterpart")
        # the Python side: the same tests, run by unittest, pass
        suite = unittest.TestSuite(python_case(module, n) for n in results)
        outcome = unittest.TextTestRunner(stream=open("/dev/null", "w"), verbosity=0).run(suite)
        self.assertTrue(outcome.wasSuccessful(), outcome.failures + outcome.errors)
        self.assertEqual(outcome.testsRun, len(results))
        # nothing silently dropped
        self.assertEqual(sorted(set(names) - set(results)), sorted(NOT_PORTED), "ported + not ported = the Python ValueTests and test_system")
        print("\n[stdlib values port] %d of %d Python tests ported, all equal verdicts (ok); not ported: %s" % (len(results), len(names), ", ".join(sorted(NOT_PORTED))))


if __name__ == "__main__":
    unittest.main()
