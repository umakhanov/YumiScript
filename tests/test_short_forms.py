"""`for where, what in E` (docs/yep/YEP-0006-for-with-two-names.md) and `${...}` in f-strings (docs/yep/YEP-0007-expressions-in-texts.md): the same output and the same errors everywhere.

Run:  cd tests && YUMI_NATIVE_VM=... YUMI_RUST_SOURCE=... PYTHONPATH=$PWD/.. python3 -m unittest test_short_forms
YUMI_RUST_SOURCE: a `yumiscript` built from native_runtime/ of this tree; an older one (YUMI_NATIVE_VM) does not know the forms."""
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from yumiscript_core.frontend import YumiScriptError, Parser
from yumiscript_core.tooling import Analysis, format_source
from test_native_closures import ClosureCase

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap/yumic-seed"
PROGRAMS = ["names_in_texts", "parts", "loop_lists", "number_forms", "first_is_a_call", "errors_of_operators", "truths_again", "insert_into_empty", "promise_and_try", "enum_below", "fast_chain", "whole_for_float", "whole_in_maps", "told_lists", "whole_for_float_tasks", "text_limits", "field_contracts", "fast_loops", "structs_are_values", "match_class", "match_class_more", "list_get", "decimal_keys", "object_float_methods", "for_pairs", "text_expressions", "print_end", "in_and_compound", "parts_and_choices", "value_methods", "map_methods", "contracts_in_place", "float_locals", "between", "whole_division", "places", "ranges_and_names", "error_kinds", "types_of_other_files", "long_numbers", "decimal_order", "quick_checks", "object_fields", "object_methods", "truth_lists", "long_division", "classes_own_fields", "classes_super", "classes_is", "classes_json", "classes_own_errors", "join_maps", "match_several", "null_index", "null_ways", "enum_loops", "sets_same", "deep_calls", "json_depth", "ways_together", "errors_same", "decimal_is_no_text", "found_by_changes", "cannot_be_put", "names_like_ours", "statistics_far", "types_in_blocks", "tuples_stay", "held_by_two", "float_as_place", "power_of_negative", "let_in_a_loop", "every_is_waited_for", "data_at_once", "text_lines", "match_and_throw", "default_names"]
# library modules that the two virtual machines do not have: they refuse the program before its first line, and `yumiscript run` builds it natively
NATIVE_ONLY = {"data_at_once": "standard library module std.regex (not ported to the Rust runtime yet)", "every_is_waited_for": "standard library module std.tasks (not ported to the Rust runtime yet)", "statistics_far": "standard library module std.statistics (not ported to the Rust runtime yet)", "whole_for_float_tasks": "standard library module std.tasks (not ported to the Rust runtime yet)", "decimal_keys": "standard library module std.decimal (not ported to the Rust runtime yet)", "decimal_is_no_text": "standard library module std.decimal (not ported to the Rust runtime yet)", "decimal_order": "standard library module std.decimal (not ported to the Rust runtime yet)"}
# source, line, column, text
ERRORS = [
    ('let a = 1\nprint(f"x ${a + }")', 2, 17, "expected expression, got }"),
    # docs/yep/YEP-0035-parts-in-braces.md
    ('let p = card {\n    text("a"),\n    text("b")\n}', 2, 14, "no comma between parts: each of them stands on a line of its own"),
    ('let p = card { text("a"), text("b") }', 1, 25, "no comma between parts: each of them stands on a line of its own"),
    ('let p = card {\n    "a": 1\n}', 2, 8, "in these braces stand parts, not names with values"),
    ('fn f() {\n    let p = card {\n        return text("a")\n    }\n}', 3, 9, "no return in the braces of a part: a value on a line of its own is a part"),
    ("for i in range(2) {\n    let p = card { break }\n}", 2, 20, "the braces of a part cannot end a loop around them"),
    ('let p = card {\n    text("a")\n    row {\n        text("b")\n}\n', 6, 1, "a } is missing: the braces of a part begin in line 1 and end nowhere"),
    ("fn f(children) { }\nf(children = [1]) { 2 }", 2, 19, "the parts stand in the braces already: leave children = ... out"),
    ('let p = card { text("a") text("b") }', 1, 26, "each part stands on a line of its own"),
    ("if card { 1 } { }", 1, 15, "expected newline or semicolon"),
    # docs/yep/YEP-0036-lists-by-loops.md, docs/yep/YEP-0037-short-functions.md
    ("fn f(xs) { return [for x in xs { return x }] }", 1, 34, "no return in a list that a loop makes: a value on a line of its own is an item"),
    ("let a = [for x in [1] { x }, 2]", 1, 28, "expected ], got ,"),
    ("let a = [for x in [1] { x, 2 }]", 1, 30, "expected =, got }"),
    ("let a = [x for x in [1]]", 1, 12, "expected ], got for"),
    ("fn f(x) => { x }", 1, 16, "expected :, got }"),
    ("let (a, b = 1, 2", 1, 11, "expected ), got ="),
    ("let (a) = 1", 1, 5, "expected ID, got ("),
    ("for (a) in [1] { }", 1, 5, "expected ID, got ("),
    ("add(a, b) {\n    return a + b\n}", 1, 11, "expected newline or semicolon"),
    ("do {\n    print(1)\n} while (true)", 1, 4, "expected newline or semicolon"),
    ("for (a, a) in [1] { }", 1, 9, "duplicate loop variable a"),
    ("for (a, 1) in [1] { }", 1, 9, "expected ID, got NUMBER"),
    ("for i, (a, b in [1] { }", 1, 14, "expected ), got in"),
    ("fn f(x) x", 1, 9, "expected {, got ID"),
    ("fn f(x) =>", 1, 11, "expected expression, got EOF"),
    ('print(f"x ${}")', 1, 11, "empty ${}: write an expression inside, or $$ for the character $"),
    ('print(f"x ${  }")', 1, 11, "empty ${}: write an expression inside, or $$ for the character $"),
    ('print(f"x ${ 1")', 1, 11, "missing } after ${ (the character $ itself is written $$)"),
    ('print(f"x ${ 1\n}")', 1, 11, "missing } after ${ (the character $ itself is written $$)"),
    ('print(f"é ${1 // 2}")', 1, 15, "a comment cannot stand inside ${ }"),
    ('print(f"ab ${1 2}")', 1, 16, "expected }, got NUMBER"),
    ('print(f"a ${f"b ${1 +}"}")', 1, 22, "expected expression, got }"),
    ('print(f"${1}', 1, 8, "unexpected character '\"'"),
    ("for a, a in [1] {}", 1, 8, "duplicate loop variable a"),
    ("let xs = [1]\nprint(xs[0:1:1])", 2, 13, "expected ], got :"),
    ("let xs = [1]\nxs[0:1] = [2]", 2, 1, "assignment requires an indexed variable"),
    ("let a = if true { 1 }", 1, 22, "an if that gives a value needs an else"),
    ("let a = if true { let b = 1; b } else { 2 }", 1, 19, "expected expression, got let"),
    ("let a = if true { 1; 2 } else { 3 }", 1, 22, "a branch of an if that gives a value is one expression"),
    ("let a, b = 1, 2, 3", 1, 1, "2 names, but 3 values"),
    ("var a = 1\nvar b = 2\na, 5 = b, a", 3, 1, "assignment requires an indexed variable"),
    ("var a = 1\na, b", 2, 5, "expected =, got EOF"),
    ("import std.json, files", 1, 18, "expected std.NAME or pkg.NAME"),
    ("import std.json as", 1, 19, "expected ID, got EOF"),
    ("for a, b, c in [1] {}", 1, 9, "expected in, got ,"),
    ("var a = 1\na += ", 2, 6, "expected expression, got EOF"),
    ("f() += 1", 1, 1, "assignment requires an indexed variable"),
    ("f()[0] = 1", 1, 1, "assignment requires an indexed variable"),
    ("print(1 not 2)", 1, 9, "expected ), got not"),
    ("for a, in [1] {}", 1, 8, "expected ID, got in"),
    ("let a = 1\nprint(a?.)", 2, 10, "expected ID, got )"),
    ("let a = 1\nprint(a ??)", 2, 11, "expected expression, got )"),
    ("let a = 1\nprint(a ? ? 1)", 2, 9, "expected ), got ?"),
    ("var a = 1\na?.b = 1", 2, 1, "assignment requires an indexed variable"),
    ("var a = {}\na?[1] = 1", 2, 1, "assignment requires an indexed variable"),
    ("var a = {}\na?[1] += 1", 2, 1, "assignment requires an indexed variable"),
    ("var a = {}\nprint(a?[)", 2, 10, "expected expression, got )"),
    ("var a = {}\nprint(a? [1])", 2, 8, "expected ), got ?"),
    ("var a = {}\nprint(a?.[1])", 2, 10, "expected ID, got ["),
    ("var a = 1\na ?? 2 = 1", 2, 1, "assignment requires an indexed variable"),
    ("match 1 { case 1, { print(1) } }", 1, 30, "expected :, got }"),
    ('let a = 1\nprint("""\n    one\n\ttwo\n    """)', 4, 1, "the lines of this text begin some with tabs and some with spaces: use the same for all of them"),
    ('print(f"""\n  \tone ${1}\n    two\n    """)', 3, 3, "the lines of this text begin some with tabs and some with spaces: use the same for all of them"),
    ('print(f"""\n    ${1 +}\n""")', 2, 10, "expected expression, got }"),
    ('print(f"""\n  a ${}""")', 2, 5, "empty ${}: write an expression inside, or $$ for the character $"),
    ('print(f"""\n  a ${ 1\n }""")', 2, 5, "missing } after ${ (the character $ itself is written $$)"),
    ('let a = 1\nprint(f"""\n  $a', 2, 7, "unterminated multiline string"),
    ('print("""\n  a""" b)', 2, 8, "expected ), got ID"),
    ('print(f"""\n  ${1}""" b)', 2, 11, "expected ), got ID"),
    # how deep a program may go: the same place in every parser
    ("let x = " + "1+" * 6000 + "1", 1, 10010, "maximum nesting or recursion depth exceeded"),
    ("let a = {}\nprint(a" + ".b" * 6000 + ")", 2, 10008, "maximum nesting or recursion depth exceeded"),
    ("let a = null\nprint(a" + "?.b" * 200 + ")", 2, 308, "maximum nesting or recursion depth exceeded"),
    ("if true {\n" * 1100 + "}\n" * 1100, 1001, 10, "maximum nesting or recursion depth exceeded"),
    ("print(" + 'f"${' * 150 + "1" + '}"' * 150 + ")", 1, 408, "maximum nesting or recursion depth exceeded"),
    ("fn f(a: " + "list[" * 150 + "int" + "]" * 150 + ") { }", 1, 509, "maximum nesting or recursion depth exceeded"),
    ("print(" + "(" * 1100 + "1" + ")" * 1100 + ")", 1, 1006, "maximum nesting or recursion depth exceeded"),
    # numbers that no program can hold
    ("print(0x" + "f" * 3600 + ")", 1, 7, "invalid numeric literal"),
    ("print(" + "9" * 4301 + ")", 1, 7, "invalid numeric literal"),
    ("print(" + "9" * 400 + ".5)", 1, 7, "invalid numeric literal"),
    ("match 1 { case if true { print(1) } }", 1, 37, "an if that gives a value needs an else"),
]


def output(*command, env=None, cwd=None):
    return subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=120, env=env, cwd=cwd).stdout


class ShortForms(ClosureCase):
    def other_files(self):
        """the files that types_of_other_files.yus imports, beside the copies of the programs (bytecode looks for them where it is started)"""
        shutil.copytree(ROOT / "tests/fixtures/other_file_types", self.tmp / "other_file_types", dirs_exist_ok=True)
        shutil.copy(ROOT / "tests/fixtures/enum_colors.yus", self.tmp)

    def test_reference_and_native(self):
        self.other_files()
        for name in PROGRAMS:
            with self.subTest(program=name):
                expected = (ROOT / "tests/fixtures" / (name + ".txt")).read_text()
                self.assertEqual(self.same((ROOT / "tests/fixtures" / (name + ".yus")).read_text(), name).stdout, expected)
                checked = subprocess.run([str(self.tmp / name)], capture_output=True, text=True, timeout=300, env={"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"})
                self.assertEqual((checked.returncode, checked.stdout, checked.stderr), (0, expected, ""), "with the heap check")

    def test_every_kind_has_one_name(self):
        """what an error calls a value: the reference (its tree and its bytecode), the native program and the machines say the same, and no name of a class of theirs"""
        ways = ["\"ab\" * one[1]", "one[1] - {}", "one[1] < {}", "\"a\"[one[1]]", "one[1].zz", "\"x\" + one[1]", "abs(one[1])"]
        program = self.tmp / "kinds.yus"
        program.write_text("""class K(a) { fn m() { return 1 } }
struct P(x) {}
enum C { A }
interface Q { fn m() -> int }
fn named(x) { return x }
for one in [["Function", fn(x) => x], ["Function", named], ["Function", K(1).m], ["Function", K], ["Function", P], ["Function", Q], ["Function", len], ["Function", print], ["Instance", K(1)], ["Instance", P(1)],
            ["EnumItem", C.A], ["EnumType", C], ["frozenset", @{1}], ["NoneType", null], ["range", range(3)], ["bool", true], ["int", 1], ["float", 1.5], ["str", "s"], ["list", [1]], ["tuple", (1, 2)], ["dict", {"a": 1}]] {
    for way in [%s, fn() { for i in one[1] { } }, fn() { let x: int = one[1] }] {
        try { way() ; print(one[0], "| ok") } catch e { print(one[0], "|", e.message) }
    }
}
""" % ", ".join("fn() => " + w for w in ways))
        subprocess.run([SEED, "compile", program, "-o", self.tmp / "kinds.ybc"], check=True, capture_output=True)
        subprocess.run([SEED, "build", program, "-o", self.tmp / "kinds", "--profile=v3"], check=True, capture_output=True)
        expected = output(self.tmp / "kinds")
        self.assertEqual(len(expected.splitlines()), 22 * 9)
        for line in expected.splitlines():
            kind, said = line.split(" | ", 1)
            if " - " not in said and re.search(r"of type|instances of|operand|must be integers|can only concatenate|not iterable", said):
                self.assertRegex(said, rf"\b(?:{kind}|null)\b")
        vm = self.build_v3(ROOT / "selfhost/vm/yumiscript_vm.yus", "yumiscript-vm")
        machines = {"tree of the reference": [sys.executable, ROOT / "yumiscript.py", "run", program], "bytecode of the reference": [sys.executable, ROOT / "yumiscript.py", "run", self.tmp / "kinds.ybc"], "yumiscript-vm": [vm, self.tmp / "kinds.ybc"]}
        if os.environ.get("YUMI_RUST_SOURCE"):
            machines["Rust"] = [os.environ["YUMI_RUST_SOURCE"], "run", self.tmp / "kinds.ybc"]
        for name, command in machines.items():
            with self.subTest(name):
                self.assertEqual(output(*command), expected)

    def test_virtual_machines(self):
        self.other_files()
        vm = self.build_v3(ROOT / "selfhost/vm/yumiscript_vm.yus", "yumiscript-vm")
        rust = os.environ.get("YUMI_RUST_SOURCE")
        for name in PROGRAMS:
            source, code = ROOT / "tests/fixtures" / (name + ".yus"), self.tmp / (name + ".ybc")
            expected = (ROOT / "tests/fixtures" / (name + ".txt")).read_text()
            subprocess.run([SEED, "compile", source, "-o", code], check=True, capture_output=True)
            if name in NATIVE_ONLY:
                with self.subTest(program=name):
                    self.assertEqual(output(sys.executable, ROOT / "yumiscript.py", "run", code, cwd=self.tmp), expected, "the bytecode machine of the reference")
                    for machine in [[vm, code]] + ([[rust, "run", source]] if rust else []):
                        done = subprocess.run([str(c) for c in machine], capture_output=True, text=True, timeout=120)
                        self.assertEqual((done.returncode, done.stdout), (3, ""))
                        self.assertIn(NATIVE_ONLY[name], done.stderr)
                continue
            with self.subTest(program=name):
                self.assertEqual(output(sys.executable, ROOT / "yumiscript.py", "run", code, cwd=self.tmp), expected, "the bytecode machine of the reference")
                self.assertEqual(output(vm, code, cwd=self.tmp), expected, "the YumiScript virtual machine")
            with self.subTest(program=name, machine="Rust"):
                if not rust:
                    self.skipTest("YUMI_RUST_SOURCE is not set")
                self.assertEqual(output(rust, "run", code), expected)
                self.assertEqual(output(rust, "run", source), expected)

    def test_the_other_targets(self):
        node = os.environ.get("YUMI_NODE") or shutil.which("node")
        qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        wine = os.environ.get("YUMI_WINE_DIR") and shutil.which("sh")
        for target, runner in (("aarch64-linux", [qemu]), ("wasm32", [node, ROOT / "selfhost/native/targets/wasm/host/run_node.js"]), ("x86_64-windows", [wine, ROOT / "platform/wine_run.sh"])):
            for name in PROGRAMS:
                with self.subTest(target=target, program=name):
                    if not runner[0]:
                        self.skipTest("no runner for " + target)
                    out = self.tmp / (name + "." + target)
                    built = subprocess.run([SEED, "build", ROOT / "tests/fixtures" / (name + ".yus"), "-o", out, "--profile=v3", "--target=" + target], capture_output=True, text=True)
                    if target == "wasm32" and name in ("whole_for_float_tasks", "every_is_waited_for"):
                        self.assertIn("unsupported: green threads", built.stdout + built.stderr)
                        continue
                    self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                    self.assertEqual(output(*runner, out), (ROOT / "tests/fixtures" / (name + ".txt")).read_text())

    def test_calls_without_an_end(self):
        """a function that calls itself for ever ends with an error that names the call, in every machine, and never with a crash (docs/yep/YEP-0033-deep-recursion.md)"""
        rust = os.environ.get("YUMI_RUST_SOURCE")
        for name, body in (("plain", "return count(n + 1)"), ("guarded", "try { return count(n + 1) } finally { n == 0 }"), ("mapped", "return [n].map(fn(x) => count(x + 1))[0]")):
            source, code, built = self.tmp / "endless.yus", self.tmp / "endless.ybc", self.tmp / "endless"
            source.write_text("fn count(n) { %s }\nprint(count(0))\n" % body)
            subprocess.run([SEED, "compile", source, "-o", code], check=True, capture_output=True)
            subprocess.run([SEED, "build", source, "-o", built, "--profile=v3"], check=True, capture_output=True)
            for machine in [[sys.executable, ROOT / "yumiscript.py", "run", source], [sys.executable, ROOT / "yumiscript.py", "run", code], [built]] + ([[rust, "run", source]] if rust else []):
                with self.subTest(body=name, machine=str(machine[0])):
                    done = subprocess.run([str(c) for c in machine], capture_output=True, text=True, timeout=120)
                    self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr[-500:])
                    self.assertRegex(done.stderr, "YumiScript error: .*(maximum nesting or recursion depth exceeded|VM call frame limit exceeded)")
                    self.assertNotIn("Traceback", done.stderr)

    def test_errors_and_their_places(self):
        self.addCleanup(sys.setrecursionlimit, sys.getrecursionlimit())
        sys.setrecursionlimit(max(40000, sys.getrecursionlimit()))          # as yumiscript.py does: the deep ones
        rust = os.environ.get("YUMI_RUST_SOURCE")
        for source, line, col, text in ERRORS:
            with self.subTest(source=source):
                with self.assertRaises(YumiScriptError) as caught:
                    Parser(source).program()
                self.assertEqual((caught.exception.token.line, caught.exception.token.col, caught.exception.detail), (line, col, text))
                path = self.tmp / "wrong.yus"
                path.write_text(source)
                place = "%s:%d:%d: " % (path, line, col)
                self.assertEqual(output(SEED, "check", path).splitlines()[0], place + "E001 " + text)
                if rust:
                    done = subprocess.run([rust, "run", str(path)], capture_output=True, text=True, timeout=60)
                    self.assertIn(place + text, done.stderr)

    def test_a_wrong_name_and_a_failure_inside_a_text(self):
        path = self.tmp / "name.yus"
        path.write_text('let xs = [1]\nprint("é", f"é ${nope + 1} ${xs[0]}")\n')
        self.assertIn("name.yus:2:18: E103 unknown name: nope", output(SEED, "check", path))
        self.assertEqual([(i.code, i.line, i.col) for i in Analysis(path.read_text()).issues], [("E103", 2, 18)])
        path.write_text('let xs = [1]\nprint(\n    f"first ${xs[0]} then ${xs[7]}")\n')
        binary = self.build_v3(path, "failing")
        done = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60, env={})
        self.assertIn(":3:29: list index out of range", done.stderr)

    def test_an_unknown_name_is_told_before_the_arguments_it_stands_in(self):
        rust = os.environ.get("YUMI_RUST_SOURCE")
        path = self.tmp / "named.yus"
        for text, place in (("print(x=missing)\n", ":1:9: "), ("fn f(a) { return a }\nprint(1, f(2), end=missing)\n", ":2:20: "), ("print(len(missing, x=1))\n", ":1:11: ")):
            path.write_text(text)
            with self.subTest(source=text):
                said = [subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=120) for command in
                        [[sys.executable, ROOT / "yumiscript.py", "run", path], [SEED, "check", path], [SEED, "build", path, "-o", self.tmp / "named", "--profile=v3"],
                         [SEED, "build", path, "-o", self.tmp / "named", "--profile=v3", "--target=aarch64-linux"]] + ([[rust, "run", path]] if rust else [])]
                for done in said:
                    self.assertEqual(done.returncode, 1, done.args)
                    self.assertRegex((done.stdout + done.stderr).splitlines()[0], re.escape(str(path) + place) + "(E103 )?unknown name: missing$")

    def test_a_function_named_like_a_library_function_stays_the_programs_own(self):
        # std.crypto.open is native only: the YumiScript virtual machine refused every program with std.crypto and a function `open`
        rust = os.environ.get("YUMI_RUST_SOURCE")
        path, code = self.tmp / "own.yus", self.tmp / "own.ybc"
        path.write_text('import std.crypto as crypto\nfn open(x) { return crypto.sha256(x)[0:4] }\nlet seal = "s"\nprint(open("x"), seal)\nthrow "bad " + open("y")\n')
        subprocess.run([SEED, "compile", path, "-o", code, "--name=" + str(path)], check=True, capture_output=True)
        vm = self.build_v3(ROOT / "selfhost/vm/yumiscript_vm.yus", "yumiscript-vm")
        want = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path)], capture_output=True, text=True, timeout=120)
        self.assertEqual((want.returncode, want.stdout), (1, "2d71 s\n"))
        self.assertIn("own.yus:5:1: uncaught exception: bad a1fc\n  throw", want.stderr)
        for machine in [[vm, code]] + ([[rust, "run", path]] if rust else []):
            done = subprocess.run([str(c) for c in machine], capture_output=True, text=True, timeout=120)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (1, want.stdout, want.stderr), machine)
        native = subprocess.run([str(self.build_v3(path, "own"))], capture_output=True, text=True, timeout=120, env={})
        self.assertEqual((native.returncode, native.stdout), (1, "2d71 s\n"))
        self.assertIn("own.yus:5:1: uncaught exception: bad a1fc", native.stderr)

    def test_old_texts_keep_their_meaning(self):
        text = 'let name = "N"\nprint(f"$name $$name {name} } { $ $5 {} $$ {$name} $$${1}", f"", f\'$name"\', "${name}", \'$name ${}\')\nprint(f"\\x24{name}")\n'
        self.assertEqual(self.same(text, "old").stdout, 'N $name {name} } { $ $5 {} $ {N} $1  N" ${name} $name ${}\n${name}\n')

    def test_editor(self):
        source = 'fn f(user) {\n    let cost = 2\n    for place, item in user {\n        print(f"${place}: ${item["n"] * cost} ${fn(a) => a + cost}")\n    }\n}\n'
        analysis = Analysis(source)
        self.assertEqual((analysis.issues, analysis.rename_complete), ([], True))
        cost = next(s for s in analysis.symbols if s.name == "cost")
        self.assertEqual([(t.line, t.col) for t in cost.uses], [(4, 41), (4, 62)])
        self.assertEqual([s.name for s in analysis.symbols if s.token.line == 3], ["place", "item"])
        self.assertFalse(Analysis('let _a = 1\nprint(f"$_a ${_a}")\n').rename_complete)
        ugly = 'for i, x in [1] {\nprint(f"${ {"a":   x}["a"]}   ${i}",\nf"${"{"}")\n  }\n'
        pretty = 'for i, x in [1] {\n    print(f"${ {"a":   x}["a"]}   ${i}",\n        f"${"{"}")\n}\n'
        self.assertEqual(format_source(ugly), pretty)
        edit = self.build_v3(ROOT / "selfhost/cli/edit.yus", "yumiscript-edit")
        path = self.tmp / "ugly.yus"
        path.write_text(ugly)
        subprocess.run([str(edit), "fmt", str(path)], check=True, capture_output=True, timeout=60)
        self.assertEqual(path.read_text(), pretty)

    def test_texts_over_lines_from_windows_and_in_the_formatter(self):
        """docs/yep/YEP-0034-texts-over-lines.md: \\r\\n gives the same text; the lines of a text move with the line where it begins, and the text stays the same"""
        windows = 'let w = """\r\n    a\r\n      b\r\n    """\r\nprint("[" + w + "]", len(w))\r\nprint(f"""\r\n  ${w}!\r\n  """)\r\n'
        path = self.tmp / "windows.yus"
        path.write_bytes(windows.encode())
        want = "[a\n  b] 5\na\n  b!\n"
        rust = os.environ.get("YUMI_RUST_SOURCE")
        for machine in [[sys.executable, ROOT / "yumiscript.py", "run", path], [self.build_v3(path, "windows")]] + ([[rust, "run", path]] if rust else []):
            self.assertEqual(subprocess.run([str(c) for c in machine], capture_output=True, timeout=120).stdout.decode(), want, machine)
        ugly = 'fn page(a) {\nif a {\nlet t = f"""\n<b>\n  $a\n</b>\n"""\n      let u = """\n        x\n\n          y\n        """\nprint(t, """\n  z\n  """, """\n  w\n""")\n}\n    let raw = """as it\n  is"""\n}\n'
        pretty = ('fn page(a) {\n    if a {\n        let t = f"""\n        <b>\n          $a\n        </b>\n        """\n        let u = """\n          x\n\n            y\n          """\n        print(t, """\n          z\n          """, """\n'
                  '          w\n        """)\n    }\n    let raw = """as it\n  is"""\n}\n')
        self.assertEqual(format_source(ugly), pretty)
        self.assertEqual(format_source(pretty), pretty)
        edit = self.build_v3(ROOT / "selfhost/cli/edit.yus", "yumiscript-edit")
        path.write_text(ugly)
        subprocess.run([str(edit), "fmt", str(path)], check=True, capture_output=True, timeout=60)
        self.assertEqual(path.read_text(), pretty)

    def test_both_names_are_constant(self):
        for name in ("a", "b"):
            path = self.tmp / "constant.yus"
            path.write_text("for a, b in [1] { %s = 2 }\n" % name)
            self.assertIn("E102 %s is immutable" % name, output(SEED, "check", path))


if __name__ == "__main__":
    unittest.main()
