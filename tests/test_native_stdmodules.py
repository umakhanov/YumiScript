"""Stage G, phase 7: std.testing, std.errors and std.validation in profile v3.  `import std.NAME` compiles selfhost/std/NAME.yus (and the files it imports:
_py.yus, _unicode_tables.yus, regex.yus) together with the program; the files travel in rtbundle.yus (scripts/gen_rt_bundle.py: STD_MODULES).  Every call is
compared with the reference: stdout, the first stderr line and the status.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_stdmodules
"""
import unittest

from test_native_classes import ClassCase

PROGRAM = r'''import std.testing as testing
import std.errors as errors
import std.validation as validation
fn t(f) {
    try { print(f()) } catch e { print("ERR", e) }
}
t(fn() => testing.require(true))
t(fn() => testing.require(1))
t(fn() => testing.require(false))
t(fn() => testing.require(false, "plain message"))
t(fn() => testing.require(false, ""))
t(fn() => testing.require(false, 5))
t(fn() => testing.require(false, null))
t(fn() => testing.require(false, 2.5))
t(fn() => testing.require(false, true))
t(fn() => testing.require(false, ["é", 1, {"a": (1,), "b": [null, false]}]))
t(fn() => testing.require(false, "x'y\"z\n\t\\ \x01 é 😀"))
t(fn() => testing.require(false, ["x'y", 'q"r', "\x7f", " ", "​", "\U0001f600", "퟿"]))
t(fn() => testing.require(false, (1,)))
t(fn() => testing.require(false, ()))
t(fn() => testing.require(false, @{1}))
t(fn() => testing.require(false, @{}))
t(fn() => testing.require(0))
t(fn() => testing.require(null, "n"))
t(fn() => testing.equal(1, 1))
t(fn() => testing.equal(1, 2))
t(fn() => testing.equal([1, [2]], [1, [2]]))
t(fn() => testing.equal({"a": 1}, {"a": 2}))
t(fn() => testing.equal("a", "a"))
t(fn() => testing.equal(1, 1.0))
t(fn() => testing.equal(null, null))
t(fn() => testing.equal((1, 2), (1, 2)))
t(fn() => errors.make("code", "message"))
t(fn() => errors.make("", ""))
t(fn() => errors.make(1, "m"))
t(fn() => errors.make("c", null))
t(fn() => errors.fail("boom"))
t(fn() => errors.fail(""))
t(fn() => errors.fail(5))
t(fn() => errors.fail(["a", 1]))
t(fn() => errors.fail(null))
t(fn() => validation.in_range(3, 1, 5))
t(fn() => validation.in_range(0, 1, 5))
t(fn() => validation.in_range(1.5, 1, 2))
t(fn() => validation.in_range("b", "a", "c"))
t(fn() => validation.in_range(1, "a", 3))
t(fn() => validation.in_range(null, 1, 3))
t(fn() => validation.identifier("abc"))
t(fn() => validation.identifier("é1"))
t(fn() => validation.identifier("1a"))
t(fn() => validation.identifier(""))
t(fn() => validation.identifier("a b"))
t(fn() => validation.identifier("Привет_мир2"))
t(fn() => validation.identifier(5))
t(fn() => validation.identifier(null))
t(fn() => validation.matches("a+b", "aaab"))
t(fn() => validation.matches("a+b", "aaabc"))
t(fn() => validation.matches("(", "x"))
t(fn() => validation.matches("a", 5))
t(fn() => validation.matches(5, "a"))
t(fn() => validation.matches("[a-c]{2,3}\\d?", "abc7"))
'''


class StdModules(ClassCase):
    def test_testing_errors_validation_equal_the_reference(self):
        self.same(PROGRAM, "std_modules")

    def test_uncaught_failures_stop_the_program_like_the_reference(self):
        for name, body in {"require": 'import std.testing as testing\nprint("before")\ntesting.require(false, ["x", 1])\nprint("after")\n',
                           "equal": 'import std.testing as testing\ntesting.equal([1], [2])\n',
                           "fail": 'import std.errors as errors\nerrors.fail("fatal é")\n',
                           "matches": 'import std.validation as validation\nprint(validation.matches("(a", "a"))\n'}.items():
            with self.subTest(name):
                self.same(body, "std_modules_" + name, stress=(None,), status=1)

    def test_a_program_that_uses_the_modules_and_regex_together(self):
        self.same(r'''import std.testing as testing
import std.regex as regex
import std.validation as validation
testing.equal(regex.find("\\d+", "a1b22"), ["1", "22"])
testing.require(validation.matches("[a-z]+", "abc"), "word")
print(regex.replace("(\\w)(\\d)", "\\2\\1", "a1 b2"))
''', "std_modules_together")


if __name__ == "__main__":
    unittest.main()
