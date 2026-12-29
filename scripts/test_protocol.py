"""Run the whole test suite and write an unambiguous protocol: one line per test with its full id and its own result.

    python3 scripts/test_protocol.py reports/TEST_RESULTS_0.4.9.txt [--baseline ids.txt] [--write-ids ids.txt]

Every line is `STATUS  module.Class.test  (seconds)  [reason]`. STATUS is PASS, SKIP, FAIL or ERROR, so two tests that
share a method name in different classes (SQLite and PostgreSQL variants) can never be confused. With --baseline the
protocol also states, test by test, whether every id of an earlier release still exists and what it did.
"""
import argparse
import importlib.metadata
import os
import platform
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Recorder(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rows, self.started = {}, 0.0

    def startTest(self, test):
        self.started = time.monotonic()
        super().startTest(test)

    def record(self, test, status, reason=""):
        if self.rows.get(test.id(), ("",))[0] in ("FAIL", "ERROR"):  # a failed subtest is not undone by later success
            return
        self.rows[test.id()] = (status, round(time.monotonic() - self.started, 2), reason.splitlines()[0][:120] if reason else "")

    def addSuccess(self, test):
        super().addSuccess(test)
        self.record(test, "PASS")

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.record(test, "SKIP", reason)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.record(test, "FAIL", str(err[1]))

    def addSubTest(self, test, subtest, err):
        # A failing subTest is reported only through this hook (never through addFailure), so without it the test would vanish from the protocol.
        super().addSubTest(test, subtest, err)
        if err is not None:
            kind = "FAIL" if issubclass(err[0], test.failureException) else "ERROR"
            self.record(test, kind, f"subtest {subtest._subDescription()}: {err[1]}")

    def addError(self, test, err):
        super().addError(test, err)
        self.record(test, "ERROR", f"{err[0].__name__}: {err[1]}")


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def main():
    # tests that need the Rust VM host (deep recursion in the bootstrap tools) read YUMI_NATIVE_VM; use the built one if present
    vm = ROOT / "native_runtime" / "target" / "release" / "yumiscript"
    if "YUMI_NATIVE_VM" not in os.environ and vm.exists():
        os.environ["YUMI_NATIVE_VM"] = str(vm)
    parser = argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument("--baseline", help="file with one test id per line from an earlier release")
    parser.add_argument("--write-ids", help="write the ids found now (for use as a later baseline)")
    parser.add_argument("--tests", default=str(ROOT / "tests"))
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT), args.tests]
    suite = unittest.defaultTestLoader.discover(args.tests)
    ids = [t.id() for t in flatten(suite)]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate test ids found: " + ", ".join(sorted({i for i in ids if ids.count(i) > 1})))
    begin = time.monotonic()
    with open(os.devnull, "w", encoding="utf-8") as quiet:  # the per-test lines below are the report; unittest's own text is dropped
        result = unittest.TextTestRunner(resultclass=Recorder, verbosity=0, stream=quiet).run(suite)
    elapsed = time.monotonic() - begin
    rows = result.rows
    counts = {s: sum(1 for r in rows.values() if r[0] == s) for s in ("PASS", "SKIP", "FAIL", "ERROR")}
    packages = {}
    for name in ("uvicorn", "websockets", "psycopg", "psycopg-pool", "playwright"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = "not installed"
    from yumiscript_core.version import VERSION
    lines = [f"YumiScript {VERSION} - test protocol ({time.strftime('%Y-%m-%d')})",
             f"Environment: {platform.system()} {platform.machine()}, Python {platform.python_version()}",
             "Rust VM host for the bootstrap tools: " + os.environ.get("YUMI_NATIVE_VM", "not set"),
             "Optional packages: " + ", ".join(f"{k} {v}" for k, v in packages.items()),
             f"Command: python3 scripts/test_protocol.py {args.output}",
             f"Totals: {len(rows)} tests, {counts['PASS']} PASS, {counts['SKIP']} SKIP, {counts['FAIL']} FAIL, {counts['ERROR']} ERROR, {elapsed:.0f} s",
             "A SKIP is not a pass: it means the test did not run (reason on its line).", ""]
    if args.baseline:
        base = [line.strip() for line in Path(args.baseline).read_text(encoding="utf-8").splitlines() if line.strip()]
        missing = [i for i in base if i not in rows]
        not_pass = [i for i in base if i in rows and rows[i][0] != "PASS"]
        lines += [f"Baseline: {len(base)} test ids from the earlier release; {len(base) - len(missing)} still exist, {len(missing)} missing; "
                  f"{sum(1 for i in base if i in rows and rows[i][0] == 'PASS')} of them PASS here, {len(not_pass)} do not.",
                  *(f"  MISSING {i}" for i in missing), *(f"  NOT PASS {i}: {rows[i][0]} {rows[i][2]}" for i in not_pass), ""]
    width = max(len(i) for i in rows)
    for test_id in sorted(rows):
        status, seconds, reason = rows[test_id]
        lines.append(f"{status:<5} {test_id:<{width}}  {seconds:>6.2f}s" + (f"  [{reason}]" if reason else ""))
    Path(args.output).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.write_ids:
        Path(args.write_ids).write_text("\n".join(sorted(rows)) + "\n", encoding="utf-8")
    print(lines[4])
    return 0 if not counts["FAIL"] and not counts["ERROR"] else 1


if __name__ == "__main__":
    sys.exit(main())
