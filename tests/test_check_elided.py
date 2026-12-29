"""yumic build --check-elided: every check that the compiler leaves out, because it knows that it holds, is made all the same, and one that does not hold ends the program with status 70 and
"internal error: a check was left out that was needed".  Here the compiler is made to know what is not so, one mistake at a time, and the program has to say it."""
import os
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = Path(os.environ.get("YUMIC", ROOT / "bootstrap" / "yumic-seed"))
IR3, OPT, PLACES = "selfhost/native/ir3.yus", "selfhost/native/opt.yus", "selfhost/native/places.yus"
# name -> (file, what stands there, what is put there, a program, what it has to say)
FAULTS = {
    "what one way to a block has looked up is taken for known on all of them": (
        IR3, "    fast_ways_to[block] = both\n", "    for name in facts { if name[0] != \"h\" { both[name] = true } }\n    fast_ways_to[block] = both\n",
        "fn f(x, y, n) {\n    var s = 0\n    for i in range(0, n) {\n        if x[i] > 3 { s = s + 1 } else if y[i + 1] > 20 { s = s + 2 }\n        s = s + y[i + 1]\n    }\n    return s\n}\nprint(f([9, 9, 9, 9], [1, 2, 3, 4], 4))\n", "a place inside of a list"),
    "the list that is looked at before a loop is not the one that is written": (
        IR3, '            put(one["name"], fast_load(list, node), node)\n', "",
        "fn f(given) {\n    var x = given\n    for i in range(0, len(x)) { x[i] = x[i] + 1 }\n    return x\n}\nlet a = [1, 2, 3]\nprint(f(a), a)\n", "a list that was looked at before a loop"),
    "a number is below another one where it is only different from it": (
        IR3, 'if head and op == "<" and a[0] == "slot"', 'if head and (op == "<" or op == "!=") and a[0] == "slot"',
        "fn f(x, from) {\n    var i = from\n    var s = 0\n    while i != 5 {\n        s = s + x[0]\n        if s > 9 { break }\n        i = i + 1\n    }\n    return s + i\n}\nprint(f([1], 4611686018427387900))\n", "a number below another one"),
    "a sum of small numbers is taken for a small one": (
        OPT, 'if x[2] == "rt_range_int" and x[1] != null {', 'if (x[2] == "rt_range_int" or x[2] == "rt_add") and x[1] != null {',
        "fn g(n: int) { return n % 7 }\nfn f(a, b) {\n    var s = 0\n    for i in range(3) { s = g(a + b) }\n    return s\n}\nprint(f(4611686018427387903, 4611686018427387903))\n", "a small whole number"),
    "an object that was asked for one class is taken for one of every class": (
        OPT, 'let key = str(args[0][1]) + ":" + str(args[4][1])', 'let key = str(args[0][1]) + ":"',
        "class A(left) {}\nclass B(zero, right) {}\nfn f(o) {\n    let p = o.left\n    let q = o.right\n    return [p, q]\n}\nprint(f(A(1)))\n", "an object of a class"),
    "whatever a function gives is taken for marked as shared": (
        OPT, "        if x[4] == 3 and dst != null and collections.contains(SUMS, x[2]) {", "        if dst != null { shared[dst] = true }\n        if x[4] == 3 and dst != null and collections.contains(SUMS, x[2]) {",
        "fn f(a) {\n    let x = a + [1]\n    let y = x\n    return [x, y]\n}\nprint(f([2]))\n", "a value that others hold too"),
    "the items of every list with a contract are taken for floats": (
        IR3, 'note["args"][0]["type"] == "float"\n}\n\n// The variables of a function', 'note["args"][0]["type"] != "str"\n}\n\n// The variables of a function',
        "fn f(v: list[int | float]) { return v[0] * 0.5 }\nprint(f([1, 2.5]))\n", "a float in a list of floats"),
}


def run(*words, **more):
    return subprocess.run([str(w) for w in words], capture_output=True, text=True, timeout=1200, **more)


@unittest.skipUnless(SEED.is_file(), "NOT MEASURED: no compiler")
class CheckElided(unittest.TestCase):
    def test_every_mistake_is_told(self):
        def one(name):
            file, old, new, program, _ = FAULTS[name]
            with tempfile.TemporaryDirectory(prefix="elided_") as folder:
                folder = Path(folder)
                shutil.copytree(ROOT / "selfhost", folder / "selfhost")
                text = (folder / file).read_text()
                if text.count(old) != 1:
                    return "the mistake does not fit the source any more", None, None
                (folder / file).write_text(text.replace(old, new))
                made = run(SEED, "build", folder / "selfhost/yumic.yus", "-o", folder / "yumic", "--profile=v3")
                if made.returncode:
                    return made.stdout + made.stderr, None, None
                (folder / "p.yus").write_text(program)
                built = run(folder / "yumic", "build", folder / "p.yus", "-o", folder / "p", "--profile=v3", "--check-elided")
                if built.returncode:
                    return built.stdout + built.stderr, None, None
                wrong = run(folder / "p")
                right = [run(SEED, "build", folder / "p.yus", "-o", folder / "q", "--profile=v3", "--check-elided").returncode, run(folder / "q")]
                return "", wrong, right
        with ThreadPoolExecutor(3) as pool:
            for name, (problem, wrong, right) in zip(FAULTS, pool.map(one, FAULTS)):
                with self.subTest(name):
                    self.assertEqual(problem, "")
                    self.assertEqual(wrong.returncode, 70, wrong.stdout + wrong.stderr)
                    self.assertRegex(wrong.stderr, r"^YumiScript: .*p\.yus:\d+:\d+: internal error: a check was left out that was needed: ")
                    self.assertIn(FAULTS[name][4], wrong.stderr)
                    self.assertEqual((right[0], right[1].returncode == 70, "internal error" in right[1].stderr), (0, False, False), "the right compiler has nothing to say")

    def test_a_function_of_the_runtime_that_takes_bits_for_values(self):
        """the runtime puts the items of a list of floats APART in this build: `insert` as it was before 1.0 gave a wrong number, here it ends the program"""
        with tempfile.TemporaryDirectory(prefix="elided_") as folder:
            folder = Path(folder)
            shutil.copytree(ROOT / "selfhost/native/rt", folder / "rt")
            text = (folder / "rt/list.yus").read_text()
            old = "are values)\n    rt_tag(l)\n"
            self.assertEqual(text.count(old), 1, "the mistake does not fit the source any more")
            (folder / "rt/list.yus").write_text(text.replace(old, "are values)\n"))
            (folder / "p.yus").write_text("var xs = []\nxs.insert(0, 1.5)\nprint(xs[0])\n")
            for flags, right in ((["--runtime-dir=" + str(folder / "rt")], False), ([], True)):
                self.assertEqual(run(SEED, "build", folder / "p.yus", "-o", folder / "p", "--profile=v3", "--check-elided", *flags).returncode, 0)
                done = run(folder / "p")
                self.assertEqual((done.returncode == 0, done.stdout), (right, "1.5\n" if right else ""))

    def test_a_function_that_calls_looks_at_the_stack(self):
        """this one is asked at every build"""
        with tempfile.TemporaryDirectory(prefix="elided_") as folder:
            folder = Path(folder)
            shutil.copytree(ROOT / "selfhost", folder / "selfhost")
            text = (folder / PLACES).read_text()
            old = "fn calls_something(f) {\n"
            self.assertEqual(text.count(old), 1)
            (folder / PLACES).write_text(text.replace(old, old + "    if len(f[\"blocks\"]) == 1 { return false }\n"))
            made = run(SEED, "build", folder / "selfhost/yumic.yus", "-o", folder / "yumic", "--profile=v3")
            self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
            (folder / "p.yus").write_text("fn down(n) { return down(n + 1) }\nprint(down(1))\n")
            built = run(folder / "yumic", "build", folder / "p.yus", "-o", folder / "p", "--profile=v3")
            self.assertNotEqual(built.returncode, 0)
            self.assertIn("calls a function and does not look at the stack", built.stdout + built.stderr)


if __name__ == "__main__":
    unittest.main()
