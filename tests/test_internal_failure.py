"""A mistake in the compiler itself is told as one: the place in the program that it was working on, and that the program is not to blame.  The compiler gets one mistake at a time here: while it
lowers a statement, while it optimizes a function, while it generates machine code, and one that its own checks find."""
import os
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = Path(os.environ.get("YUMIC", ROOT / "bootstrap" / "yumic-seed"))
PROGRAM = 'print("one")\n\nfn slow(n) {\n    var i = 0\n    while i < n { i = i + 1 }\n    return i\n}\nprint(slow(3))\n'
NOBODY = "var nobody = null\n"
# what is done -> (file, what stands there, what is put there, the line that is told, what is said behind it)
FAULTS = {
    "lowering a statement": ("ir3.yus", "fn lower_while(node) {\n", NOBODY + "fn lower_while(node) {\n    if not raw { nobody[0] = 1 }\n", 5, ""),
    "optimizing a function": ("opt.yus", "fn optimize(f) {\n", NOBODY + 'fn optimize(f) {\n    if f["name"] == "f_u0_slow" { nobody[0] = 1 }\n', (4, 5), ""),
    "generating machine code": ("codegen.yus", "    let spills = places.allocate(f, vuse)\n", '    if f["name"] == "f_u0_slow" { f["blocks"][999] = 1 }\n    let spills = places.allocate(f, vuse)\n', (4, 5), "list assignment index out of range"),
    "a check of the compiler": ("ir3.yus", "fn lower_while(node) {\n", 'fn lower_while(node) {\n    if not raw { internal("two and two is five") }\n', 5, "two and two is five"),
}


def run(*words):
    return subprocess.run([str(w) for w in words], capture_output=True, text=True, timeout=1200)


@unittest.skipUnless(SEED.is_file(), "NOT MEASURED: no compiler")
class InternalFailure(unittest.TestCase):
    def test_the_place_and_whose_fault_it_is(self):
        def one(name):
            file, old, new, _, _ = FAULTS[name]
            with tempfile.TemporaryDirectory(prefix="fault_") as folder:
                folder = Path(folder)
                shutil.copytree(ROOT / "selfhost", folder / "selfhost")
                source = folder / "selfhost/native" / file
                text = source.read_text()
                if text.count(old) != 1:
                    return "the mistake does not fit the source any more", None
                source.write_text(text.replace(old, new))
                made = run(SEED, "build", folder / "selfhost/yumic.yus", "-o", folder / "yumic", "--profile=v3")
                if made.returncode:
                    return made.stdout + made.stderr, None
                (folder / "p.yus").write_text(PROGRAM)
                return "", run(folder / "yumic", "build", folder / "p.yus", "-o", folder / "p", "--profile=v3")
        with ThreadPoolExecutor(3) as pool:
            for name, (problem, done) in zip(FAULTS, pool.map(one, FAULTS)):
                _, _, _, lines, said = FAULTS[name]
                with self.subTest(name):
                    self.assertEqual(problem, "")
                    self.assertEqual(done.returncode, 1)
                    self.assertRegex(done.stdout, r"^\S*p\.yus:(%s):\d+: internal error of the compiler \(a fault of YumiScript, not of your program\): .*%s" % ("|".join(map(str, lines if isinstance(lines, tuple) else (lines,))), said))
                    self.assertEqual(done.stdout.count("\n"), 1)

    def test_a_mistake_of_the_program_is_none_of_the_compiler(self):
        with tempfile.TemporaryDirectory(prefix="fault_") as folder:
            file = Path(folder) / "p.yus"
            for text, said in (("let n = n + 1\n", ":1:9: unknown name: n"), ("fn f() {\n    let m = m\n}\nf()\n", ":2:13: unknown name: m"), ("let a = 1\nlet a = 2\n", "a already declared"), ('import "nowhere.yus" as x\n', "cannot read imported file")):
                file.write_text(text)
                done = run(SEED, "build", file, "-o", Path(folder) / "p", "--profile=v3")
                self.assertEqual(done.returncode, 1)
                self.assertIn(said, done.stdout)
                self.assertNotIn("internal error", done.stdout)


if __name__ == "__main__":
    unittest.main()
