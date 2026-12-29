"""The helpers of the syslib mechanism for tests: yhp-sqlite and yhp-tls are PROGRAMS WRITTEN IN YUMISCRIPT (selfhost/helpers/*.yus) over the unmodified system
programs `sqlite3` and `openssl` (stage G, criterion G.7).  build_dir() compiles them with the tree's own compiler (no gcc, no go).

YUMI_TEST_HELPERS=c selects the legacy native helpers (experiments/syslib/helpers: C + SQLite amalgamation, Go + crypto/tls) for the differential run; the
callers keep their old code for it.  Nothing here skips silently: a missing system program is reported as the reason of a SkipTest by the callers."""
import importlib.util
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_CACHE = {}


def legacy():
    return os.environ.get("YUMI_TEST_HELPERS", "") == "c"


def _support():
    spec = importlib.util.spec_from_file_location("_apps_support_for_helpers", ROOT / "tests" / "apps" / "appsupport.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def missing_programs():
    """Reasons why the system programs are unusable (empty list: fine)."""
    out = []
    for name in ("sqlite3", "openssl"):
        if shutil.which(name) is None:
            out.append("%s is not installed (it is a required system program of yhp-%s)" % (name, "sqlite" if name == "sqlite3" else "tls"))
    return out


def build_dir():
    """(directory with yhp-sqlite and yhp-tls built from selfhost/helpers/*.yus, None) or (None, reason)."""
    if "dir" not in _CACHE:
        problems = missing_programs()
        out = Path(tempfile.mkdtemp(prefix="yhp_sys_"))
        if not problems:
            support = _support()
            for name, source in (("yhp-sqlite", "selfhost/helpers/yhp_sqlite.yus"), ("yhp-sqlite-lib", "selfhost/helpers/yhp_sqlite_lib.yus"), ("yhp-tls", "selfhost/helpers/yhp_tls.yus"), ("yhp-tlsd", "selfhost/helpers/yhp_tlsd.yus")):
                try:
                    command = support.compiler_command(ROOT / source, out / name)
                except Exception as e:      # SkipTest: no compiler
                    problems.append(str(e))
                    break
                done = subprocess.run(command, capture_output=True, text=True, cwd=ROOT, timeout=900)
                if done.returncode != 0 or not (out / name).exists():
                    problems.append("building %s failed: %s" % (name, (done.stdout + done.stderr)[-400:]))
                    break
        if not problems:
            # the shipping layout of `yumiscript dist`: SHA256SUMS (sha256sum -c format) and MANIFEST next to the helpers
            import hashlib
            (out / "SHA256SUMS").write_text("".join("%s  %s\n" % (hashlib.sha256((out / n).read_bytes()).hexdigest(), n) for n in ("yhp-sqlite", "yhp-sqlite-lib", "yhp-tls", "yhp-tlsd")))
            (out / "MANIFEST").write_text("yumiscript-helpers-manifest 1\ntarget linux-x86_64\nyhp-sqlite.protocol YHP1-TSV\nyhp-sqlite.backend system sqlite3 (>= 3.35)\nyhp-sqlite-lib.protocol YHP1-TSV\nyhp-sqlite-lib.backend system library (libsqlite3, winsqlite3.dll)\n"
                                           "yhp-tls.protocol YHP1-TLS\nyhp-tls.backend system openssl s_client (>= 3.0)\nyhp-tlsd.protocol PROXY1\nyhp-tlsd.backend system openssl s_server (>= 3.0)\n")
        _CACHE["dir"] = (out, None) if not problems else (None, "; ".join(problems))
    return _CACHE["dir"]
