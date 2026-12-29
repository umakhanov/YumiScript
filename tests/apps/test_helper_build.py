"""OPTIONAL legacy accelerated helpers (G.7: not in the mandatory chain; the default helpers are YumiScript programs over sqlite3 / openssl).
Reproducible, pinned build of the legacy helpers (experiments/syslib/helpers/build.sh, pack.sh, SOURCES.lock, EXPECTED, vendor/).

What is proven here (and only on the toolchain recorded in the MANIFEST):
  * two builds from two copies of the sources in different directories with different TMPDIR give byte-identical yhp-sqlite, yhp-tls, SHA256SUMS, MANIFEST;
  * SHA256SUMS passes `sha256sum -c`; the MANIFEST holds versions and source hash and no dates or host paths; no build directory is embedded in the binaries;
  * the vendored SQLite zip has the SHA-256 of SOURCES.lock and the SHA3-256 that sqlite.org publishes; the helper reports that SQLite version;
  * both binaries are static (no PT_INTERP); the archive made by pack.sh is reproducible and unpacks to a directory that passes `sha256sum -c`;
  * a tampered zip, a different Go toolchain, a missing tool each make build.sh stop with a clear message (no silent unpinned build);
  * the bytes equal the pins of EXPECTED for this source hash + toolchain (SKIPPED with the reason when the machine's toolchain has no pins: a skip is not a pass).
Needs gcc + static libc, go, unzip, sha256sum, tar, gzip (release-time tools); SKIPPED with the reason otherwise.  Run:
  python3 -m unittest discover -s tests/apps -p test_helper_build.py -v"""
import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import appsupport as A

SYSLIB = A.ROOT / "experiments" / "syslib"
BUILD = SYSLIB / "helpers" / "build.sh"


def lock_value(key):
    for line in (SYSLIB / "helpers" / "SOURCES.lock").read_text().splitlines():
        if line.startswith(key + " "):
            return line.split(None, 1)[1].strip()
    raise KeyError(key)


def manifest(directory):
    out = {}
    for line in Path(directory, "MANIFEST").read_text().splitlines():
        key, _, value = line.partition(" ")
        out[key] = value
    return out


def has_interp(path):
    """True when the ELF file has a PT_INTERP program header (a dynamic executable)."""
    d = Path(path).read_bytes()
    assert d[:4] == b"\x7fELF" and d[4] == 2, "not an ELF64 file"
    phoff, = struct.unpack_from("<Q", d, 32)
    phentsize, phnum = struct.unpack_from("<HH", d, 54)
    return any(struct.unpack_from("<I", d, phoff + i * phentsize)[0] == 3 for i in range(phnum))


class BuildCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        missing = [t for t in ("gcc", "go", "unzip", "sha256sum", "tar", "gzip") if not shutil.which(t)]
        if missing:
            raise unittest.SkipTest("release-time tools not found: " + ", ".join(missing))
        cls.tmp = Path(tempfile.mkdtemp(prefix="helper_build_"))
        # build 1: build.sh of the repository, into its own directory (since G.7 A.helper_dir() gives the YumiScript helpers; THIS module tests the optional legacy C/Go build)
        cls.one = cls.tmp / "out-one"
        r1 = subprocess.run(["sh", str(BUILD), str(cls.one)], capture_output=True, text=True, timeout=900, cwd=str(cls.tmp))
        if r1.returncode != 0:
            raise AssertionError("first build failed: " + r1.stdout[-1500:] + r1.stderr[-1500:])
        # build 2: a copy of the sources somewhere else, another TMPDIR, another output directory
        copy = cls.tmp / "other-checkout" / "experiments" / "syslib"
        copy.mkdir(parents=True)
        shutil.copytree(SYSLIB / "helpers", copy / "helpers")
        shutil.copytree(SYSLIB / "vendor", copy / "vendor")
        scratch = cls.tmp / "other-tmp"
        scratch.mkdir()
        cls.two = cls.tmp / "out-two"
        r = subprocess.run(["sh", str(copy / "helpers" / "build.sh"), str(cls.two)], capture_output=True, text=True, timeout=900,
                           env={**os.environ, "TMPDIR": str(scratch)}, cwd=str(cls.tmp))
        if r.returncode != 0:
            raise AssertionError("second build failed: " + r.stdout[-1500:] + r.stderr[-1500:])
        cls.scratch = scratch
        cls.copy = copy

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)


class TestReproducible(BuildCase):
    def test_two_builds_are_byte_identical(self):
        for name in ("yhp-sqlite", "yhp-tls", "SHA256SUMS", "MANIFEST"):
            self.assertEqual(Path(self.one, name).read_bytes(), Path(self.two, name).read_bytes(), name + " differs between two builds")

    def test_build_leaves_no_scratch_directory(self):
        self.assertEqual(sorted(p.name for p in self.scratch.iterdir()), [])

    def test_output_directory_holds_exactly_the_layout(self):
        self.assertEqual(sorted(p.name for p in Path(self.one).iterdir()), ["MANIFEST", "SHA256SUMS", "yhp-sqlite", "yhp-tls"])
        for name in ("yhp-sqlite", "yhp-tls"):
            self.assertTrue(os.access(Path(self.one, name), os.X_OK))

    def test_sha256sums_checks_with_the_standard_tool(self):
        r = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=self.one, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.split(), ["yhp-sqlite:", "OK", "yhp-tls:", "OK"])
        # and a changed byte is detected (the same tool, a copy)
        bad = self.tmp / "bad"
        shutil.copytree(self.one, bad)
        data = bytearray(Path(bad, "yhp-tls").read_bytes())
        data[1000] ^= 1
        Path(bad, "yhp-tls").write_bytes(bytes(data))
        r = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=bad, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("yhp-tls: FAILED", r.stdout)

    def test_sha256sums_matches_the_files(self):
        for line in Path(self.one, "SHA256SUMS").read_text().splitlines():
            digest, _, name = line.partition("  ")
            self.assertEqual(hashlib.sha256(Path(self.one, name).read_bytes()).hexdigest(), digest)

    def test_manifest_has_versions_and_no_dates_or_host_paths(self):
        m = manifest(self.one)
        self.assertEqual(m["yumiscript-helpers-manifest"], "1")
        self.assertEqual(m["target"], "linux-x86_64")
        self.assertEqual(m["yhp-sqlite.sqlite-version"], lock_value("sqlite.version"))
        self.assertEqual(m["yhp-sqlite.sqlite-zip-sha256"], lock_value("sqlite.zip.sha256"))
        self.assertEqual(m["yhp-sqlite.sqlite-zip-sha3-256"], lock_value("sqlite.zip.sha3-256"))
        self.assertEqual(m["yhp-tls.go-version"], lock_value("go.version"))
        self.assertEqual((m["yhp-sqlite.protocol"], m["yhp-tls.protocol"]), ("YHP1-TSV", "YHP1-TLS"))
        self.assertRegex(m["helper-source-sha256"], r"^[0-9a-f]{64}$")
        self.assertIn("gcc-", m["toolchain"])
        text = Path(self.one, "MANIFEST").read_text()
        for forbidden in ("/tmp", "/home", "/root", "yhp-build", str(A.ROOT)):
            self.assertNotIn(forbidden, text)
        self.assertNotRegex(text, r"20\d\d-\d\d-\d\d")

    def test_source_hash_covers_the_sources(self):
        expected = subprocess.run("sha256sum sqlite_helper.c tls_pipe.go go.mod SOURCES.lock build.sh | sha256sum", shell=True, cwd=SYSLIB / "helpers",
                                  capture_output=True, text=True).stdout.split()[0]
        self.assertEqual(manifest(self.one)["helper-source-sha256"], expected)

    def test_no_build_directory_inside_the_binaries(self):
        for name in ("yhp-sqlite", "yhp-tls"):
            data = Path(self.one, name).read_bytes()
            for needle in (b"yhp-build", b"/tmp/", str(A.ROOT).encode(), str(self.tmp).encode()):
                self.assertNotIn(needle, data, "%s contains %r" % (name, needle))

    def test_binaries_are_static(self):
        for name in ("yhp-sqlite", "yhp-tls"):
            self.assertFalse(has_interp(Path(self.one, name)), name + " is a dynamic executable")
        # the checker itself must see a dynamic executable as dynamic (otherwise the assertion above proves nothing)
        self.assertTrue(has_interp(shutil.which("sh")) or has_interp(shutil.which("ls")))

    def test_helper_reports_the_pinned_sqlite_version(self):
        r = subprocess.run([str(Path(self.one, "yhp-sqlite"))], input="", capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.splitlines()[0], "HELLO\tyhp-sqlite\tYHP1\tsqlite " + lock_value("sqlite.version"))

    def test_vendored_zip_has_the_pinned_hashes(self):
        data = (SYSLIB / lock_value("sqlite.zip")).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), lock_value("sqlite.zip.sha256"))
        self.assertEqual(hashlib.sha3_256(data).hexdigest(), lock_value("sqlite.zip.sha3-256"))   # the value sqlite.org publishes on its download page

    def test_bytes_equal_the_pins_of_EXPECTED(self):
        m = manifest(self.one)
        pins = {}
        for line in (SYSLIB / "helpers" / "EXPECTED").read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                source, toolchain, name, digest = line.split()
                pins[(source, toolchain, name)] = digest
        key = (m["helper-source-sha256"], m["toolchain"])
        if not any(k[:2] == key for k in pins):
            self.skipTest("EXPECTED has no pins for source %s on toolchain %s: the build is reproducible here but UNPINNED" % (key[0][:12], key[1]))
        sums = dict(reversed(l.split("  ")) for l in Path(self.one, "SHA256SUMS").read_text().splitlines())
        for name in ("yhp-sqlite", "yhp-tls"):
            self.assertEqual(sums[name], pins[key + (name,)], name + " differs from EXPECTED")

    def test_pack_is_reproducible_and_unpacks_to_a_verified_directory(self):
        pack = SYSLIB / "helpers" / "pack.sh"
        a, b = self.tmp / "a.tar.gz", self.tmp / "b.tar.gz"
        for out in (a, b):
            r = subprocess.run(["sh", str(pack), str(self.one), str(out)], capture_output=True, text=True, env={**os.environ, "TMPDIR": str(self.scratch)})
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        un = self.tmp / "unpacked"
        un.mkdir()
        subprocess.run(["tar", "-xzf", str(a), "-C", str(un)], check=True)
        self.assertEqual(sorted(p.name for p in (un / "helpers").iterdir()), ["MANIFEST", "SHA256SUMS", "yhp-sqlite", "yhp-tls"])
        r = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=un / "helpers", capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.access(un / "helpers" / "yhp-sqlite", os.X_OK))
        # pack refuses an incomplete directory
        half = self.tmp / "half"
        half.mkdir()
        r = subprocess.run(["sh", str(pack), str(half), str(self.tmp / "c.tar.gz")], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is missing", r.stderr)


class TestRefusals(unittest.TestCase):
    """build.sh stops before compiling when a pin is not met (copies of the sources in a scratch directory)."""

    @classmethod
    def setUpClass(cls):
        missing = [t for t in ("gcc", "go", "unzip", "sha256sum") if not shutil.which(t)]
        if missing:
            raise unittest.SkipTest("release-time tools not found: " + ", ".join(missing))
        cls.tmp = Path(tempfile.mkdtemp(prefix="helper_refuse_"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def tree(self, name):
        root = self.tmp / name / "experiments" / "syslib"
        root.mkdir(parents=True)
        shutil.copytree(SYSLIB / "helpers", root / "helpers")
        (root / "vendor").mkdir()
        shutil.copy(SYSLIB / lock_value("sqlite.zip"), root / "vendor")
        return root

    def run_build(self, root, env=None):
        return subprocess.run(["sh", str(root / "helpers" / "build.sh"), str(self.tmp / "o")], capture_output=True, text=True, timeout=120, env={**os.environ, **(env or {})})

    def test_tampered_zip_is_refused(self):
        root = self.tree("zip")
        z = root / lock_value("sqlite.zip")
        data = bytearray(z.read_bytes())
        data[5000] ^= 1
        z.write_bytes(bytes(data))
        r = self.run_build(root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("SOURCES.lock pins " + lock_value("sqlite.zip.sha256"), r.stderr)
        self.assertFalse((self.tmp / "o" / "yhp-sqlite").exists())

    def test_other_go_toolchain_is_refused_unless_allowed(self):
        root = self.tree("go")
        lock = root / "helpers" / "SOURCES.lock"
        lock.write_text(lock.read_text().replace("go.version " + lock_value("go.version"), "go.version go1.0.0"))
        r = self.run_build(root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("pins 'go1.0.0'", r.stderr)
        self.assertIn("YHP_ALLOW_TOOLCHAIN_MISMATCH", r.stderr)

    def test_missing_tool_is_named(self):
        root = self.tree("tool")
        bin_dir = self.tmp / "bin-without-go"
        bin_dir.mkdir()
        for tool in ("sh", "gcc", "unzip", "sha256sum", "awk", "mktemp", "dirname", "tr", "getconf"):
            found = shutil.which(tool)
            if found:
                os.symlink(found, bin_dir / tool)
        r = subprocess.run(["/bin/sh", str(root / "helpers" / "build.sh"), str(self.tmp / "o2")], capture_output=True, text=True, timeout=60, env={"PATH": str(bin_dir)})
        self.assertEqual(r.returncode, 1)
        self.assertIn("go not found", r.stderr)

    def test_incomplete_lock_is_refused(self):
        root = self.tree("lock")
        lock = root / "helpers" / "SOURCES.lock"
        lock.write_text("\n".join(l for l in lock.read_text().splitlines() if not l.startswith("go.version")) + "\n")
        r = self.run_build(root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("SOURCES.lock is incomplete", r.stderr)


if __name__ == "__main__":
    unittest.main()
