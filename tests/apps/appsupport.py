"""Shared support of tests/apps: compiling YumiScript programs to native ELFs, building the helpers, starting servers.

Compiler lookup (first that exists): $YUMIC (a native `yumic`), ../yumic-new next to the repository worktrees, else the compiler
driver selfhost/native/native_main.yus run on the Rust VM given by $YUMI_NATIVE_VM (or native_runtime/target/release/yumiscript).
If none of them exists, tests raise unittest.SkipTest with the reason (a skip is NOT a pass).
Python is used only as test client / oracle; the programs under test are native ELFs without Python."""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
_DIR = None
_BUILT = {}
_HELPERS = {}


def work_dir():
    global _DIR
    if _DIR is None:
        _DIR = Path(tempfile.mkdtemp(prefix="apps_"))
        atexit.register(shutil.rmtree, str(_DIR), True)
    return _DIR


_TREE_COMPILER = []


def tree_compiler():
    """A compiler built from THIS tree with the bootstrap seed (about 4 s, once per run): it knows every std function of the tree (net.poll and friends,
    which an older ../yumic-new does not).  None when the seed is missing or the build fails."""
    if not _TREE_COMPILER:
        seed = ROOT / "bootstrap" / "yumic-seed"
        out = work_dir() / "yumic-tree"
        ok = None
        if seed.is_file() and os.access(seed, os.X_OK):
            r = subprocess.run([str(seed), "build", str(ROOT / "selfhost" / "yumic.yus"), "-o", str(out), "--profile=v3"], capture_output=True, text=True, cwd=ROOT, timeout=900)
            if r.returncode == 0 and out.is_file():
                ok = out
        _TREE_COMPILER.append(ok)
    return _TREE_COMPILER[0]


def compiler_command(source, output, absolute=False):
    """absolute: the module paths in error positions are the real ones (`--absolute-paths`, the text of the reference's `yumiscript run`); the development
    driver native_main.yus writes real paths anyway"""
    env = os.environ.get("YUMIC")
    candidates = [Path(env)] if env else []
    if not env and tree_compiler() is not None:
        candidates.append(tree_compiler())
    candidates.append(ROOT.parent / "yumic-new")
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return [str(c), "build", str(source), "-o", str(output), "--profile=v3"] + (["--absolute-paths"] if absolute else [])
    vm = os.environ.get("YUMI_NATIVE_VM") or str(ROOT / "native_runtime" / "target" / "release" / "yumiscript")
    if os.path.isfile(vm) and os.access(vm, os.X_OK):
        return [vm, "run", "--max-steps", "4000000000", str(ROOT / "selfhost" / "native" / "native_main.yus"), "--",
                str(source), str(output), "--profile=v3"]
    raise unittest.SkipTest("no YumiScript native compiler: set YUMIC or YUMI_NATIVE_VM (looked for ../yumic-new and native_runtime/target/release/yumiscript)")


def build(relative_source, absolute=False):
    """Compile a YumiScript source (path relative to the repository root); returns the ELF path.  Cached per run.  absolute: see compiler_command."""
    key = (relative_source, absolute)
    if key not in _BUILT:
        src = ROOT / relative_source
        out = work_dir() / (relative_source.replace("/", "_") + ("_abs" if absolute else "") + ".elf")
        r = subprocess.run(compiler_command(src, out, absolute), capture_output=True, text=True, cwd=ROOT, timeout=900)
        if r.returncode != 0:
            raise AssertionError("compiling %s failed (%d): %s%s" % (relative_source, r.returncode, r.stdout[-2000:], r.stderr[-2000:]))
        _BUILT[key] = out
    return _BUILT[key]


def legacy_helpers():
    return os.environ.get("YUMI_TEST_HELPERS", "") == "c"


def helper_dir():
    """Directory with the built helpers (yhp-sqlite, yhp-tls); SkipTest with a reason when gcc/go or the libraries are missing."""
    if "dir" not in _HELPERS and not legacy_helpers():
        sys.path.insert(0, str(ROOT / "tests"))
        import syshelpers
        built, why = syshelpers.build_dir()
        _HELPERS["dir"] = built if built is not None else "SKIP: " + why
    if "dir" not in _HELPERS:
        out = work_dir() / "helpers"
        problems = []
        if not shutil.which("gcc"):
            problems.append("gcc not found")
        if not shutil.which("go"):
            problems.append("go not found")
        if problems:
            _HELPERS["dir"] = "SKIP: " + "; ".join(problems)
        else:
            r = subprocess.run(["sh", str(ROOT / "experiments" / "syslib" / "helpers" / "build.sh"), str(out)], capture_output=True, text=True, timeout=900)
            if r.returncode != 0 or not (out / "yhp-sqlite").exists():
                _HELPERS["dir"] = "SKIP: helper build failed: " + (r.stdout + r.stderr)[-500:]
            else:
                _HELPERS["dir"] = out
    v = _HELPERS["dir"]
    if isinstance(v, str):
        raise unittest.SkipTest(v)
    return v


def stray_processes():
    """ps lines of programs built by the tests that are still running (diagnostics for failure messages)."""
    r = subprocess.run(["ps", "-eo", "pid,etimes,args"], capture_output=True, text=True)
    return [l.strip()[:160] for l in r.stdout.splitlines() if "/apps_" in l and ".elf" in l]


def delayed(command):
    """Stress knob: APPS_TEST_START_DELAY=seconds makes every program started by the tests begin that much later (a loaded machine
    starts programs late).  Tests that assume a program is already running 0.8 s after Popen fail with a delay of 1.5."""
    d = os.environ.get("APPS_TEST_START_DELAY")
    n = os.environ.get("APPS_TEST_NICE")
    out = list(command)
    if n:
        out = ["/usr/bin/nice", "-n", n, *out]      # APPS_TEST_NICE=19 plus CPU burners starves the programs under test
    if d:
        out = ["/bin/sh", "-c", 'PATH=/usr/bin:/bin sleep "$0"; exec "$@"', d, *out]
    return out


class Server:
    """A native server program: starts it, waits for its first output line `PORT n`, stops it on close()."""

    def __init__(self, elf, args=(), env=None, cwd=None):
        full_env = {"PATH": "/usr/bin:/bin"}
        full_env.update(env or {})
        self.proc = subprocess.Popen(delayed([str(elf), *map(str, args)]), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=full_env, cwd=cwd)
        line = self.proc.stdout.readline()
        if not line.startswith("PORT "):
            self.proc.kill()
            err = self.proc.stderr.read()
            raise AssertionError("server did not report a port: %r %r" % (line, err))
        self.port = int(line.split()[1])
        self.base = "http://127.0.0.1:%d" % self.port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def alive(self):
        return self.proc.poll() is None

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        for f in (self.proc.stdout, self.proc.stderr):
            try:
                f.close()
            except Exception:
                pass
