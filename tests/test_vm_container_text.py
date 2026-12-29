"""Round 8 (K/L): `str` / `print` of a container and the difference of two sets in the VM written in YumiScript (selfhost/vm/yumiscript_vm.yus).

The text of a list, tuple, map or set was built with `parts = parts + [piece]`, which copies the list for every element: `len(str(m))` of a map with
8000 keys took 0.33 s of CPU, with 30000 keys about 4.6 s (quadratic; the native ELF needs 0.003 s for 8000).  The pieces now go into a builder (KL-44).
`a - b` on sets had the same loop.  The programs below compare the text and the status with the Python reference (the oracle); the timing test is a
bound that the quadratic version missed by a factor of two and more (a loaded machine is allowed 2 s for a job that takes 0.05 s).

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_vm_container_text
      (YUMI_VM=PATH uses a built yumiscript-vm and the `yumic` next to it)
"""
import subprocess
import time
import unittest

from test_vm_scopes import TOOLS, run_both, setUpModule, tearDownModule  # noqa: F401  (the module fixtures build the tools once)

PROGRAMS = {
    "nested_containers": 'let m = {"a": [1, 2.5, "x", null, true], "b": (1, 2), "c": {"k": [3]}, "d": @{3, 1, 2}}\nprint(m)\nprint(str(m), len(str(m)))\nprint([m["b"], m["d"], [[]], {}, (), (1,)])\nprint([@{"b", "a"}, @{(1, 2)}, @{}])\n',
    "empty_and_single": 'print([], (), {}, @{}, (1,), [1], {1: 2}, @{5})\nprint(str([]) + str({}) + str(()))\n',
    "text_of_big_map": 'var m = {}\nvar i = 0\nwhile i < 600 {\n    m[i] = [i, str(i)]\n    i = i + 1\n}\nlet s = str(m)\nprint(len(s), s[0], s[len(s) - 1])\nprint(m[599])\n',
    "text_of_big_list_and_set": 'var xs = []\nvar i = 0\nwhile i < 500 {\n    xs = xs + [i * 3 % 101]\n    i = i + 1\n}\nlet s = str(xs)\nprint(len(s))\nprint(len(str(@{' + ", ".join(str(i * 7 % 311) for i in range(400)) + '})))\n',
    "set_difference": 'let a = @{1, 2, 3, 4, 5, 6}\nlet b = @{2, 4, 9}\nprint(a - b, b - a, a - a, a - @{}, @{} - a, @{"x", "y"} - @{"y"})\nlet big = @{' + ", ".join(str(i) for i in range(300)) + '}\nprint(len(big - @{1, 2, 3}), len(big - big), len(big - @{}))\n',
    "write_after_str": 'var m = {}\nvar i = 0\nvar n = 0\nwhile i < 300 {\n    if i % 50 == 0 { n = n + len(str(m)) }\n    m[i] = i\n    i = i + 1\n}\nprint(n, len(m))\nlet saved = str(m)\nm[0] = 99\nprint(saved == str(m), len(saved))\n',
}
HEADER = "import std.collections as collections\n"

TIMED = 'var m = {}\nvar i = 0\nwhile i < 30000 {\n    m[i] = i\n    i = i + 1\n}\nprint(len(str(m)))\nlet a = @{' + ", ".join(str(i) for i in range(6000)) + '}\nprint(len(a - @{1, 2}), len(a - a))\n'


class ContainerTextTests(unittest.TestCase):
    def test_container_text_agrees_with_the_reference(self):
        for name, source in PROGRAMS.items():
            with self.subTest(name):
                ref, vm = run_both(HEADER + source)
                self.assertEqual(ref.returncode, 0, ref.stderr)
                self.assertEqual(vm.stdout, ref.stdout)
                self.assertEqual(vm.returncode, ref.returncode)

    def test_text_of_a_big_container_is_not_quadratic(self):
        work = TOOLS["dir"]
        (work / "timed.yus").write_text(HEADER + TIMED, encoding="utf-8")
        subprocess.run([TOOLS["yumic"], "compile", str(work / "timed.yus"), "-o", str(work / "timed.ybc")], check=True, capture_output=True)
        start = time.monotonic()
        r = subprocess.run([TOOLS["yumiscript-vm"], "--max-steps", "4000000000", str(work / "timed.ybc")], capture_output=True, text=True, timeout=300)
        elapsed = time.monotonic() - start
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ["397780", "5998", "0"])
        self.assertLess(elapsed, 2.0, elapsed)


if __name__ == "__main__":
    unittest.main()
