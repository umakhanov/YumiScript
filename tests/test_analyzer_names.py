"""KL-48 (round 9): E103 unknown name and E104 unknown member of a std module, in the reference analysis and in the analyzer written in YumiScript.

Parity of the two on the same fragments is in test_selfhost_analyzer.CASES; this module holds what the fragments cannot:
  * the false-positive guard: no `*.yus` file of the repository gets an E103 / E104 (except the files named below, which are meant to fail);
  * the member table of the std modules is the generated one and contains every member that an executor has;
  * what the messages and positions are, and what is NOT reported (the documented gaps)."""
import subprocess
import sys
import unittest
from pathlib import Path

from yumiscript_core.tooling import analyze, std_members

ROOT = Path(__file__).resolve().parents[1]
# files that fail on purpose: they call names that do not exist (the VM corpus checks the runtime error text)
MEANT_TO_FAIL = {"selfhost/vm/corpus/s4_exceptions.yus", "selfhost/vm/corpus/s6_unknown_std.yus"}
# tests/features shows what YumiScript does not have; a file that says so in its first line ("// refused: unknown name: ...") must be reported
MEANT_TO_FAIL |= {p.relative_to(ROOT).as_posix() for p in (ROOT / "tests" / "features").glob("*.yus") if p.read_text(encoding="utf-8").startswith(("// refused: unknown name", "// refused: unknown member"))}


def codes(source, code):
    return [(i.line, i.col, i.message) for i in analyze(source).issues if i.code == code]


class AnalyzerNames(unittest.TestCase):
    def test_no_file_of_the_repository_gets_a_false_positive(self):
        seen = {}
        files = [p for p in sorted(ROOT.rglob("*.yus")) if "native_runtime/target" not in p.as_posix()]
        self.assertGreater(len(files), 400)
        for path in files:
            source = path.read_bytes().decode("utf-8", "replace")
            for issue in analyze(source, str(path), module_path=path.resolve()).issues:
                if issue.code in ("E103", "E104", "E107"):
                    seen.setdefault(path.relative_to(ROOT).as_posix(), []).append((issue.code, issue.line, issue.col, issue.message))
        self.assertEqual(sorted(seen), sorted(MEANT_TO_FAIL), seen)
        self.assertEqual({m for _, _, _, m in seen["selfhost/vm/corpus/s4_exceptions.yus"]}, {"unknown name: undefined_name", "unknown name: undefined_fn"})

    def test_the_member_table_is_the_generated_one(self):
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_std_names.py"), "--check"], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_table_has_every_member_of_the_reference_and_of_the_runtime_library(self):
        from yumiscript_core import stdlib
        table = std_members()
        for module, members in stdlib.MODULES.items():
            self.assertIn(module, table)
            self.assertLessEqual(set(members), table[module], module)
        from yumiscript_core.apps import get_module
        for application in ("web", "ui", "game", "ai", "telegram"):      # KL-48 (2026-12-07): the application layers are checked too
            self.assertIn(application, table)
            self.assertLessEqual(set(get_module(application)), table[application], application)
        self.assertNotIn("python", table)                                  # its members are not checked

    def test_messages_and_positions(self):
        self.assertEqual(codes("print(a)\nlet b = c + 1\n", "E103"), [(1, 7, "unknown name: a"), (2, 9, "unknown name: c")])
        self.assertEqual(codes("x = 1\n", "E103"), [(1, 1, "unknown name: x")])
        self.assertEqual(codes("xs[0] = 1\n", "E103"), [(1, 1, "unknown name: xs")])
        self.assertEqual(codes("import std.string as string\nprint(string.nope)\n", "E104"), [(2, 13, "unknown member of std.string: nope")])

    def test_scopes_follow_the_runtime(self):
        self.assertEqual(len(codes("if true { let inner = 1 }\nprint(inner)\n", "E103")), 1)
        self.assertEqual(len(codes("print(later)\nlet later = 1\n", "E103")), 1)                      # no hoisting of a let ...
        self.assertEqual(len(codes("print(f())\nfn f() { return 1 }\n", "E103")), 1)                  # ... and none of a function at the same level
        self.assertEqual(codes("fn g() { return after }\nlet after = 2\nprint(g())\n", "E103"), [])    # a body sees what is declared later in its scope

    def test_the_documented_gaps_stay_quiet(self):
        # templates are not entered; a type name is known anywhere; the members of std.python are not checked
        for source in ("let t = f'hi $nothing'\n", "let a = Later()\nclass Later { }\n", "import std.python as p\nprint(p.anything)\n"):
            self.assertEqual(codes(source, "E103") + codes(source, "E104") + codes(source, "E107"), [], source)

    def test_method_and_match_bodies_are_entered(self):
        # (was in the "quiet gaps" test until KL-48 was extended, see TESTING.md)
        self.assertEqual(codes("class A { fn m() { return nothing } }\n", "E103"), [(1, 27, "unknown name: nothing")])
        self.assertEqual(codes("class A(x) { fn m() { return x } }\n", "E103"), [(1, 30, "unknown name: x")])             # a field is reached through self
        self.assertEqual(codes("class A(x) { fn m() { return get() } }\n", "E103"), [(1, 30, "unknown name: get")])
        self.assertEqual(codes("class A(x) { fn m(y, z = 2) { return self.x + y + z + later } }\nlet later = 1\n", "E103"), [])
        self.assertEqual(codes("struct P(x) { fn m(d = nothing) { return d } }\n", "E103"), [(1, 24, "unknown name: nothing")])
        self.assertEqual(codes("interface I { abstract fn m() }\nclass B implements I { fn m() { return 1 } }\n", "E103"), [])
        self.assertEqual(codes("match 1 { case nothing { print(1) } }\n", "E103"), [(1, 16, "unknown name: nothing")])
        self.assertEqual(codes("match 1 {\n    case 1 { print(missing) }\n    else { print(other) }\n}\n", "E103"), [(2, 20, "unknown name: missing"), (3, 18, "unknown name: other")])
        self.assertEqual(codes("let v = 2\nmatch v {\n    case 1 { let inner = 1\n print(inner) }\n    else { print(v) }\n}\nprint(inner)\n", "E103"), [(7, 7, "unknown name: inner")])
        self.assertEqual(codes("fn f() { return Later().m() }\nclass Later { fn m() { return f } }\n", "E103"), [])

    def test_unknown_std_module_and_application_members(self):
        self.assertEqual(codes("import std.nonexistent as n\nprint(n.x)\n", "E107"), [(1, 1, "unknown standard module: nonexistent")])
        for module in ("web", "coro", "python", "regex", "net", "threading", "ui", "telegram"):
            self.assertEqual(codes("import std.%s as m\n" % module, "E107"), [], module)
        self.assertEqual(codes("import std.web as w\nprint(w.anything)\n", "E104"), [(2, 8, "unknown member of std.web: anything")])
        for member in ("route", "stream_route", "sse_publish", "body_read", "ws_send", "text"):
            self.assertEqual(codes("import std.web as w\nprint(w.%s)\n" % member, "E104"), [], member)


if __name__ == "__main__":
    unittest.main()
