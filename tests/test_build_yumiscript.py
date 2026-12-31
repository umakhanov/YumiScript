"""Tests of the build tools written in YumiScript (selfhost/build/*.yus), built by the seed compiler and run as native ELF files.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_build_yumiscript

Differential against the Python scripts they replace (scripts/gen_rt_bundle.py; hashlib / GNU `sha256sum` / GNU `tar` / `tarfile`), plus negative
cases (stale bundle, missing files, corrupted checksum lists, a runtime the tool was not built from). The tools are compiled once per run with
`bootstrap/yumic-seed build ... --profile=v3`; nothing in them needs Python, Rust or a shell, only the tests do.
"""
import hashlib
import importlib.util
import os
import random
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "bootstrap" / "yumic-seed"
BUILD_DIR = ROOT / "selfhost" / "build"
GNU_SHA = shutil.which("sha256sum")
GNU_TAR = shutil.which("tar")
SKIPPED = []  # tests that could not run for lack of a reference tool are listed by tearDownModule: SKIP is not PASS

_tmp = None
_tools = {}


def native_run(args, cwd=None, timeout=300):
    done = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, env={}, timeout=timeout)
    return done.returncode, done.stdout, done.stderr


def build_tool(compiler, source, out, *extra):
    code, stdout, stderr = native_run([compiler, "build", source, "-o", out, "--profile=v3", *extra])
    if code != 0:
        raise AssertionError("cannot build %s: %s%s" % (source, stdout.decode(), stderr.decode()))
    return out


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="yumiscript-buildtest-"))
    _tools["gen"] = build_tool(SEED, BUILD_DIR / "gen_rt_bundle.yus", _tmp / "gen_rt_bundle")
    # the build tool uses std.crypto.sha256_file / std.files.stat / list_dir, which the committed seed does not know:
    # a compiler built from this tree (by the seed) builds it
    _tools["yumic"] = build_tool(SEED, ROOT / "selfhost" / "yumic.yus", _tmp / "yumic_tree")
    _tools["build"] = build_tool(_tools["yumic"], BUILD_DIR / "build.yus", _tmp / "build")


def tearDownModule():
    shutil.rmtree(_tmp, ignore_errors=True)
    if SKIPPED:
        print("\nbuild tests: not run for lack of a reference tool: " + ", ".join(SKIPPED), file=sys.stderr)


def gen(*args, cwd=None):
    return native_run([_tools["gen"], *args], cwd=cwd)


def build(*args, cwd=None, timeout=300):
    return native_run([_tools["build"], *args], cwd=cwd, timeout=timeout)


def load_python_generator(tree):
    """scripts/gen_rt_bundle.py loaded as a module with its paths pointed at TREE (a directory shaped like the repository)."""
    spec = importlib.util.spec_from_file_location("gen_rt_bundle_ref", ROOT / "scripts" / "gen_rt_bundle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = Path(tree)
    module.NATIVE = Path(tree) / "selfhost" / "native"
    module.STD = Path(tree) / "selfhost" / "std"
    module.OUT = module.NATIVE / "rtbundle.yus"
    return module


def make_tree(base, runtime):
    """A minimal repository: selfhost/native/driver.yus and rt/*.yus (RUNTIME maps name -> bytes) and the list line in driver.yus."""
    native = Path(base) / "selfhost" / "native"
    (native / "rt").mkdir(parents=True)
    names = list(runtime)
    (native / "driver.yus").write_text("// x\nlet RUNTIME_FILES = [%s]\n" % ", ".join('"%s"' % n for n in names), encoding="utf-8")
    for name, body in runtime.items():
        (native / "rt" / (name + ".yus")).write_bytes(body)
    (Path(base) / "selfhost" / "std").mkdir(parents=True)  # the std modules bundled with the runtime (STD_MODULES)
    for name in ("_debug", "decimal", "datetime", "random", "compression", "network", "statistics", "config", "xml", "tasks", "parallel", "clib", "secrets", "regex", "testing", "errors", "validation", "sqlite", "database", "web", "ui", "draw", "http", "html", "chart", "qr", "video", "accounts", "site", "image", "archive", "game", "ai", "api", "grpc", "email", "threading", "telegram", "async", "_ui_host_web", "_values"):
        (Path(base) / "selfhost" / "std" / (name + ".yus")).write_bytes(("// std.%s stand-in\n" % name).encode())
    (Path(base) / "selfhost" / "std" / "_py.yus").write_bytes(b"// helper file imported by a std module\n")
    (Path(base) / "selfhost" / "std" / "sqlite.yus").write_bytes(b'// std.sqlite stand-in\nimport "_sqlite_client.yus" as client\nimport "_sqlscan.yus" as sqlscan\n')
    (Path(base) / "selfhost" / "std" / "_sqlscan.yus").write_bytes(b"// SQL text helpers stand-in\n")
    (Path(base) / "selfhost" / "std" / "_sqlite_client.yus").write_bytes(b"// the sqlite client stand-in (a symbolic link in the repository)\n")
    # std.web imports files outside selfhost/std by relative paths, which the bundle names by their repository path ("ecosystem/codec", "ecosystem/http/http")
    (Path(base) / "selfhost" / "std" / "web.yus").write_bytes(b'// std.web stand-in\nimport "_reload.yus" as reload\nimport "../../ecosystem/http/http.yus" as http\nimport "../../ecosystem/codec.yus" as codec\n')
    (Path(base) / "selfhost" / "std" / "_reload.yus").write_bytes(b"// reload id stand-in\n")
    (Path(base) / "ecosystem" / "http").mkdir(parents=True)
    (Path(base) / "ecosystem" / "http" / "http.yus").write_bytes(b'// http stand-in\nimport "../codec.yus" as codec\nimport "log.yus" as log\n')
    (Path(base) / "ecosystem" / "http" / "log.yus").write_bytes(b"// log stand-in\n")
    (Path(base) / "ecosystem" / "codec.yus").write_bytes(b"// codec stand-in\n")
    (Path(base) / "selfhost" / "std" / "testing.yus").write_bytes(b'// std.testing stand-in\nimport "_py.yus" as _py\nimport "notes.txt" as no\n')
    return Path(base)


def copy_selfhost(copy):
    """selfhost/ with the link selfhost/std/_sqlite_client.yus followed (the copy holds the client's text, like a git archive on a system without links)."""
    shutil.copytree(ROOT / "selfhost", copy / "selfhost", ignore=shutil.ignore_patterns("__pycache__"))
    copy_ecosystem(copy)


def copy_ecosystem(dest):
    """The ecosystem files the std modules import, transitively (the bundle carries them under their repository paths): the whole directory, so a new import does not break the copy."""
    shutil.copytree(ROOT / "ecosystem", Path(dest) / "ecosystem", dirs_exist_ok=True)


def copy_real_tree(dest):
    """The files gen_rt_bundle needs, copied from the repository, with the Python script."""
    dest = Path(dest)
    shutil.copytree(ROOT / "selfhost" / "native" / "rt", dest / "selfhost" / "native" / "rt")
    for name in ("driver.yus", "rtbundle.yus"):
        shutil.copy(ROOT / "selfhost" / "native" / name, dest / "selfhost" / "native" / name)
    (dest / "selfhost" / "std").mkdir(parents=True)
    for std_file in ("decimal", "datetime", "random", "compression", "network", "statistics", "config", "xml", "tasks", "parallel", "clib", "secrets", "regex", "testing", "errors", "validation", "sqlite", "database", "web", "ui", "draw", "collections", "http", "html", "chart", "qr", "video", "accounts", "site", "image", "archive", "game", "ai", "api", "grpc", "email", "threading", "telegram", "async", *(p.stem for p in (ROOT / "selfhost" / "std").glob("_*.yus"))):
        shutil.copy(ROOT / "selfhost" / "std" / (std_file + ".yus"), dest / "selfhost" / "std" / (std_file + ".yus"))
    shutil.copytree(ROOT / "selfhost" / "build", dest / "selfhost" / "build", ignore=shutil.ignore_patterns("__pycache__"))   # std.compression imports deflate/gzip/zipwriter
    shutil.copy(ROOT / "selfhost" / "errtext.yus", dest / "selfhost" / "errtext.yus")      # zipreader imports it (std.archive)
    copy_ecosystem(dest)
    (dest / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "gen_rt_bundle.py", dest / "scripts" / "gen_rt_bundle.py")
    return dest


class GenRtBundleTests(unittest.TestCase):
    def test_output_is_byte_identical_to_python_on_the_current_tree(self):
        out = _tmp / "bundle_tree.yus"
        code, stdout, _ = gen("--root=%s/" % ROOT, "--out=%s" % out)
        self.assertEqual(code, 0)
        wanted = load_python_generator(ROOT).render().encode("utf-8")
        self.assertEqual(out.read_bytes(), wanted)
        self.assertEqual(out.read_bytes(), (ROOT / "selfhost" / "native" / "rtbundle.yus").read_bytes())
        self.assertIn(b"(%d bytes, %d files)" % (len(wanted), len(list((ROOT / "selfhost" / "native" / "rt").glob("*.yus")))), stdout)

    def test_write_message_and_default_paths_equal_the_python_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            native_tree = copy_real_tree(Path(tmp) / "n")
            python_tree = copy_real_tree(Path(tmp) / "p")
            for t in (native_tree, python_tree):
                (t / "selfhost" / "native" / "rtbundle.yus").unlink()
            code, out_native, _ = gen("--root=%s/" % native_tree)
            done = subprocess.run([sys.executable, str(python_tree / "scripts" / "gen_rt_bundle.py")], capture_output=True)
            self.assertEqual((code, done.returncode), (0, 0))
            self.assertEqual(out_native, done.stdout)  # "wrote selfhost/native/rtbundle.yus (N bytes, K files)"
            self.assertEqual((native_tree / "selfhost/native/rtbundle.yus").read_bytes(), (python_tree / "selfhost/native/rtbundle.yus").read_bytes())

    def test_difficult_text_matches_python(self):
        runtime = {
            "plain": b"fn a() { return 1 }\n",
            "quotes": b'let s = "he said \\"hi\\"" // a \\ backslash \\\\ and \\n text\n',
            "controls": b"tab\there\x01\x02\x1f\x7f end\x00nul\n\x0b\x0c\n",
            "unicode": "héllo 日本語 \U0001f600     end\n".encode("utf-8"),
            "crlf": b"one\r\ntwo\rthree\nfour\r\n",
            "empty": b"",
            "nonl": b"no final newline",
            "d1gits_9": b"x\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            tree = make_tree(tmp, runtime)
            out = Path(tmp) / "out.yus"
            code, _, err = gen("--root=%s/" % tree, "--out=%s" % out)
            self.assertEqual(code, 0, err)
            self.assertEqual(out.read_bytes(), load_python_generator(tree).render().encode("utf-8"))

    def test_runtime_list_is_read_like_the_python_regexp(self):
        runtime = {"alpha": b"a\n", "beta": b"b\n"}
        with tempfile.TemporaryDirectory() as tmp:
            tree = make_tree(tmp, runtime)
            # a decoy that the regexp does not match (indented / unterminated), then the real line, then a second list that must be ignored
            (tree / "selfhost/native/driver.yus").write_text(
                '  let RUNTIME_FILES = ["zzz"]\nlet RUNTIME_FILES = ["gamma"\nlet RUNTIME_FILES = ["alpha", "Bad-Name", "beta", "", "x y"]\nlet RUNTIME_FILES = ["beta"]\n', encoding="utf-8")
            out = Path(tmp) / "out.yus"
            code, _, err = gen("--root=%s/" % tree, "--out=%s" % out)
            self.assertEqual(code, 0, err)
            self.assertEqual(out.read_bytes(), load_python_generator(tree).render().encode("utf-8"))
            self.assertIn(b'let NAMES = ["alpha", "beta"]', out.read_bytes())

    def test_check_mode_exit_codes_match_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = copy_real_tree(Path(tmp) / "t")
            bundle = tree / "selfhost" / "native" / "rtbundle.yus"

            def both():
                code, out, _ = gen("--check", "--root=%s/" % tree)
                done = subprocess.run([sys.executable, str(tree / "scripts" / "gen_rt_bundle.py"), "--check"], capture_output=True)
                return code, done.returncode, out

            native_code, python_code, out = both()
            self.assertEqual((native_code, python_code), (0, 0))
            self.assertEqual(out, b"rtbundle.yus is up to date\n")
            good = bundle.read_bytes()
            # a stale bundle: one runtime source changed after the bundle was written
            rt = tree / "selfhost" / "native" / "rt" / "core.yus"
            rt.write_bytes(rt.read_bytes() + b"\n// changed\n")
            native_code, python_code, out = both()
            self.assertEqual((native_code, python_code), (1, 1))
            self.assertIn(b"is stale", out)
            rt.write_bytes(rt.read_bytes()[: -len(b"\n// changed\n")])
            self.assertEqual(both()[:2], (0, 0))
            # a bundle with one byte changed
            bundle.write_bytes(good[:-3] + b"X" + good[-2:])
            self.assertEqual(both()[:2], (1, 1))
            # a missing bundle
            bundle.unlink()
            self.assertEqual(both()[:2], (1, 1))
            # --check never writes
            self.assertFalse(bundle.exists())
            # a runtime file that is gone: both tools fail with status 1
            bundle.write_bytes(good)
            rt.unlink()
            native_code, python_code, _ = both()
            self.assertEqual((native_code, python_code), (1, 1))

    def test_usage_and_io_errors(self):
        code, out, _ = gen("--bogus")
        self.assertEqual(code, 2)
        self.assertIn(b"usage:", out)
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = gen("--root=%s/" % tmp)  # no selfhost/native/driver.yus at all
            self.assertEqual(code, 1)
            code, _, err = gen("--root=%s/" % ROOT, "--out=%s/missing_dir/x.yus" % tmp)
            self.assertEqual(code, 1)


class BundleCommandTests(unittest.TestCase):
    def test_bundle_command_writes_what_python_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            native_tree = copy_real_tree(Path(tmp) / "n")
            python_tree = copy_real_tree(Path(tmp) / "p")
            # make both runtimes differ from the shipped bundle first, then regenerate with each tool
            for t in (native_tree, python_tree):
                core = t / "selfhost/native/rt/core.yus"
                core.write_bytes(core.read_bytes() + b"// extra \"quoted\" \\ line\n")
            self.assertEqual(build("bundle", "--check", "--root=%s/" % native_tree)[0], 1)
            code, out, _ = build("bundle", "--root=%s/" % native_tree)
            self.assertEqual(code, 0)
            done = subprocess.run([sys.executable, str(python_tree / "scripts/gen_rt_bundle.py")], capture_output=True)
            self.assertEqual(out, done.stdout)
            self.assertEqual((native_tree / "selfhost/native/rtbundle.yus").read_bytes(), (python_tree / "selfhost/native/rtbundle.yus").read_bytes())
            self.assertEqual(build("bundle", "--check", "--root=%s/" % native_tree)[0], 0)


class CompilerCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # `_tools["yumic"]` = the seed builds yumic from this tree; s1 = that compiler builds yumic again. The seed's own runtime does not know
        # the functions added after it was committed, so its build differs from the next generation in the compiler's own runtime code: the
        # fixed point starts one generation later (s2 == s3 in docs/stages/g.md); the tool is built by that compiler (`_tools["build"]`)
        # s1 is the DEFAULT build of `yumic build`: it names module paths relative to the main program (docs/BUILD_ON_YUMISCRIPT.md), so it equals the
        # --reproducible build that `build compiler` writes (selfhost/build/build.yus) and does not depend on the directory
        cls.s1 = build_tool(_tools["yumic"], ROOT / "selfhost" / "yumic.yus", _tmp / "s1")

    def test_compiler_command_equals_the_seed_build_and_is_a_fixed_point(self):
        out = _tmp / "mc_from_tool"
        code, stdout, err = build("compiler", "-o", out, cwd=ROOT)
        self.assertEqual(code, 0, stdout + err)
        self.assertEqual(out.read_bytes(), self.s1.read_bytes(), "the in-process build differs from the seed's build of the same sources (S1 != S2)")
        self.assertTrue(os.access(out, os.X_OK))
        # the compiler it built compiles the tool itself, and that tool builds the same compiler again
        tool2 = build_tool(out, BUILD_DIR / "build.yus", _tmp / "build2")
        self.assertEqual(tool2.read_bytes(), _tools["build"].read_bytes(), "build tool built by S0 and by S1 differ")
        out2 = _tmp / "mc_from_tool2"
        self.assertEqual(native_run([tool2, "compiler", "-o", out2], cwd=ROOT)[0], 0)
        self.assertEqual(out2.read_bytes(), out.read_bytes())

    def test_verify_passes_against_the_seed_s1_and_fails_against_anything_else(self):
        code, out, err = build("verify", "--against=%s" % self.s1, cwd=ROOT)
        self.assertEqual(code, 0, out + err)
        for word in (b"PASS bundle", b"PASS deterministic", b"PASS embedded", b"PASS fixed point", b"all checks passed"):
            self.assertIn(word, out)
        broken = _tmp / "s1_broken"
        data = bytearray(self.s1.read_bytes())
        data[len(data) // 2] ^= 1
        broken.write_bytes(bytes(data))
        code, out, _ = build("verify", "--against=%s" % broken, cwd=ROOT)
        self.assertEqual(code, 1)
        self.assertIn(b"FAIL fixed point", out)
        code, out, _ = build("verify", "--against=%s" % (_tmp / "does_not_exist"), cwd=ROOT)
        self.assertEqual(code, 3)

    def test_repro_builds_are_identical(self):
        code, out, err = build("repro", "--runs=3", cwd=ROOT)
        self.assertEqual(code, 0, out + err)
        self.assertIn(b"reproducible: 3 builds", out)

    def test_build_does_not_depend_on_the_directory(self):
        # the same sources in another place, built from another working directory, give the same bytes
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "elsewhere" / "deeper"
            copy_selfhost(copy)
            out = Path(tmp) / "mc"
            code, stdout, err = build("compiler", "--root=%s/" % copy, "-o", out, cwd=tmp)
            self.assertEqual(code, 0, stdout + err)
            self.assertEqual(out.read_bytes(), self.s1.read_bytes())

    def test_stale_bundle_blocks_the_compiler_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "t"
            copy_selfhost(copy)
            core = copy / "selfhost/native/rt/core.yus"
            original = core.read_bytes()
            # a change that reaches the generated code: the text of the "uncaught exception" message
            self.assertIn(b'rt_tell("uncaught exception: ")', original)
            core.write_bytes(original.replace(b'rt_tell("uncaught exception: ")', b'rt_tell("uncaught exception (changed): ")'))
            out = Path(tmp) / "mc"
            code, stdout, err = build("compiler", "--root=%s/" % copy, "-o", out)
            self.assertEqual(code, 1)
            self.assertIn(b"stale", err)
            self.assertFalse(out.exists(), "no compiler may be written from a stale bundle")
            self.assertEqual(build("verify", "--root=%s/" % copy)[0], 1)
            # regenerating the bundle makes the build possible again, and the compiler then carries the new runtime (it differs from S1)
            self.assertEqual(build("bundle", "--root=%s/" % copy)[0], 0)
            code, stdout, err = build("compiler", "--root=%s/" % copy, "-o", out)
            self.assertEqual(code, 0, stdout + err)
            self.assertNotEqual(out.read_bytes(), self.s1.read_bytes())
            # the tool still has the old runtime inside: `verify` says so instead of passing
            code, stdout, _ = build("verify", "--root=%s/" % copy)
            self.assertEqual(code, 1)
            self.assertIn(b"FAIL embedded", stdout)

    def test_no_check_builds_from_a_stale_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "t"
            copy_selfhost(copy)
            core = copy / "selfhost/native/rt/core.yus"
            core.write_bytes(core.read_bytes() + b"\n// x\n")
            out = Path(tmp) / "mc"
            self.assertEqual(build("compiler", "--no-check", "--root=%s/" % copy, "-o", out)[0], 0)
            self.assertTrue(out.exists())

    def test_errors_of_the_compiler_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.yus"
            bad.write_text("let x = = 1\n")
            out = Path(tmp) / "bad_elf"
            code, stdout, err = build("compiler", "--source=%s" % bad, "-o", out, cwd=ROOT)
            self.assertEqual(code, 1)
            self.assertIn(b"E001", err)
            self.assertFalse(out.exists())
            unsupported = Path(tmp) / "unsupported.yus"
            unsupported.write_text("let r = missing_e\n")
            code, _, err = build("compiler", "--source=%s" % unsupported, "-o", out, cwd=ROOT)
            self.assertEqual(code, 1)
            self.assertFalse(out.exists())
            code, _, _ = build("compiler", "--source=%s" % (Path(tmp) / "missing.yus"), "-o", out, cwd=ROOT)
            self.assertEqual(code, 3)
            code, _, err = build("compiler", "--root=%s/" % tmp, "-o", out)  # no sources there
            self.assertIn(code, (1, 3))
            self.assertEqual(build("bogus")[0], 2)
            self.assertEqual(build()[0], 2)
            self.assertEqual(build("compiler", "--runtime=elsewhere")[0], 2)

    def test_compiled_hello_world_runs(self):
        out = _tmp / "mc_hello"
        self.assertEqual(build("compiler", "-o", out, cwd=ROOT)[0], 0)
        src = _tmp / "hello.yus"
        src.write_text('print("hello from " + "yumiscript")\n')
        elf = build_tool(out, src, _tmp / "hello")
        self.assertEqual(native_run([elf]), (0, b"hello from yumiscript\n", b""))


def sha256sum_line(path_text, data):
    return "%s  %s\n" % (hashlib.sha256(data).hexdigest(), path_text)


class SumsTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="sums-", dir=_tmp))
        rnd = random.Random(7)
        self.files = {
            "empty": b"",
            "text.txt": b"hello\n",
            "crlf.txt": b"a\r\nb\rc\n",
            "unicode.txt": "héllo 日本 \U0001f600\n".encode("utf-8"),
            "nul.bin": b"\x00\x01\x02\xff\xfe",
            "invalid.bin": b"abc\xc3\x28def\xed\xa0\x80\xf8\x88\x80\x80\x80",  # bad continuation, a surrogate, an overlong-lead byte
            "block55": b"x" * 55,
            "block56": b"x" * 56,
            "block64": b"y" * 64,
            "random.bin": bytes(rnd.randrange(256) for _ in range(100_000)),
            "random_small.bin": bytes(rnd.randrange(256) for _ in range(777)),
        }
        for name, data in self.files.items():
            (self.dir / name).write_bytes(data)

    def names(self):
        return sorted(self.files)

    def test_output_is_what_sha256sum_prints(self):
        names = self.names()
        code, out, err = build("sums", *names, cwd=self.dir)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.decode(), "".join(sha256sum_line(n, self.files[n]) for n in names))
        if GNU_SHA:
            gnu = subprocess.run([GNU_SHA, *names], cwd=self.dir, capture_output=True)
            self.assertEqual(out, gnu.stdout)
        else:
            SKIPPED.append("sha256sum (SumsTests.test_output_is_what_sha256sum_prints, GNU comparison)")

    def test_own_implementation_gives_the_same_digests(self):
        names = ["empty", "text.txt", "nul.bin", "invalid.bin", "block55", "block56", "block64", "random_small.bin"]
        code, out, err = build("sums", "--own", *names, cwd=self.dir)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.decode(), "".join(sha256sum_line(n, self.files[n]) for n in names))

    def test_own_implementation_on_a_large_binary(self):
        code, out, _ = build("sums", "--own", "random.bin", cwd=self.dir, timeout=600)
        self.assertEqual(code, 0)
        self.assertEqual(out.decode(), sha256sum_line("random.bin", self.files["random.bin"]))

    def test_output_file_and_sha256sum_can_check_it(self):
        names = self.names()
        code, out, _ = build("sums", "-o", "SHA256SUMS", *names, cwd=self.dir)
        self.assertEqual((code, out), (0, b""))
        text = (self.dir / "SHA256SUMS").read_text()
        self.assertEqual(text, "".join(sha256sum_line(n, self.files[n]) for n in names))
        if GNU_SHA:
            done = subprocess.run([GNU_SHA, "-c", "SHA256SUMS"], cwd=self.dir, capture_output=True)
            self.assertEqual(done.returncode, 0, done.stdout)
        else:
            SKIPPED.append("sha256sum (SumsTests.test_output_file_and_sha256sum_can_check_it)")

    def test_check_mode_reports_ok_and_failed(self):
        names = ["text.txt", "nul.bin", "empty"]
        build("sums", "-o", "LIST", *names, cwd=self.dir)
        code, out, _ = build("sums", "--check", "LIST", cwd=self.dir)
        self.assertEqual(code, 0)
        self.assertEqual(out.decode(), "".join("%s: OK\n" % n for n in names))
        (self.dir / "nul.bin").write_bytes(b"changed")
        code, out, err = build("sums", "--check", "LIST", cwd=self.dir)
        self.assertEqual(code, 1)
        self.assertEqual(out.decode(), "text.txt: OK\nnul.bin: FAILED\nempty: OK\n")
        (self.dir / "text.txt").unlink()
        code, out, _ = build("sums", "--check", "LIST", cwd=self.dir)
        self.assertEqual(code, 1)
        self.assertIn(b"text.txt: FAILED open or read", out)
        # a list without any proper line
        (self.dir / "JUNK").write_text("not a checksum line\n")
        self.assertEqual(build("sums", "--check", "JUNK", cwd=self.dir)[0], 1)
        self.assertEqual(build("sums", "--check", "NO_SUCH_LIST", cwd=self.dir)[0], 3)

    def test_missing_file_is_reported_and_the_others_are_still_listed(self):
        code, out, err = build("sums", "text.txt", "nope.txt", "empty", cwd=self.dir)
        self.assertEqual(code, 1)
        self.assertEqual(out.decode(), sha256sum_line("text.txt", b"hello\n") + sha256sum_line("empty", b""))
        self.assertIn(b"nope.txt", err)
        code, out, err = build("sums", ".", cwd=self.dir)  # a directory
        self.assertEqual((code, out), (1, b""))
        self.assertEqual(build("sums", cwd=self.dir)[0], 2)

    def test_names_with_unusual_characters_are_escaped_like_sha256sum(self):
        weird = {"sp ace.txt": b"1", "bs\\x.txt": b"2", "nl\nx.txt": b"3", "café.txt": b"4"}
        for name, data in weird.items():
            (self.dir / name).write_bytes(data)
        names = sorted(weird)
        code, out, err = build("sums", *names, cwd=self.dir)
        self.assertEqual(code, 0, err)
        if GNU_SHA:
            gnu = subprocess.run([GNU_SHA, *names], cwd=self.dir, capture_output=True)
            self.assertEqual(out, gnu.stdout)
        else:
            SKIPPED.append("sha256sum (SumsTests.test_names_with_unusual_characters)")
            self.assertIn(b"  sp ace.txt\n", out)
        # and the check mode reads the escaped names back
        build("sums", "-o", "W", *names, cwd=self.dir)
        code, out, _ = build("sums", "--check", "W", cwd=self.dir)
        self.assertEqual(code, 0)

    def test_list_option_and_a_big_binary(self):
        (self.dir / "files.txt").write_text("text.txt\nempty\n\nblock64\n")
        code, out, _ = build("sums", "--list=files.txt", cwd=self.dir)
        self.assertEqual(code, 0)
        self.assertEqual(out.decode(), "".join(sha256sum_line(n, self.files[n]) for n in ("text.txt", "empty", "block64")))
        # the seed compiler itself (890 KB, an ELF): the digest in the repository's own SHA256SUMS format
        code, out, _ = build("sums", str(SEED))
        self.assertEqual(code, 0)
        self.assertEqual(out.decode(), sha256sum_line(str(SEED), SEED.read_bytes()))

    def test_digest_of_files_over_8_mib_and_non_text(self):
        big = bytes((i * 31) & 255 for i in range(1 << 20)) * 9 + b"tail"  # 9 MiB + 4 bytes, not UTF-8
        (self.dir / "big.bin").write_bytes(big)
        code, out, err = build("sums", "big.bin", cwd=self.dir)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.decode(), sha256sum_line("big.bin", big))
        code, out, err = build("sums", "--own", "text.txt", "block64", cwd=self.dir)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.decode(), sha256sum_line("text.txt", self.files["text.txt"]) + sha256sum_line("block64", self.files["block64"]))

    def test_runs_on_the_python_reference_host_with_strict_text_decoding(self):
        # On the Python host `encoding.text` rejects invalid UTF-8 (the native runtime does not), so the binary file takes the arithmetic path.
        data = bytes(range(256)) * 2
        (self.dir / "ref.bin").write_bytes(data)
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(BUILD_DIR / "build.yus"), "--", "sums", "text.txt", "ref.bin"],
                              cwd=self.dir, capture_output=True, timeout=300, env={**os.environ, "PYTHONPATH": str(ROOT)})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode(), sha256sum_line("text.txt", b"hello\n") + sha256sum_line("ref.bin", data))


class TarTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="tar-", dir=_tmp))
        rnd = random.Random(11)
        long_name = "/".join(["d" * 60, "e" * 60, "f" * 20])
        self.files = {
            "a.txt": (b"hello\n", 0o644),
            "empty": (b"", 0o644),
            "block": (b"q" * 512, 0o644),
            "dir/run.sh": (b"#!/bin/sh\necho hi\n", 0o755),
            "dir/sub/bin.dat": (bytes(rnd.randrange(256) for _ in range(1000)), 0o644),
            "dir/sub/exact": (b"x" * 600, 0o644),
            long_name: (b"long\n", 0o644),
            "elf": (b"\x7fELF" + b"\x00" * 60, 0o755),
        }
        for name, (data, mode) in self.files.items():
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode)

    def test_archive_reads_back_with_python_tarfile(self):
        names = sorted(self.files)
        code, out, err = build("tar", "-o", "x.tar", "--prefix=yumiscript/", *names, cwd=self.dir)
        self.assertEqual(code, 0, err)
        self.assertIn(b"(10240 bytes, %d files)" % len(names), out)
        with tarfile.open(self.dir / "x.tar") as archive:
            members = archive.getmembers()
            self.assertEqual([m.name for m in members], ["yumiscript/" + n for n in names])
            for m in members:
                data, mode = self.files[m.name[len("yumiscript/"):]]
                self.assertEqual(archive.extractfile(m).read(), data)
                self.assertEqual((m.mode, m.mtime, m.uid, m.gid, m.uname, m.gname, m.type), (mode, 0, 0, 0, "", "", tarfile.REGTYPE), m.name)

    def test_archive_is_byte_identical_to_gnu_tar(self):
        if not GNU_TAR:
            SKIPPED.append("tar (TarTests.test_archive_is_byte_identical_to_gnu_tar)")
            self.skipTest("GNU tar not installed")
        names = sorted(self.files)
        code, _, err = build("tar", "-o", "mine.tar", "--prefix=yumiscript/", *names, cwd=self.dir)
        self.assertEqual(code, 0, err)
        gnu = subprocess.run([GNU_TAR, "--format=ustar", "--mtime=@0", "--owner=0", "--group=0", "--numeric-owner", "--transform=s,^,yumiscript/,", "-cf", "gnu.tar", *names],
                             cwd=self.dir, capture_output=True, env={"LC_ALL": "C", "PATH": os.environ.get("PATH", "")})
        self.assertEqual(gnu.returncode, 0, gnu.stderr)
        self.assertEqual((self.dir / "mine.tar").read_bytes(), (self.dir / "gnu.tar").read_bytes())

    def test_archive_does_not_depend_on_file_times_or_argument_order(self):
        names = sorted(self.files)
        build("tar", "-o", "one.tar", *names, cwd=self.dir)
        for name in names:
            os.utime(self.dir / name, (1_000_000_000, 1_000_000_000))
        build("tar", "-o", "two.tar", *reversed(names), "./a.txt", cwd=self.dir)  # reversed, plus a duplicate spelled "./a.txt" (stored once)
        first = (self.dir / "one.tar").read_bytes()
        second = (self.dir / "two.tar").read_bytes()
        self.assertEqual(first, second)

    def test_real_file_modes_and_the_sniffing_option(self):
        (self.dir / "private").write_bytes(b"secret-ish\n")
        (self.dir / "private").chmod(0o600)
        (self.dir / "script.txt").write_bytes(b"#!/bin/sh\n")  # looks executable, is not: the real mode wins
        (self.dir / "script.txt").chmod(0o640)
        code, _, err = build("tar", "-o", "real.tar", "private", "script.txt", "elf", cwd=self.dir)
        self.assertEqual(code, 0, err)
        with tarfile.open(self.dir / "real.tar") as archive:
            self.assertEqual({m.name: m.mode for m in archive.getmembers()}, {"private": 0o600, "script.txt": 0o640, "elf": 0o755})
        code, _, err = build("tar", "-o", "sniff.tar", "--sniff-modes", "private", "script.txt", "elf", cwd=self.dir)
        self.assertEqual(code, 0, err)
        with tarfile.open(self.dir / "sniff.tar") as archive:
            self.assertEqual({m.name: m.mode for m in archive.getmembers()}, {"private": 0o644, "script.txt": 0o755, "elf": 0o755})

    def test_tree_option_and_a_file_over_8_mib(self):
        big = bytes((i * 7 + (i >> 8)) & 255 for i in range(256)) * (8 * 4096 + 5)  # 8 MiB + 1280 bytes
        (self.dir / "dir" / "big.bin").write_bytes(big)
        code, out, err = build("tar", "-o", "tree.tar", "--prefix=p/", "--tree=dir", cwd=self.dir)
        self.assertEqual(code, 0, err)
        with tarfile.open(self.dir / "tree.tar") as archive:
            names = [m.name for m in archive.getmembers()]
            self.assertEqual(names, sorted("p/" + str(p.relative_to(self.dir)) for p in (self.dir / "dir").rglob("*") if p.is_file()))
            self.assertEqual(archive.extractfile("p/dir/big.bin").read(), big)
        os.symlink("a.txt", self.dir / "dir" / "link")
        code, _, err = build("tar", "-o", "bad.tar", "--tree=dir", cwd=self.dir)
        self.assertEqual(code, 3)
        self.assertIn(b"link", err)
        self.assertFalse((self.dir / "bad.tar").exists())

    def test_errors(self):
        code, _, err = build("tar", "-o", "x.tar", "missing", cwd=self.dir)
        self.assertEqual(code, 3)
        self.assertFalse((self.dir / "x.tar").exists())
        self.assertEqual(build("tar", "a.txt", cwd=self.dir)[0], 2)  # no -o
        self.assertEqual(build("tar", "-o", "x.tar", cwd=self.dir)[0], 2)  # no files
        long = "g" * 200
        (self.dir / long).write_bytes(b"x")  # 200 bytes, no slash to split on: ustar cannot hold it
        code, _, err = build("tar", "-o", "y.tar", long, cwd=self.dir)
        self.assertEqual(code, 1)
        self.assertIn(b"too long", err)


if __name__ == "__main__":
    unittest.main()
