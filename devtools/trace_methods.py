#!/usr/bin/env python3
"""Measure what each Python test method really executes (devtools: needed only to take the measurement, never shipped).

usage: trace_methods.py -o OUT.json MODULE [MODULE ...]          modules in tests/ (test_x), run with the unittest loader
       trace_methods.py -o OUT.json --discover DIR               every test_*.py of a directory (tests/apps, tests/platform, ...)

The tests run as they always do; this program only watches.  For every test method it writes (key `Module.Class.method`):

  outcome        ok / skip / fail / error / expected-failure / unexpected-success; `reason` for a skip, the last line of the message for a failure
  secs           wall time
  runs           how many programs the method started, by kind:
                   python-cli      the Python interpreter running yumiscript.py (the reference CLI)
                   python-other    the Python interpreter running something else (-m unittest, a script, -c)
                   rust-vm         the Rust reference VM / CLI built by cargo (native_runtime/target/...)
                   seed            the bootstrap seed compiler (recognised by the hash of the file)
                   system:NAME     a program of the operating system (gcc, openssl, sqlite3, git, sh, ...)
                   built:NAME      any other executable (a tool or program that a test or the tree built, a fixture)
  inprocess_reference   true when the method called code of the Python reference in its own process (yumiscript_core/, yumiscript.py): the setprofile hook sees the first call
  network        true when the method connected to or bound an internet socket
What ran in setUpClass / setUpModule (before the first method of a class) is attributed to the pseudo-key `<setup>` of the module and is kept in `setup`.

What the numbers mean: a method with `runs` that has no `built:`, `seed`, `rust-vm` or `python-cli` entry and no `inprocess_reference` runs nothing of YumiScript at all; a method whose runs are only
`python-cli` / `rust-vm` / `inprocess_reference` exercises the reference implementations; a method with `built:` or `seed` runs a product built from this tree.  The classification of a method in
docs/TEST_REMAINING.md is a heuristic over its source; this file is the measurement it is checked against (devtools/audit_remaining.py).
"""
import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
SEED = ROOT / "bootstrap" / "yumic-seed"
REF_DIRS = (str(ROOT / "yumiscript_core") + os.sep, str(ROOT / "yumiscript.py"))

state = {"key": "<setup>", "facts": {}}
sha_cache = {}

real_popen_init = subprocess.Popen.__init__
real_connect = socket.socket.connect
real_bind = socket.socket.bind


def facts_for(key):
    return state["facts"].setdefault(key, {"runs": {}, "inprocess_reference": False, "network": False})


def file_sha(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    if key not in sha_cache:
        try:
            sha_cache[key] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except OSError:
            sha_cache[key] = None
    return sha_cache[key]


SEED_SHA = file_sha(str(SEED)) if SEED.exists() else None


def kind_of(args):
    if isinstance(args, (str, bytes, os.PathLike)):
        args = [os.fsdecode(args)]
    args = [os.fsdecode(a) for a in args]
    if not args:
        return "built:?"
    program = args[0]
    base = os.path.basename(program)
    if base.startswith("python") or program == sys.executable:
        rest = " ".join(args[1:4])
        return "python-cli" if "yumiscript.py" in rest else "python-other"
    resolved = program
    if os.sep not in program:
        for d in os.environ.get("PATH", "").split(os.pathsep):
            if d and os.path.exists(os.path.join(d, program)):
                resolved = os.path.join(d, program)
                break
    if "native_runtime" in resolved and ("target" in resolved or base in ("yumiscript", "yumiscript-rt")):
        return "rust-vm"
    sha = file_sha(resolved)
    if sha is not None and sha == SEED_SHA:
        return "seed"
    if resolved.startswith(("/usr/", "/bin/", "/sbin/", __import__("os").environ.get("YUMI_DEV_TOOLS", "/nonexistent/tools"), __import__("os").environ.get("YUMI_DEV_RUST", "/nonexistent/rust"))) and os.sep in resolved:
        return "system:" + base
    return "built:" + base


def popen_init(self, args, *a, **kw):
    try:
        kind = kind_of(args)
        runs = facts_for(state["key"])["runs"]
        runs[kind] = runs.get(kind, 0) + 1
    except Exception:
        pass
    return real_popen_init(self, args, *a, **kw)


def sock_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        facts_for(state["key"])["network"] = True
    return real_connect(self, address)


def sock_bind(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        facts_for(state["key"])["network"] = True
    return real_bind(self, address)


def profiler(frame, event, arg):
    if event == "call":
        name = frame.f_code.co_filename
        if name.startswith(REF_DIRS):
            facts_for(state["key"])["inprocess_reference"] = True
            sys.setprofile(None)
            threading.setprofile(None)


def arm():
    facts_for(state["key"])
    threading.setprofile(profiler)
    sys.setprofile(profiler)


class Tracer(unittest.TextTestResult):
    results = {}

    def startTest(self, test):
        state["key"] = test.id()
        self.t0 = time.time()
        arm()
        super().startTest(test)

    def _finish(self, test, outcome, reason=""):
        sys.setprofile(None)
        threading.setprofile(None)
        key = test.id()
        entry = Tracer.results.setdefault(key, {})
        entry.update({"outcome": outcome, "secs": round(time.time() - getattr(self, "t0", time.time()), 3)})
        if reason:
            entry["reason"] = reason[:300]
        entry.update(facts_for(key))
        state["key"] = "<setup>"
        arm()

    def addSuccess(self, test):
        super().addSuccess(test)
        self._finish(test, "ok")

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._finish(test, "skip", reason)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._finish(test, "fail", str(err[1]).strip().splitlines()[-1] if str(err[1]).strip() else "")

    def addError(self, test, err):
        super().addError(test, err)
        self._finish(test, "error", (str(err[1]).strip().splitlines() or [repr(err[0])])[-1])

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._finish(test, "expected-failure")

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._finish(test, "unexpected-success")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", required=True)
    ap.add_argument("--discover")
    ap.add_argument("modules", nargs="*")
    opts = ap.parse_args()
    subprocess.Popen.__init__ = popen_init
    socket.socket.connect = sock_connect
    socket.socket.bind = sock_bind
    loader = unittest.TestLoader()
    if opts.discover:
        os.chdir(opts.discover)
        sys.path.insert(0, os.getcwd())
        suite = loader.discover(".", pattern="test_*.py")
    else:
        suite = unittest.TestSuite(loader.loadTestsFromName(m) for m in opts.modules)
    arm()
    with open(os.devnull, "w") as null:
        runner = unittest.TextTestRunner(stream=null, resultclass=Tracer, verbosity=0)
        runner.run(suite)
    sys.setprofile(None)
    out = {"python": sys.version.split()[0], "methods": Tracer.results, "setup": state["facts"].get("<setup>", {})}
    Path(opts.o).write_text(json.dumps(out, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    counts = {}
    for r in Tracer.results.values():
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    print(opts.o, len(Tracer.results), "methods", counts)


if __name__ == "__main__":
    main()
