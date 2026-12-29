"""Stage G, phase 6: `import std.regex` in profile v3.  The native compiler compiles selfhost/std/regex.yus (carried by rtbundle.yus) together with
the program, like a user module; this file compares every call with the reference (Python `re` behind yumiscript_core.stdlib) through the same
corpus as tests/test_std_regex.py: the reference runs the program, the native binary runs it (normal, GC stress, --no-opt) and the outputs must be equal.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_regex
"""
import unittest

from test_native_classes import ClassCase
import test_std_regex as corpus

STD_HARNESS = corpus.HARNESS.replace('import "%(module)s" as regex', "import std.regex as regex")


def program(cases):
    cases = [c for c in cases if not corpus.host_diverges(c)]  # answers that changed in CPython 3.14 itself
    lines = [STD_HARNESS]
    for k, (op, args) in enumerate(cases):
        a = list(args) + [None] * (4 - len(args))
        if op == "replace":
            lines.append("run_case(%d, %s, %s, %s, %s, %s, %d)" % (k, corpus.lit(op), corpus.lit(a[0]), corpus.lit(a[1]), corpus.lit(a[2]), corpus.lit(a[3]), len(args)))
        else:
            lines.append("run_case(%d, %s, %s, %s, null, null, 0)" % (k, corpus.lit(op), corpus.lit(a[0]), corpus.lit(a[1])))
    return "\n".join(lines) + "\n"


class RegexNative(ClassCase):
    def test_hand_written_patterns(self):
        self.same(program(corpus.cases_for(corpus.HAND, corpus.INPUTS[:8])), "regex_hand", stress=(None,))

    def test_generated_patterns(self):
        good, _ = corpus.corpus()
        self.same(program(corpus.cases_for(good[len(corpus.HAND):], corpus.INPUTS[:6])), "regex_generated", stress=(None,))

    def test_error_patterns(self):
        _, bad = corpus.corpus()
        cases = []
        for p in bad:
            cases += [("matches", (p, "a")), ("find", (p, "ab")), ("replace", (p, "x", "a"))]
        self.same(program(cases), "regex_errors", stress=(None,))

    def test_arguments_and_edge_cases(self):
        self.same(program(corpus.ARGUMENTS), "regex_args")

    def test_constructs_that_are_refused_say_so(self):
        # valid in Python, not implemented: a clear error instead of a different answer (the reference answers these, so no `same`)
        cases = [("matches", (p, "a")) for p in corpus.UNSUPPORTED]
        (self.tmp / "regex_refused.yus").write_text(program(cases), encoding="utf-8")
        binary = self.build_v3(self.tmp / "regex_refused.yus", "regex_refused")
        out = self.run_with_stress(binary, None).stdout.splitlines()
        self.assertEqual(len(out), len(cases))
        for line in out:
            self.assertTrue(line.startswith("ERR ") and ": unsupported " in line, line)

    def test_under_gc_stress(self):
        good, _ = corpus.corpus()
        self.same(program(corpus.cases_for(good[:25], corpus.INPUTS[:4])), "regex_stress", stress=(None, 3))

    def test_depth_and_long_input(self):
        cases = [("matches", ("(" * 90 + "a" + ")" * 90, "a")), ("matches", ("a*", "a" * 3000)), ("find", ("\\w", "x" * 3000)), ("replace", ("a", "bb", "a" * 2000)),
                 ("matches", ("(?:" * 70 + "a" + ")" * 70 + "+", "aaa"))]
        self.same(program(cases), "regex_depth", stress=(None,))

    def test_step_limit_is_an_error_not_a_hang(self):
        # the reference has no limit (Python would run for years on these), so this is not a differential test
        cases = [("matches", ("(a+)+$", "a" * 40 + "b")), ("find", ("(a|aa)+$", "a" * 60 + "b")), ("matches", ("(x+x+)+y", "x" * 50))]
        (self.tmp / "regex_limit.yus").write_text(program(cases), encoding="utf-8")
        binary = self.build_v3(self.tmp / "regex_limit.yus", "regex_limit")
        out = self.run_with_stress(binary, None).stdout.splitlines()
        self.assertEqual(len(out), len(cases))
        for line, (op, _) in zip(out, cases):
            self.assertIn("ERR", line)
            self.assertIn("std.regex.%s: backtracking step limit exceeded" % op, line)

    def test_std_validation_style_use_and_two_imports(self):
        self.same(r'''import std.regex as r
import std.regex as again
import std.collections as collections
fn is_email(s) { return r.matches("[a-z0-9._]+@[a-z0-9]+\\.[a-z]{2,}", s) }
print(is_email("a.b@example.com"), is_email("nope"), again.find("\\d+", "a1b22c333"))
print(r.replace("(\\w+) (\\w+)", "\\2 \\1", "hello world"))
let words = r.find("\\w+", "one, two; three")
print(words, len(words), collections.sorted(words))
''', "regex_use")

    def test_verbose_flag_x_inline_and_as_the_flags_argument(self):
        # every call is run by the reference (Python re) and by the native binary; the outputs must be equal
        self.same(program(corpus.cases_for(corpus.VERBOSE, corpus.VINPUTS[:8])), "regex_verbose", stress=(None,))
        calls = [("a b", "X", "ab ab", 64), ("a b", "X", "ab a b", 0), ("a b # c", "X", "ab", 64), ("A B", "X", "ab AB", 66), ("^ a $", "X", "a\nb\na", 72),
                 ("a . b", "X", "a\nb", 80), ("a b", "X", "ab", 64 + 2 + 8 + 16 + 32), ("(?-x:a b)", "X", "a b ab", 64),
                 ("(?x)a b", "X", "ab", 64), ("[ ]", "X", "a b", 64), ("a#b\n", "X", "a", 64), ("\\ a", "X", " a", 64)]
        lines = ["import std.regex as regex", "fn show(f) {", "    try { print(str(f())) } catch e { print(\"ERR \" + str(e)) }", "}"]
        for pattern, repl, text, flags in calls:
            lines.append("show(fn() => regex.replace(%s, %s, %s, 0, %d))" % (corpus.lit(pattern), corpus.lit(repl), corpus.lit(text), flags))
        self.same("\n".join(lines) + "\n", "regex_verbose_flags", stress=(None,))


if __name__ == "__main__":
    unittest.main()
