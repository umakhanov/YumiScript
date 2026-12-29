"""Stage G, rounds 18, 21 and 23: scripts/ci_check.py (all six checks: hygiene, zones, build, regression, selfcompile, independence) as a YumiScript tool, selfhost/build/cicheck.yus, against the
Python original.

Every case runs the ORIGINAL script (copied into a scratch git repository so that its ROOT is that repository) and the YumiScript tool on the same repository and compares the exit
status and the whole output.  build, regression and selfcompile start python3 (and cargo) in both tools: the tests give them a wrapper `python3` for the interpreter that runs the
tests, a fake `cargo`, a fake scripts/test_protocol.py and a fake scripts/native_bootstrap.py (the real ones take minutes; their own tests are elsewhere), so what is compared is the
orchestration: which program with which arguments, in which directory, with which environment, and how the verdict and the last line are made.  The unittest timing
(`Ran N tests in 0.001s`) is the only thing normalised.  The tool is built from this tree by the seed.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_cicheck_yumiscript
"""
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
ORIGINAL = ROOT / "scripts" / "ci_check.py"
_tmp = None
TOOL = None
ENV = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "HOME": "/nonexistent"}


BIN = None  # a directory with a python3 wrapper (the interpreter that runs these tests)
NO_PYTHON_ENV = None


def setUpModule():
    global _tmp, TOOL, BIN
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-cicheck-")
    BIN = Path(_tmp.name) / "bin"
    BIN.mkdir()
    wrapper = BIN / "python3"
    wrapper.write_text('#!/bin/sh\nexec "%s" "$@"\n' % sys.executable)
    wrapper.chmod(0o755)
    TOOL = Path(_tmp.name) / "cicheck"
    done = subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / "build" / "cicheck.yus"), "-o", str(TOOL), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building cicheck failed:\n%s%s" % (done.stdout, done.stderr))


def tearDownModule():
    _tmp.cleanup()


def git(repo, *args):
    done = subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false", *args], cwd=repo, capture_output=True, text=True, env=ENV)
    assert done.returncode == 0, done.stderr
    return done.stdout


def new_repo():
    repo = Path(tempfile.mkdtemp(prefix="repo-", dir=_tmp.name))
    git(repo, "init", "-q")
    (repo / "scripts").mkdir()
    shutil.copy(ORIGINAL, repo / "scripts" / "ci_check.py")
    return repo


def put(repo, name, data):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())


def commit(repo, message="c"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def original(repo, *args, env=None):
    done = subprocess.run([sys.executable, "-I", str(repo / "scripts" / "ci_check.py"), *args], cwd=repo, capture_output=True, text=True, env=env or ENV)
    return done.returncode, done.stdout


def yumiscript(repo, *args, env=None):
    done = subprocess.run([str(TOOL), "--root", str(repo), *args], cwd=repo, capture_output=True, text=True, env=env or ENV)
    return done.returncode, done.stdout


def with_python(*more_dirs):
    """The test environment with the python3 wrapper (and more directories) first in PATH."""
    env = dict(ENV)
    env["PATH"] = ":".join([str(BIN), *map(str, more_dirs), ENV["PATH"]])
    return env


def check_names(out):
    return [m.group(1) for m in re.finditer(r"^(?:PASS|FAIL|NOT RUN)\s+(\w+)", out, re.M)]


def timing(result):
    """(status, output) with the unittest timing made equal: `in 0.001s` -> `in X.XXXs`."""
    return result[0], re.sub(r"in \d+\.\d+s", "in X.XXXs", result[1])


class Same(unittest.TestCase):
    def both(self, repo, *args):
        a = original(repo, *args)
        b = yumiscript(repo, *args)
        self.assertEqual(b, a, "arguments %s" % (args,))
        return a


TOKEN36 = "x" * 36
SECRET_LINES = [
    "token = ghp_" + "A1b2C3d4" * 5,
    "token = gho_" + "z" * 29,  # one short: no finding
    "token = ghs_" + "z" * 30,
    "key=github_pat_" + "Ab_9" * 10,
    "aws AKIA" + "ABCDEFGH01234567",
    "aws AKIA" + "ABCDEFGH0123456",  # one short
    "~~~~~BEGIN RSA PRIVATE KEY~~~~~".replace("@", ".").replace("~", "-"),
    "~~~~~BEGIN PRIVATE KEY~~~~~".replace("@", ".").replace("~", "-"),
    "~~~~~BEGIN ENCRYPTED PRIVATE KEY~~~~~ and ~~~~~BEGIN OPENSSH PRIVATE KEY~~~~~".replace("@", ".").replace("~", "-"),
    "~~~~~BEGIN PUBLIC KEY~~~~~".replace("@", ".").replace("~", "-"),
    "server 8@8@4@4 here".replace("@", ".").replace("~", "-"),
    "server 8@8@8@8 and 1@1@1@1 and 9@9@9@9".replace("@", ".").replace("~", "-"),
    "local 127@0@0@1 10@1@2@3 192@168@0@1 192@0@2@7 203@0@113@9 169@254@1@1 0@0@0@0 255@255@255@0".replace("@", ".").replace("~", "-"),
    "version 1@2@3@4".replace("@", ".").replace("~", "-"),
    "Version 51@52@53@54 released".replace("@", ".").replace("~", "-"),
    "v51@52@53@54-rc1 without the word".replace("@", ".").replace("~", "-"),
    "ip 300@1@1@1 and 1@2@3@256 and 1@2@3@4@5 and 1234@1@1@1 and 01@02@03@004".replace("@", ".").replace("~", "-"),
    "1@2@3@4x and x1@2@3@4 and 1@2@3@4. and .1@2@3@4 and 1@2@3@4,5@6@7@8".replace("@", ".").replace("~", "-"),
    "a 12@34@56@78 b 98@76@54@32 c".replace("@", ".").replace("~", "-"),
    "255@255@255@255 249@250@251@252 199@99@9@0 100@200@250@255".replace("@", ".").replace("~", "-"),
    "no secrets in this line at all",
    "",
    "trailing 5@6@7@8".replace("@", ".").replace("~", "-"),
]


class HygieneTests(Same):
    def test_clean_repository_and_every_pattern_without_base(self):
        repo = new_repo()
        put(repo, "docs/a.md", "nothing\nto see\n")
        commit(repo)
        self.both(repo, "--checks", "hygiene")
        put(repo, "docs/b.md", "\n".join(SECRET_LINES) + "\n")
        commit(repo)
        code, out = self.both(repo, "--checks", "hygiene")
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)

    def test_each_secret_line_alone(self):
        repo = new_repo()
        put(repo, "docs/seed.md", "x\n")
        commit(repo)
        for index, line in enumerate(SECRET_LINES):
            put(repo, "docs/one.md", line + "\n")
            git(repo, "add", "-A")
            a = original(repo, "--checks", "hygiene")
            self.assertEqual(yumiscript(repo, "--checks", "hygiene"), a, "line %d: %r" % (index, line))

    def test_line_separators_encodings_sizes_links_and_skipped_names(self):
        repo = new_repo()
        put(repo, "a.txt", "ok\r\nbad 8@8@4@4\r\nok\rbad2 9@9@9@9\rend".replace("@", ".").replace("~", "-"))
        put(repo, "b.txt", "x\x0cy\x0b8@8@4@4\x1c9@9@9@9\x1d1@1@1@1\x1e2@2@2@2\u2028one 3@3@3@3\u2029four 4@4@4@4\x85five 5@5@5@5\n".replace("@", ".").replace("~", "-").encode("utf-8"))
        put(repo, "invalid.bin", b"\xff\xfe 8@8@4@4\n".replace(b"@", b".").replace(b"~", b"-"))
        put(repo, "big.txt", b"8@8@4@4\n".replace(b"@", b".").replace(b"~", b"-") + b"x" * 2_000_001)
        put(repo, "edge.txt", b"8@8@4@4\n".replace(b"@", b".").replace(b"~", b"-") + b"y" * 1_999_000)
        put(repo, "tests/test_templates.py", "8@8@4@4\n".replace("@", ".").replace("~", "-"))
        put(repo, "docs/target.md", "9@9@9@9\n".replace("@", ".").replace("~", "-"))
        os.symlink("target.md", repo / "docs" / "link.md")
        os.symlink("nowhere", repo / "docs" / "dangling.md")
        put(repo, "empty.txt", "")
        put(repo, "nl.txt", "\n\n\n")
        put(repo, "bom.txt", "\ufeff8@8@4@4\n".replace("@", ".").replace("~", "-"))
        put(repo, "uni.txt", "caf\u00e9 \u65e5\u672c 8@8@4@4\n".replace("@", ".").replace("~", "-"))
        commit(repo)
        a = original(repo, "--checks", "hygiene")
        b = yumiscript(repo, "--checks", "hygiene")
        self.assertEqual(b, a)

    def test_known_difference_unicode_digits(self):
        # documented in cicheck.yus: Python's \\d also matches other Unicode digits, the YumiScript tool's only 0-9
        repo = new_repo()
        put(repo, "u.txt", "ip \u0661\u0662.\u0662.\u0663.\u0664\n")
        commit(repo)
        self.assertEqual(original(repo, "--checks", "hygiene")[0], 1)
        self.assertEqual(yumiscript(repo, "--checks", "hygiene")[0], 0)

    def test_added_lines_since_a_base(self):
        repo = new_repo()
        put(repo, "docs/a.md", "keep 8@8@4@4 old line\n".replace("@", ".").replace("~", "-"))
        put(repo, "selfhost/build/x.yus", "let a = 1\n")
        commit(repo, "base")
        put(repo, "docs/a.md", "keep 8@8@4@4 old line\nnew 9@9@9@9\nnew version 7@7@7@7\n".replace("@", ".").replace("~", "-"))
        put(repo, "selfhost/build/x.yus", "let a = 1\nlet token = \"ghp_" + "Q" * 36 + "\"\n")
        put(repo, "tests/test_templates.py", "8@8@4@4\n".replace("@", ".").replace("~", "-"))
        put(repo, "scripts/ci_check.py", (ORIGINAL.read_text() + "\n# 8@8@4@4\n".replace("@", ".").replace("~", "-")))
        put(repo, "new/file.txt", "\n".join(SECRET_LINES) + "\n")
        commit(repo, "change")
        for stage in ("g", "h", "i", "kl", "all"):
            self.both(repo, "--stage", stage, "--checks", "hygiene", "--base", "HEAD~1")
        # a clean change
        put(repo, "docs/b.md", "fine\n")
        commit(repo, "clean")
        code, out = self.both(repo, "--checks", "hygiene", "--base", "HEAD~1")
        self.assertEqual(code, 0)
        # a base that does not exist: the original falls back to scanning every tracked file
        self.both(repo, "--checks", "hygiene", "--base", "no-such-ref")

    def test_random_lines(self):
        rng = random.Random(20261206)
        atoms = ["1", "2", "25", "255", "256", "0", "00", "8", "300", "1234", ".", ".", ".", "..", "-", "x", " ", " version ", "Version", "v", "ghp_", "A" * 30, "AKIA", "ABCDEFGH01234567",
                 "~~~~~BEGIN ".replace("@", ".").replace("~", "-"), "RSA ", "PRIVATE KEY~~~~~".replace("@", ".").replace("~", "-"), "github_pat_", "9" * 12, "_", "127.", "10.", "8@8@8@8".replace("@", ".").replace("~", "-"), "1.2.3.", "192.168.", "é", "\t"]
        repo = new_repo()
        put(repo, "f.txt", "x\n")
        commit(repo)
        for batch in range(40):
            lines = ["".join(rng.choice(atoms) for _ in range(rng.randint(1, 14))) for _ in range(30)]
            put(repo, "f.txt", "\n".join(lines) + "\n")
            a = original(repo, "--checks", "hygiene")
            b = yumiscript(repo, "--checks", "hygiene")
            self.assertEqual(b, a, "batch %d:\n%s" % (batch, "\n".join(lines)))

    def test_list_file_replaces_git(self):
        repo = new_repo()
        put(repo, "docs/a.md", "leak 8@8@4@4\n".replace("@", ".").replace("~", "-"))
        put(repo, "docs/b.md", "fine\n")
        commit(repo)
        listing = repo / ".." / ("list-%d.txt" % random.randint(0, 10**9))
        listing.write_text(git(repo, "ls-files"))
        plain = Path(tempfile.mkdtemp(prefix="plain-", dir=_tmp.name))  # no .git at all
        shutil.copytree(repo / "docs", plain / "docs")
        shutil.copytree(repo / "scripts", plain / "scripts")
        a = original(repo, "--checks", "hygiene")
        done = subprocess.run([str(TOOL), "--root", str(plain), "--checks", "hygiene", "--list", str(listing)], capture_output=True, text=True, env={"PATH": "/nonexistent"})
        self.assertEqual((done.returncode, done.stdout), a)
        # without a list and without git: NOT RUN with the reason, and a failure with --strict
        done = subprocess.run([str(TOOL), "--root", str(plain), "--checks", "hygiene"], capture_output=True, text=True, env={"PATH": "/nonexistent"})
        self.assertIn("NOT RUN", done.stdout)
        done = subprocess.run([str(TOOL), "--root", str(plain), "--checks", "hygiene", "--strict"], capture_output=True, text=True, env={"PATH": "/nonexistent"})
        self.assertEqual(done.returncode, 1)


class ZoneTests(Same):
    NAMES = ["selfhost/build/x.yus", "selfhost/build/deep/er/x.yus", "selfhost/analyzer.yus", "selfhost/analyzer_x.yus", "selfhost/sub/analyzer.yus", "selfhost/lexer.yus", "selfhost/lexerx.yus",
             "selfhost/foo_main.yus", "selfhost/a/foo_main.yus", "tests/test_native.py", "tests/test_native_v3.py", "tests/test_native/x.py", "tests/test_nativeb/c.py", "docs/stages/g.md", "docs/stages/h.md",
             "docs/BUILD_ON_YUMISCRIPT.md", "docs/BUILD_ON_YUMISCRIPTX.md", "README.md", "other/x", "experiments/syslib/x", "bootstrap/yumic-seed", "tests/test_build_tools_yumiscript.py", "ecosystem/a/b", "selfhost/std/x.yus",
             "platform/x/y", ".github/workflows/platform-linux.yml", ".github/workflows/platform-/x.yml", ".github/workflows/checks.yml", "reports/INDEPENDENCE_2026-12-06.md", "tests/test_independence_yumiscript.py", "tests/test_cicheck_yumiscript.py", "scripts/release.py", "scripts/release.pyx", "tests/fuzz/a/b.py", "benchmarks/a",
             "scripts/bench_run.py", "scripts/bench_x/y.py", "scripts/fuzz_a.py", "editors/lsp/x.yus", "yumiscript_core/fsprobe.py", "yumiscript_core/fsprobex.py", "a.b", "tests/apps/yus/x"]

    def test_the_zone_patterns_against_the_original_for_every_stage(self):
        repo = new_repo()
        put(repo, "x", "x")
        commit(repo)
        for stage in ("g", "h", "i", "kl", "integrator", "all"):
            for start in range(0, len(self.NAMES), 8):
                batch = self.NAMES[start:start + 8]
                listing = Path(_tmp.name) / "changed.txt"
                listing.write_text("\n".join(sorted(batch)) + "\n")  # git prints the changed names sorted
                for name in batch:
                    put(repo, name, name + stage + str(start))
                commit(repo, "c")
                a = original(repo, "--stage", stage, "--checks", "zones", "--base", "HEAD~1")
                b = yumiscript(repo, "--stage", stage, "--checks", "zones", "--base", "HEAD~1")
                self.assertEqual(b, a, (stage, batch))
                c = yumiscript(repo, "--stage", stage, "--checks", "zones", "--changed", str(listing))
                self.assertEqual(c, a, (stage, batch, "--changed"))

    def test_without_a_base_the_check_is_not_run(self):
        repo = new_repo()
        put(repo, "x", "x")
        commit(repo)
        code, out = self.both(repo, "--stage", "g", "--checks", "zones")
        self.assertIn("NOT RUN", out)
        self.assertEqual(yumiscript(repo, "--stage", "g", "--checks", "zones", "--strict")[0], original(repo, "--stage", "g", "--checks", "zones", "--strict")[0])

    def test_the_zone_table_is_the_references(self):
        source = (ROOT / "selfhost" / "build" / "cicheck.yus").read_text()
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import ci_check
        finally:
            sys.path.pop(0)
        for stage, patterns in ci_check.ZONES.items():
            for pattern in patterns:
                self.assertIn('"%s"' % pattern, source, (stage, pattern))
        # and the other way round: the YumiScript table has no pattern the original lacks
        import re
        lists = dict(re.findall(r"^let ZONE_(\w+) = \[(.*?)\]$", source, re.M | re.S))
        for stage, patterns in ci_check.ZONES.items():
            self.assertEqual(re.findall(r'"([^"]+)"', lists[stage.upper()]), patterns, stage)
        for ok in ci_check.IP_OK:
            self.assertIn('"%s"' % ok, source)
        for name in sorted(ci_check.HYGIENE_SKIP):
            self.assertIn('"%s"' % name, source)


class IndependenceTests(Same):
    def test_seed_and_dynamic_binaries(self):
        repo = new_repo()
        put(repo, "x", "x")
        (repo / "bootstrap").mkdir()
        self.both(repo, "--checks", "independence")  # no seed: NOT RUN
        shutil.copy(SEED, repo / "bootstrap" / "yumic-seed")
        self.assertEqual(self.both(repo, "--checks", "independence")[0], 0)
        (repo / "build").mkdir()
        shutil.copy(SEED, repo / "build" / "yumiscript-vm")
        self.both(repo, "--checks", "independence")
        shutil.copy(shutil.which("true"), repo / "build" / "yumiscript-vm")
        code, out = self.both(repo, "--checks", "independence")
        self.assertEqual(code, 1)
        self.assertIn("build/yumiscript-vm", out)
        (repo / "build" / "yumiscript-vm").write_text("#!/bin/sh\n")
        self.both(repo, "--checks", "independence")
        (repo / "bootstrap" / "yumic-seed").write_bytes(b"\x7fELF\x01\x01\x01" + bytes(100))  # 32-bit
        self.both(repo, "--checks", "independence")


class ScopeTests(unittest.TestCase):
    def test_all_six_checks_are_accepted_and_none_is_refused(self):
        repo = new_repo()
        put(repo, "x", "x")
        commit(repo)
        for name in ("hygiene", "zones", "build", "regression", "selfcompile", "independence"):
            code, out = yumiscript(repo, "--checks", name, env=with_python())
            self.assertNotEqual(code, 2, name)
            self.assertNotIn("NOT PORTED", out)
            self.assertEqual(check_names(out), [name], out)

    def test_usage(self):
        repo = new_repo()
        for args in (["--stage", "x"], ["--bogus"], ["--checks", "nope"], ["--stage"], ["--checks", "hygiene,"]):
            self.assertEqual(yumiscript(repo, *args)[0], 2, args)

    def test_default_checks_are_the_ported_ones(self):
        repo = new_repo()
        put(repo, "x", "x")
        commit(repo)
        code, out = yumiscript(repo, "--stage", "g")
        names = [line.split()[1] for line in out.splitlines() if line.split()[:1] and line.split()[0] in ("PASS", "FAIL", "NOT")]
        self.assertTrue(out.startswith("PASS     hygiene") or out.startswith("FAIL     hygiene"), out)
        self.assertEqual(check_names(out), ["hygiene", "zones", "build", "regression", "selfcompile", "independence"])


CARGO_FAKE = """#!/bin/sh
# a fake cargo: `cargo build --release --offline` in native_runtime; fails when the file FAIL is there, else makes the VM
if [ -f FAIL ]; then echo "error: could not compile with $*" >&2; exit 101; fi
mkdir -p target/release
echo vm > target/release/yumiscript
exit 0
"""

PROTOCOL_FAKE = """import sys
import os
print("RESULT: 3 passed")
if os.path.exists("reports/MODE"):
    print("protocol of", sys.argv[1:])
    print(open("reports/MODE").read().strip())
else:
    print("protocol of", sys.argv[1:])
sys.exit(1 if os.path.exists("reports/FAILING") else 0)
"""

BOOTSTRAP_FAKE = """import os, sys
print("args", sys.argv[1:])
mode = open("scripts/BOOT_MODE").read().strip() if os.path.exists("scripts/BOOT_MODE") else "ok"
if mode == "ok":
    print("Result: ALL CHECKS PASSED.")
elif mode == "quiet":
    print("no verdict here")
else:
    print("Result: FAILED: s2")
    sys.exit(1)
"""

PROBE_TEST = """import os
import unittest


class Probe(unittest.TestCase):
    def test_probe(self):
        with open(os.path.join(%r, "probe.txt"), "a") as out:
            out.write("%s | %%s | %%s | %%s\\n" %% (os.getcwd(), os.environ.get("PYTHONPATH"), os.environ.get("YUMI_NATIVE_VM")))
"""


def build_repo():
    """A scratch repository with a tiny Python reference, a fake cargo directory and fake protocol / bootstrap scripts."""
    repo = new_repo()
    put(repo, "yumiscript.py", "print('ok')\n")
    put(repo, "yumiscript_core/__init__.py", "")
    put(repo, "yumiscript_core/a.py", "def f():\n    return 1\n")
    put(repo, "native_runtime/Cargo.toml", "[package]\n")
    put(repo, "scripts/test_protocol.py", PROTOCOL_FAKE)
    put(repo, "scripts/native_bootstrap.py", BOOTSTRAP_FAKE)
    put(repo, "reports/.keep", "")
    commit(repo)
    return repo


def fake_cargo_dir():
    d = Path(tempfile.mkdtemp(prefix="cargo-", dir=_tmp.name))
    script = d / "cargo"
    script.write_text(CARGO_FAKE)
    script.chmod(0o755)
    return d


def vm_path(repo):
    return repo / "native_runtime" / "target" / "release" / "yumiscript"


def set_vm(repo, present):
    path = vm_path(repo)
    if present:
        put(repo, "native_runtime/target/release/yumiscript", "vm\n")
    elif path.exists():
        path.unlink()


def clean_caches(repo):
    for cache in list(repo.rglob("__pycache__")):
        shutil.rmtree(cache, ignore_errors=True)


class Pair(unittest.TestCase):
    """Run the original and the YumiScript tool on the same state; `prepare` puts the state back before each run."""

    def pair(self, repo, *args, env=None, prepare=None, probe=False):
        results = []
        probes = []
        for run in (original, yumiscript):
            if prepare:
                prepare()
            clean_caches(repo)
            probe_file = repo / "probe.txt"
            if probe_file.exists():
                probe_file.unlink()
            results.append(timing(run(repo, *args, env=env)))
            probes.append(probe_file.read_text() if probe_file.exists() else None)
        self.assertEqual(results[1], results[0], "arguments %s" % (args,))
        if probe:
            self.assertEqual(probes[1], probes[0], "what the test modules saw, arguments %s" % (args,))
        return results[0], probes[0]


class BuildTests(Pair):
    def test_reference_compiles_with_the_vm_present(self):
        repo = build_repo()
        set_vm(repo, True)
        (code, out), _ = self.pair(repo, "--checks", "build", env=with_python())
        self.assertEqual((code, out), (0, "PASS     build         reference compiles\nALL CHECKS PASSED\n"))

    def test_a_syntax_error_and_a_missing_source_fail_with_the_compiler_text(self):
        repo = build_repo()
        set_vm(repo, True)
        put(repo, "yumiscript_core/bad.py", "def f(:\n")
        (code, out), _ = self.pair(repo, "--checks", "build", env=with_python())
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)
        self.assertIn("bad.py", out)
        (repo / "yumiscript_core" / "bad.py").unlink()
        (repo / "yumiscript.py").unlink()
        self.pair(repo, "--checks", "build", env=with_python())
        # a long error text: only the last 300 characters of each stream are kept
        put(repo, "yumiscript.py", "print('ok')\n")
        put(repo, "yumiscript_core/bad.py", "x = (" + "1 + " * 200 + "\n")
        self.pair(repo, "--checks", "build", env=with_python())

    def test_no_vm_and_no_cargo_is_not_run_and_a_failure_when_strict(self):
        repo = build_repo()
        set_vm(repo, False)
        (code, out), _ = self.pair(repo, "--checks", "build", env=with_python())
        self.assertEqual(code, 0)
        self.assertIn("NOT RUN  build         reference compiles; no Rust VM and no cargo (build it: cd native_runtime && cargo build --release)", out)
        (code, out), _ = self.pair(repo, "--checks", "build", "--strict", env=with_python())
        self.assertEqual(code, 1)
        self.assertTrue(out.endswith("CHECKS FAILED\n"))

    def test_cargo_builds_the_vm_or_fails(self):
        repo = build_repo()
        cargo = fake_cargo_dir()
        fail_marker = repo / "native_runtime" / "FAIL"
        (code, out), _ = self.pair(repo, "--checks", "build", env=with_python(cargo), prepare=lambda: (set_vm(repo, False), fail_marker.unlink() if fail_marker.exists() else None))
        self.assertEqual((code, out), (0, "PASS     build         reference compiles; Rust VM built\nALL CHECKS PASSED\n"))

        def failing():
            set_vm(repo, False)
            fail_marker.write_text("x")
        (code, out), _ = self.pair(repo, "--checks", "build", env=with_python(cargo), prepare=failing)
        self.assertEqual(code, 1)
        self.assertIn("cargo build failed: error: could not compile with build --release --offline", out)

    def test_without_an_interpreter_the_check_is_not_run(self):
        repo = build_repo()
        set_vm(repo, True)
        empty = Path(tempfile.mkdtemp(prefix="nopath-", dir=_tmp.name))
        bare = dict(ENV, PATH=str(empty))
        code, out = yumiscript(repo, "--checks", "build,regression,selfcompile", env=bare)
        self.assertEqual(code, 0)
        self.assertEqual(out.count("NOT RUN"), 3, out)
        self.assertIn("needs a Python interpreter", out)
        self.assertEqual(yumiscript(repo, "--checks", "build", "--strict", env=bare)[0], 1)
        # $YUMI_PYTHON names another one
        env = dict(ENV, YUMI_PYTHON=str(BIN / "python3"))
        self.assertEqual(yumiscript(repo, "--checks", "build", env=env), (0, "PASS     build         reference compiles\nALL CHECKS PASSED\n"))


class RegressionTests(Pair):
    def stage_repo(self, modules, subdirs, failing=(), skipping=()):
        repo = build_repo()
        for name in modules:
            body = PROBE_TEST % (str(repo), name)
            if name in failing:
                body += "    def test_fail(self):\n        self.fail('no')\n"
            if name in skipping:
                body += "    @unittest.skip('later')\n    def test_skip(self):\n        pass\n"
            put(repo, "tests/%s.py" % name, body)
        for sub in subdirs:
            put(repo, "tests/%s/test_%s.py" % (sub, sub), PROBE_TEST % (str(repo), sub))
        commit(repo)
        return repo

    def test_stage_kl_passes_runs_the_subdirectories_and_sees_the_same_environment(self):
        repo = self.stage_repo(["test_stability", "test_resources", "test_large_sources"], ["fuzz", "security", "docs", "editors"])
        set_vm(repo, False)
        (code, out), probe = self.pair(repo, "--stage", "kl", "--checks", "regression", env=with_python(), probe=True)
        self.assertEqual(code, 0)
        self.assertIn("PASS     regression", out)
        self.assertIn("| tests/fuzz:", out)
        self.assertIn("| tests/editors:", out)
        self.assertEqual(probe.count("\n"), 7)
        # with the VM present YUMI_NATIVE_VM is set, unless the environment sets it already (setdefault)
        set_vm(repo, True)
        (_, _), probe = self.pair(repo, "--stage", "kl", "--checks", "regression", env=with_python(), probe=True)
        self.assertIn(str(vm_path(repo)), probe)
        env = with_python()
        env["YUMI_NATIVE_VM"] = "/given/by/the/environment"
        (_, _), probe = self.pair(repo, "--stage", "kl", "--checks", "regression", env=env, probe=True)
        self.assertNotIn(str(vm_path(repo)), probe)
        self.assertIn("/given/by/the/environment", probe)

    def test_a_failing_test_in_a_module_or_in_a_subdirectory_fails_the_check(self):
        repo = self.stage_repo(["test_stability", "test_resources"], ["fuzz", "security", "docs", "editors"], failing=["test_resources"])
        (code, out), _ = self.pair(repo, "--stage", "kl", "--checks", "regression", env=with_python())
        self.assertEqual(code, 1)
        self.assertIn("FAILED (failures=1)", out)
        self.assertTrue(out.endswith("CHECKS FAILED\n"))
        repo = self.stage_repo(["test_stability"], ["fuzz", "security", "docs", "editors"])
        put(repo, "tests/security/test_bad.py", "import unittest\nclass B(unittest.TestCase):\n    def test_b(self):\n        raise RuntimeError('x')\n")
        (code, out), _ = self.pair(repo, "--stage", "kl", "--checks", "regression", env=with_python())
        self.assertEqual(code, 1)
        self.assertIn("| tests/security: ", out)

    def test_a_missing_subdirectory_is_a_failure_here_where_the_original_stops_with_a_traceback(self):
        repo = self.stage_repo(["test_stability"], ["fuzz"])
        code, out = original(repo, "--stage", "kl", "--checks", "regression", env=with_python())
        self.assertEqual((code, out), (1, ""))
        code, out = yumiscript(repo, "--stage", "kl", "--checks", "regression", env=with_python())
        self.assertEqual(code, 1)
        self.assertIn("FAIL     regression", out)
        self.assertTrue(out.endswith("CHECKS FAILED\n"))

    def test_skips_are_reported_and_never_a_pass_by_themselves(self):
        repo = self.stage_repo(["test_native", "test_selfhost"], [], skipping=["test_native"])
        (code, out), _ = self.pair(repo, "--stage", "g", "--checks", "regression", env=with_python())
        self.assertIn("[SKIPPED 1: skips are not passes]", out)
        self.assertEqual(code, 0)

    def test_only_the_modules_that_exist_are_run_and_none_means_discovery(self):
        repo = self.stage_repo(["test_telegram"], ["apps"])
        (code, out), probe = self.pair(repo, "--stage", "h", "--checks", "regression", env=with_python(), probe=True)
        self.assertEqual(code, 0)
        self.assertEqual(probe.count("\n"), 2)
        repo = self.stage_repo(["test_something_else"], [])
        (code, out), probe = self.pair(repo, "--stage", "g", "--checks", "regression", env=with_python(), probe=True)
        self.assertEqual(code, 0)
        self.assertEqual(probe.count("\n"), 1)
        # a stage with no profile (all handled below, an unknown one is refused by both) and stage i with its directory
        repo = self.stage_repo(["test_platform", "test_delivery", "test_release"], ["platform"])
        self.pair(repo, "--stage", "i", "--checks", "regression", env=with_python())

    def test_stage_all_and_integrator_run_the_protocol(self):
        repo = build_repo()
        for stage in ("all", "integrator"):
            (code, out), _ = self.pair(repo, "--stage", stage, "--checks", "regression", env=with_python())
            self.assertEqual(code, 0)
            self.assertIn("protocol of ['" + str(repo) + "/reports/ci_protocol.txt']", out)
        put(repo, "reports/MODE", "RESULT: 1 failed\n")
        (repo / "reports" / "FAILING").write_text("x")
        (code, out), _ = self.pair(repo, "--stage", "all", "--checks", "regression", env=with_python())
        self.assertEqual(code, 1)
        self.assertIn("FAIL     regression    RESULT: 1 failed", out)
        # no output at all: the note is empty
        put(repo, "scripts/test_protocol.py", "import sys\nsys.exit(0)\n")
        self.pair(repo, "--stage", "all", "--checks", "regression", env=with_python())


class SelfcompileTests(Pair):
    def test_stages_that_do_not_need_it_pass(self):
        repo = build_repo()
        for stage in ("h", "i", "kl"):
            (code, out), _ = self.pair(repo, "--stage", stage, "--checks", "selfcompile", env=with_python())
            self.assertEqual((code, out), (0, "PASS     selfcompile   not required for this stage\nALL CHECKS PASSED\n"))

    def test_without_the_vm_it_is_not_run(self):
        repo = build_repo()
        set_vm(repo, False)
        (code, out), _ = self.pair(repo, "--stage", "g", "--checks", "selfcompile", env=with_python())
        self.assertEqual((code, out), (0, "NOT RUN  selfcompile   needs the Rust VM (stage 0)\nALL CHECKS PASSED\n"))
        self.assertEqual(self.pair(repo, "--stage", "all", "--checks", "selfcompile", "--strict", env=with_python())[0][0], 1)

    def test_verdict_comes_from_the_status_and_the_all_checks_passed_line(self):
        repo = build_repo()
        set_vm(repo, True)
        for stage in ("g", "all", "integrator"):
            (code, out), _ = self.pair(repo, "--stage", stage, "--checks", "selfcompile", env=with_python())
            self.assertEqual(code, 0)
            self.assertEqual(out, "PASS     selfcompile   Result: ALL CHECKS PASSED.\nALL CHECKS PASSED\n")
        for mode, expected in (("quiet", 1), ("failed", 1)):
            put(repo, "scripts/BOOT_MODE", mode)
            (code, out), _ = self.pair(repo, "--stage", "g", "--checks", "selfcompile", env=with_python())
            self.assertEqual(code, expected, mode)
            self.assertIn("FAIL     selfcompile", out)
        # the arguments of the script are in the output when the script says them last
        put(repo, "scripts/native_bootstrap.py", "import sys\nprint('Result: ALL CHECKS PASSED.')\nprint('args', sys.argv[1:])\n")
        put(repo, "scripts/BOOT_MODE", "ok")
        (code, out), _ = self.pair(repo, "--stage", "g", "--checks", "selfcompile", env=with_python())
        self.assertIn("args ['--quick', '--out', '" + str(repo) + "/reports/ci_bootstrap.md']", out)
        self.assertEqual(code, 0)


class WholeRunTests(Pair):
    def test_default_checks_for_a_stage_with_a_base_run_all_six_the_same(self):
        repo = build_repo()
        put(repo, "selfhost/build/x.yus", "let a = 1\n")
        put(repo, "tests/test_native.py", PROBE_TEST % (str(repo), "test_native"))
        commit(repo, "change")
        cargo = fake_cargo_dir()
        for have_vm in (False, True):
            set_vm(repo, have_vm)
            (code, out), _ = self.pair(repo, "--stage", "g", "--base", "HEAD~1", env=with_python(cargo), prepare=lambda: set_vm(repo, have_vm))
            self.assertEqual(len(out.splitlines()), 7, out)
        # a zone violation among the changes: the verdict is the same
        put(repo, "docs/elsewhere.md", "x\n")
        commit(repo, "outside")
        (code, out), _ = self.pair(repo, "--stage", "g", "--base", "HEAD~1", env=with_python(cargo), prepare=lambda: set_vm(repo, True))
        self.assertEqual(code, 1)
        self.assertIn("FAIL     zones", out)
        self.assertTrue(out.endswith("CHECKS FAILED\n"))

    def test_the_table_of_profile_tests_is_the_references(self):
        source = (ROOT / "selfhost" / "build" / "cicheck.yus").read_text()
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import ci_check
        finally:
            sys.path.pop(0)
        lists = dict(re.findall(r"^let TESTS_(\w+) = \[(.*?)\]$", source, re.M | re.S))
        for stage, modules in ci_check.PROFILE_TESTS.items():
            self.assertEqual(re.findall(r'"([^"]+)"', lists[stage.upper()]), modules, stage)
        self.assertEqual(sorted(re.findall(r"^let TESTS_(\w+) = ", source, re.M)), sorted(s.upper() for s in ci_check.PROFILE_TESTS))
        # the sub-directories of the stages are written inline in the original: they are pinned here and compared by behaviour above
        self.assertIn('let PROFILE_SUBDIRS = {"kl": ["fuzz", "security", "docs", "editors"], "h": ["apps"], "i": ["platform"]}', source)
        self.assertIn('{"kl": ("fuzz", "security", "docs", "editors"), "h": ("apps",), "i": ("platform",)}', (ROOT / "scripts" / "ci_check.py").read_text())


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------
# Round 23 (G.2): `--native` runs build, regression and selfcompile with YumiScript programs only (seed -> toolchain and build tools -> `build bundle --check`, `testrun --yus`, `bootstrap --quick`)
# and gives the verdict words (PASS / FAIL / NOT RUN) of the Python original in the same line format.  What is judged differs on purpose: the original judges the Python reference
# and the Rust VM, the native checks judge the YumiScript chain.  The tests pin where the two agree (healthy tree: PASS and exit 0 from both; a broken tree: FAIL and exit 1;
# missing prerequisite: NOT RUN, a failure with --strict) and that each native check really fails when what it judges is broken.

SHARED_WORK = None
NATIVE_BUILD_OUTPUT = None
YUS_PASS = '''import "../selfhost/build/mtest.yus" as mt
import std.system as system

fn test_sum() { mt.assert_equal(1 + 1, 2) }

mt.test("test_sum", test_sum)
system.exit(mt.run())
'''
YUS_FAIL = YUS_PASS.replace("assert_equal(1 + 1, 2)", "assert_equal(1 + 1, 3)")


def line_of(out, name):
    return [line for line in out.splitlines() if re.match(r"^(PASS|FAIL|NOT RUN)\s+%s\s" % name, line)][0]


def status_of(out, name):
    return re.match(r"^(PASS|FAIL|NOT RUN)", line_of(out, name)).group(1)


def native(repo, *args, env=None, work=None, seed=None):
    return yumiscript(repo, "--native", "--seed", str(seed or SEED), "--work", str(work or SHARED_WORK), *args, env=env)


def native_repo(modules=(), subdirs=(), failing=(), skipping=(), yus=(), with_python_tests=True):
    """build_repo() plus a copy of mtest.yus and native tests under tests/, the Python modules and sub-directories of a stage."""
    repo = build_repo()
    put(repo, "selfhost/build/mtest.yus", (ROOT / "selfhost" / "build" / "mtest.yus").read_text())
    for name, text in yus:
        put(repo, "tests/%s.yus" % name, text)
    for name in modules:
        body = PROBE_TEST % (str(repo), name)
        if name in failing:
            body += "    def test_fail(self):\n        self.fail('no')\n"
        if name in skipping:
            body += "    @unittest.skip('later')\n    def test_skip(self):\n        pass\n"
        put(repo, "tests/%s.py" % name, body)
    for sub in subdirs:
        put(repo, "tests/%s/test_%s.py" % (sub, sub), PROBE_TEST % (str(repo), sub))
    commit(repo)
    return repo


class NativeSetup(unittest.TestCase):
    """The toolchain and the build tools are built once by the seed (about half a minute) into a work directory that every native test shares."""

    @classmethod
    def setUpClass(cls):
        global SHARED_WORK, NATIVE_BUILD_OUTPUT
        if SHARED_WORK is None:
            SHARED_WORK = Path(_tmp.name) / "native-work"
            # the real tree is the root of the build check: the seed compiles the sources of this checkout
            done = subprocess.run([str(TOOL), "--root", str(ROOT), "--native", "--seed", str(SEED), "--work", str(SHARED_WORK), "--checks", "build"], capture_output=True, text=True,
                                  cwd=ROOT, env=ENV, timeout=900)
            NATIVE_BUILD_OUTPUT = (done.returncode, done.stdout)


class NativeBuildTests(NativeSetup):
    def test_the_seed_builds_the_toolchain_and_the_build_tools_and_the_bundle_is_current(self):
        code, out = NATIVE_BUILD_OUTPUT
        self.assertEqual((code, out), (0, "PASS     build         15 YumiScript programs built by the seed, runtime bundle current\nALL CHECKS PASSED\n"), out)
        for name in ("stage", "yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim", "yumiscript", "build", "bootstrap", "cicheck", "release", "testrun", "gen_rt_bundle",
                     "independence", "artifacts"):
            self.assertTrue((SHARED_WORK / "bin" / name).is_file(), name)

    def test_the_built_compiler_is_the_seed_and_the_tools_run(self):
        # the compiler that the seed builds from this tree is the seed (the fixed point), byte for byte
        self.assertEqual((SHARED_WORK / "bin" / "yumic").read_bytes(), SEED.read_bytes())
        done = subprocess.run([str(SHARED_WORK / "bin" / "yumiscript"), "version"], capture_output=True, text=True, env=ENV)
        self.assertEqual(done.returncode, 0)
        version = re.search(r'^VERSION = "([^"]+)"', (ROOT / "yumiscript_core" / "version.py").read_text(), re.M).group(1)  # one source of the number
        self.assertIn("YumiScript " + version + " ", done.stdout)

    def test_the_verdict_equals_the_originals_on_a_healthy_tree(self):
        # original: the Python reference compiles and a VM is there; native: the YumiScript chain builds.  Same words, same line format, same exit status.
        repo = build_repo()
        set_vm(repo, True)
        shutil.rmtree(repo / "yumiscript_core")
        shutil.copytree(ROOT / "yumiscript_core", repo / "yumiscript_core", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "yumiscript.py", repo / "yumiscript.py")
        a = original(repo, "--checks", "build", env=with_python())
        b = yumiscript(repo, "--root", str(ROOT), "--native", "--seed", str(SEED), "--work", str(SHARED_WORK), "--checks", "build", env=with_python())
        self.assertEqual(a[0], 0, a)
        self.assertEqual(b[0], a[0])
        self.assertEqual(line_of(a[1], "build")[:23], line_of(b[1], "build")[:23])  # the status column and the name column
        self.assertEqual(a[1].splitlines()[-1], b[1].splitlines()[-1])

    def copied_tree(self):
        """A scratch root with copies of selfhost/ and bootstrap/ and a work directory that already holds every program but the one the test breaks."""
        root = Path(tempfile.mkdtemp(prefix="tree-", dir=_tmp.name))
        shutil.copytree(ROOT / "selfhost", root / "selfhost", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "bootstrap", root / "bootstrap")
        work = Path(tempfile.mkdtemp(prefix="work-", dir=_tmp.name))
        shutil.rmtree(work)
        shutil.copytree(SHARED_WORK, work)
        return root, work

    def test_a_program_that_does_not_compile_fails_the_check_naming_it(self):
        root, work = self.copied_tree()
        (work / "bin" / "release").unlink()
        put(root, "selfhost/build/release.yus", "let = 1\n")
        code, out = yumiscript(root, "--native", "--work", str(work), "--checks", "build", env=with_python())
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"^FAIL     build         release: ")
        self.assertTrue(out.endswith("CHECKS FAILED\n"))
        # the same words as the original gives for a Python reference that does not compile
        repo = build_repo()
        set_vm(repo, True)
        put(repo, "yumiscript_core/bad.py", "def f(:\n")
        a = original(repo, "--checks", "build", env=with_python())
        self.assertEqual((a[0], status_of(a[1], "build"), a[1].splitlines()[-1]), (1, "FAIL", "CHECKS FAILED"))
        # a missing source is a failure too
        (work / "bin" / "release").unlink(missing_ok=True)
        (root / "selfhost" / "build" / "release.yus").unlink()
        code, out = yumiscript(root, "--native", "--work", str(work), "--checks", "build", env=with_python())
        self.assertEqual(code, 1)
        self.assertIn("release: missing selfhost/build/release.yus", out)

    def test_a_stale_runtime_bundle_fails_the_check(self):
        root, work = self.copied_tree()
        with open(root / "selfhost" / "native" / "rt" / "stdio.yus", "a") as handle:
            handle.write("\n// changed after the bundle was made\n")
        code, out = yumiscript(root, "--native", "--work", str(work), "--checks", "build", env=with_python())
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"^FAIL     build         runtime bundle is stale")

    def test_without_the_seed_the_check_is_not_run_and_a_failure_when_strict(self):
        repo = build_repo()
        set_vm(repo, False)
        a = original(repo, "--checks", "build", env=with_python())  # no VM, no cargo: NOT RUN
        self.assertEqual(status_of(a[1], "build"), "NOT RUN")
        code, out = yumiscript(repo, "--native", "--seed", str(repo / "no-seed"), "--work", str(SHARED_WORK), "--checks", "build")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^NOT RUN  build         needs the bootstrap seed \(")
        self.assertEqual(yumiscript(repo, "--native", "--seed", str(repo / "no-seed"), "--work", str(SHARED_WORK), "--checks", "build", "--strict")[0], 1)
        self.assertEqual(original(repo, "--checks", "build", "--strict", env=with_python())[0], 1)

    def test_usage_of_the_new_options(self):
        repo = new_repo()
        for args in (["--seed"], ["--jobs", "x"], ["--jobs", ""], ["--native", "--work"], ["--tests"]):
            self.assertEqual(yumiscript(repo, *args)[0], 2, args)


class NativeSelfcompileTests(NativeSetup):
    def test_stages_that_do_not_need_it_pass_with_the_originals_line(self):
        repo = build_repo()
        for stage in ("h", "i", "kl"):
            a = original(repo, "--stage", stage, "--checks", "selfcompile", env=with_python())
            b = native(repo, "--stage", stage, "--checks", "selfcompile")
            self.assertEqual(b, a)
            self.assertEqual(b, (0, "PASS     selfcompile   not required for this stage\nALL CHECKS PASSED\n"))

    def test_without_the_seed_it_is_not_run(self):
        repo = build_repo()
        code, out = yumiscript(repo, "--native", "--seed", str(repo / "no-seed"), "--stage", "g", "--checks", "selfcompile")
        self.assertEqual((code, status_of(out, "selfcompile")), (0, "NOT RUN"))
        self.assertEqual(yumiscript(repo, "--native", "--seed", str(repo / "no-seed"), "--stage", "all", "--checks", "selfcompile", "--strict")[0], 1)

    def test_a_seed_that_cannot_build_the_compiler_fails_and_so_does_a_failing_bootstrap(self):
        repo = build_repo()
        fresh = Path(tempfile.mkdtemp(prefix="work-", dir=_tmp.name))
        code, out = yumiscript(repo, "--native", "--seed", "/bin/false", "--work", str(fresh), "--stage", "g", "--checks", "selfcompile")
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"^FAIL     selfcompile   stage compiler \(built by the seed\)")
        # the original fails the same way when the harness reports a failure
        put(repo, "scripts/BOOT_MODE", "failed")
        set_vm(repo, True)
        a = original(repo, "--stage", "g", "--checks", "selfcompile", env=with_python())
        self.assertEqual((a[0], status_of(a[1], "selfcompile")), (1, "FAIL"))
        # a stage compiler that exists and a bootstrap harness that is not the tool: the harness's own failure is the verdict
        work = Path(tempfile.mkdtemp(prefix="work-", dir=_tmp.name))
        shutil.rmtree(work)
        shutil.copytree(SHARED_WORK, work)
        (work / "bin" / "bootstrap").write_text("#!/bin/sh\necho 'Result: FAILED: s2'\nexit 1\n")
        (work / "bin" / "bootstrap").chmod(0o755)
        code, out = native(repo, "--stage", "g", "--checks", "selfcompile", work=work)
        self.assertEqual((code, out), (1, "FAIL     selfcompile   Result: FAILED: s2\nCHECKS FAILED\n"))
        # exit 0 without the ALL CHECKS PASSED line is a failure, like in the original
        (work / "bin" / "bootstrap").write_text("#!/bin/sh\necho 'no verdict here'\nexit 0\n")
        code, out = native(repo, "--stage", "g", "--checks", "selfcompile", work=work)
        self.assertEqual((code, out), (1, "FAIL     selfcompile   no verdict here\nCHECKS FAILED\n"))
        (work / "bin" / "bootstrap").write_text("#!/bin/sh\necho 'args '\"$*\"\necho 'Result: ALL CHECKS PASSED.'\nexit 0\n")
        code, out = native(repo, "--stage", "all", "--checks", "selfcompile", work=work)
        self.assertEqual((code, out), (0, "PASS     selfcompile   Result: ALL CHECKS PASSED.\nALL CHECKS PASSED\n"))

    def test_the_real_chain_agrees_with_the_python_harness_on_this_tree(self):
        """Stage g on the real tree: the YumiScript harness (bootstrap --quick) and the original check (scripts/native_bootstrap.py on the Rust VM) both PASS.  Needs the Rust VM
        (native_runtime/target/release/yumiscript or $YUMI_NATIVE_VM): without it the comparison is not measured, and this test says so (a skip, not a pass)."""
        vm = Path(os.environ.get("YUMI_NATIVE_VM", str(ROOT / "native_runtime" / "target" / "release" / "yumiscript")))
        if not vm.exists():
            self.skipTest("the original needs the Rust VM (%s is not built): the Python verdict is not measured here" % vm)
        scratch = Path(tempfile.mkdtemp(prefix="real-", dir=_tmp.name))
        for entry in ROOT.iterdir():
            if entry.name not in (".git", "scripts", "reports", "native_runtime", "tests", "__pycache__"):
                os.symlink(entry, scratch / entry.name)
        (scratch / "scripts").mkdir()
        for name in ("ci_check.py", "native_bootstrap.py", "gen_rt_bundle.py"):
            shutil.copy(ROOT / "scripts" / name, scratch / "scripts" / name)
        (scratch / "reports").mkdir()
        (scratch / "native_runtime" / "target" / "release").mkdir(parents=True)
        os.symlink(vm, scratch / "native_runtime" / "target" / "release" / "yumiscript")
        env = dict(with_python(), YUMI_NATIVE_VM=str(vm))
        b = subprocess.run([str(TOOL), "--root", str(scratch), "--native", "--seed", str(SEED), "--work", str(SHARED_WORK), "--stage", "g", "--checks", "selfcompile"], cwd=scratch,
                           capture_output=True, text=True, env=env, timeout=1500)
        a = subprocess.run([sys.executable, "-I", str(scratch / "scripts" / "ci_check.py"), "--stage", "g", "--checks", "selfcompile"], cwd=scratch, capture_output=True, text=True,
                           env=env, timeout=3000)
        self.assertEqual((a.returncode, status_of(a.stdout, "selfcompile")), (0, "PASS"), a.stdout + a.stderr[-2000:])
        self.assertEqual((b.returncode, status_of(b.stdout, "selfcompile")), (0, "PASS"), b.stdout + b.stderr[-2000:])
        self.assertEqual(a.stdout.splitlines()[-1], b.stdout.splitlines()[-1])
        report = (scratch / "reports" / "ci_bootstrap.md").read_text()
        self.assertIn("ALL CHECKS PASSED", report)


class NativeRegressionTests(NativeSetup):
    def test_native_tests_and_stage_modules_pass_like_the_original_for_its_modules(self):
        repo = native_repo(["test_stability", "test_resources", "test_large_sources"], ["fuzz", "security", "docs", "editors"], yus=[("test_sum", YUS_PASS)])
        a = original(repo, "--stage", "kl", "--checks", "regression", env=with_python())
        code, out = native(repo, "--stage", "kl", "--checks", "regression", env=with_python())
        self.assertEqual(a[0], 0, a)
        self.assertEqual(code, 0, out)
        self.assertEqual(line_of(out, "regression")[:23], line_of(a[1], "regression")[:23])
        self.assertRegex(out, r"PASS     regression    6 jobs: 6 passed, 0 failed, 0 timed out, 0 skipped \(not passed\), 0 not run")
        self.assertTrue(out.endswith("ALL CHECKS PASSED\n"))

    def test_a_failing_native_test_or_python_module_or_subdirectory_fails_the_check(self):
        for kwargs in (dict(yus=[("test_sum", YUS_PASS), ("test_bad", YUS_FAIL)]), dict(failing=["test_resources"], yus=[("test_sum", YUS_PASS)]),
                       dict(yus=[("test_sum", YUS_PASS)], bad_sub=True)):
            bad_sub = kwargs.pop("bad_sub", False)
            repo = native_repo(["test_stability", "test_resources"], ["fuzz", "security", "docs", "editors"], **kwargs)
            if bad_sub:
                put(repo, "tests/security/test_bad.py", "import unittest\nclass B(unittest.TestCase):\n    def test_b(self):\n        raise RuntimeError('x')\n")
            code, out = native(repo, "--stage", "kl", "--checks", "regression", env=with_python())
            self.assertEqual(code, 1, out)
            self.assertEqual(status_of(out, "regression"), "FAIL")
            self.assertRegex(out, r"[1-9]\d* failed")
            self.assertTrue(out.endswith("CHECKS FAILED\n"))
            # the original calls a failing Python module the same word
            if kwargs.get("failing"):
                a = original(repo, "--stage", "kl", "--checks", "regression", env=with_python())
                self.assertEqual((a[0], status_of(a[1], "regression")), (1, "FAIL"))

    def test_skips_are_reported_and_never_a_pass_by_themselves(self):
        repo = native_repo(["test_native", "test_selfhost"], [], skipping=["test_native"], yus=[("test_sum", YUS_PASS)])
        a = original(repo, "--stage", "g", "--checks", "regression", env=with_python())
        code, out = native(repo, "--stage", "g", "--checks", "regression", env=with_python())
        self.assertEqual((a[0], code), (0, 0))
        self.assertIn("[SKIPPED 1: skips are not passes]", a[1])
        self.assertIn("[SKIPPED 1: skips are not passes]", out)

    def test_without_an_interpreter_the_python_modules_are_named_and_not_run(self):
        repo = native_repo(["test_native"], [], yus=[("test_sum", YUS_PASS)])
        empty = Path(tempfile.mkdtemp(prefix="nopath-", dir=_tmp.name))
        code, out = native(repo, "--stage", "g", "--checks", "regression", env=dict(ENV, PATH=str(empty)))
        self.assertEqual(code, 0, out)
        self.assertIn("1 jobs: 1 passed", out)
        self.assertIn("the Python modules of stage g are not run (no interpreter in $PATH)", out)

    def test_stage_all_runs_the_protocol_and_a_failing_protocol_fails(self):
        repo = native_repo(yus=[("test_sum", YUS_PASS)])
        a = original(repo, "--stage", "all", "--checks", "regression", env=with_python())
        code, out = native(repo, "--stage", "all", "--checks", "regression", env=with_python())
        self.assertEqual((a[0], code), (0, 0), out)
        self.assertIn("2 jobs: 2 passed", out)
        put(repo, "reports/MODE", "RESULT: 1 failed\n")
        (repo / "reports" / "FAILING").write_text("x")
        a = original(repo, "--stage", "all", "--checks", "regression", env=with_python())
        code, out = native(repo, "--stage", "all", "--checks", "regression", env=with_python())
        self.assertEqual((a[0], status_of(a[1], "regression")), (1, "FAIL"))
        self.assertEqual((code, status_of(out, "regression")), (1, "FAIL"))

    def test_no_tests_at_all_is_not_run_and_the_tests_option_names_another_directory(self):
        repo = native_repo()
        empty = Path(tempfile.mkdtemp(prefix="nopath-", dir=_tmp.name))
        code, out = native(repo, "--stage", "h", "--checks", "regression", env=dict(ENV, PATH=str(empty)))
        self.assertEqual(status_of(out, "regression"), "NOT RUN", out)
        self.assertEqual(native(repo, "--stage", "h", "--checks", "regression", "--strict", env=dict(ENV, PATH=str(empty)))[0], 1)
        other = Path(tempfile.mkdtemp(prefix="tests-", dir=_tmp.name))
        put(repo, "selfhost/build/mtest.yus", (ROOT / "selfhost" / "build" / "mtest.yus").read_text())
        put(other, "test_sum.yus", YUS_PASS.replace("../selfhost", os.path.relpath(repo / "selfhost", other)))
        code, out = native(repo, "--stage", "h", "--checks", "regression", "--tests", str(other), env=dict(ENV, PATH=str(empty)))
        self.assertEqual((code, status_of(out, "regression")), (0, "PASS"), out)

    def test_the_real_native_test_programs_of_the_tree_run(self):
        """examples/testing is the tree's own native test directory (three programs, one with a skip)."""
        code, out = yumiscript(ROOT, "--native", "--seed", str(SEED), "--work", str(SHARED_WORK), "--stage", "kl", "--checks", "regression", "--tests", str(ROOT / "examples" / "testing"),
                           env=dict(ENV, PATH=str(Path(tempfile.mkdtemp(prefix="nopath-", dir=_tmp.name)))))
        self.assertEqual(code, 0, out)
        self.assertIn("3 jobs: 3 passed, 0 failed, 0 timed out, 0 skipped (not passed), 0 not run [SKIPPED 1: skips are not passes]", out)


if __name__ == "__main__":
    unittest.main()
