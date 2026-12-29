"""Record the runs of the self-hosted lexer and parser (selfhost/lex_main.yus, selfhost/parse_main.yus) made by tests/test_selfhost.py (devtools: needed only to TAKE a recording, never shipped).

usage: python3 devtools/record_selfhost_oracle.py [-o tests/manifests/selfhost_oracle.json] [--driver-dir DIR]

The two driver programs are built with the seed compiler as NATIVE programs (not run on the Rust VM) and put in place of the Rust VM in the Python test cases:
the Python test classes SelfHostedLexer and SelfHostedParser run unchanged (their own case lists, their own oracle `lex()` / `Parser`, their own assertions: the native
answer must equal the Python reference, or the recording stops).  Each run of a driver is recorded: the case (inline text, or a file of the repository with the hash of
its text), the exit status and the sha256 of the standard output.  tests/g2_programs/test_selfhost_oracle.yus replays the cases with YumiScript only: builds the drivers,
runs every case and compares status and hash.  A recorded repository file whose text changed is reported as STALE (record again with this script).

Manifest: {"schema": 1, "cases": {id: {"driver": "lex"|"parse", "source": text | null, "path": rel | null, "src_sha": hex, "code": n, "out_sha": hex, "out_len": n}},
           "methods": {"module.Class.method": [case id, ...]}}
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import test_selfhost as ts  # noqa: E402

cases = {}
methods = {}
state = {"test": None, "drivers": {}}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run_native(kind, source, label):
    tmp = Path(state["tmp"])
    path = tmp / "input.yus"
    path.write_text(source, encoding="utf-8", newline="")
    env = {"PATH": "/nonexistent", "LANG": "C.UTF-8", "YUMI_LEX_INPUT": str(path)}
    done = subprocess.run([state["drivers"][kind]], capture_output=True, env=env, timeout=600)
    data = source.encode("utf-8")
    rel = None
    candidate = Path(label)
    if candidate.is_absolute():
        try:
            rel = str(candidate.relative_to(ROOT))
        except ValueError:
            rel = None
    elif (ROOT / "selfhost" / label).is_file():
        rel = "selfhost/" + label
    if rel is not None and not ((ROOT / rel).is_file() and (ROOT / rel).read_bytes() == data):
        rel = None
    key = sha(kind.encode() + b"\0" + data)
    row = {"driver": kind, "source": None if rel else source, "path": rel, "src_sha": sha(data), "code": done.returncode,
           "out_sha": sha(done.stdout), "out_len": len(done.stdout)}
    if key in cases:
        old = cases[key]
        if [old[k] for k in ("code", "out_sha", "out_len")] != [row[k] for k in ("code", "out_sha", "out_len")]:
            raise SystemExit("the native driver answered differently to the same input: " + label)
        if old["path"] is not None:
            row = old
    cases[key] = row
    methods.setdefault(state["test"], [])
    if key not in methods[state["test"]]:
        methods[state["test"]].append(key)
    return done


def completed(done):
    return subprocess.CompletedProcess(done.args, done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8", "replace"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--out", default=str(ROOT / "tests/manifests/selfhost_oracle.json"))
    parser.add_argument("--driver-dir", default=None)
    args = parser.parse_args()
    work = Path(args.driver_dir) if args.driver_dir else Path(tempfile.mkdtemp(prefix="selfhost-oracle-"))
    work.mkdir(parents=True, exist_ok=True)
    seed = ROOT / "bootstrap" / "yumic-seed"
    for kind, src in (("lex", "lex_main"), ("parse", "parse_main")):
        out = work / src
        subprocess.run([str(seed), "build", str(ROOT / "selfhost" / (src + ".yus")), "-o", str(out), "--profile=v3"], check=True, cwd=ROOT)
        state["drivers"][kind] = str(out)

    class Lexer(ts.SelfHostedLexer):
        @classmethod
        def setUpClass(klass):
            klass.tmp = tempfile.TemporaryDirectory()
            klass.yus = None
            state["tmp"] = klass.tmp.name

        def tokens(self, source):
            state["test"] = "test_selfhost.SelfHostedLexer." + self.id().split(".")[-1]
            return completed(run_native("lex", source, getattr(self, "_label", "?")))

        def check(self, source, label):
            self._label = label
            return super().check(source, label)

    class Parser(ts.SelfHostedParser):
        @classmethod
        def setUpClass(klass):
            klass.tmp = tempfile.TemporaryDirectory()
            klass.yus = None
            state["tmp"] = klass.tmp.name

        def tree(self, source):
            state["test"] = "test_selfhost.SelfHostedParser." + self.id().split(".")[-1]
            return completed(run_native("parse", source, getattr(self, "_label", "?")))

        def check(self, source, label):
            self._label = label
            return super().check(source, label)

    # the original classes are skipped when cargo is missing; the subclasses must run in any case
    for klass in (Lexer, Parser):
        klass.__unittest_skip__ = False
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    for klass in (Lexer, Parser):
        suite.addTests(loader.loadTestsFromTestCase(klass))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():
        raise SystemExit("a Python test failed with the native drivers: nothing recorded")
    ordered = {key: cases[key] for key in sorted(cases)}
    data = {"schema": 1, "cases": ordered, "methods": dict(methods)}
    Path(args.out).write_text(json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("recorded", len(ordered), "cases for", len(methods), "methods")


if __name__ == "__main__":
    main()
