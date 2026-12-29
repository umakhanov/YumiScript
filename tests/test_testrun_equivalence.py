"""Stage G, testing harness on YumiScript: the YumiScript harness (selfhost/build/testrun.yus + mtest.yus) gives the same verdicts as Python unittest / the Python `yumiscript test`.

  1. twin programs: the same assertions as a Python unittest module and as a native YumiScript test program (mtest) -> the same verdict and the same counts (tests, failures, errors, skipped);
  2. existing Python unittest modules (small ones of this tree) run directly and through `testrun --spec` -> the same verdict, the same "Ran N tests" and skipped count;
  3. existing .yus tests (project templates, tests/test_examples.yus) -> `testrun --yus` and the Python `yumiscript.py test` agree.

Verdict mapping (the one rule where the two harnesses differ on purpose): Python reports a module whose tests are ALL skipped as `OK (skipped=N)`, exit 0; testrun counts it as SKIP (not passed).

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_testrun_equivalence
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import testrun_support as S

ROOT = S.ROOT
MTEST = ROOT / "selfhost" / "build" / "mtest.yus"


def setUpModule():
    S.tools()


def python_verdict(rc, counts):
    ran, failures, errors, skipped = counts
    if rc != 0 or failures or errors:
        return "FAIL"
    if ran > 0 and skipped == ran:
        return "SKIP"
    return "PASS"


# name -> (python unittest body, yumiscript test body (functions + registration), expected verdict, expected counts (ran, failures, errors, skipped))
TWINS = {
    "all_pass": (
        "    def test_sum(self): self.assertEqual(sum([1, 2, 3]), 6)\n    def test_text(self): self.assertEqual('a-b'.split('-'), ['a', 'b'])\n    def test_in(self): self.assertIn(2, [1, 2])\n",
        'fn test_sum() { mt.assert_equal(1 + 2 + 3, 6) }\nfn test_text() { mt.assert_equal(string.split("a-b", "-"), ["a", "b"]) }\nfn test_in() { mt.assert_in(2, [1, 2]) }\n'
        'mt.test("test_sum", test_sum)\nmt.test("test_text", test_text)\nmt.test("test_in", test_in)\n', "PASS", (3, 0, 0, 0)),
    "failure_and_error": (
        "    def test_ok(self): self.assertTrue(True)\n    def test_bad(self): self.assertEqual(1 + 1, 3)\n    def test_boom(self): [1][5]\n",
        'fn test_ok() { mt.assert_true(true) }\nfn test_bad() { mt.assert_equal(1 + 1, 3) }\nfn test_boom() { let xs = [1]\n    print(xs[5]) }\n'
        'mt.test("test_ok", test_ok)\nmt.test("test_bad", test_bad)\nmt.test("test_boom", test_boom)\n', "FAIL", (3, 1, 1, 0)),
    "partly_skipped": (
        "    def test_ok(self): self.assertEqual(2 * 3, 6)\n    @unittest.skip('not here')\n    def test_later(self): self.fail('never runs')\n",
        'fn test_ok() { mt.assert_equal(2 * 3, 6) }\nfn test_later() { mt.skip("not here") }\nmt.test("test_ok", test_ok)\nmt.test("test_later", test_later)\n', "PASS", (2, 0, 0, 1)),
    "all_skipped": (
        "    @unittest.skip('a')\n    def test_a(self): pass\n    @unittest.skip('b')\n    def test_b(self): pass\n",
        'fn test_a() { mt.skip("a") }\nfn test_b() { mt.skip("b") }\nmt.test("test_a", test_a)\nmt.test("test_b", test_b)\n', "SKIP", (2, 0, 0, 2)),
}


class TwinTests(unittest.TestCase):
    def test_native_tests_and_python_unittest_agree(self):
        base = Path(tempfile.mkdtemp(prefix="twin-", dir=S.TOOLS))
        for name, (py_body, yus_body, verdict, counts) in TWINS.items():
            with self.subTest(case=name):
                py = base / ("py_%s.py" % name)
                py.write_text("import unittest\n\n\nclass T(unittest.TestCase):\n" + py_body + "\n\nif __name__ == '__main__':\n    unittest.main()\n")
                mn = base / ("test_%s.yus" % name)
                rel = Path(__import__("os").path.relpath(MTEST, base)).as_posix()
                mn.write_text('import "%s" as mt\nimport std.string as string\nimport std.system as system\n%ssystem.exit(mt.run())\n' % (rel, yus_body))
                ref = subprocess.run([sys.executable, str(py)], capture_output=True, text=True)
                ref_counts = S.inner_counts(ref.stderr)
                self.assertEqual(ref_counts, counts, ref.stderr)
                self.assertEqual(python_verdict(ref.returncode, ref_counts), verdict)
                done = S.testrun(base / ("out_" + name), "--yus", mn)
                summary = (base / ("out_" + name) / "SUMMARY").read_text()
                self.assertEqual(S.verdicts(summary), {"test_" + name: verdict}, summary)
                log = (base / ("out_" + name) / "logs" / ("test_%s.log" % name)).read_text()
                self.assertEqual(S.inner_counts(log), counts, log)
                # the exit status of the runner: a FAIL fails it, a SKIP does not (without --strict) and does with it
                self.assertEqual(done.returncode, 1 if verdict == "FAIL" else 0)
                strict = S.testrun(base / ("outs_" + name), "--yus", mn, "--strict")
                self.assertEqual(strict.returncode, 0 if (verdict == "PASS" and counts[3] == 0) else 1)


    def test_the_protocol_gives_every_test_the_status_of_scripts_test_protocol(self):
        """`testrun --protocol FILE` writes the lines of scripts/test_protocol.py (`STATUS id seconds [reason]`, a `Totals:` line, SKIP is not a pass): for the twin programs the status of
        every single test (PASS, SKIP, FAIL for a failed assertion, ERROR for a test that stops with an error) and the totals are the Python protocol's."""
        import os
        base = Path(tempfile.mkdtemp(prefix="proto-", dir=S.TOOLS))
        pydir, mdir = base / "py", base / "mn"
        pydir.mkdir()
        mdir.mkdir()
        rel = Path(os.path.relpath(MTEST, mdir)).as_posix()
        for name, (py_body, yus_body, verdict, counts) in TWINS.items():
            (pydir / ("test_%s.py" % name)).write_text("import unittest\n\n\nclass T(unittest.TestCase):\n" + py_body)
            (mdir / ("test_%s.yus" % name)).write_text('import "%s" as mt\nimport std.string as string\nimport std.system as system\n%ssystem.exit(mt.run())\n' % (rel, yus_body))
        reference = base / "python-protocol.txt"
        subprocess.run([sys.executable, str(ROOT / "scripts" / "test_protocol.py"), str(reference), "--tests", str(pydir)], capture_output=True, text=True, cwd=ROOT)
        mine = base / "yumiscript-protocol.txt"
        S.testrun(base / "out", "--yus", mdir, "--protocol", mine)

        def rows(path, python):
            found = {}
            for line in path.read_text().splitlines():
                m = re.match(r"^(PASS|SKIP|FAIL|ERROR)\s+(\S+)\s", line)
                if m:
                    ident = m.group(2).split(".")
                    found[(ident[0] if python else ident[-2], ident[-1])] = m.group(1)
            totals = re.search(r"^Totals: (\d+) tests, (\d+) PASS, (\d+) SKIP, (\d+) FAIL, (\d+) ERROR", path.read_text(), re.M).groups()
            return found, totals
        want, want_totals = rows(reference, True)
        got, got_totals = rows(mine, False)
        self.assertEqual(len(want), 10, reference.read_text())
        self.assertEqual(got, want, mine.read_text())
        self.assertEqual(got_totals, want_totals)
        text = mine.read_text()
        self.assertIn("A SKIP is not a pass", text)
        ids = [l.split()[1] for l in text.splitlines() if re.match(r"^(PASS|SKIP|FAIL|ERROR) ", l)]
        self.assertEqual(ids, sorted(ids))
        # a job that reports no single tests is one line with the job's verdict; a timeout is an ERROR line, never a missing one
        spec = base / "spec.json"
        spec.write_text(json.dumps([{"name": "plain_ok", "argv": ["/bin/sh", "-c", "exit 0"]}, {"name": "plain_fail", "argv": ["/bin/sh", "-c", "exit 1"]},
                                    {"name": "plain_slow", "argv": ["/bin/sh", "-c", "sleep 30"], "timeout": 1}, {"name": "plain_skip", "argv": ["/bin/sh", "-c", "exit 77"]}]))
        S.testrun(base / "out2", "--spec", spec, "--protocol", base / "plain.txt")
        plain = {l.split()[1]: l.split()[0] for l in (base / "plain.txt").read_text().splitlines() if re.match(r"^(PASS|SKIP|FAIL|ERROR) ", l)}
        self.assertEqual(plain, {"plain_ok": "PASS", "plain_fail": "FAIL", "plain_slow": "ERROR", "plain_skip": "SKIP"})


# existing, small Python unittest modules of this tree (each runs in about a second)
EXISTING_PY = ["test_decimal", "test_auth_store", "test_database_pool", "test_ai_local", "test_bytecode"]


class ExistingPythonTests(unittest.TestCase):
    def test_python_unittest_modules_directly_and_through_testrun(self):
        base = Path(tempfile.mkdtemp(prefix="expy-", dir=S.TOOLS))
        env = {"PYTHONPATH": "%s:%s" % (ROOT, ROOT / "tests")}
        specs = [{"name": m, "argv": [sys.executable, "-m", "unittest", m], "cwd": str(ROOT / "tests"), "env": env, "timeout": 200} for m in EXISTING_PY]
        (base / "spec.json").write_text(json.dumps(specs))
        done = S.testrun(base / "out", "--spec", base / "spec.json", "--jobs", "2")
        summary = (base / "out" / "SUMMARY").read_text()
        got = S.verdicts(summary)
        self.assertEqual(set(got), set(EXISTING_PY))
        for module in EXISTING_PY:
            with self.subTest(module=module):
                import os
                ref = subprocess.run([sys.executable, "-m", "unittest", module], cwd=ROOT / "tests", capture_output=True, text=True, env=dict(os.environ, **env))
                counts = S.inner_counts(ref.stderr)
                self.assertIsNotNone(counts, ref.stderr)
                self.assertEqual(got[module], python_verdict(ref.returncode, counts), summary)
                self.assertEqual(got[module], "PASS")
                log = (base / "out" / "logs" / (module + ".log")).read_text()
                self.assertEqual(S.inner_counts(log), counts, "the runner saw the same test and skip counts as the direct run")
                self.assertIn("inside: %d tests, %d skipped" % (counts[0], counts[3]), summary)
        self.assertEqual(done.returncode, 0)
        # test_decimal skips 4 tests: reported, not passed
        self.assertIn("inside: 41 tests, 4 skipped", summary)
        self.assertRegex(summary, r"RESULT: PASSED WITH SKIPS")

    def test_a_failing_python_module_fails_in_both(self):
        base = Path(tempfile.mkdtemp(prefix="expyf-", dir=S.TOOLS))
        mod = base / "bad_module.py"
        mod.write_text("import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.assertEqual(1, 2)\n    def test_b(self): pass\n")
        ref = subprocess.run([sys.executable, "-m", "unittest", "bad_module"], cwd=base, capture_output=True, text=True)
        self.assertNotEqual(ref.returncode, 0)
        done = S.testrun(base / "out", "--cmd", "bad", "--", sys.executable, "-m", "unittest", "bad_module", cwd=base)
        self.assertEqual(S.verdicts((base / "out" / "SUMMARY").read_text()), {"bad": "FAIL"})
        self.assertEqual(done.returncode, 1)
        self.assertEqual(S.inner_counts((base / "out" / "logs" / "bad.log").read_text()), S.inner_counts(ref.stderr))


class ExistingYumiScriptTests(unittest.TestCase):
    TEMPLATES = ["notes", "automation", "game", "ai", "telegram", "api"]

    def test_templates_and_examples_agree_with_the_python_yumiscript_test(self):
        base = Path(tempfile.mkdtemp(prefix="exmn-", dir=S.TOOLS))
        places = [ROOT / "yumiscript_core" / "templates" / t / "tests" for t in self.TEMPLATES] + [ROOT / "tests" / "test_examples.yus"]
        for place in places:
            with self.subTest(place=place.relative_to(ROOT).as_posix()):
                ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "test", str(place)], capture_output=True, text=True, cwd=ROOT)
                want = {Path(m.group(2)).stem: m.group(1) for m in re.finditer(r"^(PASS|FAIL) (\S+)", ref.stdout + ref.stderr, re.M)}
                self.assertTrue(want, ref.stdout + ref.stderr)
                out = base / ("out_" + place.parent.name + place.stem)
                done = S.testrun(out, "--yus", place, cwd=ROOT)
                summary = (out / "SUMMARY").read_text()
                got = {name.split(".")[-1]: v for name, v in S.verdicts(summary).items()}
                if "needs the helper yhp-sqlite" in summary:
                    # the reference passes, this machine has no SQLite helper: the runner says SKIP with the reason (never a pass); nothing to compare
                    self.assertEqual(set(got.values()), {"SKIP"})
                    self.skipTest("yhp-sqlite is not installed on this machine (a SKIP, not a pass)")
                self.assertEqual(got, want)
                self.assertEqual(done.returncode, ref.returncode)
        self.assertGreaterEqual(len(places), 6)


if __name__ == "__main__":
    unittest.main()
