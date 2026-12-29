"""Tests of std.json.encode in profile v3 of the native x86-64 backend (0.6.0 work, runtime selfhost/native/rt/json.yus).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_json

Every test compiles a program with `--profile=v3`, runs the binary with an empty environment and compares stdout and exit status with
the reference interpreter (`python3 yumiscript.py run`, which calls CPython's json.dumps with ensure_ascii=False, separators=(",", ":"))
and, where it supports the feature, with the Rust VM (`YUMI_NATIVE_VM`).  The reference prefixes the text of an error with
`FILE:LINE:COL: `; the binary knows no position, so that prefix is removed from the reference before comparing.
Random cases are seeded, so a failure reproduces.
"""
import math
import os
import random
import subprocess
import sys
import unittest
from pathlib import Path

from test_native_backend import ROOT, check_elf, run_native, run_reference
from test_native_v3 import V3Case, first_line, same_text, strip_positions
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

REFERENCE_HOST = sys.version_info[:2] == (3, 13)
VM = os.environ.get("YUMI_NATIVE_VM")


def lit(v):
    """YumiScript source text of a Python value (floats go through float("repr"): YumiScript has no exponent literals)."""
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int):
        if abs(v) >= 10 ** 4000:       # write q * 10**2000 + r: a literal of more than 4300 digits is refused
            sign, mag = (-1, -v) if v < 0 else (1, v)
            q, r = divmod(mag, 10 ** 2000)
            return f"({'-' if sign < 0 else ''}({q} * 10 ** 2000 + {r}))"
        return f"({v})" if v < 0 else str(v)
    if isinstance(v, float):
        return f'float("{v!r}")'
    if isinstance(v, str):
        out = ['"']
        for ch in v:
            c = ord(ch)
            if ch == '"':
                out.append('\\"')
            elif ch == "\\":
                out.append("\\\\")
            elif 32 <= c < 127 and ch != "$":
                out.append(ch)
            elif c <= 0xFFFF:
                out.append("\\u%04x" % c)
            else:
                out.append("\\U%08x" % c)
        out.append('"')
        return "".join(out)
    if isinstance(v, list):
        return "[" + ", ".join(lit(x) for x in v) + "]"
    if isinstance(v, tuple):
        return "(" + ", ".join(lit(x) for x in v) + ("," if len(v) == 1 else "") + ")"
    if isinstance(v, dict):
        return "({" + ", ".join(f"{lit(k)}: {lit(x)}" for k, x in v.items()) + "})"
    raise TypeError(type(v))


STRINGS = ["", "a", "hello world", "Привет, мир!", "ё", "😀", "é", "tab\there", "line\nbreak", "quote\"back\\slash", "/slash/",
           "\x00\x01\x1f", "\x7f", "  ", " ", "﻿", "straße ǅ ﬁ", "𝒜𝓑", "\U0001f1f7\U0001f1fa", "a" * 100, "\b\f\r", "  ",
           "\x1b[0m", "$dollar", "퟿￿", "\U0010ffff"]


def gen(rng, depth=0):
    r = rng.random()
    if r < 0.1:
        return None
    if r < 0.18:
        return rng.choice([True, False])
    if r < 0.33:
        return rng.choice([0, 1, -1, 7, 42, -273, 10 ** 15, 2 ** 62, -2 ** 62, 2 ** 62 - 1, 2 ** 63, -2 ** 63, 10 ** 30, rng.randint(-10 ** 9, 10 ** 9)])
    if r < 0.5:
        return rng.choice([0.0, -0.0, 0.5, -1.5, 3.14159, 1e22, 1e16, 1e15, 1e-4, 1e-5, 1e-7, 1.7976931348623157e308, 5e-324, 123456.789e3, 2.5e-5,
                           0.1 + 0.2, 100.0, 1e21, 9007199254740993.0, rng.uniform(-1e6, 1e6), rng.uniform(0, 1) * 10 ** rng.randint(-30, 30)])
    if r < 0.7 or depth > 4:
        if rng.random() < 0.6:
            return rng.choice(STRINGS)
        return "".join(rng.choice("abcЖжё 😀\"\\\n\t\x01é\x7f\x1f/") for _ in range(rng.randint(0, 12)))
    if r < 0.85:
        return [gen(rng, depth + 1) for _ in range(rng.randint(0, 5))]
    return {rng.choice(STRINGS + ["a", "b", "c", "key", "ключ"]) + str(rng.randint(0, 3)) * rng.randint(0, 1): gen(rng, depth + 1)
            for _ in range(rng.randint(0, 5))}


HEAD = """import std.json as json
import std.collections as collections
fn show(v) {
    try {
        print("OK " + json.encode(v))
    } catch e {
        print("ERR " + str(e))
    }
}
fn nest_list(n, leaf) {
    var v = leaf
    for i in range(n) { v = [v] }
    return v
}
fn nest_map(n, leaf) {
    var v = leaf
    for i in range(n) { v = {"k": v} }
    return v
}
"""


def program(values, extra=""):
    return HEAD + "".join("show(%s)\n" % v for v in values) + extra


class JsonEncode(V3Case):
    def differential(self, text, name, with_vm=True):
        source = self.snippet(text, name)
        reference = run_reference(source)
        self.assertEqual(reference.returncode, 0, reference.stderr)
        binary = self.build_v3(source, name)
        check_elf(self, binary)
        native = run_native(binary)
        self.assertEqual(native.returncode, 0, native.stderr)
        self.assertEqual(same_text(native.stdout), same_text(reference.stdout))
        if with_vm and VM:
            vm = subprocess.run([VM, "run", str(source)], capture_output=True, text=True, cwd=ROOT, timeout=600)
            self.assertEqual(vm.returncode, 0, vm.stderr)
            self.assertEqual(same_text(native.stdout), same_text(vm.stdout))
        return native.stdout

    def test_scalars_and_containers(self):
        values = [lit(v) for v in [None, True, False, 0, -0.0, 1.5, "", "x", [], {}, [[]], [{}], {"a": []}, {"a": {}}, 1e22, 1e-7, 2 ** 100, -2 ** 100,
                                   "\x00\x1f\x7f é😀\"\\/", [1, [2, [3, [4]]]], 5, "text", [1, "a", None], {"b": 1, "a": 2, "c": {"z": [1, 2], "y": None}}]]
        out = self.differential(program(values), "enc_basic")
        self.assertEqual(out.count("OK "), len(values))

    def test_random_values_match_the_reference(self):
        rng = random.Random(20260606)
        values = [lit(gen(rng)) for _ in range(400)]
        out = self.differential(program(values), "enc_random")
        self.assertEqual(out.count("OK "), 400)

    def test_float_formatting(self):
        rng = random.Random(7)
        floats = [0.0, -0.0, 1.0, -1.0, 0.1, 1e15, 1e16, 1e17, 1.5e300, 1e-5, 1e-4, 0.0001234, 123456789012345678.0, 5e-324, 2.2250738585072014e-308,
                  1.7976931348623157e308, 0.30000000000000004, 2 ** 53 + 0.0, 2 ** 63 + 0.0, 1e100, 1e21, 1e22, 123.456]
        floats += [rng.uniform(-1, 1) * 10 ** rng.randint(-320, 300) for _ in range(300)]
        out = self.differential(program([lit([f]) for f in floats]), "enc_floats")
        self.assertEqual(out.count("OK "), len(floats))

    def test_unicode_escaping_is_exact(self):
        text = ["".join(chr(c) for c in range(start, start + 64)) for start in range(0, 256, 64)]
        text += ["  \u0085 ퟿�￿", "\U00010000\U0010ffff", "\x00a\x00", "\x1f\x20\x21\x22\x5c\x7e\x7f\x80"]
        out = self.differential(program([lit(t) for t in text]), "enc_unicode")
        self.assertEqual(out.count("OK "), len(text))

    def test_key_order_is_insertion_order(self):
        rng = random.Random(11)
        maps = []
        for _ in range(30):
            keys = [rng.choice(STRINGS) + str(rng.randint(0, 99)) for _ in range(rng.randint(0, 12))]
            maps.append({k: rng.randint(0, 9) for k in keys})
        out = self.differential(program([lit(m) for m in maps]), "enc_order")
        self.assertEqual(out.count("OK "), 30)

    def test_error_cases_and_their_priority(self):
        nan, inf = float("nan"), float("inf")
        junk = [(1, 2), {1: 2}, {None: 1}, {True: 1}, {2.5: 1}, [1, (2,)], {"a": (1,)}, [nan], [inf], [-inf], {"a": nan}, [1, 2, {"k": [nan, (1,)]}],
                [(1,), nan], [nan, (1,)], {1: nan}, {1: (1,)}, {"a": 1, 2: nan}, {"a": 1, "b": nan, 2: 3}]
        values = [lit(j) for j in junk]
        values += ["collections.list_builder()", "[1, collections.string_builder()]", '{"a": collections.byte_buffer()}', "{}", "[()]"]
        out = self.differential(program(values), "enc_errors")
        self.assertIn("ERR std.json.encode: JSON number must be finite", _strip(out))
        self.assertIn("ERR std.json.encode: JSON object keys must be strings", _strip(out))
        self.assertIn("ERR std.json.encode: unsupported JSON value", _strip(out))

    def test_nesting_limit_128(self):
        lines = []
        for n in (0, 1, 50, 127, 128, 129, 130, 200):
            lines.append("show(nest_list(%d, 1))" % n)
            lines.append("show(nest_list(%d, []))" % n)
            lines.append("show(nest_map(%d, 1))" % n)
            lines.append("show(nest_list(%d, 1.5))" % n)
            lines.append('show([nest_list(%d, 1), float("nan")])' % n)
            lines.append('show([nest_list(%d, 1), (1,)])' % n)
        out = self.differential(HEAD + "\n".join(lines) + "\n", "enc_nesting")
        self.assertIn("ERR std.json.encode: JSON nesting exceeds 128", _strip(out))

    @unittest.skipUnless(REFERENCE_HOST, "the text of the 4300-digit limit is CPython's (3.11 and later wording); the reference host must be CPython 3.13")
    def test_integer_digit_limit(self):
        ints = [10 ** 4300, 10 ** 4300 - 1, -10 ** 4300, 10 ** 4299, -(10 ** 4299), 10 ** 4301, 10 ** 5000, -10 ** 5000, 7 * 10 ** 4400]
        values = [lit([i]) for i in ints]
        nan = float("nan")
        values += [lit([10 ** 4301, nan]), lit([nan, 10 ** 5000]), lit([10 ** 5000, (1,)]), lit({"a": 10 ** 4301, "b": {1: 2}})]
        out = self.differential(program(values), "enc_digits", with_vm=False)  # the Rust VM has no digit limit
        self.assertIn("Exceeds the limit (4300 digits)", out)

    def test_round_trip_through_parse(self):
        rng = random.Random(5)
        values = [gen(rng) for _ in range(60)]
        # no NaN and no big floats in this list; the native parse must give back the value the encoder wrote
        body = "".join("let v%d = %s\nlet t%d = json.encode(v%d)\nprint(t%d == json.encode(json.parse(t%d)))\n" % (i, lit(v), i, i, i, i)
                       for i, v in enumerate(values))
        source = self.snippet(HEAD + body, "enc_roundtrip")
        binary = self.build_v3(source, "enc_roundtrip")
        native = run_native(binary)
        self.assertEqual(native.stdout, "true\n" * 60)

    def test_only_programs_that_use_encode_carry_it(self):
        plain = self.snippet('print("hello")\n', "enc_plain")
        with_encode = self.snippet('import std.json as json\nprint(json.encode([1]))\n', "enc_used")
        a = self.build_v3(plain, "enc_plain")
        b = self.build_v3(with_encode, "enc_used")
        self.assertLess(a.stat().st_size, b.stat().st_size)
        self.assertEqual(run_native(b).stdout, "[1]\n")

SURROGATE_PROGRAM = r'''import std.json as json
import std.encoding as encoding
import std.string as string
let s = json.parse("\"a\\ud800b\"")
print(len(s))
print(ord(s[1]))
print(s == "a" + chr(65) + "b")
print(s[1] == s[1], s < "b", s > "a")
print(len(s + s), len(string.chars(s)), string.slice(s, 1, 2) == s[1])
try { print(encoding.utf8(s)) } catch e { print("ERR " + str(e)) }
try { print(json.encode(s) == json.encode(s)) } catch e { print("ERR " + str(e)) }
try { print(len(json.encode(s))) } catch e { print("ERR " + str(e)) }
try { print(len(str(s)), len(f'x$s')) } catch e { print("ERR " + str(e)) }
try { print(string.upper(s) == s, string.is_letter(s[1])) } catch e { print("ERR " + str(e)) }
try { print(json.parse(json.encode(s)) == s) } catch e { print("ERR " + str(e)) }
let t = json.parse("[\"\\udc00\", \"\\ud83d\\ude00\", \"\\ud83d\", \"\\ud83d\\u0041\"]")
print(len(t[0]), len(t[1]), len(t[2]), len(t[3]), ord(t[0]), ord(t[2]))
'''


class LoneSurrogate(V3Case):
    @unittest.skipUnless(REFERENCE_HOST, "the encoder error text is CPython's")
    def test_lone_surrogates_behave_like_the_reference(self):
        source = self.snippet(SURROGATE_PROGRAM, "surrogate")
        reference = run_reference(source)
        self.assertEqual(reference.returncode, 0, reference.stderr)
        native = run_native(self.build_v3(source, "surrogate"))
        self.assertEqual(native.returncode, 0, native.stderr)
        self.assertEqual(same_text(native.stdout), same_text(reference.stdout))
        self.assertIn("surrogates not allowed", native.stdout)

    def test_printing_a_surrogate_text_writes_its_generalised_utf8(self):
        # documented difference: the reference raises when it prints such a text; the native binary writes the bytes ED A0 80
        source = self.snippet('import std.json as json\nprint(json.parse("\\"\\\\ud800\\""))\n', "surrogate_print")
        native = subprocess.run([str(self.build_v3(source, "surrogate_print"))], capture_output=True, env={"PATH": "/nonexistent"}, cwd="/", timeout=60)
        self.assertEqual(native.stdout, b"\xed\xa0\x80\n")


if __name__ == "__main__":
    unittest.main()
