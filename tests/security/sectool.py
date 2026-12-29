"""Helpers for the security checks of the native runtime: compile a snippet with the native compiler, run the binary
under resource limits (RLIMIT_AS / CPU / NOFILE / STACK optional), report how it ended.  localhost only, no network."""
import hashlib
import os
import resource
import shutil
import subprocess
import tempfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from call_sites import strip_checked  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent


def compiler():
    env = os.environ.get("YUMIC")
    if env:
        return Path(env)
    return ROOT / "bootstrap" / "yumic-seed"


def compiler_id():
    return hashlib.sha256(compiler().read_bytes()).hexdigest()[:16]


class Outcome:
    def __init__(self, rc, out, err, secs):
        self.rc, self.out, self.err, self.secs = rc, out, err, secs

    @property
    def signalled(self):
        return isinstance(self.rc, int) and self.rc < 0

    @property
    def timed_out(self):
        return self.rc == "timeout"

    def clean_error(self, text=None):
        """Exited by itself with status 1 and a `YumiScript error:` line (never a signal)."""
        return self.rc == 1 and self.err.startswith("YumiScript error:") and (text is None or text in self.err)

    def __repr__(self):
        return "Outcome(rc=%r, out=%r, err=%r, %.2fs)" % (self.rc, self.out[:200], self.err[:300], self.secs)


def limits(address_space=None, cpu=None, nofile=None, stack=None, nproc=None):
    def apply():
        if address_space:
            resource.setrlimit(resource.RLIMIT_AS, (address_space, address_space))
        if cpu:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        if nofile:
            resource.setrlimit(resource.RLIMIT_NOFILE, (nofile, nofile))
        if stack:
            resource.setrlimit(resource.RLIMIT_STACK, (stack, stack))
        if nproc:
            resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))
    return apply


class Work:
    """A scratch directory with compile/run helpers."""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="sec_"))
        self.n = 0
        self.sources = {}         # executable -> {file name: source text}: the call-site positions of its error texts are checked against it

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def build(self, source, flags=(), name=None):
        self.n += 1
        name = name or "p%d" % self.n
        src = self.dir / (name + ".yus")
        src.write_text(source, encoding="utf-8")
        out = self.dir / name
        done = subprocess.run([str(compiler()), "build", str(src), "-o", str(out), "--profile=v3", *flags],
                              capture_output=True, text=True, timeout=300)
        if done.returncode != 0:
            raise RuntimeError("compile failed (%d): %s%s" % (done.returncode, done.stdout, done.stderr))
        self.sources[str(out)] = {name + ".yus": source}
        return out

    def run(self, source, args=(), flags=(), timeout=30, env=None, stdin=None, preexec=None, cwd=None):
        exe = self.build(source, flags)
        return self.exec(exe, args, timeout, env, stdin, preexec, cwd)

    def exec(self, exe, args=(), timeout=30, env=None, stdin=None, preexec=None, cwd=None):
        import time
        t = time.time()
        try:
            p = subprocess.run([str(exe), *args], capture_output=True, timeout=timeout, env=env if env is not None else {"PATH": "/usr/bin:/bin"},
                               cwd=str(cwd or self.dir), input=stdin, preexec_fn=preexec)
        except subprocess.TimeoutExpired:
            return Outcome("timeout", "", "", time.time() - t)
        out, err = p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
        return Outcome(p.returncode, self.checked(exe, out, "stdout"), self.checked(exe, err, "stderr"), time.time() - t)

    def checked(self, exe, text, where):
        """The expected texts of the checks are written without positions: each `FILE:LINE:COL: ` of an executable built here is checked against its
        program (tests/call_sites.py: the file, a line and column that call the failing function; a library failure without a position fails) and removed."""
        sources = self.sources.get(str(exe))
        return text if sources is None else strip_checked(text, sources, where=where)
