"""Packaging reproducibility (direction G: `release`): two independent runs of the YumiScript packer give byte-identical archives, and the YumiScript ZIP is the Python ZIP in every field
except the compression.

  * perturbed copies of the same file set (other directory, other creation order, other modification times, other permission bits as a different umask gives, other cwd, other TZ/LANG)
    give the same ZIP, the same ZIP with a wheel, the same wheel and the same tar;
  * `git archive HEAD` extracted twice under different umasks and packed twice gives the same archives (a named skip only outside a git checkout);
  * the ZIP of `release zip` equals, byte for byte, the ZIP that Python's zipfile writes when it re-stores the members of the ZIP of scripts/release.py with the same
    ZipInfo fields: the only difference from the Python archive itself is the compression (method, sizes), which cannot be byte-equal because deflate is not implemented in YumiScript;
  * `build tar` keeps the real permission bits by default and `--normalize-modes` (what `release package` uses) maps them to git's 0644 / 0755.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_release_repro
"""
import os
import random
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_STORED

from yumiscript_core.version import VERSION
from release_support import ROOT, python_inventory, python_zip, release, run, sha, tools


def copy_tree(dst, names, order, mode_bits, seed):
    """Copy ROOT/names into dst in the given order, with the given permission flavour and random modification times."""
    rnd = random.Random(seed)
    for name in order:
        target = Path(dst) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
        executable = bool((ROOT / name).stat().st_mode & 0o100)
        os.chmod(target, mode_bits[1] if executable else mode_bits[0])
        stamp = 1_500_000_000 + rnd.randrange(0, 200_000_000)
        os.utime(target, (stamp, stamp))

WHEEL_VERSION = VERSION.replace("-dev.", ".dev").replace("-rc.", "rc")


def products(tree, out, cwd, env):
    """The archives the packer makes from a tree: ZIP, wheel, ZIP with that wheel, tar.  Returns {kind: path}."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    wheel = out / ("yumiscript_language-%s-py3-none-any.whl" % WHEEL_VERSION)
    made = {"zip": out / "yumiscript.zip", "wheel": wheel, "zipwheel": out / "yumiscript-with-wheel.zip", "tar": out / "yumiscript.tar"}
    steps = [["zip", "-o", made["zip"], "--root", tree], ["wheel", "-o", wheel, "--root", tree],
             ["zip", "-o", made["zipwheel"], "--root", tree, "--wheel", wheel], ["package", "-o", made["tar"], "--root", tree]]
    for step in steps:
        done = release(*step, cwd=cwd, env=env)
        if done.returncode:
            raise AssertionError("release %s failed (%d):\n%s%s" % (step[0], done.returncode, done.stdout, done.stderr))
    return made


def restored_stored(reference, output):
    """The members of the reference ZIP written again by Python's zipfile, STORED, with the same name, time stamp, create_system and external attributes."""
    with ZipFile(reference) as src, ZipFile(output, "w") as dst:
        for info in src.infolist():
            header = ZipInfo(info.filename, info.date_time)
            header.create_system = info.create_system
            header.external_attr = info.external_attr
            dst.writestr(header, src.read(info), compress_type=ZIP_STORED)


class Reproducible(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools()
        cls.tmp = tempfile.TemporaryDirectory(prefix="yumiscript-repro-")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.names = python_inventory(ROOT)

    def test_perturbed_copies_give_identical_archives(self):
        base = Path(self.tmp.name)
        a, b = base / "a" / "src", base / "deeper" / "than" / "the" / "other" / "one" / "b-tree"
        copy_tree(a, self.names, self.names, (0o644, 0o755), 1)
        copy_tree(b, self.names, list(reversed(self.names)), (0o664, 0o775), 2)
        cwd_a, cwd_b = base / "cwd-a", base / "cwd-b" / "x"
        cwd_a.mkdir(parents=True)
        cwd_b.mkdir(parents=True)
        one = products(a, base / "out-a", cwd_a, {"TZ": "UTC", "LANG": "C"})
        two = products(b, base / "out-b", cwd_b, {"TZ": "Asia/Tokyo", "LANG": "C.UTF-8", "SOURCE_DATE_EPOCH": "1"})
        for kind in one:
            self.assertEqual(sha(one[kind]), sha(two[kind]), kind)
        # the second run in the same place is the same again
        three = products(a, base / "out-c", cwd_b, {})
        for kind in one:
            self.assertEqual(sha(one[kind]), sha(three[kind]), kind)
        # the set of files is the inventory of the reference, the time stamps are fixed
        with ZipFile(one["zip"]) as z:
            self.assertEqual(z.namelist(), ["yumiscript/" + n for n in self.names])
            self.assertTrue(all(i.date_time == (2026, 1, 1, 0, 0, 0) for i in z.infolist()))
        with ZipFile(one["zipwheel"]) as z:
            self.assertEqual(z.namelist()[-1], "yumiscript/dist/yumiscript_language-%s-py3-none-any.whl" % WHEEL_VERSION)
        with tarfile.open(one["tar"]) as t:
            modes = {m.mode for m in t.getmembers()}
            self.assertLessEqual(modes, {0o644, 0o755})
            self.assertTrue(all(m.mtime == 0 and m.uid == 0 and m.gid == 0 for m in t.getmembers()))

    def test_git_archive_extracted_twice_gives_identical_archives(self):
        git = shutil.which("git")
        if not git or run([git, "rev-parse", "--git-dir"], cwd=ROOT).returncode:
            self.skipTest("not a git checkout (or no git): the copy-based test above is the check that ran")
        archive = subprocess.run([git, "archive", "HEAD"], cwd=ROOT, capture_output=True, check=True).stdout
        base = Path(self.tmp.name) / "git"
        trees = []
        for number, umask in enumerate((0o022, 0o077)):
            tree = base / ("tree%d" % number)
            tree.mkdir(parents=True)
            subprocess.run(["tar", "-x", "--no-same-permissions", "-C", str(tree)], input=archive, check=True, preexec_fn=lambda m=umask: os.umask(m))
            trees.append(tree)
        results = []
        for number, tree in enumerate(trees):
            out = base / ("out%d" % number)
            results.append((products(tree, out, base, {"TZ": "UTC" if number == 0 else "America/Sao_Paulo"}), tree))
        for kind in results[0][0]:
            self.assertEqual(sha(results[0][0][kind]), sha(results[1][0][kind]), kind)
        # the Python reference, run in each tree: the same members, order, modes and CRCs as the YumiScript ZIP; the deflated bytes themselves belong to the zlib of the host
        refs = []
        for number, (made, tree) in enumerate(results):
            ref = base / ("ref%d.zip" % number)
            python_zip(tree, ref, cwd=base / ("out%d" % number))
            refs.append(ref)
        self.assertEqual(sha(refs[0]), sha(refs[1]), "scripts/release.py is not deterministic on this host")
        with ZipFile(refs[0]) as r, ZipFile(results[0][0]["zip"]) as m:
            self.assertEqual(r.namelist(), m.namelist())
            self.assertEqual([(i.CRC, i.file_size, i.external_attr, i.date_time) for i in r.infolist()], [(i.CRC, i.file_size, i.external_attr, i.date_time) for i in m.infolist()])
        restored = base / "restored.zip"
        restored_stored(refs[0], restored)
        self.assertEqual(sha(restored), sha(results[0][0]["zip"]))


class AgainstPython(unittest.TestCase):
    def test_the_zip_is_the_python_zip_restored_without_compression_byte_for_byte(self):
        with tempfile.TemporaryDirectory(prefix="yumiscript-zipcmp-") as tmp:
            reference = Path(tmp) / "reference.zip"
            python_zip(ROOT, reference)
            mine = Path(tmp) / "mine.zip"
            done = release("zip", "-o", mine, "--root", ROOT)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            restored = Path(tmp) / "restored.zip"
            restored_stored(reference, restored)
            self.assertEqual(restored.stat().st_size, mine.stat().st_size)
            self.assertEqual(sha(restored), sha(mine))
            # and what is NOT equal to the reference itself is exactly the compression
            with ZipFile(reference) as r, ZipFile(mine) as m:
                self.assertTrue(all(i.compress_type == zipfile.ZIP_DEFLATED for i in r.infolist()))
                self.assertTrue(all(i.compress_type == ZIP_STORED for i in m.infolist()))
                self.assertGreater(mine.stat().st_size, reference.stat().st_size)
                for a, b in zip(r.infolist(), m.infolist()):
                    self.assertEqual((a.filename, a.CRC, a.file_size, a.external_attr, a.create_system, a.date_time), (b.filename, b.CRC, b.file_size, b.external_attr, b.create_system, b.date_time))


class TarModes(unittest.TestCase):
    def tree(self, base, bits):
        for name, content, mode in (("README.md", b"r\n", bits[0]), ("scripts/tool.py", b"print(1)\n", bits[1]), ("bootstrap/yumic-seed", b"\x7fELF" + bytes(20), bits[2])):
            p = Path(base) / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content)
            os.chmod(p, mode)

    def test_release_package_maps_modes_like_git_and_build_tar_keeps_the_real_ones(self):
        build = tools() / "build"
        with tempfile.TemporaryDirectory(prefix="yumiscript-tarmodes-") as tmp:
            one, two = Path(tmp) / "one", Path(tmp) / "two"
            self.tree(one, (0o644, 0o644, 0o755))
            self.tree(two, (0o664, 0o600, 0o775))
            outs = []
            for tree in (one, two):
                out = Path(tmp) / (tree.name + ".tar")
                done = release("package", "-o", out, "--root", tree, "--build", build, cwd=tmp)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                outs.append(out)
            self.assertEqual(sha(outs[0]), sha(outs[1]))
            with tarfile.open(outs[0]) as t:
                self.assertEqual({m.name: m.mode for m in t.getmembers()}, {"yumiscript/README.md": 0o644, "yumiscript/scripts/tool.py": 0o644, "yumiscript/bootstrap/yumic-seed": 0o755})
            raw = []
            for tree in (one, two):
                out = Path(tmp) / (tree.name + "-raw.tar")
                done = run([build, "tar", "-o", out, "--tree=" + str(tree)], cwd=tmp)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                raw.append(out)
            self.assertNotEqual(sha(raw[0]), sha(raw[1]), "the default of `build tar` is the real permission bits")
            with tarfile.open(raw[1]) as t:
                self.assertEqual(sorted(m.mode for m in t.getmembers()), [0o600, 0o664, 0o775])


if __name__ == "__main__":
    unittest.main()
