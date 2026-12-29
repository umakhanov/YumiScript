"""Shared helpers of tests/test_testrun_*.py: the tools of selfhost/build built from this tree by the bootstrap seed (the seed is the fixed point, so its output is what a stage compiler gives)."""
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
TOOLS = None


def build(source, output):
    done = subprocess.run([str(SEED), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def tools():
    """Build (once per process) yumic, yumiscript-vm, yumiscript, testrun and measure; returns the directory."""
    global _tmp, TOOLS
    if TOOLS is None:
        _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-testrun-")
        TOOLS = Path(_tmp.name)
        build(ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
        build(ROOT / "selfhost" / "vm" / "yumiscript_vm.yus", TOOLS / "yumiscript-vm")
        build(ROOT / "selfhost" / "cli" / "yumiscript.yus", TOOLS / "yumiscript")
        build(ROOT / "selfhost" / "build" / "testrun.yus", TOOLS / "testrun")
        build(ROOT / "selfhost" / "build" / "measure.yus", TOOLS / "measure")
    return TOOLS


def environment():
    t = tools()
    return {"PATH": "/usr/bin:/bin:/usr/local/bin", "YUMI_VM": str(t / "yumiscript-vm"), "YUMI_YUMIC": str(t / "yumic")}


def run(argv, cwd=None, timeout=300):
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, text=True, env=environment(), timeout=timeout)


def testrun(out, *args, cwd=None, timeout=300):
    t = tools()
    return run([t / "testrun", "--yumiscript", t / "yumiscript", "--out", out] + list(args), cwd=cwd, timeout=timeout)


def verdicts(text):
    """{job name: verdict} from the lines of a testrun SUMMARY."""
    return {m.group(2): m.group(1) for m in re.finditer(r"^(PASS|FAIL|SKIP|TIMEOUT|NOT RUN) (\S+) \(", text, re.M)}


def inner_counts(text):
    """(tests, failures, errors, skipped) from the last unittest-shaped summary of a program's output, whichever harness printed it; None when there is none."""
    ran = re.findall(r"^Ran (\d+) tests? in", text, re.M)
    if not ran:
        return None
    tail = text[text.rfind("Ran "):]

    def number(key):
        m = re.search(key + r"=(\d+)", tail)
        return int(m.group(1)) if m else 0

    return int(ran[-1]), number("failures"), number("errors"), number("skipped")
