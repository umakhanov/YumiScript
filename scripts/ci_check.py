#!/usr/bin/env python3
"""One entry point for the checks of COORDINATION.md section 8 (people and GitHub Actions run the same thing).

    python3 scripts/ci_check.py --stage g|h|i|kl|integrator|all [--base REF] [--checks hygiene,zones,build,regression,selfcompile,independence] [--strict]

hygiene       secrets, tokens, server addresses in the lines added since --base (all tracked files when there is no base)
zones         files changed since --base must lie in the zone of --stage (COORDINATION.md section 3)
build         the Python reference compiles; the Rust VM (temporary component) builds when cargo exists
regression    the profile tests of the stage (all: scripts/test_protocol.py)
selfcompile   scripts/native_bootstrap.py --quick (native self-compilation, s0 == s1 == s2 == s3)
independence  the seed and native ELFs have no PT_INTERP / PT_DYNAMIC (static, no dynamic loader)

A check that could not run is reported NOT RUN. With --strict that is a failure (SKIP is never a pass)."""
import argparse
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VM = ROOT / "native_runtime" / "target" / "release" / "yumiscript"

ZONES = {
    "g": ["selfhost/native/**", "selfhost/vm/**", "selfhost/build/**", "selfhost/cli/**", "selfhost/ypm/**", "selfhost/lexer.yus", "selfhost/parser.yus",
          "selfhost/compiler.yus", "selfhost/analyzer*.yus", "selfhost/values.yus", "selfhost/yumic.yus", "selfhost/*_main.yus",
          "bootstrap/**", "native_runtime/**", "scripts/native_bootstrap.py", "scripts/gen_rt_bundle.py",
          "docs/BUILD_ON_YUMISCRIPT.md", "docs/VM_ON_YUMISCRIPT.md", "docs/SYSLIB_MECHANISM.md", "docs/stages/g.md",
          "experiments/**", "devtools/**", "tests/manifests/**", "tests/test_native*.py", "tests/test_vm_yumiscript.py", "tests/test_build_yumiscript.py", "tests/test_yumic*.py",
          "tests/test_selfhost*.py", "tests/test_bootstrap_tools.py", "tests/nativebuild.py", "tests/test_build_tools_yumiscript.py", "tests/test_independence_yumiscript.py", "tests/test_cicheck_yumiscript.py", "tests/test_hygiene_yumiscript.py", "tests/test_cli_yumiscript.py", "scripts/cli_parity.py", "docs/CLI_PARITY.md", "tests/test_testrun*.py", "tests/testrun_support.py", "tests/release_support.py", "tests/test_release*.py", "tests/test_artifacts_yumiscript.py", "reports/DEPENDENCIES_G_INDEPENDENCE.md", "reports/INDEPENDENCE_*.md", "examples/testing/**", "tests/g2_programs/**", "tests/test_cli_parity.py", "tests/test_telegram_sim_native.py", "tests/test_toolchain_layout.py", "scripts/release.py"],
    "h": ["selfhost/std/**", "ecosystem/**", "examples/apps/**", "deploy/**", "PACKAGE_MANAGER.md", "STANDARD_LIBRARY.md",
          "docs/stages/h.md", "tests/test_telegram*.py", "tests/test_web*.py", "tests/test_database*.py", "tests/test_miniapp.py",
          "tests/test_ypm.py", "tests/test_workers.py", "tests/test_std_yumiscript.py", "tests/apps/**"],
    "i": ["platform/**", "selfhost/native/targets/**", "docs/PLATFORMS.md", "docs/stages/i.md", "tests/platform/**",
          ".github/workflows/platform-*.yml"],
    "kl": ["benchmarks/**", "tests/fuzz/**", "tests/security/**", "tests/docs/**", "tests/editors/**", "editors/**", "scripts/bench_run.py", "scripts/fuzz_*.py", "yumiscript_core/fsprobe.py", "reports/**", "SECURITY.md", "docs/PERFORMANCE.md",
           "docs/SECURITY_REVIEW.md", "docs/stages/kl.md", "scripts/bench_*.py", "scripts/fuzz_*.py", "scripts/audit_*.py"],
}
PROFILE_TESTS = {
    "g": ["test_native", "test_native_backend", "test_native_backend_v2", "test_native_v3", "test_native_numeric", "test_native_memory",
          "test_native_system", "test_native_process", "test_native_json", "test_native_time", "test_native_math", "test_native_helpers",
          "test_vm_yumiscript", "test_build_yumiscript", "test_yumic", "test_selfhost", "test_bootstrap_tools"],
    "h": ["test_telegram", "test_telegram_sim", "test_web", "test_web_schema", "test_miniapp", "test_ypm", "test_workers", "test_std_yumiscript",
          "test_stdlib"],
    "i": ["test_platform", "test_delivery", "test_release"],  # plus tests/platform (own runner, see docs/PLATFORMS.md)
    "kl": ["test_stability", "test_resources", "test_large_sources"],
}
SECRET_PATTERNS = [
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"), "GitHub token"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{30,}"), "GitHub token"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"(?<![\d.])(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?![\d.])"), "IPv4 address"),
]
IP_OK = ("127.", "0.0.0.0", "10.", "192.168.", "255.", "169.254.", "1.2.3.", "8.8.8.8", "192.0.2.", "198.51.100.", "203.0.113.")
HYGIENE_SKIP = {"tests/test_templates.py", "scripts/ci_check.py"}


def sh(cmd, **kw):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, **kw)


def glob_re(pattern):
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile("^" + out + "$")


def changed_files(base):
    if not base:
        return None
    r = sh(["git", "diff", "--name-only", f"{base}...HEAD"])
    return r.stdout.split() if r.returncode == 0 else None


def check_hygiene(args):
    files = changed_files(args.base)
    lines = []
    if files is None:
        tracked = sh(["git", "ls-files"]).stdout.split()
        for f in tracked:
            if f in HYGIENE_SKIP or not (ROOT / f).is_file() or (ROOT / f).stat().st_size > 2_000_000:
                continue
            try:
                for n, text in enumerate((ROOT / f).read_text(encoding="utf-8").splitlines(), 1):
                    lines.append((f, n, text))
            except (UnicodeDecodeError, OSError):
                pass
    else:
        diff = sh(["git", "diff", "-U0", f"{args.base}...HEAD"]).stdout
        current = ""
        for text in diff.splitlines():
            if text.startswith("+++ b/"):
                current = text[6:]
            elif text.startswith("+") and not text.startswith("+++") and current not in HYGIENE_SKIP:
                lines.append((current, 0, text[1:]))
    bad = []
    for f, n, text in lines:
        for pattern, what in SECRET_PATTERNS:
            for m in pattern.finditer(text):
                if what == "IPv4 address" and (m.group(0).startswith(IP_OK) or re.search(r"v?\d+\.\d+\.\d+\.\d+[-\w]*", text) and "version" in text.lower()):
                    continue
                bad.append(f"{f}:{n}: {what}")
    return ("FAIL", "; ".join(bad[:10])) if bad else ("PASS", f"{len(lines)} lines scanned")


def check_zones(args):
    if args.stage not in ZONES:
        return "PASS", f"no zone limits for stage {args.stage}"
    files = changed_files(args.base)
    if files is None:
        return "NOT RUN", "needs --base REF that exists in this clone"
    allowed = [glob_re(p) for p in ZONES[args.stage]]
    outside = [f for f in files if not any(a.match(f) for a in allowed)]
    return ("FAIL", "outside the zone of stage %s: %s" % (args.stage, ", ".join(outside[:10]))) if outside else ("PASS", f"{len(files)} files inside the zone")


def check_build(args):
    r = sh([sys.executable, "-m", "compileall", "-q", "yumiscript.py", "yumiscript_core"])
    if r.returncode != 0:
        return "FAIL", r.stdout[-300:] + r.stderr[-300:]
    note = "reference compiles"
    if not VM.exists():
        if sh(["which", "cargo"]).returncode != 0:
            return "NOT RUN", note + "; no Rust VM and no cargo (build it: cd native_runtime && cargo build --release)"
        r = subprocess.run(["cargo", "build", "--release", "--offline"], cwd=ROOT / "native_runtime", capture_output=True, text=True)
        if r.returncode != 0:
            return "FAIL", "cargo build failed: " + r.stderr[-300:]
        note += "; Rust VM built"
    return "PASS", note


def run_unittests(modules):
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'tests'}:{ROOT}")
    if VM.exists():
        env.setdefault("YUMI_NATIVE_VM", str(VM))
    modules = [m for m in modules if (ROOT / "tests" / (m + ".py")).exists()]
    r = subprocess.run([sys.executable, "-W", "error::ResourceWarning", "-m", "unittest", *modules], cwd=ROOT / "tests", env=env,
                       capture_output=True, text=True)
    tail = r.stderr.strip().splitlines()[-3:]
    skipped = re.search(r"skipped=(\d+)", r.stderr)
    return r.returncode, " ".join(tail) + (f" [SKIPPED {skipped.group(1)}: skips are not passes]" if skipped else "")


def run_unittests_dir(folder):
    """unittest discovery inside tests/<folder> (tests/fuzz, tests/security, tests/apps, tests/platform: own helpers)."""
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    if VM.exists():
        env.setdefault("YUMI_NATIVE_VM", str(VM))
    r = subprocess.run([sys.executable, "-W", "error::ResourceWarning", "-m", "unittest", "discover", "-s", str(folder), "-p", "test_*.py"],
                       cwd=folder, env=env, capture_output=True, text=True)
    tail = r.stderr.strip().splitlines()[-3:]
    skipped = re.search(r"skipped=(\d+)", r.stderr)
    return r.returncode, " ".join(tail) + (f" [SKIPPED {skipped.group(1)}: skips are not passes]" if skipped else "")


def check_regression(args):
    if args.stage in ("all", "integrator"):
        out = ROOT / "reports" / "ci_protocol.txt"
        r = subprocess.run([sys.executable, "-W", "error::ResourceWarning", "scripts/test_protocol.py", str(out)], cwd=ROOT,
                           capture_output=True, text=True)
        return ("PASS" if r.returncode == 0 else "FAIL"), (r.stdout.strip().splitlines() or [""])[-1]
    modules = PROFILE_TESTS.get(args.stage, [])
    code, text = run_unittests(modules)
    subdirs = {"kl": ("fuzz", "security", "docs", "editors"), "h": ("apps",), "i": ("platform",)}.get(args.stage, ())
    for sub in subdirs:
        c, t = run_unittests_dir(ROOT / "tests" / sub)
        code = code or c
        text += f" | tests/{sub}: {t}"
    return ("PASS" if code == 0 else "FAIL"), text


def check_selfcompile(args):
    if args.stage not in ("g", "all", "integrator"):
        return "PASS", "not required for this stage"
    if not VM.exists():
        return "NOT RUN", "needs the Rust VM (stage 0)"
    r = subprocess.run([sys.executable, "scripts/native_bootstrap.py", "--quick", "--out", str(ROOT / "reports" / "ci_bootstrap.md")], cwd=ROOT,
                       capture_output=True, text=True)
    ok = r.returncode == 0 and "ALL CHECKS PASSED" in r.stdout
    return ("PASS" if ok else "FAIL"), (r.stdout.strip().splitlines() or [""])[-1]


def elf_is_static(path):
    data = Path(path).read_bytes()[:4096]
    if data[:4] != b"\x7fELF" or data[4] != 2:
        return None
    phoff, = struct.unpack_from("<Q", data, 32)
    phentsize, phnum = struct.unpack_from("<HH", data, 54)
    for i in range(phnum):
        ptype, = struct.unpack_from("<I", data, phoff + i * phentsize)
        if ptype in (3, 2):  # PT_INTERP, PT_DYNAMIC
            return False
    return True


def check_independence(args):
    targets = [ROOT / "bootstrap" / "yumic-seed"]
    targets += sorted((ROOT / "build").glob("yumiscript-vm")) if (ROOT / "build").exists() else []
    bad, seen = [], 0
    for t in targets:
        if not t.exists():
            continue
        result = elf_is_static(t)
        seen += 1
        if result is not True:
            bad.append(str(t.relative_to(ROOT)))
    if not seen:
        return "NOT RUN", "no native binaries found"
    return ("FAIL", "dynamic or not ELF: " + ", ".join(bad)) if bad else ("PASS", f"{seen} binaries are static (no PT_INTERP/PT_DYNAMIC)")


CHECKS = {"hygiene": check_hygiene, "zones": check_zones, "build": check_build, "regression": check_regression,
          "selfcompile": check_selfcompile, "independence": check_independence}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all", choices=["g", "h", "i", "kl", "integrator", "all"])
    ap.add_argument("--base", default=None)
    ap.add_argument("--checks", default=",".join(CHECKS))
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()
    worst = 0
    for name in args.checks.split(","):
        status, note = CHECKS[name](args)
        print(f"{status:8} {name:13} {note}")
        if status == "FAIL" or (status == "NOT RUN" and args.strict):
            worst = 1
    print("ALL CHECKS PASSED" if worst == 0 else "CHECKS FAILED")
    return worst


if __name__ == "__main__":
    sys.exit(main())
