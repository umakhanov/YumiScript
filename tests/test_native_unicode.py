"""Unicode and string functions of the native backend, profile v3 (selfhost/native/rt/uni.yus, rt/unitab.yus).

Run:  YUMI_NATIVE_VM=native_runtime/target/release/yumiscript python3 -m unittest discover -s tests -p "test_native_unicode.py"

Three kinds of evidence:
  * exhaustive native runs over every code point against the tables the reference uses (yumiscript_core/unicode_data.py for the
    character classes; Python's own str.upper / str.lower, which the reference binds, for the case maps);
  * differential runs: the same program on the reference (`python3 yumiscript.py run`) and as a native binary, stdout + status +
    first error line, error texts included (the reference's `FILE:L:C: ` prefix is removed, as in test_native_v3.py);
  * the lexer of the compiler (selfhost/lexer.yus, which uses string.is_digit / is_alnum for non-ASCII characters) compiled
    natively and compared with the Python reference lexer on English, Russian, CJK, emoji and combining-mark sources.
"""
import os
import re
import sys
import unittest

REFERENCE_HOST = sys.version_info[:2] == (3, 13)
from pathlib import Path

import test_native_v3 as v3
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)
from test_native_backend import ROOT, run_native

from yumiscript_core import unicode_data as ud
from yumiscript_core.frontend import YumiScriptError, lex

CLASS_LOOP = """
import std.string as string
import std.collections as collections
let out = collections.string_builder()
var i = 0
while i < 1114112 {
    if i < 55296 or i > 57343 {
        let c = chr(i)
        var bits = 0
        if string.is_letter(c) { bits = bits + 1 }
        if string.is_digit(c) { bits = bits + 2 }
        if string.is_alnum(c) { bits = bits + 4 }
        if string.is_space(c) { bits = bits + 8 }
        if string.is_identifier(c) { bits = bits + 16 }
        out.push(chr(48 + bits))
    } else {
        out.push("-")
    }
    i = i + 1
}
print(out.to_string())
"""

CASE_LOOP = """
import std.string as string
var i = 0
while i < 1114112 {
    if i < 55296 or i > 57343 {
        let c = chr(i)
        let u = string.upper(c)
        let l = string.lower(c)
        if u != c or l != c { print(i, u, l) }
    }
    i = i + 1
}
"""


def table_set(table):
    out = set()
    for lo, hi in table:
        out.update(range(lo, hi + 1))
    return out


def in_table(table):
    s = table_set(table)
    return lambda cp: cp in s


class UnicodeCase(v3.V3Case):
    pass


class ExhaustiveTests(UnicodeCase):
    def test_character_classes_equal_the_reference_tables_for_every_code_point(self):
        native = run_native(self.build_v3(self.snippet(CLASS_LOOP, "classes"), "classes"))
        self.assertEqual(native.returncode, 0, native.stderr)
        letter, digit, alnum, space = (in_table(t) for t in (ud.ALPHA, ud.DIGIT, ud.ALNUM, ud.SPACE))
        expected = []
        for cp in range(0x110000):
            if 0xD800 <= cp <= 0xDFFF:
                expected.append("-")
                continue
            bits = (1 if letter(cp) else 0) + (2 if digit(cp) else 0) + (4 if alnum(cp) else 0) + (8 if space(cp) else 0)
            ident = cp == 95 or (alnum(cp) and not digit(cp))
            bits += 16 if ident else 0
            expected.append(chr(48 + bits))
        self.assertEqual(native.stdout.rstrip("\n"), "".join(expected))

    @unittest.skipUnless(REFERENCE_HOST, "the case mappings of the reference come from the host CPython's Unicode database; the native tables are Unicode 15.1 (CPython 3.13)")
    def test_upper_and_lower_of_every_code_point_equal_python(self):
        native = run_native(self.build_v3(self.snippet(CASE_LOOP, "cases"), "cases"))
        self.assertEqual(native.returncode, 0, native.stderr)
        lines = []
        for cp in range(0x110000):
            if 0xD800 <= cp <= 0xDFFF:
                continue
            c = chr(cp)
            u, l = c.upper(), c.lower()
            if u != c or l != c:
                lines.append("%d %s %s" % (cp, u, l))
        self.assertEqual(native.stdout, "\n".join(lines) + "\n")
        self.assertGreater(len(lines), 2500)


class DifferentialTests(UnicodeCase):
    def test_classes_on_selected_characters(self):
        chars = ["a", "Z", "é", "Ж", "ж", "中", "ア", "٣", "٣٣", "²", "½", "\u00a0", "\u2003", "\u3000", "\u0085", "\u001c", "\u200b",
                 "a\u0301", "\u0301", "😀", "𝒜", "_", "_é", "é_1", "1é", "٣é", "a b", "\t", "", "ß", "ǅ", "ᾈ", "\ufeff"]
        literal = "[" + ", ".join('"%s"' % c.encode("unicode_escape").decode("ascii").replace("\\x", "\\u00").replace('"', '\\"') for c in chars) + "]"
        self.check("""
import std.string as string
for t in %s {
    print(string.is_letter(t), string.is_digit(t), string.is_alnum(t), string.is_space(t), string.is_identifier(t))
}
""" % literal, "classes_selected")

    def test_final_sigma_and_context_rules_of_lower(self):
        cases = ["ΑΣ", "ΑΣ ", "Σ", "ΑΣΑ", "ΑΣ.", "Α.Σ", "Α.Σ.", "ΑΣ\u0345", "Α\u0301Σ", "ΑΣ\u0301Α", "ΑΣΣ", "ΣΑ", " Σ", "ΑΒΓΣ ΔΕΣ", "ΌΣΟΣ",
                 "ΑΣ'", "Α'Σ", "ΑΣ-Α", "ΑΣ\u200bΑ", "Σ\u0301", "aΣ", "Σa", "İ", "İSTANBUL", "ǅ", "ß", "ŉ", "ǰ", "ΐ", "ﬃ", "ῼ", "Ω", "Å", "ᲀ"]
        body = "\n".join('print(string.lower("%s"), string.upper("%s"))' % ((c.encode("unicode_escape").decode("ascii").replace("\\x", "\\u00"),) * 2) for c in cases)
        self.check("import std.string as string\n" + body + "\n", "sigma")

    def test_trim_split_replace(self):
        self.check("""
import std.string as string
print("[" + string.trim("  \\t a b \\n") + "]", "[" + string.trim("") + "]", "[" + string.trim("   ") + "]", "[" + string.trim("\\u00a0x\\u3000") + "]")
print("[" + string.trim("xxaxx", "x") + "]", "[" + string.trim("abcba", "ab") + "]", "[" + string.trim("éaé", "é") + "]", "[" + string.trim("abc", "") + "]")
print(string.split("a,b,,c", ","), string.split(",", ","), string.split("", ","), string.split("abc", "abc"), string.split("a--b--c", "--"))
print(string.split("  a  b\\tc\\n d  "), string.split("   "), string.split(""), string.split("a b c", null, 1), string.split("a b c  ", null, 1))
print(string.split("a,b,c,d", ",", 2), string.split("a,b,c,d", ",", 0), string.split("a,b,c,d", ",", -1), string.split("é,ж,中", ","), string.split("éжx中", "ж"))
print(string.split("a\\u00a0b\\u2003c"), string.split("a b", " ", true))
print(string.replace("a-b-c", "-", "+"), string.replace("aaa", "a", "bb"), string.replace("aaa", "a", "b", 2), string.replace("abc", "", "-"), string.replace("abc", "", "-", 2))
print(string.replace("abc", "x", "y"), string.replace("", "", "x"), string.replace("", "a", "x"), string.replace("éaé", "é", "ee"), string.replace("abab", "ab", ""), string.replace("abc", "b", "", 0))
print(string.upper(""), string.lower(""), string.upper("abcXYZ123"), string.lower("ABCxyz123"), string.upper("straße"), string.lower("ÀÉÎ"), string.upper("ǆ"))
print(string.join(", ", ["a", "b"]), string.join("", []), string.join("-", "abc"), string.valid_code(65), string.valid_code(55296), string.valid_code(1114112), string.valid_code(-1))
""", "tsr")

    def test_error_texts_equal_the_reference(self):
        self.check("""
import std.string as string
try { print(string.is_letter(5)) } catch e { print(e) }
try { print(string.is_digit(null)) } catch e { print(e) }
try { print(string.is_alnum([1])) } catch e { print(e) }
try { print(string.is_space({})) } catch e { print(e) }
try { print(string.is_identifier(true)) } catch e { print(e) }
try { print(string.upper(5)) } catch e { print(e) }
try { print(string.lower(null)) } catch e { print(e) }
try { print(string.lower([1])) } catch e { print(e) }
try { print(string.trim(5)) } catch e { print(e) }
try { print(string.trim("a", 5)) } catch e { print(e) }
try { print(string.split(5, ",")) } catch e { print(e) }
try { print(string.split("a", 5)) } catch e { print(e) }
try { print(string.split("a", "")) } catch e { print(e) }
try { print(string.split("a", ",", "x")) } catch e { print(e) }
try { print(string.split("a", ",", null)) } catch e { print(e) }
try { print(string.replace(5, "a", "b")) } catch e { print(e) }
try { print(string.replace("a", 1, "b")) } catch e { print(e) }
try { print(string.replace("a", "a", null)) } catch e { print(e) }
try { print(string.replace("a", "a", "b", "x")) } catch e { print(e) }
try { print(string.join(1, [])) } catch e { print(e) }
try { print(string.join(",", [1])) } catch e { print(e) }
try { print(string.join(",", ["a", null])) } catch e { print(e) }
try { print(string.join(",", 5)) } catch e { print(e) }
try { print(string.starts_with(5, "a")) } catch e { print(e) }
try { print(string.starts_with("a", 5)) } catch e { print(e) }
try { print(string.ends_with(null, "a")) } catch e { print(e) }
try { print(string.ends_with("a", [])) } catch e { print(e) }
try { print(string.chars(5)) } catch e { print(e) }
try { print(string.slice(5, 0, 1)) } catch e { print(e) }
try { print(string.slice("abc", 2, 1)) } catch e { print(e) }
try { print(string.slice("abc", "a", 1)) } catch e { print(e) }
try { print(string.valid_code("x")) } catch e { print(e) }
print(string.upper(7))
""", "errors")

    def test_wrong_argument_counts_are_compile_errors(self):
        for call in ("string.trim()", "string.trim('a', 'b', 'c')", "string.split()", "string.split('a', ',', 1, 2)", "string.replace('a', 'b')", "string.upper()", "string.lower('a', 'b')"):
            with self.subTest(call=call):
                source = self.snippet("import std.string as string\nprint(%s)\n" % call, "bad_arity")
                from test_native_backend import compile_program
                done = compile_program(source, self.tmp / "bad_arity", v3.FLAGS)
                self.assertEqual(done.returncode, 1)
                self.assertRegex(done.stderr, r"bad_arity\.yus:2:7: %s expects .* arguments?, got \d" % re.escape("std." + call.split("(")[0]))      # a mistake in the program, with its place (B7)
                self.assertFalse((self.tmp / "bad_arity").exists())


# the lexer of the compiler with its two float spots replaced (profile v3 has no floats; the numeric work item adds them):
# the Unicode behaviour under test is in is_decimal / is_word / is_start, which are untouched
def patched_lexer():
    text = (ROOT / "selfhost" / "lexer.yus").read_text(encoding="utf-8")
    text = text.replace("len(NONPRINTABLE) / 2 - 1", "int(len(NONPRINTABLE) / 2) - 1").replace("value = float(ascii_decimal(raw))", "value = 0")
    return text


LEX_SOURCES = {
    "english": "let total = 1 + 2\nfn add(a, b) { return a + b }\nprint('hello', add(total, 3))\n",
    "russian": "let привет = 'мир'\nfn сумма(а, б) { return а + б }\nprint(привет, сумма(1, 2))\n",
    "cjk": "let 数据 = [1, 2]\nlet 名前 = '日本語のテキスト'\nprint(名前, 数据)\n",
    "emoji_in_strings": "let s = 'hi 😀 there 👍🏽'\nprint(s)\n# comment 🎉\n",
    "combining": "let e\u0301 = 1\nlet a\u0308b = 2\nprint(e\u0301 + a\u0308b)\n",
    "digits": "let a\u0663 = 1\nlet x = 12\nprint(a\u0663, x)\n",
    "mixed": "let naïve_café = 'x'\nlet Ελληνικά = 3\nprint(naïve_café, Ελληνικά)\n",
    "fstring": "let имя = 'Анна'\nprint(f'привет, $имя! 😀')\n",
    "emoji_identifier": "let 😀 = 1\n",
    "no_break_space": "let a = \u00a0 1\n",
    "bom": "\ufeffprint(1)\n",
    "bom_only": "\ufeff",
    "bom_twice": "\ufeff\ufeffprint(1)\n",
    "bom_in_the_middle": "print(1)\n\ufeffprint(2)\n",
    "bom_then_comment_and_error": "\ufeff# c\nlet a = 1 @ 2\n",
    "dash": "let \u2014 = 1\n",
    "zero_width": "let a\u200b = 1\n",
    "digit_start": "let \u0663 = 1\n",
    "escapes": "print('\\u00e9 \\U0001F600 \\x41')\n",
}


def python_tokens(source):
    try:
        return "\n".join("%s|%s|%d|%d" % (t.kind, "null" if t.value is None else t.value, t.line, t.col) for t in lex(source)) + "\n"
    except YumiScriptError as exc:
        return "error|%s|%d|%d\n" % (exc.detail, exc.token.line, exc.token.col)


def yumiscript_literal(text):
    out = ['"']
    for ch in text:
        cp = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "$":
            out.append("\\u0024")
        elif 32 <= cp < 127:
            out.append(ch)
        elif cp <= 0xFFFF:
            out.append("\\u%04x" % cp)
        else:
            out.append("\\U%08x" % cp)
    out.append('"')
    return "".join(out)


class LexerTests(UnicodeCase):
    def test_the_compiler_lexer_tokenizes_like_the_reference_when_compiled_natively(self):
        (self.tmp / "lexer.yus").write_text(patched_lexer(), encoding="utf-8")
        parts = ['import "lexer.yus" as lexer', "fn show(source) {", "    try {", "        for t in lexer.lex(source) { print(t[0] + \"|\" + str(t[1]) + \"|\" + str(t[2]) + \"|\" + str(t[3])) }",
                 "    } catch problem {", "        print(\"error|\" + problem[\"detail\"] + \"|\" + str(problem[\"line\"]) + \"|\" + str(problem[\"col\"]))", "    }", "}"]
        for name, source in LEX_SOURCES.items():
            parts.append("print(\"== %s\")" % name)
            parts.append("show(%s)" % yumiscript_literal(source))
        driver = self.snippet("\n".join(parts) + "\n", "lex_driver")
        native = run_native(self.build_v3(driver, "lex_driver"))
        self.assertEqual(native.returncode, 0, native.stderr)
        expected = []
        for name, source in LEX_SOURCES.items():
            expected.append("== %s\n" % name + python_tokens(source))
        self.assertEqual(native.stdout, "".join(expected))
        # the patched copy differs from the project lexer only where announced
        self.assertIn("float(ascii_decimal(raw))", (ROOT / "selfhost" / "lexer.yus").read_text(encoding="utf-8"))


class BinaryTests(UnicodeCase):
    def test_programs_that_do_not_use_unicode_do_not_carry_the_tables(self):
        plain = self.build_v3(self.snippet("print(1 + 2)\n", "plain"), "plain")
        classes = self.build_v3(self.snippet('import std.string as string\nprint(string.is_alnum("é"))\n', "alnum"), "alnum")
        data_plain, data_classes = plain.read_bytes(), classes.read_bytes()
        self.assertNotIn(b"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", data_plain)
        alnum_head = self._table_head("rt_uni_t_alnum")
        # (assertTrue, not assertIn: a failure message must not dump a binary)
        for function in ("rt_uni_t_upper", "rt_uni_t_lower", "rt_uni_t_ignorable"):
            head = self._table_head(function)
            self.assertTrue(head not in data_plain, function + " is in a program that does not use Unicode")
            self.assertTrue(head not in data_classes, function + " is in a program that only uses is_alnum")
        self.assertTrue(alnum_head not in data_plain)
        self.assertTrue(alnum_head in data_classes)
        self.assertLess(len(data_classes), len(data_plain) + 20000)
        upper = self.build_v3(self.snippet('import std.string as string\nprint(string.upper("é"))\n', "upper"), "upper").read_bytes()
        self.assertTrue(self._table_head("rt_uni_t_upper") in upper)
        self.assertTrue(alnum_head not in upper and self._table_head("rt_uni_t_lower") not in upper)

    @staticmethod
    def _table_head(function):
        text = (ROOT / "selfhost" / "native" / "rt" / "unitab.yus").read_text(encoding="ascii")
        match = re.search(r"fn %s\(\) \{\n    return \"([A-Za-z0-9+/]{48})" % function, text)
        return match.group(1).encode("ascii")

    def test_large_strings_scale_natively(self):
        source = self.snippet("""
import std.string as string
import std.collections as collections
let parts = collections.list_builder()
var i = 0
while i < 100000 {
    parts.push("wörd" + str(i))
    i = i + 1
}
let text = string.join(" ", parts.to_list())
let words = string.split(text)
print(len(words), len(text), len(string.upper(text)), len(string.lower(string.upper(text))))
print(len(string.replace(text, " ", "--")), len(string.split(text, "ö")), string.trim("   " + text + "   ") == text)
""", "scale")
        native = run_native(self.build_v3(source, "scale"))
        self.assertEqual(native.returncode, 0, native.stderr)
        words = ["wörd%d" % i for i in range(100000)]
        text = " ".join(words)
        want = "%d %d %d %d\n%d %d true\n" % (len(words), len(text), len(text.upper()), len(text.upper().lower()),
                                              len(text.replace(" ", "--")), len(text.split("ö")))
        self.assertEqual(native.stdout, want)


class CryptoTests(UnicodeCase):
    def test_sha256_equals_hashlib_and_the_reference_errors(self):
        import hashlib
        texts = ["", "abc", "a" * 55, "a" * 56, "a" * 63, "a" * 64, "a" * 65, "a" * 119, "a" * 120, "a" * 1000,
                 "Привет, мир", "日本語 😀 e\u0301", "line\nbreak\ttab"]
        lines = ["import std.crypto as crypto"]
        for t in texts:
            lines.append("print(crypto.sha256(%s))" % yumiscript_literal(t))
        lines += ["try { print(crypto.sha256(5)) } catch e { print(e) }", "try { print(crypto.sha256(null)) } catch e { print(e) }",
                  "try { print(crypto.sha256([1])) } catch e { print(e) }", "try { print(crypto.sha256({})) } catch e { print(e) }"]
        source = "\n".join(lines) + "\n"
        native = run_native(self.build_v3(self.snippet(source, "sha"), "sha"))
        self.assertEqual(native.returncode, 0, native.stderr)
        want = "".join(hashlib.sha256(t.encode("utf-8")).hexdigest() + "\n" for t in texts)
        for kind in ("int", "NoneType", "list", "dict"):
            want += "std.crypto.sha256: '%s' object has no attribute 'encode'\n" % kind
        self.assertEqual(_strip(native.stdout), want)


class PathTests(UnicodeCase):
    @unittest.skipUnless(REFERENCE_HOST, "the error texts of the reference are those of CPython 3.13; other CPython versions word them differently (the native texts follow 3.13)")
    def test_std_path_equals_the_reference(self):
        paths = ["", ".", "..", "/", "//", "///", "a", "a/", "/a", "//a", "///a/b", "a//b", "a/./b", "a/../b", "../a/..", "a/b/..",
                 "/../..", "//a/./b/../../../c//", "x/.bashrc", "a.tar.gz", "a.", "a/b.c/", "a.b/.", ".", "..", "a/.hidden.txt",
                 "dir.d/file", "日本/語.txt", "Привет/мир.", "/usr/local/lib/", "a/b/c/../../..", "a/b/c/../../../..", "../../x",
                 "./a", "a/.", "/.", "a b/c d.e f"]
        lines = ["import std.path as path"]
        for p in paths:
            lit = yumiscript_literal(p)
            lines.append("print(path.name(%s) + \"|\" + path.parent(%s) + \"|\" + path.suffix(%s) + \"|\" + path.normalize(%s))" % (lit, lit, lit, lit))
        joins = [["a"], ["a", "b"], ["a/", "b"], ["a", "/b"], ["", "b"], ["a", ""], ["", ""], ["a", "b", "c", "d", "e", "f", "g", "h"],
                 ["a/", "/b", "c", "d/", "e"], ["/", "a"], ["日本", "語"], ["a", "b/", "c"], ["/a", "/b", "/c", "d"]]
        for args in joins:
            lines.append("print(path.join(%s))" % ", ".join(yumiscript_literal(a) for a in args))
        bad = ["5", "null", "[1]", "{}", "true"]
        for b in bad:
            for f in ("join", "name", "parent", "suffix", "normalize"):
                lines.append("try { print(path.%s(%s)) } catch e { print(e) }" % (f, b))
            lines.append("try { print(path.join(\"a\", %s)) } catch e { print(e) }" % b)
            lines.append("try { print(path.join(\"a\", \"b\", %s, 5)) } catch e { print(e) }" % b)
        source = "\n".join(lines) + "\n"
        self.check(source, "stdpath")


class JsonTests(UnicodeCase):
    DOCUMENTS = [
        "null", "true", "false", "0", "-0", "12", "-12", "1.5", "-1.5e3", "1E2", "0.1", "1e-7", "123456789012345678901234567890",
        "-9223372036854775809", "4611686018427387904", "1e999", "-1e999", "1e-999", '""', '"abc"', '"a\\nb\\t\\"q\\" \\\\ \\/"',
        '"\\u00e9\\u0041\\u20ac"', '"\\ud83d\\ude00"', '"日本語 😀 é"', "[]", "{}", "[1, 2, 3]",
        '{"a": 1, "b": [true, null, "x"], "c": {"d": {}}}', '{"a": 1, "a": 2}', ' \n\t [ 1 ,\r\n 2 ] \n', '{"k": [[], [[]], {}]}',
        '{"name": "pkg", "version": "1.0.0", "deps": {"x": "^1", "y": "~2"}}', "[" * 128 + "]" * 128, "[" * 129 + "]" * 129,
        "[" * 130 + "1" + "]" * 130, '{"a":' * 129 + "1" + "}" * 129, "[1e999]", "[" * 129 + "1e999" + "]" * 129,
        "", " ", "[", "]", "{", "}", "[1,", "[1 2]", "[1,]", "{\"a\":1,}", "{\"a\" 1}", "{a: 1}", "{1: 2}", '{"a":}', "[,1]", "tru", "nul",
        "True", "NaN", "Infinity", "-Infinity", "[NaN]", "[-Infinity]", "-", "-x", "01", "1.", "1.e5", ".5", "+1", "1e", "1e+", "0x10",
        '"abc', '"a\nb"', '"a\tb"', '"\\x"', '"\\u12"', '"\\u12G4"', '"\\ud800\\u12"', '"\\ud800\\uZZZZ"', "1 2", "[] x", "{}}", "\ufeff[1]",
        "[1,\n  2,\n  x]", "[\"日本\", \"語\", ?]", "{\n  \"a\": 1,\n  \"b\" 2\n}", "\n\n  {\"a\": tru}", "[1] [2]",
        "1" * 4300, "1" * 4301, "-" + "1" * 4301, "[" * 12000 + "]" * 12000,
    ]

    @unittest.skipUnless(REFERENCE_HOST, "the error texts of the reference are those of CPython 3.13; other CPython versions word them differently (the native texts follow 3.13)")
    def test_json_parse_equals_the_reference(self):
        lines = ["import std.json as json"]
        lines.append("fn show(text) {")
        lines.append("    try { print(json.parse(text)) } catch e { print(e) }")
        lines.append("}")
        for d in self.DOCUMENTS:
            if len(d) > 200:
                lines.append("show(%s)" % yumiscript_literal(d)) if len(d) < 100000 else None
            else:
                lines.append("show(%s)" % yumiscript_literal(d))
        for b in ("5", "null", "[1]", "{}", "true", "1.5"):
            lines.append("show(%s)" % b)
        source = "\n".join(lines) + "\n"
        self.check(source, "jsonparse")

    def test_a_lone_surrogate_escape_is_kept_and_syntax_errors_still_win(self):
        # 0.6.0: the reference returns a str holding the surrogate and so does the native runtime (as WTF-8 bytes); before 0.6.0 this
        # test expected a refusal.  Differential against the reference; the strings are not printed (the reference cannot print them).
        lines = ["import std.json as json", "fn show(text) {", "    try { let v = json.parse(text)\n        print(len(v)) } catch e { print(e) }", "}"]
        for d in ['"\\ud800"', '["\\udc00", 1]', '["\\ud800x", 1,]', '["\\ud800", 1e999]', '"\\ud800\\udc00"', '"a\\ud83dz"', '{"\\udfff": 1}']:
            lines.append("show(%s)" % yumiscript_literal(d))
        native = self.check("\n".join(lines) + "\n", "jsonsur")
        self.assertEqual(_strip(native.stdout).split("\n")[:4], ["1", "2", "std.json.parse: Illegal trailing comma before end of array: line 1 column 14 (char 13)", "std.json.parse: JSON number must be finite"])


if __name__ == "__main__":
    unittest.main()
