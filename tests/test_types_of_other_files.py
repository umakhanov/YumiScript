"""Classes, interfaces and enums of imported files as types and as parents (docs/yep/YEP-0021-types-of-other-files.md): what must be refused, with the same words by the reference, the
bytecode, the VM in Rust (YUMI_NATIVE_VM) and the native compiler.  What works: tests/fixtures/types_of_other_files.yus (tests/test_short_forms.py runs it everywhere).

Run:  cd tests && python3 -m unittest test_types_of_other_files
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
RUST = os.environ.get("YUMI_NATIVE_VM")
FILES = {
    "a.yus": """enum Role { guest, admin }
interface Priced { fn total(r: Role) -> int }
class Item(name: str) { fn twin(o: Role) -> Item { return self } }
class Order(id: int) {
    fn total(r: Role) -> int { return self.id }
    fn pick(r: Role?) -> Role { return Role.guest }
}
class _Closed() {}
let number = 5
""",
    "b.yus": """import "a.yus" as a
enum Role { guest, admin }
class Order(id: int) {}
class Middle() extends a.Order { fn pick(r: a.Role?) -> a.Role { return a.Role.admin } }
""",
}
HEAD = 'import "a.yus" as a\nimport "b.yus" as b\nimport std.json as json\n'
# program -> words of the error; None: it runs
CASES = [
    ("fn f(x: a._Closed) { return 1 }\nprint(f(a.Order(1)))", "unknown public module member: _Closed"),
    ("fn f(x: a.Nothing) { return 1 }\nprint(f(a.Order(1)))", "unknown public module member: Nothing"),
    ("class X() extends a._Closed {}", "unknown public module member: _Closed"),
    ("class X() extends a.Nothing {}", "unknown public module member: Nothing"),
    ("class X() implements a.Nothing {}", "unknown public module member: Nothing"),
    ("fn f(x: json.Text) { return 1 }", "unknown type: json"),
    ("fn f(x: a.b.Order) { return 1 }", "expected"),
    ("fn f(x: c.Order) { return 1 }", "unknown type: c"),
    ("class X() extends a.Role {}", "extends requires a class"),
    ("class X() extends a.Priced {}", "extends requires a class"),
    ("class X() implements a.Order {}", "implements requires an interface"),
    ("class X() implements a.Priced {}", "X has unimplemented methods"),
    ("class X() implements a.Priced { fn total(r: int) -> int { return 1 } }", "incompatible method signature"),
    # the same name, but the class of another file
    ("class X() implements a.Priced { fn total(r: b.Role) -> int { return 1 } }", "incompatible method signature"),
    ("class X() extends b.Middle { fn pick(r: b.Role?) -> a.Role { return a.Role.guest } }", "incompatible method signature"),
    ("class X() extends a.Order { fn total(other: a.Role) -> int { return 1 } }", "incompatible method signature"),
    ("class X(id: int) extends a.Order {}", "duplicate or reserved field"),
    ("fn f(x: a.Order) { return 1 }\nprint(f(b.Order(1)))", "x expects a.Order, incompatible value of type Instance"),
    ("class X() implements a.Priced { fn total(r: a.Role) -> int { return 1 } }\nprint(X().total(a.Role.admin))", None),
    ("class X() extends b.Middle { fn pick(r: a.Role?) -> a.Role { return a.Role.guest } }\nprint(X(1).pick(null) == a.Role.guest, X(4).total(a.Role.guest))", None),
    ("fn f(x: a.Order) { return x.id }\nprint(f(b.Middle(7)))", None),
]


class TypesOfOtherFiles(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        for name, text in FILES.items():
            (self.dir / name).write_text(text, encoding="utf-8")

    def ends(self, *command):
        r = subprocess.run([str(x) for x in command], capture_output=True, text=True, timeout=120, cwd=self.dir)
        return r.returncode, r.stdout, r.stderr

    def test_every_executor_says_the_same(self):
        for k, (body, words) in enumerate(CASES):
            path = self.dir / ("case%d.yus" % k)
            path.write_text(HEAD + body + "\n", encoding="utf-8")
            runs = {"reference": (sys.executable, ROOT / "yumiscript.py", "run", path)}
            if RUST:
                runs["rust"] = (RUST, "run", path)
            code, wanted, err = self.ends(*runs["reference"])
            for name, command in runs.items():
                with self.subTest(body=body, executor=name):
                    code, out, err = self.ends(*command)
                    self.assertEqual(code == 0, words is None, err)
                    self.assertIn(words or "", err)
                    self.assertEqual(out, wanted)
            with self.subTest(body=body, executor="native"):
                code, out, err = self.ends(YUMIC, "build", path, "-o", self.dir / "x", "--profile=v3")
                if code == 0:
                    code, out, err = self.ends(self.dir / "x")
                    self.assertEqual(out, wanted)
                self.assertEqual(code == 0, words is None, out + err)
                self.assertIn(words or "", out + err)
            with self.subTest(body=body, executor="bytecode"):
                code, out, err = self.ends(YUMIC, "compile", path, "-o", self.dir / "x.ybc")
                if code == 0:
                    code, out, err = self.ends(sys.executable, ROOT / "yumiscript.py", "run", self.dir / "x.ybc")
                    self.assertEqual(out, wanted)
                self.assertEqual(code == 0, words is None, out + err)
                self.assertIn(words or "", out + err)

    def test_three_files_and_a_required_field_behind_a_default(self):
        path = self.dir / "p.yus"
        path.write_text('import "c.yus" as c\nclass D(z) extends c.C {}\nlet d = D(1, z = 3)\nprint(d.id, d.y, d.z, d.total(c.role()))\ntry { D(1) } catch e { print(e.message) }\n', encoding="utf-8")
        (self.dir / "c.yus").write_text('import "b.yus" as b\nimport "a.yus" as a\nfn role() { return a.Role.admin }\nfn seven() { return 7 }\nclass C(y = seven()) extends b.Middle {}\n', encoding="utf-8")
        want = "1 7 3 1\nD: missing argument z\n"
        self.assertEqual(self.ends(sys.executable, ROOT / "yumiscript.py", "run", path)[:2], (0, want))
        for options in ([], ["--no-opt"]):
            built = self.ends(YUMIC, "build", path, "-o", self.dir / "x", "--profile=v3", *options)
            self.assertEqual(built[0], 0, built)
            self.assertEqual(self.ends(self.dir / "x")[:2], (0, want))


if __name__ == "__main__":
    unittest.main()
