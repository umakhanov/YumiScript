"""A list that nothing else holds grows in place: n additions allocate bytes in proportion to n, not to n * n (docs/yep/YEP-0009, YEP-0014).
The bytes that the runtime allocated are counted (native_mem_stats), no time is measured.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_list_growth
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = os.environ.get("YUMIC", str(ROOT / "bootstrap/yumic-seed"))
GROW = {"add": "P.add(i)", "+=": "P += [i]", "= P +": "P = P + [i]"}
# name -> declarations, the place, how the round is called; STEP is the statement that grows PLACE
PLACES = {
    "local": ("fn work(n) { var xs = []; for i in range(n) { STEP }; return len(xs) }", "xs"),
    "local with a contract": ("fn work(n) { var xs: list[int] = []; for i in range(n) { STEP }; return len(xs) }", "xs"),
    "local with a deep contract": ("fn work(n) { var xs: list[int | str] = []; for i in range(n) { STEP }; return len(xs) }", "xs"),
    "global": ("var xs = []\nfn work(n) { xs = []; for i in range(n) { STEP }; return len(xs) }", "xs"),
    "global with a contract": ("var xs: list[int] = []\nfn work(n) { xs = []; for i in range(n) { STEP }; return len(xs) }", "xs"),
    "captured": ("fn work(n) { var xs = []; let put = fn(i) { STEP }; for i in range(n) { put(i) }; return len(xs) }", "xs"),
    "field": ("class Bag(items: list[any]) { fn put(i) { STEP } }\nfn work(n) { let b = Bag([]); for i in range(n) { b.put(i) }; return len(b.items) }", "self.items"),
    "field with a contract": ("class Bag(items: list[int]) { fn put(i) { STEP } }\nfn work(n) { let b = Bag([]); for i in range(n) { b.put(i) }; return len(b.items) }", "self.items"),
    "item of a map": ("fn work(n) { var m = {\"k\": []}; for i in range(n) { STEP }; return len(m[\"k\"]) }", "m[\"k\"]"),
    "item of a map with a contract": ("fn work(n) { var m: map[str, list[int]] = {\"k\": []}; for i in range(n) { STEP }; return len(m[\"k\"]) }", "m[\"k\"]"),
    "item of a field with a contract": ("class Bag(groups: map[str, list[int]]) { fn put(i) { STEP } }\nfn work(n) { let b = Bag({\"k\": []}); for i in range(n) { b.put(i) }; return len(b.groups[\"k\"]) }",
                                        "self.groups[\"k\"]"),
}
MAIN = '''
fn used(n) {
    let before = native_mem_stats()["allocated_bytes"]
    if work(n) < n { throw "the list did not grow" }
    return native_mem_stats()["allocated_bytes"] - before
}
let small = used(5000)
print(small, used(20000))
'''


class GrowthTests(unittest.TestCase):
    def test_bytes_grow_with_the_number_of_additions(self):
        with tempfile.TemporaryDirectory() as tmp:
            for place, (program, target) in PLACES.items():
                for way, step in GROW.items():
                    with self.subTest(place=place, way=way):
                        source = Path(tmp) / "grow.yus"
                        source.write_text(program.replace("STEP", step.replace("P", target)) + MAIN)
                        built = subprocess.run([SEED, "build", source, "-o", Path(tmp) / "grow", "--profile=v3"], capture_output=True, text=True, timeout=300)
                        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                        ran = subprocess.run([Path(tmp) / "grow"], capture_output=True, text=True, timeout=120)
                        self.assertEqual(ran.returncode, 0, ran.stderr)
                        small, large = map(int, ran.stdout.split())
                        self.assertLess(large, small * 6, f"4 times the additions, {large / small:.1f} times the bytes")      # n * n would be 16

    def test_a_float_loop_allocates_nothing(self):
        """float variables of a function are kept as bits (ir3.yus "UNBOXED FLOAT LOCALS"), so more rounds need no more bytes"""
        work = """fn work(n) {
    var x = 1.0
    var acc = 0.0
    for i in range(n) {
        x = x * 1.0000001 + 0.5 / float(i + 1)
        if x > 100.0 { x -= 1.0 }
        acc += x * i
    }
    if acc < 0.0 { return 0 }
    return n
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "loop.yus"
            source.write_text(work + MAIN)
            built = subprocess.run([SEED, "build", source, "-o", Path(tmp) / "loop", "--profile=v3"], capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            small, large = map(int, subprocess.run([Path(tmp) / "loop"], capture_output=True, text=True, timeout=120).stdout.split())
            self.assertLess(large, 5000)


if __name__ == "__main__":
    unittest.main()
