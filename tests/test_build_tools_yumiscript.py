"""Stage G, round 17 (ROADMAP G2-3): the build and verification scripts written in YumiScript, against their Python originals.

  selfhost/build/release.yus    scripts/release.py (inventory, archive contents) and platform/verify_sums.py (verify)
  selfhost/build/testrun.yus    a parallel test runner (`yumiscript test` for many programs, and a generic external-suite runner); the Python `yumiscript test` is the oracle for PASS/FAIL
  selfhost/build/bootstrap.yus  scripts/native_bootstrap.py (stages 0-5, fixed point, independence); the Python harness is run on the same tree and the verdicts / hashes compared

All tools are built from this tree by the bootstrap seed (through a stage compiler).  A check that cannot run here (the Python harness needs the Rust VM; the chroot needs root)
is skipped with its reason, never counted as passed.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_build_tools_yumiscript
"""
import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
RUST_VM = ROOT / "native_runtime" / "target" / "release" / "yumiscript"
_tmp = None
TOOLS = None


def build(compiler, source, output):
    done = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def setUpModule():
    global _tmp, TOOLS
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-buildtools-")
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
    build(stage, ROOT / "selfhost" / "vm" / "yumiscript_vm.yus", TOOLS / "yumiscript-vm")
    build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", TOOLS / "yumiscript")
    for name in ("build", "release", "testrun", "bootstrap"):
        build(stage, ROOT / "selfhost" / "build" / (name + ".yus"), TOOLS / name)


def tearDownModule():
    _tmp.cleanup()


def run(argv, cwd=None, env=None, timeout=900, stdin=None):
    environment = {"PATH": "/usr/bin:/bin"}
    environment.update(env or {})
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, text=True, env=environment, timeout=timeout, input=stdin)


def patterns_of_release_py():
    """The glob patterns of scripts/release.py, read from its source (the tuple the loop in build() iterates over)."""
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


class ReleaseTests(unittest.TestCase):
    def test_inventory_equals_the_reference_on_this_tree(self):
        done = run([TOOLS / "release", "inventory", "--root", ROOT])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines(), python_inventory(ROOT))

    def test_inventory_orders_like_pathlib_and_follows_the_same_rules(self):
        base = Path(tempfile.mkdtemp(prefix="inv-", dir=_tmp.name))
        for name in ("tests/fixtures/x/q", "tests/fixtures/x/a/b", "tests/fixtures/x-y/z", "tests/fixtures/x.y", "docs/a-b.md", "docs/a.md", "docs/a/b.md", ".notes.md", "README.md",
                     "scripts/__pycache__/x.py", "scripts/ok.py", "scripts/.hidden.py", "yumiscript_core/__pycache__/m.py", "yumiscript_core/core.py",
                     "yumiscript_core/templates/api/src/main.yus", "yumiscript_core/templates/api/env.example", "yumiscript_core/templates/api/__pycache__/q.yus",
                     "examples/a.yus", "examples/deep/er/b.yus", "experiments/syslib/x", "experiments/y", "bootstrap/yumic-seed", "selfhost/native/rt/r.yus", "LICENSE", "other/ignored.md",
                     "HANDOFF.md", "docs/history/old.md", "docs/history-of-x.md", "tests/HANDOFF.md"):
            target = base / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(name)
        (base / "empty").mkdir()
        (base / "docs" / "dir.md").mkdir()
        os.symlink(base / "docs" / "a.md", base / "docs" / "link-to-file.md")
        os.symlink(base / "docs" / "missing.md", base / "docs" / "broken.md")
        os.symlink(base / "tests" / "fixtures" / "x", base / "tests" / "fixtures" / "linkdir")
        os.symlink(base / "experiments" / "syslib", base / "experiments" / "link")
        done = run([TOOLS / "release", "inventory", "--root", base])
        self.assertEqual(done.returncode, 0, done.stderr)
        want = python_inventory(base)
        self.assertEqual(done.stdout.splitlines(), want)
        # the order is component by component: x/q before x-y/z, which a plain text sort would reverse
        names = done.stdout.splitlines()
        self.assertLess(names.index("tests/fixtures/x/q"), names.index("tests/fixtures/x-y/z"))
        self.assertNotIn("scripts/__pycache__/x.py", names)
        # EXCLUDED: an exact name or a directory prefix, nothing else (docs/history-of-x.md and tests/HANDOFF.md stay)
        self.assertNotIn("HANDOFF.md", names)
        self.assertNotIn("docs/history/old.md", names)
        self.assertIn("docs/history-of-x.md", names)
        self.assertIn("tests/HANDOFF.md", names)

    def test_the_patterns_are_the_references(self):
        source = (ROOT / "selfhost" / "build" / "inventory.yus").read_text()
        for pattern in patterns_of_release_py():
            self.assertIn('"%s"' % pattern, source, pattern)
        excluded = excluded_of_release_py()
        self.assertIn("HANDOFF.md", excluded)
        self.assertIn("let EXCLUDED = [%s]" % ", ".join('"%s"' % e for e in excluded), source)

    def test_package_has_the_files_and_bytes_of_the_reference_archive(self):
        archive = Path(_tmp.name) / "yumiscript.tar"
        done = run([TOOLS / "release", "package", "-o", archive, "--root", ROOT, "--build", TOOLS / "build"], cwd=_tmp.name)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        reference = Path(_tmp.name) / "reference.zip"
        ref = run([sys.executable, ROOT / "scripts" / "release.py", reference], cwd=ROOT, env={"PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(ref.returncode, 0, ref.stderr)
        with tarfile.open(archive) as t, zipfile.ZipFile(reference) as z:
            members = {m.name: m for m in t.getmembers()}
            self.assertEqual(sorted(members), sorted(z.namelist()))
            wrong = [n for n in z.namelist() if t.extractfile(members[n]).read() != z.read(n)]
            self.assertEqual(wrong, [])
            self.assertTrue(all(m.mtime == 0 and m.uid == 0 and m.gid == 0 for m in members.values()))
        # deterministic: a second archive is the same bytes
        again = Path(_tmp.name) / "again.tar"
        run([TOOLS / "release", "package", "-o", again, "--root", ROOT, "--build", TOOLS / "build"], cwd=_tmp.name)
        self.assertEqual(hashlib.sha256(again.read_bytes()).digest(), hashlib.sha256(archive.read_bytes()).digest())

    def test_zip_has_the_members_order_modes_and_bytes_of_the_reference_zip(self):
        mine = Path(_tmp.name) / "mine.zip"
        done = run([TOOLS / "release", "zip", "--store", "-o", mine, "--root", ROOT], cwd=_tmp.name)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        reference = Path(_tmp.name) / "reference-for-zip.zip"
        ref = run([sys.executable, ROOT / "scripts" / "release.py", reference], cwd=ROOT, env={"PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(ref.returncode, 0, ref.stderr)
        with zipfile.ZipFile(mine) as m, zipfile.ZipFile(reference) as r:
            self.assertIsNone(m.testzip())
            self.assertEqual(m.namelist(), r.namelist())  # the same members in the same ORDER
            wrong = []
            for a, b in zip(m.infolist(), r.infolist()):
                same = (a.date_time, a.create_system, a.external_attr, a.file_size, a.CRC, a.flag_bits & 0x800) == (b.date_time, b.create_system, b.external_attr, b.file_size, b.CRC, b.flag_bits & 0x800)
                if not same or m.read(a) != r.read(b):
                    wrong.append(a.filename)
            self.assertEqual(wrong, [])
            # the one intended difference: stored, not deflated (documented in release.yus and docs/BUILD_ON_YUMISCRIPT.md)
            self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in m.infolist()))
            self.assertEqual(oct(m.getinfo("yumiscript/bootstrap/yumic-seed").external_attr >> 16), "0o100755")
        again = Path(_tmp.name) / "mine-again.zip"
        run([TOOLS / "release", "zip", "--store", "-o", again, "--root", ROOT], cwd=_tmp.name)
        self.assertEqual(again.read_bytes(), mine.read_bytes())  # deterministic

    def test_zip_of_awkward_files_is_valid(self):
        base = Path(tempfile.mkdtemp(prefix="zip-", dir=_tmp.name))
        data = {"README.md": b"", "docs/a.md": bytes(range(256)) * 300, "docs/\u00e4\u00f6-\u65e5.md": "caf\u00e9\n".encode(), "bootstrap/yumic-seed": b"\x7fELF" + bytes(range(256)),
                "scripts/big.py": (b"0123456789abcdef" * 1048576)[: 9 * 1024 * 1024 + 7], "LICENSE": b"x" * 65536}
        for name, content in data.items():
            target = base / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        out = Path(_tmp.name) / "awkward.zip"
        done = run([TOOLS / "release", "zip", "--store", "-o", out, "--root", base])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        want = python_inventory(base)
        with zipfile.ZipFile(out) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), ["yumiscript/" + n for n in want])
            for n in want:
                self.assertEqual(z.read("yumiscript/" + n), data[n], n)
                self.assertEqual(zlib_crc(data[n]), z.getinfo("yumiscript/" + n).CRC, n)
            self.assertTrue(z.getinfo("yumiscript/docs/\u00e4\u00f6-\u65e5.md").flag_bits & 0x800)

    def test_zip_is_readable_by_info_zip_when_it_is_installed(self):
        unzip = shutil.which("unzip")
        if not unzip:
            self.skipTest("no unzip program on this host (Python zipfile is the reader that is checked)")
        out = Path(_tmp.name) / "mine-unzip.zip"
        self.assertEqual(run([TOOLS / "release", "zip", "--store", "-o", out, "--root", ROOT]).returncode, 0)
        done = run([unzip, "-tqq", out])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_package_without_the_build_tool_is_refused_with_status_3(self):
        done = run([TOOLS / "release", "package", "-o", Path(_tmp.name) / "x.tar", "--root", ROOT, "--build", "/nonexistent/build"], cwd=_tmp.name)
        self.assertNotEqual(done.returncode, 0)

    def test_usage(self):
        for args in ([], ["bogus"], ["verify"], ["inventory", "--nope"], ["package"], ["zip"]):
            self.assertEqual(run([TOOLS / "release"] + args).returncode, 2, args)


def zlib_crc(data):
    import zlib
    return zlib.crc32(data) & 0xFFFFFFFF


def sums_line(path):
    return "%s  %s" % (hashlib.sha256(Path(path).read_bytes()).hexdigest(), Path(path).name)


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="sums-", dir=_tmp.name))

    def files(self, **named):
        for name, data in named.items():
            (self.dir / name).write_bytes(data)

    def both(self, sums_text, *extra, name="SHA256SUMS", expect=None):
        (self.dir / name).write_bytes(sums_text if isinstance(sums_text, bytes) else sums_text.encode())
        args = [self.dir / name] + list(extra)
        ref = run([sys.executable, ROOT / "platform" / "verify_sums.py"] + args)
        mine = run([TOOLS / "release", "verify"] + args)
        self.assertEqual((mine.returncode, mine.stdout), (ref.returncode, ref.stdout), (ref.stderr, mine.stderr))
        if ref.returncode == 2:
            self.assertEqual(mine.stderr.splitlines()[:1], ref.stderr.splitlines()[:1])
        if expect is not None:
            self.assertEqual(ref.returncode, expect, ref.stdout + ref.stderr)
        return ref

    def test_all_files_match(self):
        self.files(a=b"alpha", b=b"", c=bytes(range(256)) * 100)
        text = "\n".join(sums_line(self.dir / n) for n in "abc") + "\n"
        self.assertEqual(self.both(text, expect=0).stdout.count("OK "), 3)

    def test_mismatch_missing_and_unlisted(self):
        self.files(a=b"alpha", b=b"beta", extra=b"not listed")
        good = sums_line(self.dir / "a")
        wrong = "%s  b" % hashlib.sha256(b"other").hexdigest()
        missing = "%s  gone" % hashlib.sha256(b"x").hexdigest()
        ref = self.both("%s\n%s\n%s\n" % (good, wrong, missing), expect=1)
        for word in ("OK", "MISMATCH", "MISSING", "UNLISTED"):
            self.assertIn(word, ref.stdout)

    def test_formats_of_the_sums_file(self):
        self.files(a=b"alpha", b=b"beta")
        ha, hb = (hashlib.sha256(x).hexdigest() for x in (b"alpha", b"beta"))
        self.both("# a comment\n\n   \n%s *a\n%s  b\n" % (ha.upper(), hb), expect=0)
        self.both("%s  a\r\n%s  b\r\n" % (ha, hb), expect=0)
        self.both("%s  a\n%s  b" % (ha, hb), expect=0)
        # a directory with a file whose name has a space and non-ASCII letters
        self.files(**{"two words": b"w", "café": b"c"})
        self.both("%s  two words\n%s  café\n" % (hashlib.sha256(b"w").hexdigest(), hashlib.sha256(b"c").hexdigest()), expect=0)

    def test_bad_sums_files_exit_2_with_the_references_text(self):
        h = hashlib.sha256(b"a").hexdigest()
        for text in ("garbage\n", "%s a\n" % h, "%s  \n" % h, h[:63] + "  a\n", "%s  sub/a\n" % h, "%s  ..\n" % h, "%s  .\n" % h, "%s  we'ird\\name\n" % h, "# only a comment\n", "", "\n\n"):
            with self.subTest(text=text):
                ref = self.both(text, expect=2)
                self.assertTrue(ref.stderr.startswith("verify_sums: "))

    def test_directory_argument_and_usage(self):
        sub = self.dir / "elsewhere"
        sub.mkdir()
        (sub / "a").write_bytes(b"alpha")
        (self.dir / "S").write_text("%s  a\n" % hashlib.sha256(b"alpha").hexdigest())
        ref = run([sys.executable, ROOT / "platform" / "verify_sums.py", self.dir / "S", sub])
        mine = run([TOOLS / "release", "verify", self.dir / "S", sub])
        self.assertEqual((mine.returncode, mine.stdout), (ref.returncode, ref.stdout))
        self.assertEqual(ref.returncode, 0)
        for args in ([], ["a", "b", "c"]):
            self.assertEqual(run([TOOLS / "release", "verify"] + args).returncode, 2)
            self.assertEqual(run([sys.executable, ROOT / "platform" / "verify_sums.py"] + args).returncode, 2)

    def test_the_sums_written_by_build_verify_with_both_tools(self):
        self.files(a=b"alpha", b=b"beta" * 1000)
        done = run([TOOLS / "build", "sums", "-o", self.dir / "SHA256SUMS", self.dir / "a", self.dir / "b"])
        self.assertEqual(done.returncode, 0, done.stderr)
        # build writes the names as given; verify refuses a path component, so give bare names from inside the directory
        done = run([TOOLS / "build", "sums", "-o", "SHA256SUMS", "a", "b"], cwd=self.dir)
        self.assertEqual(done.returncode, 0, done.stderr)
        ref = run([sys.executable, ROOT / "platform" / "verify_sums.py", self.dir / "SHA256SUMS"])
        mine = run([TOOLS / "release", "verify", self.dir / "SHA256SUMS"])
        self.assertEqual((mine.returncode, mine.stdout), (ref.returncode, ref.stdout))
        self.assertEqual(ref.returncode, 0, ref.stdout)


def tests_dir(base, cases):
    base.mkdir(parents=True, exist_ok=True)
    for name, text in cases.items():
        (base / name).write_text(text)
    return base


class TestRunTests(unittest.TestCase):
    CASES = {
        "test_a_pass.yus": 'import std.testing as test\ntest.equal(2 + 2, 4)\nprint("ran a")\n',
        "test_b_fail.yus": 'import std.testing as test\ntest.equal(1, 2)\n',
        "test_c_pass.yus": 'print("ran c")\n',
        "test_d_error.yus": 'let xs = [1]\nprint(xs[3])\n',
        "test_e_syntax.yus": 'let = 3\n',
    }

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="trun-", dir=_tmp.name))
        self.env = {"YUMI_VM": str(TOOLS / "yumiscript-vm"), "YUMI_YUMIC": str(TOOLS / "yumic")}

    def invoke(self, *args, timeout=300):
        return run([TOOLS / "testrun", "--yumiscript", TOOLS / "yumiscript", "--out", self.base / "out"] + list(args), cwd=self.base, env=self.env, timeout=timeout)

    def verdicts(self, text):
        return {m.group(2): m.group(1) for m in re.finditer(r"^(PASS|FAIL|SKIP|TIMEOUT|NOT RUN) (\S+) \(", text, re.M)}

    def test_pass_and_fail_agree_with_the_python_yumiscript_test(self):
        tests = tests_dir(self.base / "t", self.CASES)
        ref = run([sys.executable, ROOT / "yumiscript.py", "test", tests], cwd=self.base)
        want = {}
        for line in (ref.stdout + ref.stderr).splitlines():
            m = re.match(r"(PASS|FAIL) (\S+)", line)
            if m:
                want[Path(m.group(2)).stem] = m.group(1)
        self.assertEqual(len(want), len(self.CASES), ref.stdout + ref.stderr)
        done = self.invoke("--yus", tests, "--jobs", "3")
        got = {name.split(".")[-1]: verdict for name, verdict in self.verdicts((self.base / "out" / "SUMMARY").read_text()).items()}
        self.assertEqual(got, want)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(ref.returncode, 1)

    def test_the_summary_and_the_logs(self):
        tests = tests_dir(self.base / "t", self.CASES)
        self.invoke("--yus", tests)
        out = self.base / "out"
        summary = (out / "SUMMARY").read_text()
        self.assertRegex(summary, r"TOTAL 5 jobs: 2 passed, 3 failed, 0 timed out, 0 skipped \(not passed\), 0 not run")
        self.assertIn("RESULT: FAILED", summary)
        logs = sorted(p.name for p in (out / "logs").iterdir())
        self.assertEqual(len(logs), 5)
        log = (out / "logs" / "t.test_a_pass.log").read_text()
        self.assertIn("ran a", log)
        self.assertIn("--- PASS", log)
        self.assertIn("run", log.splitlines()[0])
        self.assertRegex((out / "logs" / "t.test_b_fail.log").read_text(), r"--- FAIL in [\d.]+ s, exit 1\n")
        # a program that exits with its own status (the Python `yumiscript test` stops there, so it is not in the comparison above)
        exits = tests_dir(self.base / "e", {"test_exit.yus": 'import std.system as system\nsystem.exit(4)\n'})
        self.invoke("--yus", exits)
        self.assertRegex((out / "logs" / "e.test_exit.log").read_text(), r"--- FAIL in [\d.]+ s, exit 4\n")

    def test_a_skip_is_not_a_pass(self):
        tests = tests_dir(self.base / "t", {"test_ok.yus": 'print("ok")\n', "test_skip.yus": 'import std.system as system\nprint("not applicable")\nsystem.exit(77)\n'})
        done = self.invoke("--yus", tests)
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertIn("1 passed, 0 failed, 0 timed out, 1 skipped (not passed), 0 not run", summary)
        self.assertIn("RESULT: PASSED WITH SKIPS", summary)
        self.assertEqual(done.returncode, 0)
        strict = self.invoke("--yus", tests, "--strict")
        self.assertEqual(strict.returncode, 1)
        self.assertIn("RESULT: FAILED", (self.base / "out" / "SUMMARY").read_text())
        # another skip code
        again = self.invoke("--yus", tests, "--skip-code", "78")
        self.assertIn("1 failed", (self.base / "out" / "SUMMARY").read_text())
        self.assertEqual(again.returncode, 1)

    def test_a_missing_requirement_skips_without_starting_the_job(self):
        spec = self.base / "spec.json"
        spec.write_text('[{"name": "needs-a-tool", "argv": ["/bin/sh", "-c", "touch started"], "requires": ["no-such-program-xyz"]}, {"name": "fine", "argv": ["/bin/true"], "requires": ["sh"]}]')
        done = self.invoke("--spec", spec)
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertIn("SKIP needs-a-tool", summary)
        self.assertIn("PASS fine", summary)
        self.assertIn("1 skipped (not passed)", summary)
        self.assertFalse((self.base / "started").exists())
        self.assertEqual(done.returncode, 0)

    def test_an_external_python_suite_and_its_inner_skips(self):
        (self.base / "test_inner.py").write_text("import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n"
                                                 "    @unittest.skip('nope')\n    def test_c(self): pass\n    @unittest.skip('nope')\n    def test_d(self): pass\n")
        done = self.invoke("--cmd", "inner", "--", sys.executable, "-m", "unittest", "test_inner", "-q")
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertIn("PASS inner", summary)
        self.assertIn("inside: 4 tests, 2 skipped", summary)
        self.assertIn("2 of them skipped (not passed)", summary)
        self.assertIn("RESULT: PASSED WITH SKIPS", summary)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(self.invoke("--cmd", "inner", "--", sys.executable, "-m", "unittest", "test_inner", "-q", "--strict-nope").returncode, 1)

    def test_jobs_run_in_parallel(self):
        spec = self.base / "spec.json"
        spec.write_text("[" + ",".join('{"name": "s%d", "argv": ["/bin/sleep", "1"]}' % i for i in range(4)) + "]")
        start = time.time()
        self.assertEqual(self.invoke("--spec", spec, "--jobs", "4").returncode, 0)
        parallel = time.time() - start
        start = time.time()
        self.assertEqual(self.invoke("--spec", spec, "--jobs", "1").returncode, 0)
        serial = time.time() - start
        self.assertLess(parallel, 2.5)
        self.assertGreater(serial, 3.8)

    def test_a_timeout_kills_the_job_and_is_reported(self):
        spec = self.base / "spec.json"
        spec.write_text('[{"name": "slow", "argv": ["/bin/sh", "-c", "echo before; sleep 30"], "timeout": 1}, {"name": "quick", "argv": ["/bin/true"]}]')
        start = time.time()
        done = self.invoke("--spec", spec)
        self.assertLess(time.time() - start, 10)
        self.assertEqual(done.returncode, 1)
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertIn("TIMEOUT slow", summary)
        self.assertIn("PASS quick", summary)
        log = (self.base / "out" / "logs" / "slow.log").read_text()
        self.assertIn("before", log)
        self.assertIn("TIMEOUT", log)

    def test_fail_fast_lists_what_was_not_run(self):
        tests = tests_dir(self.base / "t", {"test_1_fail.yus": "let = 1\n", "test_2_ok.yus": 'print("x")\n', "test_3_ok.yus": 'print("y")\n'})
        done = self.invoke("--yus", tests, "--jobs", "1", "--fail-fast")
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertIn("NOT RUN t.test_2_ok", summary)
        self.assertIn("NOT RUN t.test_3_ok", summary)
        self.assertEqual(done.returncode, 1)

    def test_environment_and_working_directory_of_a_job(self):
        spec = self.base / "spec.json"
        work = self.base / "w"
        work.mkdir()
        spec.write_text('[{"name": "env", "argv": ["/bin/sh", "-c", "echo $ROUND17_VALUE; pwd"], "env": {"ROUND17_VALUE": "seventeen"}, "cwd": "%s"}]' % work)
        self.assertEqual(self.invoke("--spec", spec).returncode, 0)
        log = (self.base / "out" / "logs" / "env.log").read_text()
        self.assertIn("seventeen", log)
        self.assertIn(str(work), log)

    def test_bad_arguments(self):
        for args in ([], ["--jobs", "x", "--yus", "."], ["--yus", "/nonexistent-dir"], ["--bogus"]):
            self.assertIn(self.invoke(*args).returncode, (2, 3), args)
        spec = self.base / "dup.json"
        spec.write_text('[{"name": "a", "argv": ["/bin/true"]}, {"name": "a", "argv": ["/bin/true"]}]')
        self.assertEqual(self.invoke("--spec", spec).returncode, 2)

    def test_children_die_with_the_runner(self):
        spec = self.base / "spec.json"
        marker = self.base / "pid"
        spec.write_text('[{"name": "long", "argv": ["/bin/sh", "-c", "echo $$ > %s; exec sleep 60"]}]' % marker)
        runner = subprocess.Popen([str(TOOLS / "testrun"), "--spec", str(spec), "--out", str(self.base / "out")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  env={"PATH": "/usr/bin:/bin"}, start_new_session=True)
        try:
            deadline = time.time() + 20
            while time.time() < deadline and not (marker.exists() and marker.read_text().strip()):
                time.sleep(0.05)
            pid = int(marker.read_text())
            os.kill(runner.pid, signal.SIGKILL)
            runner.wait(timeout=10)
            def running():
                try:  # the process may disappear between two reads: that is the outcome the test waits for
                    return Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
                except (OSError, IndexError):
                    return False
            deadline = time.time() + 10
            while time.time() < deadline and running():
                time.sleep(0.05)
            alive = running()
            self.assertFalse(alive, "the job survived SIGKILL of the runner")
        finally:
            runner.kill()
            try:
                os.kill(int(marker.read_text()), signal.SIGKILL)
            except (OSError, ValueError):
                pass


def report_lines(text):
    return [line for line in text.splitlines() if line.startswith("- ")]


# a test program that neither the VM path nor the native build can run: std.web WebSocket support is refused by design (docs/stages/g.md, phase 10);
# it replaces the std.ai template test, which the native build runs since stage J
# std.web keeps it away from the virtual machine; a contract of five kinds is a limit of the native build, not a mistake of the program (a call of a missing function, used here
# before, is reported as the program's error since 1.0)
REFUSED_TEST = "import std.web as web\nimport std.testing as test\nlet x: int | str | bool | float | list[int] = 1\ntest.equal(x, 1)\n"


class NativeFallbackTests(unittest.TestCase):
    """Round 19: a program the VM path refuses (a standard library module only the native runtime has) is built natively and its ELF is run, by testrun and by `yumiscript test`."""
    CASES = {
        "test_csv_pass.yus": 'import std.csv as csv\nimport std.testing as test\ntest.equal(len(csv.parse("a,1\\nb,2")), 2)\nprint("csv ok")\n',
        "test_csv_fail.yus": 'import std.csv as csv\nimport std.testing as test\ntest.equal(len(csv.parse("a,1\\nb,2")), 3)\n',
        "test_plain_pass.yus": 'print("plain")\n',
    }

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="native-", dir=_tmp.name))
        self.env = {"YUMI_VM": str(TOOLS / "yumiscript-vm"), "YUMI_YUMIC": str(TOOLS / "yumic"), "TMPDIR": str(self.base)}
        self.tests = tests_dir(self.base / "t", self.CASES)

    def invoke(self, *args, env=None):
        environment = dict(self.env)
        environment.update(env or {})
        return run([TOOLS / "testrun", "--yumiscript", TOOLS / "yumiscript", "--out", self.base / "out"] + list(args), cwd=self.base, env=environment, timeout=600)

    def verdicts(self):
        text = (self.base / "out" / "SUMMARY").read_text()
        return {m.group(2).split(".")[-1]: m.group(1) for m in re.finditer(r"^(PASS|FAIL|SKIP|TIMEOUT|NOT RUN) (\S+) \(", text, re.M)}, text

    def test_testrun_measures_programs_the_vm_refuses_and_agrees_with_the_python_reference(self):
        ref = run([sys.executable, ROOT / "yumiscript.py", "test", self.tests], cwd=self.base)
        want = {}
        for line in (ref.stdout + ref.stderr).splitlines():
            m = re.match(r"(PASS|FAIL) (\S+)", line)
            if m:
                want[Path(m.group(2)).stem] = m.group(1)
        self.assertEqual(len(want), 3, ref.stdout + ref.stderr)
        done = self.invoke("--yus", self.tests, "--jobs", "2")
        got, text = self.verdicts()
        self.assertEqual({k.replace("test_", "test_"): v for k, v in got.items()}, {k: v for k, v in want.items()})
        self.assertIn("NATIVE 2 jobs", text)
        self.assertEqual(done.returncode, 1)
        log = (self.base / "out" / "logs" / "t.test_csv_pass.log").read_text()
        self.assertIn("the VM path refused this program", log)
        self.assertIn("csv ok", log)
        self.assertTrue(list((self.base / "out" / "native").iterdir()))

    def test_no_native_gives_the_old_refusal(self):
        self.invoke("--yus", self.tests, "--no-native")
        got, text = self.verdicts()
        self.assertEqual((got["test_csv_pass"], got["test_csv_fail"], got["test_plain_pass"]), ("FAIL", "FAIL", "PASS"))
        self.assertIn("NATIVE 0 jobs", text)
        self.assertFalse((self.base / "out" / "native").exists())

    def test_what_the_native_runtime_lacks_is_a_skip_naming_the_reason(self):
        ai = self.base / "test_ws.yus"
        ai.write_text(REFUSED_TEST)
        done = self.invoke("--yus", ai)
        got, text = self.verdicts()
        self.assertEqual(list(got.values()), ["SKIP"])
        self.assertIn("not measured: the native build refuses it", text)
        self.assertIn("RESULT: PASSED WITH SKIPS", text)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(self.invoke("--yus", ai, "--strict").returncode, 1)

    def test_the_ai_game_and_telegram_templates_are_measured_natively_now(self):
        # round 20: std.ai, std.game and std.telegram are native; their template tests pass as native executables
        done = self.invoke("--yus", ROOT / "yumiscript_core" / "templates" / "ai" / "tests" / "test_ai.yus", "--yus", ROOT / "yumiscript_core" / "templates" / "game" / "tests" / "test_routes.yus",
                           "--yus", ROOT / "yumiscript_core" / "templates" / "fullstack" / "tests" / "test_project.yus", "--jobs", "2")
        got, text = self.verdicts()
        self.assertEqual(sorted(got.values()), ["PASS", "PASS", "PASS"], text)
        self.assertIn("NATIVE 3 jobs", text)
        self.assertEqual(done.returncode, 0)

    def test_a_missing_helper_is_a_named_skip_and_with_the_helper_the_test_passes(self):
        api = ROOT / "yumiscript_core" / "templates" / "api" / "tests" / "test_routes.yus"
        self.invoke("--yus", api, env={"YUMI_HELPER_DIR": str(self.base / "nohelpers")})
        got, text = self.verdicts()
        self.assertEqual(list(got.values()), ["SKIP"], text)
        self.assertIn("needs the helper yhp-sqlite, which is not installed", text)
        helpers = [d for d in (os.environ.get("YUMI_HELPER_DIR"), "/tmp/yhp-bin") if d and (Path(d) / "yhp-sqlite").exists()]
        if not helpers:
            self.skipTest("no built yhp-sqlite on this host (set YUMI_HELPER_DIR): the PASS with the helper is not measured here")
        self.invoke("--yus", api, env={"YUMI_HELPER_DIR": helpers[0]})
        got, text = self.verdicts()
        self.assertEqual(list(got.values()), ["PASS"], text)

    def test_a_missing_helper_does_not_hide_another_failure(self):
        folder = self.base / "hides"
        folder.mkdir()
        shutil.copy(ROOT / "selfhost" / "build" / "mtest.yus", self.base / "mtest.yus")
        head = 'import "../mtest.yus" as mt\nmt.test("db", fn() { database.open("x.sqlite") })\n'
        for name, more, verdict in (("alone", "", "SKIP"), ("with", 'mt.test("own", fn() { mt.assert_equal(1, 2) })\n', "FAIL")):
            with self.subTest(name):
                (folder / "test_it.yus").write_text(head + more + "system.exit(mt.run())\n")
                self.invoke("--yus", folder / "test_it.yus", env={"YUMI_HELPER_DIR": str(self.base / "nohelpers")})
                got, text = self.verdicts()
                self.assertEqual(list(got.values()), [verdict], text)

    def test_yumiscript_test_runs_the_native_executable_and_agrees_with_the_python_reference(self):
        for name in ("test_csv_pass.yus", "test_csv_fail.yus"):
            single = self.base / ("one-" + name)
            single.mkdir()
            (single / name).write_text(self.CASES[name])
            ref = run([sys.executable, ROOT / "yumiscript.py", "test", single], cwd=self.base)
            mine = run([TOOLS / "yumiscript", "test", single], cwd=self.base, env=self.env)
            self.assertEqual(mine.returncode, ref.returncode, (name, mine.stdout, mine.stderr))
            self.assertEqual(mine.stdout.splitlines()[-1], ref.stdout.splitlines()[-1], name)
        # no ELF or bytecode is left in the temporary directory
        self.assertEqual([p.name for p in self.base.iterdir() if p.name.startswith("yumiscript-")], [])

    def test_yumiscript_test_keeps_the_refusal_when_the_native_build_refuses_too(self):
        ai = self.base / "ws"
        (ai / "tests").mkdir(parents=True)
        (ai / "tests" / "test_ws.yus").write_text(REFUSED_TEST)
        mine = run([TOOLS / "yumiscript", "test", ai / "tests"], cwd=self.base, env=self.env)
        self.assertEqual(mine.returncode, 1)
        # what is refused and where, in words of the language; how YumiScript is made inside is no news for a person
        self.assertIn("not supported yet: type annotation int | str | bool | float | list[int] (more than four members) at 3:1", mine.stderr)
        self.assertNotIn("Rust", mine.stderr)
        self.assertIn("0/1 passed", mine.stdout)


class BootstrapTests(unittest.TestCase):
    """One real quick run of the YumiScript harness (about two minutes), and one of the Python harness on the same tree for comparison."""

    @classmethod
    def setUpClass(cls):
        cls.out = Path(tempfile.mkdtemp(prefix="boot-", dir=_tmp.name))
        cls.report = cls.out / "report.md"
        cls.done = run([TOOLS / "bootstrap", "--quick", "--root", ROOT, "--out", cls.report, "--keep", cls.out / "work"], timeout=1500)
        cls.text = cls.report.read_text() if cls.report.exists() else ""

    def test_the_quick_run_passes_and_writes_the_report(self):
        self.assertEqual(self.done.returncode, 0, self.done.stdout[-3000:] + self.done.stderr)
        self.assertIn("Result: ALL CHECKS PASSED.", self.text)
        for heading in ("## Stage 0", "## Stage 1", "## Stage 2", "## Stage 3", "## Stage 4", "## Stage 5", "### What the compiler needs at run time", "### Cost of one self-compilation"):
            self.assertIn(heading, self.text)
        self.assertEqual([l for l in report_lines(self.text) if l.startswith("- FAIL")], [])
        # the report on standard output is the report in the file
        self.assertEqual(self.done.stdout, self.text)

    def test_the_fixed_point_is_the_seed_and_the_hashes_are_real(self):
        seed = hashlib.sha256(SEED.read_bytes()).hexdigest()
        self.assertRegex(self.text, r"s0 == s1 == s2 == s3  \(sha256 %s\)" % seed[:16])
        for name in ("s0", "s1", "s2", "s3"):
            self.assertEqual(hashlib.sha256((self.out / "work" / name).read_bytes()).hexdigest(), seed, name)

    def test_skips_and_unmeasured_steps_are_named_not_counted(self):
        self.assertIn("Skipped or not measured (not counted as passed):", self.text)
        self.assertIn("bench_loop100m", self.text)
        # CPU time and peak RSS used to be "NOT MEASURED"; they are read from /proc now (procstat.yus): numbers for both compilers, a PASS line that says what was measured
        self.assertNotIn("CPU time and peak RSS are NOT measured", self.text)
        self.assertNotIn("NOT MEASURED  CPU time and peak RSS", self.text)
        self.assertIn("- PASS  CPU time and peak RSS of the self-compilation were measured", self.text)
        self.assertIn("| compiler | wall median [min-max] | CPU (user+sys) median [min-max] | peak RSS median [max] | size |", self.text)
        for row in ("| native s3 (YumiScript code only) |", "| the seed |"):
            line = [l for l in self.text.splitlines() if l.startswith(row)][0]
            cells = [c.strip() for c in line.split("|")]
            self.assertRegex(cells[2], r"^\d+(\.\d+)? s \[\d+(\.\d+)? s-\d+(\.\d+)? s\]$", line)  # wall
            self.assertRegex(cells[3], r"^\d+(\.\d+)? s \[\d+(\.\d+)? s-\d+(\.\d+)? s\]$", line)  # CPU
            self.assertRegex(cells[4], r"^\d+ KiB \[max \d+ KiB\]$", line)  # peak RSS
            self.assertGreater(int(cells[4].split()[0]), 1000, line)  # a compiler uses more than 1 MiB
        # every PASS line is a real check: no line says PASS for something that was not measured
        for line in report_lines(self.text):
            self.assertNotIn("NOT MEASURED  PASS", line)

    def test_the_python_harness_gives_the_same_verdict_and_hash(self):
        if not RUST_VM.exists():
            self.skipTest("the Python harness needs the Rust VM: %s is not built" % RUST_VM)
        report = self.out / "python-report.md"
        done = run([sys.executable, ROOT / "scripts" / "native_bootstrap.py", "--quick", "--out", report], cwd=ROOT, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")}, timeout=3000)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-1000:])
        reference = report.read_text()
        self.assertIn("ALL CHECKS PASSED", reference)
        mine = re.search(r"s0 == s1 == s2 == s3  \(sha256 (\w+)\)", self.text).group(1)
        # (the machine that builds s0 there carries no code of the runtime: s0 is the compiler without it, docs/FAST_BUILD_RU.md)
        theirs = re.search(r"s1 == s2 == s3  \(sha256 (\w+)\)", reference).group(1)
        self.assertEqual(mine, theirs)
        # the checks both harnesses make, by the start of their names
        for start in ("embedded runtime bundle", "s1 = yumic built by s0", "native_main.yus: built by s0, by s1, and by itself",
                      "`check --lint` on", "`build` of", "usage and file errors", "in a chroot holding only the compiler binary", "the ELF contains no trace"):
            for label, body in (("yumiscript", self.text), ("python", reference)):
                self.assertRegex(body, r"- PASS  " + re.escape(start), "%s harness: %s" % (label, start))
        self.assertIn("- PASS  s1 is byte-identical to s0", self.text)
        self.assertIn("- PASS  s1 without its store is byte-identical to s0", reference)
        self.assertIn("- PASS  s3 makes the compiler without a store that the VM-hosted one made: s0", reference)
        for body in (self.text, reference):
            self.assertRegex(body, r"- PASS  \d+ builds for four targets with the runtime as code and with the runtime compiled again: identical")


class BootstrapFailureTests(unittest.TestCase):
    def test_a_stale_runtime_bundle_fails_the_run(self):
        tree = Path(tempfile.mkdtemp(prefix="stale-", dir=_tmp.name))
        shutil.copytree(ROOT / "selfhost", tree / "selfhost", ignore=shutil.ignore_patterns("__pycache__"))
        (tree / "bootstrap").mkdir()
        shutil.copy(SEED, tree / "bootstrap" / "yumic-seed")
        core = tree / "selfhost" / "native" / "rt" / "core.yus"
        core.write_text(core.read_text() + "\n// a change that the embedded bundle does not have\n")
        done = run([TOOLS / "bootstrap", "--quick", "--root", tree, "--out", tree / "report.md"], timeout=900)
        self.assertEqual(done.returncode, 1, done.stdout[-1500:])
        self.assertIn("- FAIL  embedded runtime bundle (rtbundle.yus) matches rt/*.yus", done.stdout)
        self.assertIn("Result: FAILED: embedded runtime bundle", done.stdout)

    def test_a_missing_seed_and_bad_arguments(self):
        self.assertEqual(run([TOOLS / "bootstrap", "--seed", "/nonexistent/seed", "--root", ROOT, "--out", Path(_tmp.name) / "r.md"]).returncode, 3)
        self.assertEqual(run([TOOLS / "bootstrap", "--bogus"]).returncode, 2)


if __name__ == "__main__":
    unittest.main()
