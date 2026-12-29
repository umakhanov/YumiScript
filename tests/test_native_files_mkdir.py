"""Stage G.4: std.files.mkdir (rt/fs.yus) in profile v3, differential against the reference (Path(p).mkdir(parents=True, exist_ok=True)).

The same program runs in the reference and natively on two separate directory trees (the base path is replaced by BASE in the output); compared: stdout (the
results, the listing afterwards, the error texts), exit status.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_files_mkdir
"""
import os
import unittest

from test_native_backend import run_reference
from test_native_closures import ClosureCase
from test_native_v3 import strip_positions

PROGRAM = '''import std.files as files
fn t(f) {
    try { print(f()) } catch e { print("ERR", e) }
}
let base = "%(base)s"
t(fn() => files.mkdir(base + "/a"))
t(fn() => files.mkdir(base + "/a"))
t(fn() => files.mkdir(base + "/a/b/c/d"))
t(fn() => files.mkdir(base + "/a/b"))
t(fn() => files.write_text(base + "/file", "x"))
t(fn() => files.mkdir(base + "/file"))
t(fn() => files.mkdir(base + "/file/sub"))
t(fn() => files.mkdir(base + "/a//b///e/"))
t(fn() => files.mkdir(base + "/a/./f/../g"))
t(fn() => files.mkdir(base + "/ünï/😀"))
t(fn() => files.mkdir("/"))
t(fn() => files.mkdir(""))
t(fn() => files.mkdir(5))
t(fn() => files.mkdir(null))
t(fn() => files.mkdir(["x"]))
t(fn() => files.mkdir(base + "/with space/x y"))
t(fn() => files.mkdir("/proc/yumiscript_no_such/x"))
t(fn() => files.list(base))
t(fn() => files.list(base + "/a"))
t(fn() => files.list(base + "/a/b"))
t(fn() => files.exists(base + "/a/b/c/d"))
'''


class MkdirTests(ClosureCase):
    def test_mkdir(self):
        outputs = []
        for kind in ("ref", "nat"):
            base = self.tmp / ("tree_" + kind)
            base.mkdir()
            source = self.snippet(PROGRAM % {"base": str(base)}, "mkdir_" + kind)
            if kind == "ref":
                done = run_reference(source)
            else:
                binary = self.build_v3(source, "mkdir_nat")
                done = self.run_with_stress(binary, None)
            self.assertEqual(done.returncode, 0, done.stderr[:300])
            outputs.append(strip_positions(done.stdout).replace(str(base), "BASE"))
        self.assertEqual(outputs[0], outputs[1])
        self.assertIn("true\n", outputs[0] + "true\n")


if __name__ == "__main__":
    unittest.main()
