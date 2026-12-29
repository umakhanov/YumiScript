"""Shared helpers of tests/test_release_*.py: the YumiScript release tools built from this tree by the bootstrap seed, and the Python reference of scripts/release.py.

The tools are built once per process in a temporary directory (the seed compiles `build` and `release` in about a second).  There is no skip here: a missing seed or a failed
build is an error.
"""
import atexit
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_state = {}


def run(argv, cwd=None, env=None, timeout=900):
    environment = {"PATH": "/usr/bin:/bin"}
    environment.update(env or {})
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, text=True, env=environment, timeout=timeout)


def tools():
    """Directory holding the compiled `build` and `release` programs (built on first use)."""
    if "dir" not in _state:
        tmp = tempfile.TemporaryDirectory(prefix="yumiscript-release-tools-")
        atexit.register(tmp.cleanup)
        for name in ("build", "release"):
            done = run([SEED, "build", ROOT / "selfhost" / "build" / (name + ".yus"), "-o", Path(tmp.name) / name, "--profile=v3"], cwd=ROOT)
            if done.returncode:
                raise RuntimeError("building %s failed:\n%s%s" % (name, done.stdout, done.stderr))
        _state["tmp"] = tmp
        _state["dir"] = Path(tmp.name)
    return _state["dir"]


def release(*args, cwd=None, env=None, deflate=False):
    """Runs the `release` tool.  `zip` and `wheel` write STORED members (`--store`) unless deflate=True: the stored output is what the byte-for-byte comparisons with
    Python's zipfile are about (the default of the tool itself became DEFLATED when deflate.yus was added; see TESTING.md)."""
    args = list(args)
    if args and args[0] in ("zip", "wheel") and not deflate:
        args.insert(1, "--store")
    return run([tools() / "release"] + args, cwd=cwd, env=env)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def patterns_of_release_py():
    import ast
    tree = ast.parse((ROOT / "scripts" / "release.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple):
            return [e.value for e in node.iter.elts]
    raise AssertionError("no pattern loop in scripts/release.py")


def excluded_of_release_py():
    """the EXCLUDED tuple of scripts/release.py (internal files left out of the archive; a name ending in "/" is a directory)"""
    import ast
    tree = ast.parse((ROOT / "scripts" / "release.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "EXCLUDED" for t in node.targets):
            return [e.value for e in node.value.elts]
    raise AssertionError("no EXCLUDED in scripts/release.py")


def python_inventory(root):
    files = set()
    excluded = excluded_of_release_py()
    for pattern in patterns_of_release_py():
        files.update(p for p in Path(root).glob(pattern) if p.is_file() and "__pycache__" not in p.parts
                     and not any(p.relative_to(root).as_posix() == e or (e.endswith("/") and p.relative_to(root).as_posix().startswith(e)) for e in excluded))
    return [p.relative_to(root).as_posix() for p in sorted(files)]


def python_zip(root, output, cwd=None, extra_env=None):
    """scripts/release.py of the tree `root` (the reference ZIP, deflated)."""
    env = {"PYTHONDONTWRITEBYTECODE": "1"}
    env.update(extra_env or {})
    done = run([sys.executable, Path(root) / "scripts" / "release.py", output], cwd=cwd or root, env=env)
    if done.returncode:
        raise RuntimeError("release.py failed: " + done.stderr)
