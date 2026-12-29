#!/usr/bin/env python3
"""Record the Python reference's answers of the `same()` cases of native differential test methods, for tests/g2_programs/test_same_outputs_dynamic.yus
(devtools: needed only to TAKE the recording, never shipped).  G.3.

usage: record_same_outputs.py -o tests/manifests/oracle_methods/same_outputs.json METHOD_ID [...]

`same(text, name, stress, status)` (tests/test_native_closures.py ClosureCase, and ClassCase which adds the --no-opt build) writes a program, runs it on the reference
(`yumiscript.py run`) and compares the native build (normal and GC stress, and --no-opt for ClassCase) with it: standard output, exit status and the first line of standard
error, full texts with the reference's `FILE:LINE:COL: ` positions (same_text).  The methods run with same() replaced by its reference half (the native half is the replay): every same() call is observed: the program text, the reference's standard
output (positions kept), exit status and first error line.  The test's temporary directory is written {TMP} (the replay puts its own directory there).  A method is recorded only when
it passed and made at least one same() call; its other assertions are about the returned reference result (the replay requires the identical native output, so
they hold).  Only methods whose body is same() calls and assertions on their results may be registered (checked by hand: see the YumiScript test's header).
"""
import argparse
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("names", nargs="+")
    args = ap.parse_args()
    import test_native_closures as closures
    from test_native_v3 import first_line, same_text
    from test_native_backend import run_reference
    original = closures.ClosureCase.same
    current = {"test": None}
    cases = {}

    def same(self, text, name, stress=(None, 3), status=0):
        source = self.snippet(text, name)
        reference = run_reference(source)
        tmp = str(self.tmp)
        import test_native_classes
        cases.setdefault(current["test"], []).append({"name": name, "text": text.replace(tmp, "{TMP}"), "status": status,
                                                      "stdout": same_text(reference.stdout).replace(tmp, "{TMP}"), "code": reference.returncode,
                                                      "stderr1": same_text(first_line(reference.stderr)).replace(tmp, "{TMP}"),
                                                      "stress": [s for s in stress], "no_opt": isinstance(self, test_native_classes.ClassCase)})
        # the native half of same() is what the YumiScript replay does; here only the reference runs, and the method's own assertions check its result
        self.assertEqual(reference.returncode, status, "reference: " + reference.stderr[:300])
        return reference
    closures.ClosureCase.same = same

    class Result(unittest.TextTestResult):
        def startTest(self, test):
            current["test"] = test.id()
            super().startTest(test)
    suite = unittest.TestLoader().loadTestsFromNames(args.names)
    result = unittest.TextTestRunner(verbosity=1, resultclass=Result).run(suite)
    bad = {t.id() for t, _ in result.failures + result.errors + result.skipped}
    out = {"schema": 1, "recorder": "devtools/record_same_outputs.py", "methods": {}}
    path = Path(args.out)
    if path.exists():
        out = json.loads(path.read_text(encoding="utf-8"))
    for test, rows in cases.items():
        if test in bad or not rows:
            continue
        out["methods"][test] = rows
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("recorded", sorted(t for t in cases if t not in bad), "failed or skipped:", sorted(bad), file=sys.stderr)


if __name__ == "__main__":
    main()
