"""`for x in OBJECT` through the object's next() (docs/yep/YEP-0004-for-over-objects.md): one program, the same output everywhere.

Run:  cd tests && YUMI_NATIVE_VM=... YUMI_RUST_SOURCE=... PYTHONPATH=$PWD/.. python3 -m unittest test_for_objects
YUMI_RUST_SOURCE: a `yumiscript` built from native_runtime/ of this tree; an older one (YUMI_NATIVE_VM) does not know the rule."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from test_native_closures import ClosureCase

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tests/fixtures/for_objects.yus"
EXPECTED = (ROOT / "tests/fixtures/for_objects.txt").read_text()
SEED = ROOT / "bootstrap/yumic-seed"


def output(*command):
    return subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=120).stdout


class ForObjects(ClosureCase):
    def test_reference_and_native(self):
        # also with the collector at every third allocation
        self.assertEqual(self.same(SOURCE.read_text(), "walk").stdout, EXPECTED)

    def test_virtual_machines(self):
        code = self.tmp / "walk.ybc"
        subprocess.run([SEED, "compile", SOURCE, "-o", code], check=True, capture_output=True)
        self.assertEqual(output(sys.executable, ROOT / "yumiscript.py", "run", code), EXPECTED, "the bytecode machine of the reference")
        self.assertEqual(output(self.build_v3(ROOT / "selfhost/vm/yumiscript_vm.yus", "yumiscript-vm"), code), EXPECTED, "the YumiScript virtual machine")
        with self.subTest(machine="Rust"):
            rust = os.environ.get("YUMI_RUST_SOURCE")
            if not rust:
                self.skipTest("YUMI_RUST_SOURCE is not set")
            self.assertEqual(output(rust, "run", code), EXPECTED)
            self.assertEqual(output(rust, "run", SOURCE), EXPECTED)

    def test_the_other_targets(self):
        node = os.environ.get("YUMI_NODE") or shutil.which("node")
        qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        for target, runner in (("aarch64-linux", [qemu]), ("wasm32", [node, ROOT / "selfhost/native/targets/wasm/host/run_node.js"])):
            with self.subTest(target=target):
                if not runner[0]:
                    self.skipTest("no runner for " + target)
                out = self.tmp / ("walk." + target)
                built = subprocess.run([SEED, "build", SOURCE, "-o", out, "--profile=v3", "--target=" + target], capture_output=True, text=True)
                self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                self.assertEqual(output(*runner, out), EXPECTED)

    def test_a_field_that_holds_a_function(self):
        self.assertEqual(self.same("class Feed(next) {}\nvar n = 0\nlet f = Feed(fn() {\n    n = n + 1\n    if n > 3 { return false }\n    return n * n\n})\nfor x in f { print(x) }\n", "field").stdout, "1\n4\n9\n")


if __name__ == "__main__":
    unittest.main()
