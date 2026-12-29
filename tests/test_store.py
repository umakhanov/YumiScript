"""The compiler carries its runtime as code (docs/FAST_BUILD_RU.md): a program that is put together from it is the same, byte for byte, as one whose runtime is compiled again (--no-store); a
store that was not made by a compiler of the same sources is never used.  All programs of the repository and thousands of random ones: scripts/dev/same_bytes.py."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = Path(os.environ.get("YUMIC", ROOT / "bootstrap" / "yumic-seed"))
FILES = ["tests/fixtures/truths_again.yus", "tests/fixtures/classes_super.yus", "tests/fixtures/told_lists.yus", "examples/kinds/site.yus", "examples/kinds/command.yus", "selfhost/analyzer.yus"]
PROGRAM = 'import std.json as json\nclass Spot(x: float, y) { fn far() { return self.x * 2.0 } }\nvar xs = [0.5] * 3\nxs.add(1.5)\nprint(xs, Spot(1.5, "a").far(), json.encode({"k": xs}))\ntry { xs[9] = 1 } catch e { print(e) }\n'


def run(*words):
    return subprocess.run([str(w) for w in words], capture_output=True, text=True, cwd=ROOT, timeout=1700)


@unittest.skipUnless(SEED.is_file(), "NOT MEASURED: no compiler")
class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="store_")
        self.tmp = Path(self.dir.name)
        (self.tmp / "p.yus").write_text(PROGRAM)

    def tearDown(self):
        self.dir.cleanup()

    def built(self, compiler, name, *flags, source=None):
        done = run(compiler, "build", source or self.tmp / "p.yus", "-o", self.tmp / name, "--profile=v3", *flags)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return (self.tmp / name).read_bytes()

    def test_the_same_bytes_for_every_target(self):
        for words in (FILES, ["--random", "12", "--seed", "9000"]):
            done = subprocess.run([sys.executable, ROOT / "scripts/dev/same_bytes.py", *words], capture_output=True, text=True, cwd=ROOT, timeout=1700, env=dict(os.environ, YUMIC=str(SEED)))
            self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-1000:])

    def test_the_compiler_itself(self):
        """it builds itself again with its store and without; the store costs less than 1 MB"""
        with_store = self.built(SEED, "a", "--reproducible", source="selfhost/yumic.yus")
        self.assertEqual(self.built(self.tmp / "a", "b", "--reproducible", source="selfhost/yumic.yus"), with_store)
        without = self.built(SEED, "c", "--reproducible", "--store-for=none", source="selfhost/yumic.yus")
        self.assertEqual(self.built(self.tmp / "c", "d", "--reproducible", "--store-for=none", source="selfhost/yumic.yus"), without)
        # (the one without a store makes the one with it)
        self.assertEqual(self.built(self.tmp / "c", "e", "--reproducible", source="selfhost/yumic.yus"), with_store)
        self.assertGreater(len(with_store) - len(without), 300000, "the compiler carries no store")
        self.assertLess(len(with_store) - len(without), 1000000)
        # (--no-store is about the runtime of the program that is built: a compiler still gets a store)
        self.assertEqual(self.built(SEED, "f", "--reproducible", "--no-store", source="selfhost/yumic.yus"), with_store)
        self.assertEqual(self.built(self.tmp / "c", "p1"), self.built(SEED, "p2"))

    def test_the_long_way_is_as_it_was(self):
        for flags in (["--no-opt"], ["--check-elided"], ["--debug"], ["--heap-limit=100000000"], ["--reproducible"], ["--no-opt", "--reproducible"], ["--target=wasm32"]):
            with self.subTest(flags):
                self.assertEqual(self.built(SEED, "a", *flags), self.built(SEED, "b", *flags, "--no-store"))

    def test_a_store_of_other_sources_is_not_used(self):
        """a compiler whose runtime or whose optimizer was changed: the store of the compiler that builds it does not go into it, and what it builds has the change"""
        for file, old, new in (("rtbundle.yus", "list assignment index out of range", "no such place in the list"), ("opt.yus", "fn optimize(f) {\n", "fn optimize(f) {\n    if f[\"name\"] == \"f_rt_index_set\" { return f }\n")):
            with self.subTest(file):
                folder = self.tmp / file
                shutil.copytree(ROOT / "selfhost", folder / "selfhost")
                shutil.copytree(ROOT / "ecosystem", folder / "ecosystem")
                shutil.rmtree(folder / "selfhost/native/rt")
                text = (folder / "selfhost/native" / file).read_text()
                self.assertIn(old, text)
                (folder / "selfhost/native" / file).write_text(text.replace(old, new))
                first = self.tmp / "first"
                self.built(SEED, "first", source=folder / "selfhost/yumic.yus")
                self.built(first, "second", source=folder / "selfhost/yumic.yus")
                usual = self.built(SEED, "p")
                changed = self.built(first, "q")
                self.assertNotEqual(changed, usual, "the change is not in the program")
                self.assertEqual(changed, self.built(first, "r", "--no-store"))
                # the changed compiler, built by itself, carries a store of its own
                self.assertEqual(self.built(self.tmp / "second", "s"), changed)
                self.assertGreater((self.tmp / "second").stat().st_size - first.stat().st_size, 300000)
                if file == "rtbundle.yus":
                    self.assertIn("no such place in the list", run(self.tmp / "s").stdout)


if __name__ == "__main__":
    unittest.main()
