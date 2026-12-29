"""The bootstrap probe (selfhost/native/probe_main.yus + ir3.probe_program) and its report scripts.

Run:  YUMI_NATIVE_VM=native_runtime/target/release/yumiscript python3 -m unittest discover -s tests -p "test_bootstrap_tools.py"

The probe must list EVERY construct profile v3 rejects (not only the first), with FILE:LINE:COL, without cascades of follow-up
errors, while the normal compile keeps failing fast on the first one with the same position.  Constructs used here as
"unsupported" (a set literal, `match`, an unknown function, std.python; stage G made nested functions supported, they were the first example here) are ones no work item plans to add.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bootstrap_probe  # noqa: E402
import test_native_v3  # noqa: E402
from test_native_backend import compile_program, run_native, run_reference  # noqa: E402

BAD = """import std.python as py
let a = 1
fn outer() {
    let u = missing_a
    return 2
}
print(a)
let kept = foo(1)
print(kept, foo(2), bar())
fn inner(n) { class B(x: int) { fn m() { return n } } }
let r = missing_b
print(py.eval("x"))
"""


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="probe-"))

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def probe(self, *paths):
        return bootstrap_probe.probe([str(p) for p in paths])

    def test_every_construct_is_listed_with_its_position(self):
        path = self.write("bad.yus", BAD)
        data = self.probe(path)
        listed = [(i["line"], i["col"], i["what"]) for i in data["items"]]
        self.assertEqual(listed, [
            (4, 13, "unknown name: missing_a"),
            (8, 12, "unknown name: foo"),
            (9, 13, "unknown name: foo"),
            (9, 21, "unknown name: bar"),
            (10, 15, "class B declared inside a function or a block uses the local name n"),
            (11, 9, "unknown name: missing_b"),
            (12, 7, "std.python.eval"),
        ])
        self.assertEqual(data["total"], 7)
        for item in data["items"]:
            self.assertEqual(os.path.normpath(item["file"]), os.path.normpath(str(path)))

    def test_the_normal_compile_still_stops_at_the_first_one(self):
        path = self.write("bad.yus", BAD)
        out = self.tmp / "bad.out"
        done = compile_program(path, out, ("--profile=v3",))
        self.assertEqual(done.returncode, 1)
        self.assertIn("bad.yus:4:13: unknown name: missing_a", done.stderr)
        self.assertFalse(out.exists())

    def test_a_failed_declaration_does_not_cascade(self):
        path = self.write("cascade.yus", "let x = foo(1)\nlet y = x + 1\nprint(y, x)\nfor k in foo() { print(k) }\n")
        data = self.probe(path)
        self.assertEqual([i["what"] for i in data["items"]], ["unknown name: foo", "unknown name: foo"])

    def test_clean_files_have_no_findings_and_the_report_shape_is_stable(self):
        data = self.probe(ROOT / "selfhost" / "native" / "x86.yus", ROOT / "selfhost" / "native" / "elf.yus", ROOT / "selfhost" / "parser.yus")
        self.assertEqual(data["total"], 0)
        self.assertEqual(data["constructs"], [])
        self.assertEqual(sorted(data.keys()), ["constructs", "files", "items", "total"])

    def test_groups_are_counted_and_ordered_by_count(self):
        path = self.write("groups.yus", "print(foo(1))\nprint(foo(2))\nprint(foo(3))\nprint(bar())\n")
        data = self.probe(path)
        self.assertEqual([(c["construct"], c["count"]) for c in data["constructs"]],
                         [("unknown name: foo", 3), ("unknown name: bar", 1)])
        self.assertEqual(len(data["constructs"][0]["first"]), 3)

    def test_imported_modules_are_probed_and_attributed_to_their_file(self):
        self.write("lib.yus", "fn f() { return foo(1) }\n")
        main = self.write("main.yus", 'import "lib.yus" as lib\nprint(lib.f(), bar())\n')
        data = self.probe(main)
        files = sorted(os.path.basename(i["file"]) for i in data["items"])
        self.assertEqual(files, ["lib.yus", "main.yus"])

    def test_classes_enums_and_match_are_supported_not_findings(self):
        path = self.write("cls.yus", "class P(x: int) { fn get() { return self.x + nosuch(1) } }\nenum E { a, b }\nlet p = P(1)\nmatch E.a { case E.a { print(p.get()) } }\nprint(E.b)\n")
        data = self.probe(path)
        self.assertEqual([(i["line"], i["what"]) for i in data["items"]], [(1, "unknown name: nosuch")])

    def test_the_first_finding_is_what_the_normal_compile_reports(self):
        programs = ["print(foo(1))\nmatch 1 { case 1 { print(2) } }\n", "fn f() {\n    let s = missing_c(1)\n}\nprint(1)\n", "let r = missing_d\n",
                    "import std.python as py\nlet x = py.eval(\"a\")\n", "fn f(n) {\n    class A(v: int) { fn m() { return n } }\n}\nprint(1)\n"]
        for n, text in enumerate(programs):
            with self.subTest(program=text):
                path = self.write("agree%d.yus" % n, text)
                data = self.probe(path)
                self.assertGreaterEqual(data["total"], 1)
                first = data["items"][0]
                done = compile_program(path, self.tmp / ("agree%d.out" % n), ("--profile=v3",))
                self.assertEqual(done.returncode, 1)
                self.assertRegex(done.stderr, "(native: unsupported: %s at %d:%d)|(:%d:%d: %s)" % ((re.escape(first["what"]), first["line"], first["col"], first["line"], first["col"], re.escape(first["what"]))))


class TupleTests(test_native_v3.V3Case):
    """Tuples (rt/tuple.yus): the analyzer of the compiler uses `offsets[(line, col)]`, so profile v3 needs them as hashable values."""

    def test_tuples_match_the_reference(self):
        self.check('let t = (1, "a", null)\nprint(t, (1,), (), str(t), len(t), t[0], t[-1])\nvar m = {}\nm[(1, 2)] = "x"\nm[(1, 2)] = "y"\nm[(3, (4, 5))] = "z"\nprint(m, m[(1, 2)], m[(3, (4, 5))])\nprint((1, 2) == (1, 2), (1, 2) == [1, 2], (1, 2) != (1, 3), (1,2) == (1,2,3))\nfor x in t { print(x) }\nprint([1, (2, 3)], {"k": (1, [2])})\ntry { m[(9, 9)] } catch e { print(e) }\ntry { t[5] } catch e { print(e) }\nvar tv = (1, 2)\ntry { tv[0] = 5 } catch e { print(e) }\ntry { print({[1]: 2}) } catch e { print(e) }\ntry { print({([1], 2): 2}) } catch e { print(e) }\nprint(t + (4,))\nprint((1, 2) < (1, 3), (2,) > (1, 5))\n', "tuples")

    def test_tuple_keys_scale(self):
        native = self.check("""
var m = {}
var i = 0
while i < 20000 {
    m[(i, i % 7)] = i
    i = i + 1
}
var total = 0
for k in m { total = total + m[k] + k[1] }
print(len(m), total, m[(19999, 19999 % 7)])
""", "tuple_keys")
        self.assertEqual(native.stdout, "20000 %d %d\n" % (sum(range(20000)) + sum(i % 7 for i in range(20000)), 19999))


class LongElseIfTests(unittest.TestCase):
    def test_a_long_else_if_chain_compiles_and_runs(self):
        # the lowering loops over `else if` chains instead of recursing: 70 branches would exceed the VM's 128-frame limit
        tmp = Path(tempfile.mkdtemp(prefix="elseif-"))
        branches = 70
        body = "    if n == 0 { r = 0 }"
        for i in range(1, branches):
            body += " else if n == %d { r = %d }" % (i, i * 2)
        source = ("fn pick(n) {\n    var r = -1\n%s\n    return r\n}\nvar total = 0\nvar i = -2\n"
                  "while i < %d { total = total + pick(i)\n i = i + 1 }\nprint(pick(0), pick(33), pick(%d), pick(%d), total)\n") % (body, branches + 2, branches - 1, branches)
        path = tmp / "chain.yus"
        path.write_text(source)
        out = tmp / "chain.out"
        done = compile_program(path, out, ("--profile=v3",))
        self.assertEqual(done.returncode, 0, done.stderr)
        native = run_native(out)
        reference = run_reference(path)
        self.assertEqual(native.stdout, reference.stdout)
        self.assertEqual(native.stdout, "0 66 %d -1 %d\n" % ((branches - 1) * 2, -4 + sum(i * 2 for i in range(branches))))


if __name__ == "__main__":
    unittest.main()
