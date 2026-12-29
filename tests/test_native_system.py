"""Tests of the system interface of native profile v3: std.files, std.cli, std.system.getenv / exit, std.logging.write.

Run:  YUMI_NATIVE_VM=native_runtime/target/release/yumiscript python3 -m unittest discover -s tests -p "test_native_system.py"

The probe programs in examples/native/system are compiled once with `--profile=v3`; every case runs the produced ELF with an
EMPTY environment (plus the variables a case sets) and runs the same program on the reference (`python3 yumiscript.py run FILE -- ARGS`),
then compares stdout, exit status and the stderr text.  Normalisations (only these): the `FILE:LINE:COL: ` prefix of reference error
texts, the random name of a temporary file (`tmpXXXXXXXX`), and the working directory path (the native and the reference run use two
identical directories).  Write cases also compare the whole resulting directory (names, kinds, modes, contents).
CPython's own UnicodeDecodeError texts are the oracle for the UTF-8 cases (random sequences, no reference run needed).
"""
import atexit
import os
import random
import re
import resource
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

REFERENCE_HOST = sys.version_info[:2] == (3, 13)
from pathlib import Path

from test_native_backend import ROOT, check_elf, compile_program, run_native
from test_native_v3 import strip_positions
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

PROBES = ROOT / "examples" / "native" / "system"
POSITION = re.compile(r"(?<!\S)[^\s:]+\.yus:\d+:\d+: ")
TEMP_NAME = re.compile(r"tmp[a-z0-9_]{8}")
MIB8 = 8 * 1024 * 1024
BUILT = {}
_BUILD_DIR = None


def build_dir():
    global _BUILD_DIR
    if _BUILD_DIR is None:
        _BUILD_DIR = Path(tempfile.mkdtemp(prefix="native_system_"))
        atexit.register(shutil.rmtree, str(_BUILD_DIR), True)
    return _BUILD_DIR


def build_source(source, name=None):
    source = Path(source)
    key = str(source)
    if key not in BUILT:
        output = build_dir() / (name or source.stem)
        done = compile_program(source, output, ("--profile=v3",))
        if done.returncode != 0:
            raise AssertionError("compile of %s failed: %s" % (source, done.stderr))
        BUILT[key] = output
    return BUILT[key]


def probe(name):
    return build_source(PROBES / (name + ".yus"))


def normalise(text, *directories):
    text = POSITION.sub("", text)
    for directory in directories:
        text = text.replace(str(directory), "<DIR>")
    return TEMP_NAME.sub("tmpXXXXXXXX", text)


def first_line(text):
    return text.splitlines()[0] if text else ""


def run_reference(source, args=(), env=None, cwd=None, stdin=None):
    return subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source), "--", *args],
                          capture_output=True, text=True, env={} if env is None else env, cwd=cwd, input=stdin, timeout=600)


def run_binary(binary, args=(), env=None, cwd=None, stdin=None, **options):
    return subprocess.run([str(binary), *args], capture_output=True, text=True, env={} if env is None else env,
                          cwd=cwd, input=stdin, timeout=120, **options)


def snapshot(root):
    """Everything below root: relative path -> (kind, permission bits, content)."""
    result = {}
    root = Path(root)
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            result[rel] = ("link", os.readlink(path))
        elif stat.S_ISDIR(mode):
            result[rel] = ("dir", stat.S_IMODE(mode))
        else:
            result[rel] = ("file", stat.S_IMODE(mode), path.read_bytes())
    return result


class SystemCase(unittest.TestCase):
    def pair(self, name, args=(), env=None, setup=None, stdin=None, expect_status=None):
        """Run the native probe and the reference on the same arguments in two identical fresh directories."""
        base = Path(tempfile.mkdtemp(prefix="nsys_"))
        self.addCleanup(shutil.rmtree, base, True)
        native_dir, reference_dir = base / "n", base / "r"
        for directory in (native_dir, reference_dir):
            directory.mkdir()
            if setup:
                setup(directory)
        binary = probe(name)
        native = run_binary(binary, args, env, native_dir, stdin)
        reference = run_reference(PROBES / (name + ".yus"), args, env, reference_dir, stdin)
        label = "%s %r" % (name, list(args))
        self.assertEqual(normalise(native.stdout, native_dir), normalise(reference.stdout, reference_dir), label)
        self.assertEqual(native.returncode, reference.returncode, label)
        self.assertEqual(first_line(normalise(native.stderr, native_dir)),
                         first_line(normalise(reference.stderr, reference_dir)), label)
        if expect_status is not None:
            self.assertEqual(native.returncode, expect_status, label)
        self.assertEqual(snapshot(native_dir), snapshot(reference_dir), label + ": directories differ")
        return native


def prepare(directory):
    """The files the read and exists cases look at."""
    d = Path(directory)
    (d / "empty.txt").write_bytes(b"")
    (d / "small.txt").write_text("hello\n日本語\n", encoding="utf-8")
    (d / "nonutf8.bin").write_bytes(b"ok\xff\xfe")
    (d / "sub").mkdir()
    (d / "sub" / "inner.txt").write_text("inner")
    (d / "sp ace.txt").write_text("space")
    (d / "new\nline.txt").write_text("newline")
    (d / "日本😀.txt").write_text("unicode name")
    (d / "it's.txt").write_text("single quote")
    (d / 'dq"it\'s.txt').write_text("both quotes")
    (d / "back\\slash.txt").write_text("backslash")
    (d / "loop").symlink_to("loop")
    (d / "link.txt").symlink_to("small.txt")
    (d / "dangling").symlink_to("nowhere")
    (d / "bytes.bin").write_bytes(bytes(range(256)))
    (d / "executable.sh").write_text("#!/bin/sh\n")
    os.chmod(d / "executable.sh", 0o755)
    (d / "readonly.txt").write_text("ro")
    os.chmod(d / "readonly.txt", 0o444)


class FilesReadTests(SystemCase):
    def test_read_text_paths_and_errors_match_the_reference(self):
        paths = ["small.txt", "empty.txt", "sub/inner.txt", "./small.txt", "sub/../small.txt", "small.txt/", "sub//inner.txt",
                 "sub/./inner.txt", "link.txt", "sp ace.txt", "new\nline.txt", "日本😀.txt", "it's.txt", 'dq"it\'s.txt',
                 "back\\slash.txt", "missing.txt", "nodir/missing.txt", "sub", "sub/", ".", "", "..", "small.txt/x", "loop",
                 "dangling", "nonutf8.bin", "a" * 300, "x/" * 3 + "y", "/etc/hostname-does-not-exist", "//", "/", "///",
                 "//nonexistent-root-dir/x", "./sub/../sub/inner.txt/"]
        self.pair("files_probe", ["read_text", *paths], setup=prepare)

    def test_read_bytes_matches_the_reference(self):
        self.pair("files_probe", ["read_bytes", "bytes.bin", "small.txt", "empty.txt", "nonutf8.bin", "sub", "missing", "", "link.txt",
                                  "dangling", "loop"], setup=prepare)

    def test_exists_matches_the_reference(self):
        self.pair("files_probe", ["exists", "small.txt", "empty.txt", "sub", "sub/", "", ".", "..", "/", "//", "missing", "small.txt/x",
                                  "link.txt", "dangling", "loop", "sub/../small.txt", "a" * 300, "nodir/x", "日本😀.txt", "sub/inner.txt/"],
                  setup=prepare)

    @unittest.skipUnless(REFERENCE_HOST, "the error texts of the reference are those of CPython 3.13; other CPython versions word them differently (the native texts follow 3.13)")
    def test_wrong_argument_types_and_embedded_nul(self):
        self.pair("files_probe", ["types"], setup=prepare)
        self.pair("files_probe", ["nul"], setup=prepare)

    def test_uncaught_file_error_text_and_status(self):
        native = self.pair("files_probe", ["uncaught", "missing.txt"], setup=prepare, expect_status=1)
        # the position of the call ("FILE:LINE:COL: ", like the reference) is stripped: the text after it is compared
        self.assertEqual(strip_positions(first_line(native.stderr)),
                         "YumiScript error: std.files.read_text: [Errno 2] No such file or directory: 'missing.txt'")

    def test_size_limit_of_8_mib(self):
        big = build_dir() / "limits"
        big.mkdir(exist_ok=True)
        (big / "exact.txt").write_bytes(b"a" * MIB8)
        (big / "over.txt").write_bytes(b"a" * (MIB8 + 1))
        (big / "exact.bin").write_bytes(bytes(range(256)) * (MIB8 // 256))
        (big / "over.bin").write_bytes(b"\x01" * (MIB8 + 1))
        (big / "multibyte.txt").write_bytes("é".encode() * (MIB8 // 2))
        for name in ("exact.txt", "over.txt", "multibyte.txt"):
            with self.subTest(file=name):
                self.pair("files_probe", ["size_text", str(big / name)])
        for name in ("exact.bin", "over.bin"):
            with self.subTest(file=name):
                self.pair("files_probe", ["size_bytes", str(big / name)])
        native = run_binary(probe("files_probe"), ["size_text", str(big / "over.txt")])
        self.assertEqual(normalise(native.stdout), "SIZE %d\n" % (MIB8 + 1))
        # the limit of a text is 256 MiB (docs/DECISIONS.md, 2026-12-25), asked before anything is read; a hole needs no disk
        with open(big / "over256.txt", "wb") as file:
            file.truncate(32 * MIB8 + 1)
        self.pair("files_probe", ["size_text", str(big / "over256.txt")])
        native = run_binary(probe("files_probe"), ["size_text", str(big / "over256.txt")])
        self.assertEqual(normalise(native.stdout), "ERR std.files.read_text: file exceeds 256 MiB; more with limit = BYTES\n")

    def test_partial_reads_from_a_slow_pipe(self):
        chunks = [b"first ", "второй ".encode(), b"", b"x" * 100000, b" end\n"]

        read_end, write_end = os.pipe()

        def feed():
            with os.fdopen(write_end, "wb", buffering=0) as stream:
                for chunk in chunks:
                    time.sleep(0.05)
                    if chunk:
                        stream.write(chunk)

        process = subprocess.Popen([str(probe("files_probe")), "read_text", "/dev/stdin"], stdin=read_end,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={})
        os.close(read_end)
        writer = threading.Thread(target=feed)
        writer.start()
        out, err = process.communicate()
        writer.join()
        expected = ("TEXT " + b"".join(chunks).decode() + "\n").encode()
        self.assertEqual(out, expected)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(err, b"")

    def test_utf8_error_texts_equal_cpythons(self):
        random.seed(20260205)
        alphabet = [0x00, 0x41, 0x7f, 0x80, 0x8f, 0x90, 0x9f, 0xa0, 0xbf, 0xc0, 0xc1, 0xc2, 0xdf, 0xe0, 0xe1, 0xec, 0xed, 0xee, 0xef,
                    0xf0, 0xf1, 0xf3, 0xf4, 0xf5, 0xf8, 0xff]
        samples = [b"\xff", b"\x80", b"\xc3", b"\xe3\x81", b"\xe3", b"\xf0\x9f\x98", b"\xf0\x9f", b"\xf0", b"\xed\xa0\x80",
                   b"\xc0\x80", b"\xe0\x80\x80", b"\xf4\x90\x80\x80", b"ok\xe6\x97", b"\xe6\x97\xa5", "日本語".encode(), "😀".encode(),
                   b"", b"plain ascii", b"a\xc3\xa9b\xc3"]
        while len(samples) < 450:
            samples.append(bytes(random.choice(alphabet) for _ in range(random.randint(1, 7))))
        directory = Path(tempfile.mkdtemp(prefix="nsys_utf8_"))
        self.addCleanup(shutil.rmtree, directory, True)
        paths = []
        for index, sample in enumerate(samples):
            path = directory / ("s%03d" % index)
            path.write_bytes(sample)
            paths.append(str(path))
        done = run_binary(probe("files_probe"), ["read_text_each", *paths])
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.split("\n")[:-1]
        self.assertEqual(len(lines), len(samples))
        invalid = 0
        for sample, line in zip(samples, lines):
            try:
                text = sample.decode("utf-8")
                expected = "OK %d %d" % (len(text), len(sample))
            except UnicodeDecodeError as error:
                invalid += 1
                expected = "ERR std.files.read_text: " + str(error)
            self.assertEqual(_strip(line), expected, repr(sample))
        self.assertGreater(invalid, 100)


class FilesWriteTests(SystemCase):
    def test_write_text_cases_match_the_reference(self):
        first = ["new.txt", "empty.txt", "small.txt", "./sub//n.txt", "sub/../up.txt", "日本😀 new.txt", "new\nline2.txt", "nodir/f.txt",
                 "sub", "sub/", "small.txt/", "", ".", "small.txt/x", "readonly.txt", "/proc/nonexistent-dir/f", "a" * 300, "x" * 200,
                 "it's.txt", "nodir/it's.txt", "//", "/", "executable.sh"]
        self.pair("files_probe", ["write_text", "hello\n日本語", *first], setup=prepare)
        self.pair("files_probe", ["write_text", "", "empty-new.txt", "small.txt", "link.txt"], setup=prepare)
        self.pair("files_probe", ["write_text", "through links", "link.txt", "dangling", "loop"], setup=prepare)

    def test_write_bytes_cases_match_the_reference(self):
        self.pair("files_probe", ["write_bytes", "0,1,2,127,128,254,255", "out.bin", "small.txt", "nodir/f.bin", "sub", "bytes.bin",
                                  "日本.bin"], setup=prepare)
        self.pair("files_probe", ["write_bytes", "", "empty.bin", "small.txt"], setup=prepare)

    def test_a_written_file_is_private_like_the_reference_and_has_no_leftovers(self):
        directory = Path(tempfile.mkdtemp(prefix="nsys_w_"))
        self.addCleanup(shutil.rmtree, directory, True)
        done = run_binary(probe("files_probe"), ["write_text", "data", "f.txt"], cwd=directory)
        self.assertEqual(done.stdout, "RESULT null\n")
        self.assertEqual(sorted(p.name for p in directory.iterdir()), ["f.txt"])
        self.assertEqual(stat.S_IMODE((directory / "f.txt").stat().st_mode), 0o600)
        self.assertEqual((directory / "f.txt").read_text(), "data")

    def test_a_device_or_a_pipe_is_written_to_and_never_replaced(self):
        # an atomic replace of /dev/null, run as root, put an ordinary file in its place for the whole machine: the test uses LINKS to the device
        # and a pipe of its own, so that code with the old behaviour destroys only the link
        def nodes(directory):
            os.symlink("/dev/null", directory / "null")
            os.mkfifo(directory / "pipe")
        for command, value, sent in (("write_text", "hello", b"hello"), ("write_bytes", "0,1,255", b"\x00\x01\xff")):
            for run in ("native", "reference"):
                with self.subTest(command=command, run=run):
                    directory = Path(tempfile.mkdtemp(prefix="nsys_n_"))
                    self.addCleanup(shutil.rmtree, directory, True)
                    nodes(directory)
                    reader = os.open(directory / "pipe", os.O_RDONLY | os.O_NONBLOCK)
                    self.addCleanup(os.close, reader)
                    argv = [command, value, "null", "pipe"]
                    done = run_binary(probe("files_probe"), argv, cwd=directory) if run == "native" else run_reference(PROBES / "files_probe.yus", argv, cwd=directory)
                    self.assertEqual(done.stdout, "RESULT null\nRESULT null\n", done.stderr)
                    self.assertTrue((directory / "null").is_symlink(), "the link to the device was replaced by a file")
                    self.assertTrue(stat.S_ISCHR(os.stat("/dev/null").st_mode))
                    self.assertTrue(stat.S_ISFIFO((directory / "pipe").lstat().st_mode), "the pipe was replaced by a file")
                    self.assertEqual(os.read(reader, 100), sent)
                    self.assertEqual(sorted(os.listdir(directory)), ["null", "pipe"])

    def test_make_executable_matches_the_reference(self):
        self.pair("files_probe", ["make_executable", "small.txt", "empty.txt", "executable.sh", "readonly.txt", "link.txt", "sub", "missing", "",
                                  "loop", "dangling", "small.txt/", "small.txt/x", "sub/inner.txt", "bytes.bin", "a" * 300], setup=prepare)

    def test_make_executable_sets_mode_0755(self):
        directory = Path(tempfile.mkdtemp(prefix="nsys_x_"))
        self.addCleanup(shutil.rmtree, directory, True)
        target = directory / "t"
        target.write_bytes(b"x")
        os.chmod(target, 0o600)
        done = run_binary(probe("files_probe"), ["make_executable", str(target)])
        self.assertEqual(done.stdout, "RESULT null\n")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)

    def test_large_write_is_complete(self):
        directory = Path(tempfile.mkdtemp(prefix="nsys_big_"))
        self.addCleanup(shutil.rmtree, directory, True)
        source = directory / "in.bin"
        payload = bytes((i * 7 + i // 256) % 256 for i in range(MIB8))
        source.write_bytes(payload)
        done = run_binary(build_source(PROBES / "transform_executable.yus"), [str(source), str(directory / "out.bin"), "copy"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((directory / "out.bin").read_bytes(), payload)
        self.assertEqual(stat.S_IMODE((directory / "out.bin").stat().st_mode), 0o755)

    def test_no_descriptors_leak_on_any_path(self):
        """With only 24 descriptors allowed, hundreds of failing reads and writes would hit EMFILE if one leaked."""
        def limit():
            resource.setrlimit(resource.RLIMIT_NOFILE, (24, 24))

        directory = Path(tempfile.mkdtemp(prefix="nsys_fd_"))
        self.addCleanup(shutil.rmtree, directory, True)
        prepare(directory)
        with open(directory / "over.txt", "wb") as file:
            file.truncate(32 * MIB8 + 1)                 # refused by its size: more than 256 MiB, in a hole
        binary = probe("files_probe")
        for path in ("sub", "nonutf8.bin", "missing", "over.txt", "small.txt/x"):
            done = subprocess.run([str(binary), "repeat_read_text", path, "300"], capture_output=True, text=True, env={},
                                  cwd=directory, preexec_fn=limit, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(first_line(done.stdout).split(" ")[:2], ["FAILURES", "300"], done.stdout)
            self.assertNotIn("Too many open files", done.stdout)
        for path in ("sub", "nodir/x", "small.txt"):
            done = subprocess.run([str(binary), "repeat_write_text", path, "data", "300"], capture_output=True, text=True, env={},
                                  cwd=directory, preexec_fn=limit, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertNotIn("Too many open files", done.stdout)
        self.assertEqual(sorted(p.name for p in directory.iterdir() if p.name.startswith("tmp")), [])

    def test_permission_errors(self):
        """EACCES / EPERM: as root the binary runs as the user `nobody` (setuid in the child), otherwise as the current user."""
        directory = Path(tempfile.mkdtemp(prefix="nsys_perm_"))
        self.addCleanup(shutil.rmtree, directory, True)
        binary = probe("files_probe")
        drop = None
        if os.geteuid() == 0:
            for path in (build_dir(), directory, binary):
                os.chmod(path, 0o755)

            def drop():
                os.setgid(65534)
                os.setuid(65534)
        (directory / "secret.txt").write_text("s")
        os.chmod(directory / "secret.txt", 0o000)
        (directory / "ro").mkdir()
        os.chmod(directory / "ro", 0o555)
        (directory / "locked").mkdir()
        (directory / "locked" / "inside.txt").write_text("i")
        os.chmod(directory / "locked", 0o000)
        done = subprocess.run([str(binary), "read_text", "secret.txt", "locked/inside.txt"], capture_output=True, text=True, env={},
                              cwd=directory, preexec_fn=drop, timeout=60)
        self.assertEqual(_strip(done.stdout), "ERR std.files.read_text: [Errno 13] Permission denied: 'secret.txt'\n"
                                      "ERR std.files.read_text: [Errno 13] Permission denied: 'locked/inside.txt'\n", done.stderr)
        done = subprocess.run([str(binary), "write_text", "x", "ro/f", "locked/f"], capture_output=True, text=True, env={}, cwd=directory,
                              preexec_fn=drop, timeout=60)
        self.assertEqual(TEMP_NAME.sub("tmpXXXXXXXX", _strip(done.stdout)).replace(str(directory), "<DIR>"),
                         "ERR std.files.write_text: [Errno 13] Permission denied: '<DIR>/ro/tmpXXXXXXXX'\n"
                         "ERR std.files.write_text: [Errno 13] Permission denied: '<DIR>/locked/tmpXXXXXXXX'\n")
        done = subprocess.run([str(binary), "exists", "locked/inside.txt", "ro", "secret.txt"], capture_output=True, text=True, env={},
                              cwd=directory, preexec_fn=drop, timeout=60)
        self.assertEqual(_strip(done.stdout), "ERR std.files.exists: [Errno 13] Permission denied: 'locked/inside.txt'\nEXISTS true\nEXISTS true\n")
        done = subprocess.run([str(binary), "make_executable", "/etc/passwd"], capture_output=True, text=True, env={}, cwd=directory,
                              preexec_fn=drop, timeout=60)
        self.assertEqual(_strip(done.stdout), "ERR std.files.make_executable: [Errno 1] Operation not permitted: '/etc/passwd'\n")
        os.chmod(directory / "locked", 0o700)
        os.chmod(directory / "ro", 0o700)
        os.chmod(directory / "secret.txt", 0o600)


class TransformTests(unittest.TestCase):
    def test_reads_transforms_and_writes_an_executable(self):
        directory = Path(tempfile.mkdtemp(prefix="nsys_tr_"))
        self.addCleanup(shutil.rmtree, directory, True)
        binary = build_source(PROBES / "transform_executable.yus")
        # text transformation: native result equals the reference result
        (directory / "in.txt").write_text("hello world\nsecond ünï line\n\nlast", encoding="utf-8")
        for who, command in (("native", [str(binary)]),
                             ("reference", [sys.executable, str(ROOT / "yumiscript.py"), "run", str(PROBES / "transform_executable.yus"), "--"])):
            out = directory / (who + ".txt")
            done = subprocess.run([*command, str(directory / "in.txt"), str(out), "text"], capture_output=True, text=True, env={}, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o755, who)
        self.assertEqual((directory / "native.txt").read_bytes(), (directory / "reference.txt").read_bytes())
        self.assertEqual((directory / "native.txt").read_text(encoding="utf-8"),
                         "1: HELLO WORLD\n2: SECOND üNï LINE\n3: \n4: LAST\n")
        # an executable: copy a native ELF through read_bytes / write_bytes / make_executable and run the copy
        hello = build_source(ROOT / "examples" / "native" / "v3" / "strings.yus")
        copy = directory / "copy"
        done = subprocess.run([str(binary), str(hello), str(copy), "copy"], capture_output=True, text=True, env={}, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "wrote %s %d\n" % (copy, hello.stat().st_size))
        self.assertEqual(copy.read_bytes(), hello.read_bytes())
        self.assertEqual(stat.S_IMODE(copy.stat().st_mode), 0o755)
        original = run_native(hello)
        copied = run_native(copy)
        self.assertEqual(copied.returncode, 0)
        self.assertEqual((copied.stdout, copied.stderr), (original.stdout, original.stderr))
        self.assertNotEqual(copied.stdout, "")
        check_elf(self, copy)

    def test_errors_of_the_driver_shape(self):
        directory = Path(tempfile.mkdtemp(prefix="nsys_tre_"))
        self.addCleanup(shutil.rmtree, directory, True)
        binary = build_source(PROBES / "transform_executable.yus")
        done = subprocess.run([str(binary), str(directory / "missing"), str(directory / "out"), "text"], capture_output=True, text=True,
                              env={}, timeout=60)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(strip_positions(first_line(done.stderr)), "YumiScript error: std.files.read_text: [Errno 2] No such file or directory: '%s'" % (directory / "missing"))
        self.assertEqual(list(directory.iterdir()), [])


class CliAndEnvironmentTests(SystemCase):
    def test_argument_lists_match_the_reference(self):
        cases = [[], [""], ["a"], ["a b", "c\td"], ["new\nline", "x\r\ny"], ["日本語", "é", "😀"], ["--x=1", "--y", "--", "--z", "--"],
                 ["--a=b=c", "-x", "-"], ["--a", "--a"], ["--", "--"], ["--=v"], ["--x=", "--y=="], ["--日本=語"], [" ", "  "],
                 ["'", '"', "\\", "$HOME", "`x`", "*", "?"], ["x" * 100000], [str(i) for i in range(2000)]]
        for args in cases:
            with self.subTest(args=[a[:20] for a in args][:8]):
                self.pair("cli_probe", args)

    def test_environment_variables_absent_empty_and_present(self):
        env = {"PROBE_SET": "value", "PROBE_EMPTY": "", "PROBE_UNI": "日本 é 😀", "PROBE_SPACE": " a b ", "PROBE_EQ": "a=b=c",
               "PROBE_NL": "line1\nline2", "PROBE_ABSENTISH": "x", "LONG": "y" * 100000}
        names = ["PROBE_SET", "PROBE_EMPTY", "PROBE_UNI", "PROBE_SPACE", "PROBE_EQ", "PROBE_NL", "PROBE_ABSENT", "PROBE_ABSENTISH",
                 "probe_set", "PROBE_SE", "PROBE_SETX", "LONG", "A=B", "=", "", "PROBE_EQ=a"]
        self.pair("cli_probe", names, env=env)
        self.pair("cli_probe", names, env={})
        self.pair("cli_probe", [], env=env)

    def test_native_binary_runs_with_env_i_and_without_arguments(self):
        done = subprocess.run(["env", "-i", str(probe("cli_probe"))], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("count 0\nprogram-set true\n"), done.stdout)

    def test_program_name_is_argv0(self):
        source = build_dir() / "program_name.yus"
        source.write_text('import std.cli as cli\nprint(cli.program(), len(cli.args()))\n')
        binary = build_source(source)
        done = subprocess.run([str(binary), "x", "y"], capture_output=True, text=True, env={}, timeout=60)
        self.assertEqual(done.stdout, "%s 2\n" % binary)
        done = subprocess.run(["custom name"], executable=str(binary), capture_output=True, text=True, env={}, timeout=60)
        self.assertEqual(done.stdout, "custom name 0\n")

    def test_empty_argv_does_not_crash(self):
        source = build_dir() / "argc_zero.yus"
        source.write_text('import std.cli as cli\nprint(len(cli.program()), cli.args())\n')
        binary = build_source(source)
        script = ("import ctypes, sys\nlibc = ctypes.CDLL(None)\nargv = (ctypes.c_char_p * 1)(None)\n"
                  "envp = (ctypes.c_char_p * 1)(None)\nlibc.execve(sys.argv[1].encode(), argv, envp)\nsys.exit(99)\n")
        done = subprocess.run([sys.executable, "-c", script, str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (0, "0 []\n"), done.stderr)

    def test_invalid_utf8_arguments_and_environment_become_replacement_characters(self):
        source = build_dir() / "invalid_utf8.yus"
        source.write_text('import std.cli as cli\nimport std.system as system\nfor a in cli.args() {\n    print(len(a), a)\n}\n'
                          'print(system.getenv("BAD"))\n')
        binary = build_source(source)
        done = subprocess.run([str(binary), b"\xff\xfeabc", b"\xe3\x81", b"ok", b"\xf0\x9f\x98x"], capture_output=True, env={"BAD": b"v\xc0\xaf\x80"}, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode(), "5 ��abc\n1 �\n2 ok\n2 �x\nv���\n")


class ExitAndLoggingTests(SystemCase):
    def test_exit_codes_and_errors_match_the_reference(self):
        for args, status in [(["none"], 0), (["int", "0"], 0), (["int", "1"], 1), (["int", "7"], 7), (["int", "255"], 255),
                             (["int", "256"], 0), (["int", "-1"], 0), (["int", "1000"], 0), (["true"], 0), (["text"], 1),
                             (["null"], 0), (["list"], 0), (["other"], 0)]:
            with self.subTest(args=args):
                native = self.pair("exit_probe", args)
                if args[0] == "int" and 0 <= int(args[1]) <= 255:
                    self.assertEqual(native.returncode, int(args[1]))
                    self.assertEqual(native.stdout, "before\n")
                elif args[0] == "none":
                    self.assertEqual(native.stdout, "before\n")
                elif args[0] == "text":         # system.exit("reason"): the reason on standard error, status 1
                    self.assertEqual((native.returncode, native.stdout), (1, "before\n"))
                else:
                    self.assertTrue(native.stdout.endswith("after\n"), native.stdout)

    def test_logging_write_is_byte_identical_to_the_reference_on_stderr(self):
        native = run_binary(probe("log_probe"))
        reference = run_reference(PROBES / "log_probe.yus")
        self.assertEqual(native.stderr, reference.stderr)
        self.assertEqual(normalise(native.stdout), normalise(reference.stdout))
        self.assertEqual((native.returncode, reference.returncode), (0, 0))
        self.assertIn('{"level":"error","message":"quote \\" backslash', native.stderr)
        self.assertIn("\\u001f del \x7f", native.stderr)


class SyscallTests(unittest.TestCase):
    ALLOWED = {"execve", "mmap", "open", "read", "write", "close", "stat", "rename", "unlink", "chmod", "getcwd", "getrandom", "exit",
               "exit_group", "arch_prctl", "munmap", "getrlimit"}  # getrlimit: stack limit read once at start (KL-19)

    def trace(self, command, **options):
        log = Path(tempfile.mkdtemp(prefix="nsys_strace_")) / "log"
        self.addCleanup(shutil.rmtree, str(log.parent), True)
        done = subprocess.run(["strace", "-f", "-o", str(log), *command], capture_output=True, text=True, timeout=120, **options)
        if done.returncode == 1 and "ptrace" in done.stderr:
            self.fail("strace cannot trace here: " + done.stderr)
        rows = [line.split(None, 1)[1] if line.split(None, 1)[0].isdigit() else line for line in log.read_text().splitlines()]
        calls = [re.match(r"([a-z_0-9]+)\(", row).group(1) for row in rows if re.match(r"[a-z_0-9]+\(", row)]
        return done, rows, calls

    def test_only_expected_system_calls_and_no_processes(self):
        directory = Path(tempfile.mkdtemp(prefix="nsys_sc_"))
        self.addCleanup(shutil.rmtree, str(directory), True)
        (directory / "in.txt").write_text("some text\nmore\n")
        binary = build_source(PROBES / "transform_executable.yus")
        done, rows, calls = self.trace([str(binary), str(directory / "in.txt"), str(directory / "out"), "text"], env={})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(set(calls) - self.ALLOWED, set(), calls)
        self.assertEqual(calls.count("execve"), 1)
        self.assertEqual(calls.count("getrlimit"), 1, calls)
        for forbidden in ("clone", "clone3", "fork", "vfork", "socket", "connect", "ptrace", "kill", "mprotect", "execveat"):
            self.assertNotIn(forbidden, calls)
        self.assertEqual(calls.count("open"), calls.count("close") + sum(1 for r in rows if r.startswith("open(") and "= -1" in r))
        self.assertIn("rename", calls)
        self.assertIn("chmod", calls)
        self.assertIn("getrandom", calls)
        self.assertFalse(any("PROT_EXEC" in r for r in rows if r.startswith("mmap(")), "no executable mapping")

    def test_failure_paths_close_what_they_open(self):
        directory = Path(tempfile.mkdtemp(prefix="nsys_sf_"))
        self.addCleanup(shutil.rmtree, str(directory), True)
        prepare(directory)
        binary = probe("files_probe")
        for args in (["read_text", "sub"], ["read_text", "nonutf8.bin"], ["write_text", "x", "sub"], ["write_text", "x", "nodir/x"],
                     ["read_bytes", "missing"], ["make_executable", "sub"], ["exists", "small.txt/x"]):
            with self.subTest(args=args):
                done, rows, calls = self.trace([str(binary), *args], env={}, cwd=directory)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(set(calls) - self.ALLOWED, set(), calls)
                opened = sum(1 for r in rows if r.startswith("open(") and not re.search(r"= -\d+ E", r))
                self.assertEqual(opened, calls.count("close") - sum(1 for r in rows if r.startswith("close(") and re.search(r"= -\d+ E", r)))
        self.assertEqual(sorted(p.name for p in directory.iterdir() if p.name.startswith("tmp")), [])


class GcStressTests(SystemCase):
    """rt/mem.yus collects at every N-th allocation when YUMI_GC_STRESS=N is set; the system interface must not lose a buffer."""

    def test_file_cli_and_environment_results_do_not_change_under_gc_stress(self):
        for stress in ("1", "3"):
            env = {"YUMI_GC_STRESS": stress, "PROBE_SET": "value 日本"}
            with self.subTest(stress=stress):
                self.pair("files_probe", ["read_text", "small.txt", "nonutf8.bin", "missing", "sub", "日本😀.txt", "bytes.bin"], env=env, setup=prepare)
                self.pair("files_probe", ["read_bytes", "bytes.bin", "small.txt"], env=env, setup=prepare)
                self.pair("files_probe", ["write_text", "hello\n日本語", "n.txt", "nodir/x", "sub", "small.txt"], env=env, setup=prepare)
                self.pair("files_probe", ["write_bytes", "0,1,2,255", "n.bin", "nodir/x"], env=env, setup=prepare)
                self.pair("cli_probe", ["--a=1", "b c", "日本", "PROBE_SET", "--z", "--", "--q"], env=env)


class CompileTimeTests(unittest.TestCase):
    def test_wrong_argument_counts_are_compile_errors(self):
        for text, where in [('import std.files as files\nfiles.size()\n', ":2:1: std.files.size expects 1 argument, got 0"),
                            ('import std.files as files\nfiles.size("a", "b")\n', ":2:1: std.files.size expects 1 argument, got 2"),
                            ('import std.files as files\nfiles.read_text()\n', ":2:1: read_text: missing argument path"),
                            ('import std.files as files\nfiles.read_text("a", 1, 2)\n', ":2:1: read_text expects at most 2 arguments"),
                            ('import std.cli as cli\nprint(cli.args(1))\n', ":2:7: std.cli.args expects 0 arguments, got 1"),
                            ('import std.system as system\nsystem.getenv()\n', ":2:1: std.system.getenv expects 1 to 2 arguments, got 0"),
                            ('import std.system as system\nsystem.exit(1, 2)\n', ":2:1: std.system.exit expects 0 to 1 arguments, got 2"),
                            ('import std.python as py\npy.eval("x")\n', "native: unsupported: std.python.eval at 2:1")]:      # a limit of the compiler, not a mistake
            with self.subTest(text=text):
                source = build_dir() / "bad.yus"
                source.write_text(text)
                output = build_dir() / "bad"
                if output.exists():
                    output.unlink()
                done = compile_program(source, output, ("--profile=v3",))
                self.assertEqual(done.returncode, 1)
                self.assertIn((str(source) if where[0] == ":" else "") + where, done.stderr)      # a mistake in the program has a place (B7)
                self.assertFalse(output.exists())

    def test_binary_is_a_valid_static_elf(self):
        for name in ("files_probe", "cli_probe", "exit_probe", "log_probe", "transform_executable"):
            check_elf(self, probe(name))


if __name__ == "__main__":
    unittest.main()
