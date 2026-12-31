"""Differential tests of the pure-YumiScript standard library (selfhost/std/*.yus).

Every ported function is run twice on the same inputs: by the YumiScript module on the Rust VM (`yumiscript run`, EMPTY
environment, so no Python is available to it) and by the Python reference standard library (yumiscript_core.stdlib).
Results and errors are compared exactly (the type of every value is part of the comparison: 1 and 1.0 and True
differ).  Many cases of one module are batched into ONE YumiScript process.  Python is only the oracle.

Performance tests measure wall-clock time of both sides (5 repeats, median) and print an honest table; they assert
only correctness, never a speed claim.
"""
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
STD = ROOT / "selfhost" / "std"

sys.path.insert(0, str(STD))
import coverage  # noqa: E402
from yumiscript_core.stdlib import get_module  # noqa: E402
from yumiscript_core.runtime import _legacy_text  # noqa: E402

SEED = 20260412
MAX_STEPS = "4000000000"


def binary():
    """The Rust `yumiscript` binary: $YUMI_BIN, else the release build in native_runtime/, else the shared test build."""
    given = os.environ.get("YUMI_BIN")
    if given:
        return Path(given)
    built = ROOT / "native_runtime" / "target" / "release" / "yumiscript"
    if built.exists():
        return built
    import nativebuild
    return nativebuild.binaries()[1]


# ---------------------------------------------------------------- values: Python -> YumiScript source, and `show`

REFERENCE_HOST = sys.version_info[:2] == (3, 13)

class Fn:
    """A function argument: YumiScript source text and the equivalent Python callable."""
    def __init__(self, name, yus, py):
        self.name, self.yus, self.py = name, yus, py

    def __repr__(self):
        return f"<fn {self.name}>"

    def __call__(self, *args):
        return self.py(*args)


KEYS = {
    "neg": Fn("neg", "fn(x) => -x", lambda x: -x),
    "len": Fn("len", "fn(x) => len(x)", lambda x: len(x)),
    "second": Fn("second", "fn(x) => x[1]", lambda x: x[1]),
    "mod3": Fn("mod3", "fn(x) => x % 3", lambda x: x % 3),
    "first": Fn("first", "fn(x) => x[0]", lambda x: x[0]),
    "ident": Fn("ident", "fn(x) => x", lambda x: x),
}


def lit(v):
    """YumiScript source text of a Python value (floats go through float("repr"): YumiScript has no exponent literals)."""
    if isinstance(v, Fn):
        return "(" + v.yus + ")"
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int):
        if abs(v) >= 10 ** 4000:       # the runtime reads no literal of more than 4300 digits: write q * 10**2000 + r
            sign, mag = (-1, -v) if v < 0 else (1, v)
            q, r = divmod(mag, 10 ** 2000)
            return f"({'-' if sign < 0 else ''}({q} * 10 ** 2000 + {r}))"
        return str(v)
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
    if isinstance(v, frozenset):
        return "@{" + ", ".join(lit(x) for x in v) + "}"
    raise TypeError(f"cannot write {type(v).__name__} as YumiScript")


def show(v):
    """Typed, exact text of a result; the YumiScript harness below prints the same format."""
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(show(x) for x in v) + "]"
    if isinstance(v, tuple):
        return "(" + ", ".join(show(x) for x in v) + ")"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{show(k)}: {show(x)}" for k, x in v.items()) + "}"
    if isinstance(v, frozenset):
        return "@{" + ", ".join(sorted(show(x) for x in v)) + "}"
    return "<" + type(v).__name__ + ">"


HARNESS = r'''
import std.json as native_json
import std.string as native_string
fn h_flat(t) { return native_string.replace(str(t), "\n", "\\n") }
fn h_is(v, which) {
    try {
        if which == "bool" { let x: bool = v }
        if which == "int" { let x: int = v }
        if which == "float" { let x: float = v }
        if which == "str" { let x: str = v }
        if which == "list" { let x: list[any] = v }
        if which == "map" { let x: map[any, any] = v }
        if which == "tuple" { let x: tuple[any] = v }
        if which == "set" { let x: set[any] = v }
        return true
    } catch problem {
        return false
    }
}
fn h_join(sep, parts) {
    var out = ""
    var first = true
    for p in parts {
        if not first { out = out + sep }
        first = false
        out = out + p
    }
    return out
}
fn h_sort_texts(parts) {
    var xs = parts
    var i = 1
    while i < len(xs) {
        var j = i
        while j > 0 and xs[j - 1] > xs[j] {
            let t = xs[j]
            xs[j] = xs[j - 1]
            xs[j - 1] = t
            j = j - 1
        }
        i = i + 1
    }
    return xs
}
fn show(v) {
    if v == null { return "None" }
    if h_is(v, "str") { return native_json.encode(v) }
    if h_is(v, "bool") {
        if v { return "True" }
        return "False"
    }
    if h_is(v, "int") or h_is(v, "float") { return str(v) }
    if h_is(v, "list") {
        var parts = []
        for x in v { parts = append(parts, show(x)) }
        return "[" + h_join(", ", parts) + "]"
    }
    if h_is(v, "tuple") {
        var parts = []
        for x in v { parts = append(parts, show(x)) }
        return "(" + h_join(", ", parts) + ")"
    }
    if h_is(v, "map") {
        var parts = []
        for k in v { parts = append(parts, show(k) + ": " + show(v[k])) }
        return "{" + h_join(", ", parts) + "}"
    }
    if h_is(v, "set") {
        var parts = []
        for x in v { parts = append(parts, show(x)) }
        return "@{" + h_join(", ", h_sort_texts(parts)) + "}"
    }
    return "<object>"
}
'''

ERR_PREFIX = re.compile(r"^\S+:\d+:\d+: ")


class Case:
    """One call: module name, function name, positional args (Python values), optional keyword args."""
    def __init__(self, module, fn, *args, **kwargs):
        self.module, self.fn, self.args, self.kwargs = module, fn, args, kwargs

    def call_source(self, alias):
        parts = [lit(a) for a in self.args] + [f"{k}={lit(v)}" for k, v in self.kwargs.items()]
        return f"{alias}.{self.fn}({', '.join(parts)})"

    def json_result(self):
        """json.parse results are printed by the runtime's own json.encode (they nest up to 128 levels, more than the
        harness's recursive `show` can walk with the VM's 128-frame limit) and compared with CPython's json.dumps."""
        return self.module == "json" and self.fn == "parse"

    def label(self):
        def safe(a):
            try:
                text = repr(a)
            except ValueError:
                return "<huge int>"
            return text if len(text) < 120 else text[:120] + "..."
        text = f"std.{self.module}.{self.fn}(" + ", ".join([safe(a) for a in self.args] + [f"{k}={safe(v)}" for k, v in self.kwargs.items()]) + ")"
        return text if len(text) < 300 else text[:300] + "..."


def reference(case):
    fn = get_module(case.module)[case.fn]
    try:
        result = fn(*case.args, **case.kwargs)
        if case.json_result():
            return "OK " + json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        return "OK " + show(result)
    except Exception as error:  # the reference raises ValueError("std.M.F: detail") for every library failure
        return "ERR " + _legacy_text(str(error))


def run_yumiscript_source(source, *, timeout=900, extra_args=()):
    """Run a YumiScript program with an empty environment; returns (stdout, stderr, returncode, seconds)."""
    with tempfile.TemporaryDirectory(prefix="stdm-") as tmp:
        path = Path(tmp) / "main.yus"
        path.write_text(source, encoding="utf-8")
        started = time.perf_counter()
        done = subprocess.run([str(binary()), "run", str(path), "--max-steps", MAX_STEPS, *extra_args], capture_output=True,
                              env={}, timeout=timeout)
        elapsed = time.perf_counter() - started
    return done.stdout.decode("utf-8"), done.stderr.decode("utf-8", "replace"), done.returncode, elapsed


_vm_library = None


def vm_library():
    """selfhost/std as the Rust VM can load it (see copy_for_the_vm of selfhost/std/coverage.py)"""
    global _vm_library
    if _vm_library is None:
        _vm_library = tempfile.TemporaryDirectory(prefix="stdvm-")
        coverage.copy_for_the_vm(_vm_library.name)
    return Path(_vm_library.name)


def import_line(tmp_hint, module, alias):
    return f'import "{os.path.relpath(vm_library() / (module + ".yus"), tmp_hint)}" as {alias}\n'


def run_cases(cases, *, chunk=400):
    """Run the YumiScript port on all cases (a few big batches, one process each); returns one text per case."""
    results = []
    modules = sorted({c.module for c in cases})
    for start in range(0, len(cases), chunk):
        part = cases[start:start + chunk]
        # the program lives in a fresh temp dir of the system temp folder; imports use a relative path to selfhost/std
        with tempfile.TemporaryDirectory(prefix="stdm-") as tmp:
            lines = []
            for m in modules:
                lines.append(import_line(tmp, m, "m_" + m))
            lines.append(HARNESS)
            for c in part:
                shower = "native_json.encode" if c.json_result() else "show"
                lines.append(f'try {{ print("OK " + {shower}({c.call_source("m_" + c.module)})) }} catch err {{ print("ERR " + h_flat(err)) }}\n')
            path = Path(tmp) / "main.yus"
            path.write_text("".join(lines), encoding="utf-8")
            done = subprocess.run([str(binary()), "run", str(path), "--max-steps", MAX_STEPS], capture_output=True, env={}, timeout=1800)
        out = done.stdout.decode("utf-8")
        if done.returncode != 0:
            raise AssertionError(f"yumiscript exited {done.returncode}: {done.stderr.decode('utf-8', 'replace')[-2000:]}")
        texts = out.split("\n")
        if texts and texts[-1] == "":
            texts.pop()
        if len(texts) != len(part):
            raise AssertionError(f"expected {len(part)} result lines, got {len(texts)} (a result contains a newline?)\n" + out[-1500:])
        results.extend(texts)
    return results


def normalize_error(text):
    return text


def differential(testcase, cases, *, limit_report=12, tolerate=None):
    """Compare YumiScript and the reference on all cases; fail with the first mismatches.  `tolerate(case, want, got)` may
    accept a DOCUMENTED difference (the number of accepted ones is returned as the second value)."""
    got = run_cases(cases)
    bad = []
    tolerated = 0
    for case, g in zip(cases, got):
        w = reference(case)
        if g.startswith("ERR "):
            g = "ERR " + ERR_PREFIX.sub("", g[4:])
        # one line per result: the reference side is flattened the same way
        w = w.replace("\n", "\\n")
        if g != w:
            if tolerate is not None and tolerate(case, w, g):
                tolerated += 1
                continue
            bad.append((case.label(), w, g))
    if bad:
        shown = "\n".join(f"  {a}\n    reference: {b[:300]}\n    yumiscript:    {c[:300]}" for a, b, c in bad[:limit_report])
        testcase.fail(f"{len(bad)} of {len(cases)} cases differ:\n{shown}")
    return len(cases), tolerated


# ---------------------------------------------------------------- generators

ASCII_PUNCT = " !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
WORDS_EN = ["Hello", "world", "YumiScript", "straße", "ǅungla", "ﬁne", "Ödön", "naïve", "résumé"]
WORDS_RU = ["Привет", "мир", "ЁЖИК", "ёлка", "Съешь", "ещё", "этих", "мягких", "французских", "булок"]
SPECIAL = ["ß", "İ", "ı", "Σ", "ΑΣ", "ΑΣΑ", "ΑΣ ", "Σ.", "ǅ", "ﬃ", "ŉ", "ΐ", "ᾳ", "é", "Å", " ", " ", "　",
           "​", "﻿", "😀", "👍🏽", "𝒜", "\U0001f1f7\U0001f1fa", "\u0000", "\x1c", "\x85", " ", " ", "\t", "\n", "\r\n", "\x0b", "\x0c"]


def random_text(rng, max_len=24):
    pool = rng.choice([
        "abcXYZ019 ", "abcdef .,;-_ \t\n", "АаБбЁёЯя ", "αβγΣσςΩω ", "aAßΣİıﬁ   ", "😀👍a b",
        "éä ", ASCII_PUNCT, "abc" + " " * 3 + "def",
    ])
    n = rng.randint(0, max_len)
    chars = []
    for _ in range(n):
        r = rng.random()
        if r < 0.08:
            chars.append(rng.choice(SPECIAL))
        elif r < 0.12:
            chars.append(rng.choice(WORDS_RU + WORDS_EN))
        else:
            chars.append(rng.choice(pool))
    return "".join(chars)


# ================================================================= tests

class MathPort(unittest.TestCase):
    def test_math_differential(self):
        rng = random.Random(SEED)
        cases = []
        big = 10 ** 400
        values = [0, 1, -1, 2, 3, 4, 8, 9, 10, 15, 16, 17, 99, 100, 10 ** 15, 2 ** 52, 2 ** 53, 2 ** 53 + 1, 2 ** 63, 2 ** 64 - 1, 2 ** 100,
                  2 ** 1000, 2 ** 1023, 2 ** 1024, 2 ** 2000, -2 ** 2000, big, -big, True, False,
                  0.0, -0.0, 0.5, 1.5, -1.5, 2.0, 2.5, -2.5, 0.1, 0.2, 0.3, 1e-300, 5e-324, 2.2250738585072014e-308, 1e300,
                  1.7976931348623157e308, 9007199254740991.0, 9007199254740992.0, 4503599627370496.5, -4503599627370495.5, 1e15 + 0.5,
                  float("inf"), float("-inf"), float("nan"), 3.141592653589793, 2.718281828459045, 144.0, 1e22, 1e23, 123456789.123456789]
        values += [rng.uniform(-1000, 1000) for _ in range(150)]
        values += [rng.uniform(0, 1) ** 20 for _ in range(60)]
        values += [10 ** rng.uniform(-300, 300) for _ in range(80)]
        values += [float(rng.randint(-10 ** 6, 10 ** 6)) / 8 for _ in range(60)]
        values += [rng.randint(-10 ** 12, 10 ** 12) for _ in range(60)]
        values += [k * k for k in range(0, 70)] + [float(k * k) for k in range(0, 40)]
        bad_types = ["a", "", None, [1], (1,), {1: 2}, frozenset([1]), [], {}]
        for v in values + bad_types:
            for f in ("floor", "ceil", "sqrt", "is_finite"):
                cases.append(Case("math", f, v))
        for _ in range(250):
            args = [rng.choice([rng.randint(-10 ** 3, 10 ** 3), rng.randint(-10 ** 30, 10 ** 30), 0, True, 2 ** 70 * rng.randint(1, 9)]) for _ in range(rng.randint(0, 8))]
            cases.append(Case("math", "gcd", *args))
        cases += [Case("math", "gcd", 12, 18), Case("math", "gcd", 0, 0), Case("math", "gcd", 0, -5), Case("math", "gcd", 1.5, 2),
                  Case("math", "gcd", "a", 2), Case("math", "gcd", 4, None), Case("math", "gcd", 4, 6, 8, 10, 12, 14, 16, 18),
                  Case("math", "gcd", 2 ** 200, 2 ** 100 * 3), Case("math", "gcd", [1])]
        for _ in range(40):
            cases.append(Case("math", "sqrt", rng.randint(0, 10 ** 15)))
        n, _ = differential(self, cases)
        self.assertGreater(n, 1000)

    def test_math_constants(self):
        got = run_cases([Case("math", "floor", 0)])  # module loads
        self.assertEqual(got, ["OK 0"])
        out, err, code, _ = run_yumiscript_source(
            import_line(tempfile.gettempdir() + "/x", "math", "m") + 'print(m.pi == float("3.141592653589793"), m.e == float("2.718281828459045"))\n'
            'print(str(m.pi), str(m.e))\n')
        self.assertEqual(code, 0, err)
        ref = get_module("math")
        self.assertEqual(out, f"true true\n{ref['pi']!r} {ref['e']!r}\n")

    def test_sqrt_exhaustive_small_and_random_bits(self):
        """sqrt must be bit-exact: compare IEEE sqrt (CPython) on integers and random bit patterns, one batch."""
        import struct
        rng = random.Random(SEED + 1)
        xs = [float(i) for i in range(0, 400)]
        while len(xs) < 1500:
            bits = rng.getrandbits(63)
            x = struct.unpack("<d", struct.pack("<Q", bits))[0]
            if math.isfinite(x):
                xs.append(x)
        cases = [Case("math", "sqrt", x) for x in xs]
        differential(self, cases)


def string_cases(rng, n_random=700):
    cases = []
    texts = ["", " ", "a", "abc", "  abc  ", "\t\n a b\u00a0c \u2003", "Hello, World!", "Привет, мир!", "ЁЖИК и ёлка", "straße", "ǅungla ﬁne ŉ", "İstanbul ıi",
             "ΑΣ", "ΑΣ ΑΣΑ Σ.", "ὈΔΥΣΣΕΎΣ", "ΣΑΣ", "A\u0301Σ", "ΑΣ\u0301", "Σ\u0345Α", "a\u00adΣ", "ΑΣ'Α", "e\u0301", "😀 smile 👍🏽", "\x1c\x1d a \x1f", "\x85a\x85",
             "a,b,,c,", ",", ",,", "a--b---c", "aaaa", "abababab", "x" * 50, "  " * 20]
    texts += [random_text(rng) for _ in range(n_random)]
    for t in texts:
        cases.append(Case("string", "upper", t))
        cases.append(Case("string", "lower", t))
        cases.append(Case("string", "trim", t))
        cases.append(Case("string", "split", t))
        for f in ("is_letter", "is_digit", "is_alnum", "is_space", "is_identifier", "chars"):
            cases.append(Case("string", f, t))
    for t in texts[:60] + texts[-120:]:
        seps = [",", "a", "ab", " ", "aa", "--", "Σ", "ё", "😀", "abc", "\u00a0", t[:2] or "q", t[1:3] or "q"]
        for sep in rng.sample(seps, 5):
            cases.append(Case("string", "split", t, sep))
            cases.append(Case("string", "split", t, sep, rng.choice([-1, 0, 1, 2, 3, 100])))
            cases.append(Case("string", "replace", t, sep, rng.choice(["", "X", "ЮЮ", "😀", sep])))
            cases.append(Case("string", "replace", t, sep, "<>", rng.choice([0, 1, 2, 5, -1, -7])))
            cases.append(Case("string", "starts_with", t, sep))
            cases.append(Case("string", "ends_with", t, sep))
            cases.append(Case("string", "starts_with", t, sep, rng.choice([None, 0, 1, -1, 3, 100, -100]), rng.choice([None, 0, 2, -1, 5, 100])))
            cases.append(Case("string", "ends_with", t, sep, rng.choice([None, 0, 1, -1, 3, 100]), rng.choice([None, 0, 2, -1, 5, 100, -100])))
        cases.append(Case("string", "split", t, None, rng.choice([0, 1, 2, 3])))
        cases.append(Case("string", "split", t, maxsplit=1))
        cases.append(Case("string", "split", t, sep=","))
        cases.append(Case("string", "replace", t, "", "-"))
        cases.append(Case("string", "replace", t, "a", "b", count=1))
        cases.append(Case("string", "trim", t, " "))
        cases.append(Case("string", "trim", t, "ab,"))
        cases.append(Case("string", "trim", t, ""))
        cases.append(Case("string", "trim", t, "\u00a0 ,"))
        cases.append(Case("string", "trim", t, None))
        cases.append(Case("string", "starts_with", t, ("a", "Пр", "")))
        cases.append(Case("string", "ends_with", t, ("c", "!", "😀")))
    for t in texts[:40]:
        parts = [rng.choice(texts) for _ in range(rng.randint(0, 5))]
        cases.append(Case("string", "join", t, parts))
        cases.append(Case("string", "join", t, tuple(parts)))
        cases.append(Case("string", "join", t, t))
        cases.append(Case("string", "join", t, {p: 1 for p in parts}))
    cases += [Case("string", "join", ",", frozenset(["only"])), Case("string", "join", ",", frozenset()), Case("string", "join", ",", {})]
    # wrong types and edge arguments: the reference's Python TypeError texts
    junk = [5, None, 1.5, True, [1], ["a"], (1,), {"a": 1}, frozenset(["a"])]
    for j in junk:
        for f in ("upper", "lower", "trim", "chars", "is_letter", "is_digit", "is_alnum", "is_space", "is_identifier", "valid_code"):
            cases.append(Case("string", f, j))
        cases += [Case("string", "split", j), Case("string", "split", j, ","), Case("string", "split", "a b", j), Case("string", "split", "a b", ",", j),
                  Case("string", "split", "a b", None, j),
                  Case("string", "join", j, ["a"]), Case("string", "join", ",", j), Case("string", "join", ",", ["a", j]), Case("string", "join", ",", [j]),
                  Case("string", "replace", j, "a", "b"), Case("string", "replace", "abc", j, "b"), Case("string", "replace", "abc", "a", j),
                  Case("string", "replace", "abc", "a", "b", j),
                  Case("string", "trim", "abc", j), Case("string", "trim", j, "a"),
                  Case("string", "starts_with", j, "a"), Case("string", "starts_with", "abc", j), Case("string", "starts_with", "abc", "a", j),
                  Case("string", "starts_with", "abc", "a", 0, j), Case("string", "ends_with", "abc", j), Case("string", "ends_with", j, "c"),
                  Case("string", "starts_with", "abc", ("a", j)), Case("string", "starts_with", "abc", ("x", j)),
                  Case("string", "slice", j, 0, 1), Case("string", "slice", "abc", j, 1), Case("string", "slice", "abc", 0, j)]
    cases += [Case("string", "split", "a,b", ",", 2 ** 70), Case("string", "split", "a,b", ",", -2 ** 70), Case("string", "replace", "aa", "a", "b", 2 ** 63),
              Case("string", "replace", "aa", "a", "b", 2 ** 63 - 1), Case("string", "replace", "aa", "a", "b", -2 ** 63 - 1),
              Case("string", "split", "a b", None, True), Case("string", "replace", "aaa", "a", "b", True),
              Case("string", "starts_with", "abc", "a", 2 ** 70), Case("string", "starts_with", "abc", "", -2 ** 70), Case("string", "starts_with", "abc", "c", True),
              Case("string", "slice", "abcd", 1, 3), Case("string", "slice", "abcd", 3, 1), Case("string", "slice", "abcd", 0, 5), Case("string", "slice", "abcd", -1, 2),
              Case("string", "slice", "abcd", 0, 4), Case("string", "slice", "", 0, 0), Case("string", "slice", "héllo😀", 1, 6), Case("string", "slice", "abcd", True, 3),
              Case("string", "slice", "abcd", 1.0, 3), Case("string", "slice", "abcd", None, 3), Case("string", "split", "a", ""), Case("string", "split", "", ""),
              Case("string", "split", "a", "", "x"), Case("string", "split", "", ","), Case("string", "split", "", None), Case("string", "split", "  ", None)]
    for code in [0, 1, 65, 0xD7FF, 0xD800, 0xDBFF, 0xDC00, 0xDFFF, 0xE000, 0x10FFFF, 0x110000, -1, 2 ** 70, True, False, 1.0, "a"]:
        cases.append(Case("string", "valid_code", code))
    return cases


class StringPort(unittest.TestCase):
    @unittest.skipUnless(REFERENCE_HOST, "the reference answers (json error texts, Unicode tables, case mapping) depend on the host CPython version; the YumiScript port follows CPython 3.13 / Unicode 15.1")
    def test_string_differential(self):
        rng = random.Random(SEED + 2)
        cases = string_cases(rng)
        n, _ = differential(self, cases)
        self.assertGreater(n, 3000)


class StringUnicodeSweep(unittest.TestCase):
    """Every code point (except surrogates, which a YumiScript string cannot hold): case mapping and character classes."""

    @unittest.skipUnless(REFERENCE_HOST, "the reference answers (json error texts, Unicode tables, case mapping) depend on the host CPython version; the YumiScript port follows CPython 3.13 / Unicode 15.1")
    def test_all_code_points(self):
        ref = get_module("string")
        want = []
        preds = ["is_letter", "is_digit", "is_alnum", "is_space"]
        ranges = {p: [] for p in preds + ["is_identifier_start", "is_identifier_part"]}
        for cp in range(0x110000):
            if 0xD800 <= cp <= 0xDFFF:
                continue
            c = chr(cp)
            for name in ("upper", "lower"):
                r = ref[name](c)
                if r != c:
                    want.append(f"{name} {cp} " + ",".join(str(ord(x)) for x in r))
            flags = {p: ref[p](c) for p in preds}
            flags["is_identifier_start"] = ref["is_identifier"](c)
            flags["is_identifier_part"] = ref["is_identifier"]("a" + c)
            for p, on in flags.items():
                if on:
                    if ranges[p] and ranges[p][-1][1] == cp - 1:
                        ranges[p][-1][1] = cp
                    else:
                        ranges[p].append([cp, cp])
        for p, rs in ranges.items():
            want.append(f"{p} " + " ".join(f"{a}-{b}" for a, b in rs))
        with tempfile.TemporaryDirectory(prefix="stdm-") as tmp:
            src = import_line(tmp, "string", "s") + r'''
fn codes(t) {
    var out = ""
    var first = true
    for ch in s.chars(t) {
        if not first { out = out + "," }
        first = false
        out = out + str(ord(ch))
    }
    return out
}
let names = ["is_letter", "is_digit", "is_alnum", "is_space", "is_identifier_start", "is_identifier_part"]
var starts = [-1, -1, -1, -1, -1, -1]
var texts = ["", "", "", "", "", ""]
var cp = 0
while cp <= 1114111 {
    if cp < 55296 or cp > 57343 {
        let c = chr(cp)
        let u = s.upper(c)
        if u != c { print("upper " + str(cp) + " " + codes(u)) }
        let l = s.lower(c)
        if l != c { print("lower " + str(cp) + " " + codes(l)) }
        let flags = [s.is_letter(c), s.is_digit(c), s.is_alnum(c), s.is_space(c), s.is_identifier(c), s.is_identifier("a" + c)]
        var k = 0
        while k < 6 {
            if flags[k] {
                if starts[k] < 0 { starts[k] = cp }
            } else if starts[k] >= 0 {
                texts[k] = texts[k] + " " + str(starts[k]) + "-" + str(cp - 1)
                starts[k] = -1
            }
            k = k + 1
        }
    }
    cp = cp + 1
}
var k = 0
while k < 6 {
    if starts[k] >= 0 { texts[k] = texts[k] + " " + str(starts[k]) + "-1114111" }
    print(names[k] + texts[k])
    k = k + 1
}
'''
            path = Path(tmp) / "main.yus"
            path.write_text(src, encoding="utf-8")
            started = time.perf_counter()
            done = subprocess.run([str(binary()), "run", str(path), "--max-steps", MAX_STEPS], capture_output=True, env={}, timeout=3000)
            elapsed = time.perf_counter() - started
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
        got = done.stdout.decode("utf-8").split("\n")
        if got and got[-1] == "":
            got.pop()
        # the YumiScript run prints the class lines last, in the order of `names`; compare as sets of lines (case lines first)
        want_set, got_set = set(want), set(got)
        only_want, only_got = sorted(want_set - got_set)[:8], sorted(got_set - want_set)[:8]
        self.assertEqual((only_want, only_got), ([], []), f"sweep differs (first lines): reference-only {only_want} yumiscript-only {only_got}")
        self.assertEqual(len(want), len(got))
        print(f"\n[sweep] all 1112064 code points x 8 predicates/mappings in {elapsed:.1f}s on the Rust VM", file=sys.stderr)

    def test_final_sigma_contexts(self):
        rng = random.Random(SEED + 3)
        pool = ["Σ", "σ", "ς", "A", "a", "Ω", "ω", " ", ".", "'", "-", "́", "­", "​", "ʰ", "ͅ", "1", "Ǆ", "ǅ", "ß", "İ", "😀", "Б", "ʹ", "ꙿ", ":"]
        cases = []
        for _ in range(3000):
            cases.append(Case("string", "lower", "".join(rng.choice(pool) for _ in range(rng.randint(1, 8)))))
        differential(self, cases)


def rand_value(rng, depth=0):
    r = rng.random()
    if r < 0.25:
        return rng.randint(-5, 5)
    if r < 0.4:
        return rng.choice([0.0, 1.0, -1.5, 2.5, 0.1, 1e10, -0.0])
    if r < 0.55:
        return random_text(rng, 4)
    if r < 0.62:
        return rng.choice([True, False, None])
    if depth < 2 and r < 0.8:
        return [rand_value(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    if depth < 2 and r < 0.9:
        return tuple(rand_value(rng, depth + 1) for _ in range(rng.randint(0, 3)))
    if depth < 2:
        return {random_text(rng, 2): rand_value(rng, depth + 1) for _ in range(rng.randint(0, 3))}
    return rng.randint(0, 9)


def hashable_value(rng, depth=0):
    while True:
        v = rand_value(rng, depth)
        if not isinstance(v, (list, dict)) and not (isinstance(v, tuple) and any(isinstance(x, (list, dict)) for x in v)):
            return v


class CollectionsPort(unittest.TestCase):
    @unittest.skipUnless(REFERENCE_HOST, "the reference answers (json error texts, Unicode tables, case mapping) depend on the host CPython version; the YumiScript port follows CPython 3.13 / Unicode 15.1")
    def test_collections_differential(self):
        rng = random.Random(SEED + 4)
        cases = []
        # sorted: homogeneous data of many sizes (below and above CPython's minrun 64), duplicates, reverse, key
        for n in list(range(0, 12)) + [31, 32, 63, 64, 65, 100, 127, 128, 129, 200, 257, 500, 1000, 3000]:
            cases.append(Case("collections", "sorted", [rng.randint(-50, 50) for _ in range(n)]))
            cases.append(Case("collections", "sorted", [rng.randint(-50, 50) for _ in range(n)], reverse=True))
            cases.append(Case("collections", "sorted", [rng.uniform(-9, 9) for _ in range(n)]))
            cases.append(Case("collections", "sorted", [random_text(rng, 5) for _ in range(n)]))
            cases.append(Case("collections", "sorted", [[rng.randint(0, 3), rng.randint(0, 3)] for _ in range(n)]))
            cases.append(Case("collections", "sorted", [(rng.randint(0, 3), random_text(rng, 2)) for _ in range(n)], reverse=True))
            cases.append(Case("collections", "sorted", list(range(n))))                      # ascending run
            cases.append(Case("collections", "sorted", list(range(n, 0, -1))))               # descending run
            cases.append(Case("collections", "sorted", [rng.choice([True, False, 0, 1, 1.0, 0.0]) for _ in range(n)]))   # equal values of other types: stability
            cases.append(Case("collections", "sorted", [[rng.randint(0, 4), i] for i in range(n)], key=KEYS["first"]))
            cases.append(Case("collections", "sorted", [[rng.randint(0, 4), i] for i in range(n)], key=KEYS["first"], reverse=True))
            cases.append(Case("collections", "sorted", [rng.randint(-20, 20) for _ in range(n)], key=KEYS["neg"]))
            cases.append(Case("collections", "sorted", [rng.randint(-20, 20) for _ in range(n)], key=KEYS["mod3"], reverse=True))
            cases.append(Case("collections", "sorted", [random_text(rng, 4) for _ in range(n)], key=KEYS["len"]))
            cases.append(Case("collections", "sorted", [rng.randint(2 ** 70, 2 ** 71) * rng.choice([-1, 1]) for _ in range(min(n, 40))]))
        cases += [Case("collections", "sorted", "hello wörld"), Case("collections", "sorted", {"b": 1, "a": 2, "ё": 3}), Case("collections", "sorted", (3, 1, 2)),
                  Case("collections", "sorted", frozenset([3, 1, 2])), Case("collections", "sorted", frozenset()),
                  Case("collections", "sorted", [3, 1, 2], reverse=1), Case("collections", "sorted", [1, 2], reverse="x"), Case("collections", "sorted", [1, 2], reverse=None),
                  Case("collections", "sorted", [1, 2], key=None), Case("collections", "sorted", [], key=5), Case("collections", "sorted", [1, 2], key=5)]
        # sorted: errors (mixed types: the text depends on the comparison order CPython uses)
        for bad in [[1, "a"], ["a", 1], [None, 1], [1, None], [None, None], [[1, "a"], [1, 2]], [{"a": 1}, {"a": 2}], [1, [1]], [(1,), 1], ["a", "b", 3], [3, 2, "a"],
                    [1.5, "x"], [True, "x"], [1, 2, 3, "z", 4], ["b", "a", None], [[1], ["a"]], [(1, 2), (1, "a")]]:
            cases.append(Case("collections", "sorted", bad))
            cases.append(Case("collections", "sorted", bad, reverse=True))
        for j in [5, None, 1.5, True]:
            cases.append(Case("collections", "sorted", j))
        # unique
        for _ in range(200):
            cases.append(Case("collections", "unique", [hashable_value(rng) for _ in range(rng.randint(0, 12))]))
            cases.append(Case("collections", "unique", [rng.randint(0, 5) for _ in range(rng.randint(0, 40))]))
        cases += [Case("collections", "unique", [1, 1.0, True, 2, 2.0]), Case("collections", "unique", [0.0, -0.0, 0, False]), Case("collections", "unique", "hello wörld 😀😀"),
                  Case("collections", "unique", {"a": 1, "b": 2}), Case("collections", "unique", (1, 2, 1)), Case("collections", "unique", [(1, 2), (1, 2), (2, 1)]),
                  Case("collections", "unique", [[1]]), Case("collections", "unique", [1, {}]), Case("collections", "unique", [(1, [2])]), Case("collections", "unique", [frozenset([1]), frozenset([1])]),
                  Case("collections", "unique", [None, None]), Case("collections", "unique", [5]), Case("collections", "unique", 5), Case("collections", "unique", None),
                  Case("collections", "unique", [[1], [1]]), Case("collections", "unique", [1, [1]])]
        # items / get
        for _ in range(60):
            d = {random_text(rng, 3): rand_value(rng) for _ in range(rng.randint(0, 5))}
            cases.append(Case("collections", "items", d))
            cases.append(Case("collections", "get", d, rng.choice(list(d) + ["zz"]) if d else "zz"))
            cases.append(Case("collections", "get", d, "zz", rand_value(rng)))
        cases += [Case("collections", "get", {1: 2}, 1.0), Case("collections", "get", {1: 2}, True), Case("collections", "get", {"a": 1}, [1]), Case("collections", "get", {"a": 1}, {}),
                  Case("collections", "get", {"a": 1}, ("a", [1])), Case("collections", "get", {(1, 2): 5}, (1, 2)), Case("collections", "get", [1], 0), Case("collections", "get", None, 0),
                  Case("collections", "get", "ab", "a"), Case("collections", "get", {"a": None}, "a", 5), Case("collections", "get", {}, "a", default=7),
                  Case("collections", "items", [1]), Case("collections", "items", None), Case("collections", "items", "a"), Case("collections", "items", {})]
        # reversed
        for _ in range(40):
            cases.append(Case("collections", "reversed", [rand_value(rng) for _ in range(rng.randint(0, 6))]))
            cases.append(Case("collections", "reversed", random_text(rng, 10)))
        cases += [Case("collections", "reversed", (1, 2, 3)), Case("collections", "reversed", {"a": 1, "b": 2}), Case("collections", "reversed", {}), Case("collections", "reversed", ""),
                  Case("collections", "reversed", frozenset([1])), Case("collections", "reversed", frozenset()), Case("collections", "reversed", 5), Case("collections", "reversed", None), Case("collections", "reversed", True)]
        # contains
        for _ in range(150):
            xs = [hashable_value(rng) for _ in range(rng.randint(0, 6))]
            x = rng.choice(xs + [hashable_value(rng)]) if xs else hashable_value(rng)
            cases.append(Case("collections", "contains", xs, x))
            cases.append(Case("collections", "contains", tuple(xs), x))
            cases.append(Case("collections", "contains", {k: 1 for k in xs if not isinstance(k, float) or k == k}, x))
            t = random_text(rng, 8)
            cases.append(Case("collections", "contains", t, t[rng.randint(0, len(t)):rng.randint(0, len(t))] if t else ""))
            cases.append(Case("collections", "contains", t, random_text(rng, 2)))
        cases += [Case("collections", "contains", [1, 2], 1.0), Case("collections", "contains", [1, 2], True), Case("collections", "contains", [[1]], [1]), Case("collections", "contains", [1], None),
                  Case("collections", "contains", "abc", ""), Case("collections", "contains", "", ""), Case("collections", "contains", "abc", "abcd"), Case("collections", "contains", "abc", 5),
                  Case("collections", "contains", "abc", None), Case("collections", "contains", 5, 1), Case("collections", "contains", None, 1), Case("collections", "contains", True, 1),
                  Case("collections", "contains", {"a": 1}, [1]), Case("collections", "contains", {"a": 1}, {}), Case("collections", "contains", frozenset([1]), [1]),
                  Case("collections", "contains", frozenset([1, 2]), 2.0), Case("collections", "contains", frozenset([1, 2]), 3), Case("collections", "contains", frozenset(), 3),
                  Case("collections", "contains", [], 1), Case("collections", "contains", {1: 1}, 1.0), Case("collections", "contains", {1: 1}, True), Case("collections", "contains", "😀 b", "😀"),
                  Case("collections", "contains", [(1, 2)], (1, 2)), Case("collections", "contains", [1.0], 1), Case("collections", "contains", {(1, 2): 1}, (1, [2]))]
        # set_intersection (set_union is NOT ported: it is listed in the README, not tested)
        for _ in range(60):
            a = frozenset(rng.randint(0, 8) for _ in range(rng.randint(0, 6)))
            b = [rng.randint(0, 8) for _ in range(rng.randint(0, 6))]
            cases.append(Case("collections", "set_intersection", a, frozenset(b)))
            cases.append(Case("collections", "set_intersection", a, b))
            cases.append(Case("collections", "set_intersection", a, b, frozenset(rng.randint(0, 8) for _ in range(5))))
        cases += [Case("collections", "set_intersection", frozenset([1, 2])), Case("collections", "set_intersection", frozenset([1, 2]), 5), Case("collections", "set_intersection", frozenset([1, 2]), [[1]]),
                  Case("collections", "set_intersection", frozenset([1, 2]), "ab"), Case("collections", "set_intersection", frozenset(["a", "b"]), "ab"), Case("collections", "set_intersection", [1], [1]),
                  Case("collections", "set_intersection", frozenset(), [1]), Case("collections", "set_intersection", frozenset([1, 2]), {2: 1}), Case("collections", "set_intersection", frozenset([1, 2]), None),
                  Case("collections", "set_intersection", frozenset([1, 2]), [2], [2, 1], (2, 5))]
        n, _ = differential(self, cases)
        self.assertGreater(n, 1000)


# ---------------------------------------------------------------- json generators

JSON_STRINGS = ["", "a", "hello world", "Привет, мир!", "ё", "😀", "é", "tab\there", "line\nbreak", "quote\"back\\slash", "/slash/", "\x00\x01\x1f", "\x7f", "  ",
                " ", "﻿", "straße ǅ ﬁ", "𝒜𝓑", "\U0001f1f7\U0001f1fa", "a" * 100, "\b\f\r"]


def gen_json_value(rng, depth=0):
    r = rng.random()
    if r < 0.12:
        return None
    if r < 0.2:
        return rng.choice([True, False])
    if r < 0.35:
        return rng.choice([0, 1, -1, 7, 42, -273, 10 ** 15, 2 ** 63, -2 ** 63, 10 ** 30, rng.randint(-10 ** 9, 10 ** 9)])
    if r < 0.5:
        return rng.choice([0.0, -0.0, 0.5, -1.5, 3.14159, 1e22, 1e-7, 1.7976931348623157e308, 5e-324, 123456.789e3, 2.5e-5, 0.1 + 0.2, rng.uniform(-1e6, 1e6)])
    if r < 0.7 or depth > 4:
        return rng.choice(JSON_STRINGS) if rng.random() < 0.6 else "".join(rng.choice("abcЖжё 😀\"\\\n\t\x01é") for _ in range(rng.randint(0, 12)))
    if r < 0.85:
        return [gen_json_value(rng, depth + 1) for _ in range(rng.randint(0, 5))]
    return {rng.choice(JSON_STRINGS + ["a", "b", "c", "key", "ключ"]) + str(rng.randint(0, 3)) * rng.randint(0, 1): gen_json_value(rng, depth + 1) for _ in range(rng.randint(0, 5))}


def json_text(rng, value, escape_unicode=False):
    """A JSON text for value with random whitespace and random (valid) escapes."""
    ws = lambda: rng.choice(["", "", "", " ", "\n", "\t", "\r\n", "  "])  # noqa: E731

    def string(s):
        out = ['"']
        for ch in s:
            c = ord(ch)
            if ch == '"':
                out.append('\\"')
            elif ch == "\\":
                out.append("\\\\")
            elif ch == "\n" and rng.random() < 0.9:
                out.append("\\n")
            elif c < 32 or (escape_unicode and rng.random() < 0.5) or (c > 127 and rng.random() < 0.05) or (ch == "/" and rng.random() < 0.3):
                if ch == "/" and rng.random() < 0.5:
                    out.append("\\/")
                elif c > 0xFFFF:
                    c2 = c - 0x10000
                    out.append("\\u%04x\\u%04X" % (0xD800 + (c2 >> 10), 0xDC00 + (c2 & 0x3FF)))
                else:
                    out.append(("\\u%04x" if rng.random() < 0.5 else "\\u%04X") % c)
            else:
                out.append(ch)
        out.append('"')
        return "".join(out)

    def go(v):
        if v is None:
            return "null"
        if v is True:
            return "true"
        if v is False:
            return "false"
        if isinstance(v, int):
            return str(v)
        if isinstance(v, float):
            t = repr(v)
            if rng.random() < 0.3 and "e" not in t and "." in t:
                t = t + rng.choice(["e0", "E+1", "e-2"])
                return t
            return t
        if isinstance(v, str):
            return string(v)
        if isinstance(v, list):
            return "[" + ws() + ("," + ws()).join(go(x) + ws() for x in v) + "]" if v else "[" + ws() + "]"
        if isinstance(v, dict):
            return "{" + ws() + ("," + ws()).join(string(k) + ws() + ":" + ws() + go(x) + ws() for k, x in v.items()) + "}" if v else "{" + ws() + "}"
        raise TypeError(v)

    return ws() + go(value) + ws()


def mutate_json(rng, text):
    chars = list(text)
    for _ in range(rng.randint(1, 3)):
        kind = rng.randint(0, 5)
        if not chars:
            chars = [rng.choice('{}[]",:0-')]
            continue
        i = rng.randrange(len(chars))
        if kind == 0:
            del chars[i]
        elif kind == 1:
            chars.insert(i, rng.choice(list('{}[],:"\\ \n\t0-+.eE/nulltrfNaIy') + ["\x00", "\x1f", "é", "😀", "\ud800" if False else "u"]))
        elif kind == 2:
            chars[i] = rng.choice(list('{}[],:"\\0-1.eEntfu') + [" ", "\n"])
        elif kind == 3:
            del chars[i:]
        elif kind == 4:
            chars[i:i + 1] = list(rng.choice(['\\u12', '\\ud800', '\\ud83d\\ude00', '\\uZZZZ', '\\x', '\\', ',,', ',]', ',}', '1e', '-', '--', 'NaN', 'Infinity', '-Infinity', 'nul', '01', '1.', '.5']))
        else:
            chars.insert(i, rng.choice([" ", "﻿", "\x0b", "\x0c"]))
    return "".join(chars)


class JsonPort(unittest.TestCase):
    @unittest.skipUnless(REFERENCE_HOST, "the reference answers (json error texts, Unicode tables, case mapping) depend on the host CPython version; the YumiScript port follows CPython 3.13 / Unicode 15.1")
    def test_json_parse_differential(self):
        rng = random.Random(SEED + 6)
        cases = []
        valid_texts = []
        for _ in range(400):
            v = gen_json_value(rng)
            t = json_text(rng, v, escape_unicode=rng.random() < 0.3)
            valid_texts.append(t)
            cases.append(Case("json", "parse", t))
        for t in valid_texts[:300]:
            for _ in range(3):
                cases.append(Case("json", "parse", mutate_json(rng, t)))
        fixed = ['', ' ', 'x', '[', '[1', '[1,', '[1,]', '[1, ]', '[1 ,\n ]', '[,1]', '{', '{"a"', '{"a":', '{"a":1', '{"a":1,', '{"a":1,}', '{"a":1, }', '{,}', '{1:2}', "{'a':1}",
                 '{"a" 1}', '"abc', '"a\\', '"a\\x"', '"a\\u12"', '"a\\u12G4"', '"a\\u1234', '"a\\u1234"', '"\ta"', '"\\ud83d\\ude00"', '"\\ud83d\\ud83d\\ude00"',
                 '"\\ud83d\\u12"', '"\\ud83d\\uZZZZ"', '"\\ude00\\ud83d"', 'nul', 'null x', 'tru', 'True', 'NaN', 'Infinity', '-Infinity', '[NaN]', '{"a":-Infinity}', '-', '-x', '01', '1.',
                 '1.e5', '.5', '1e', '1e+', '1E5', '1e5.5', '-0', '-0.0', '0e0', '1e999', '-1e999', '[1e999]', '1e-999', '1' * 4300, '1' * 4301, '-' + '1' * 4301, '﻿1', '1 2', '[1 2]',
                 '{"a":1 "b":2}', '\x00', '[1]\x00', '"\x7f"', '" "', '[\n1,\n2,\n x]', '{"a":1,"a":2,"b":3}', '{"b":1,"a":2,"b":3,"a":4}', '[1]]', ']', '}', '[[]', '[[][[]',
                 '"\\/"', '"\\b\\f\\n\\r\\t\\\\\\""', '1.5e3', '123456789012345678901234567890', '0.1', '-1.5E-3', 'nan', '"abc\n"', '[1,\r\n2]', '{"a":\n\t1}', ' 1', '1 ',
                 '[1e999, [' * 3, '[1e999,' + '[' * 130 + ']' * 130 + ']', '[' + '[' * 130 + ']' * 130 + ',1e999]', '{"a":1e999,"a":2}', '{"a":[[' + '[' * 130 + ']' * 130 + ']],"a":1}',
                 '"\\u0000"', '"\\uD834\\uDD1E"', '[true,false,null]', '[tru]', '{"a":nul}', '{"a"}', '{"a":}', '{:1}', '[1,,2]', '[,]', '{,"a":1}', '"\\u00e9\\u00C9"']
        cases += [Case("json", "parse", t) for t in fixed]
        refused = "ERR std.json.parse: lone surrogate escape cannot be represented in a YumiScript string"
        surrogate = re.compile("[\ud800-\udfff]")

        def tolerate(case, want, got):
            # the one documented difference: CPython returns a str that holds a lone surrogate
            return got == refused and want.startswith("OK ") and surrogate.search(want) is not None

        for n in (1, 2, 50, 127, 128, 129, 130, 131, 200, 500, 1000, 5000):
            cases.append(Case("json", "parse", "[" * n + "]" * n))
            cases.append(Case("json", "parse", "[" * n + "1" + "]" * n))
            cases.append(Case("json", "parse", '{"a":' * n + "1" + "}" * n))
            cases.append(Case("json", "parse", "[" * n + "1"))
            cases.append(Case("json", "parse", '{"a":[' * n + "]" + "}" * n if False else "[" * n + "x" + "]" * n))
            cases.append(Case("json", "parse", "[{}" * n if False else ("[[1]," * 3 + "[" * n + "]" * n + "]" * 3)))
        for j in [5, None, [1], {1: 2}, True, 1.5, (1,), frozenset()]:
            cases.append(Case("json", "parse", j))
        # numbers
        for _ in range(150):
            digits = "".join(rng.choice("0123456789") for _ in range(rng.randint(1, 25)))
            for t in (digits, "-" + digits, digits[:1] + "." + digits, "-" + digits + "e" + rng.choice(["", "+", "-"]) + str(rng.randint(0, 340)),
                      digits + "E" + str(rng.randint(0, 30)), "0." + digits, digits + "." + digits + rng.choice(["", "e5", "E-5"])):
                cases.append(Case("json", "parse", t))
        n, tolerated = differential(self, cases, tolerate=tolerate)
        self.assertGreater(n, 1500)
        self.assertLess(tolerated, 40)

    def test_json_parse_lone_surrogate_is_refused_after_syntax_errors(self):
        """CPython returns a str holding a surrogate; a YumiScript string cannot: the port refuses with its own message,
        but only when nothing else is wrong with the document (syntax errors come first, as in the reference)."""
        refused = "std.json.parse: lone surrogate escape cannot be represented in a YumiScript string"
        cases = [Case("json", "parse", '"\\ud800"'), Case("json", "parse", '["a", "\\udc00x"]'), Case("json", "parse", '"\\ud800\\u0041"'),
                 Case("json", "parse", '["\\ud800", 1,'), Case("json", "parse", '["\\ud800" 1]'), Case("json", "parse", '["\\ud800", NaN]'), Case("json", "parse", '{"\\udfff": 1}')]
        got = run_cases(cases)
        self.assertEqual(got[0], "ERR " + refused)
        self.assertEqual(got[1], "ERR " + refused)
        self.assertEqual(got[2], "ERR " + refused)
        self.assertEqual(got[3], "ERR " + reference(cases[3])[4:])          # syntax error wins
        self.assertEqual(got[4], "ERR " + reference(cases[4])[4:])
        self.assertEqual(got[5], "ERR " + reference(cases[5])[4:])
        self.assertEqual(got[6], "ERR " + refused)
        # and the reference really accepts the first three
        self.assertTrue(reference(cases[0]).startswith("OK "))

    @unittest.skipUnless(REFERENCE_HOST, "the reference answers (json error texts, Unicode tables, case mapping) depend on the host CPython version; the YumiScript port follows CPython 3.13 / Unicode 15.1")
    def test_json_encode_differential(self):
        rng = random.Random(SEED + 7)
        cases = []
        for _ in range(500):
            cases.append(Case("json", "encode", gen_json_value(rng)))
        nan, inf = float("nan"), float("inf")
        junk = [(1, 2), frozenset([1]), {1: 2}, {None: 1}, {True: 1}, {(1, 2): 1}, [1, (2,)], {"a": (1,)}, [nan], [inf], [-inf], {"a": nan}, [1, 2, {"k": [nan, (1,)]}],
                [(1,), nan], [nan, (1,)], {1: nan}, {1: (1,)}, [10 ** 4300], [10 ** 4300 - 1], [-10 ** 4300], [10 ** 4301, nan], [nan, 10 ** 5000], [10 ** 5000], 10 ** 4299, -(10 ** 4299)]
        cases += [Case("json", "encode", j) for j in junk]
        cases += [Case("json", "encode", v) for v in [None, True, False, 0, -0.0, 1.5, "", "x", [], {}, [[]], [{}], {"a": []}, {"a": {}}, 1e22, 1e-7, 2 ** 100, "\x00\x1f\x7f é😀\"\\/", [1, [2, [3, [4]]]]]]
        for n in (1, 50, 127, 128, 129, 130, 200):
            nested = []
            for _ in range(n):
                nested = [nested]
            cases.append(Case("json", "encode", nested))
            deep = 1
            for _ in range(n):
                deep = [deep]
            cases.append(Case("json", "encode", deep))
            obj = 1
            for _ in range(n):
                obj = {"k": obj}
            cases.append(Case("json", "encode", obj))
            cases.append(Case("json", "encode", [deep, nan]))
        for j in [5, "text", None, [1, "a", None]]:
            cases.append(Case("json", "encode", j))
        n, _ = differential(self, cases)
        self.assertGreater(n, 500)

    def test_json_roundtrip_and_key_order(self):
        rng = random.Random(SEED + 8)
        cases = []
        for _ in range(200):
            v = gen_json_value(rng)
            cases.append(Case("json", "encode", v))
        got = run_cases(cases)
        # the YumiScript encoder's output must be parsed back by the REFERENCE parser to the same value, byte for byte equal to the reference encoder
        ref = get_module("json")
        for case, text in zip(cases, got):
            self.assertTrue(text.startswith("OK "), text)
            encoded = json.loads(text[3:])
            self.assertEqual(encoded, ref["encode"](case.args[0]))
            self.assertEqual(ref["parse"](encoded), case.args[0])


class EncodingPort(unittest.TestCase):
    @unittest.skipUnless(REFERENCE_HOST, "the reference answers (json error texts, Unicode tables, case mapping) depend on the host CPython version; the YumiScript port follows CPython 3.13 / Unicode 15.1")
    def test_encoding_differential(self):
        rng = random.Random(SEED + 9)
        cases = []
        # utf8 / text round trips and invalid sequences
        texts = ["", "a", "é", "Привет, мир!", "😀", "€", "\x00", "é", "\U0010ffff", "퟿", "", "￿", "\u0080", "߿", "ࠀ", "\U00010000"] + [random_text(rng, 12) for _ in range(150)]
        for t in texts:
            cases.append(Case("encoding", "utf8", t))
            cases.append(Case("encoding", "text", list(t.encode("utf-8"))))
            cases.append(Case("encoding", "base64", list(t.encode("utf-8"))))
        for _ in range(500):
            n = rng.randint(0, 9)
            cases.append(Case("encoding", "text", [rng.choice([0x41, 0x7f, 0x80, 0xbf, 0xc0, 0xc1, 0xc2, 0xdf, 0xe0, 0xe1, 0xec, 0xed, 0xef, 0xf0, 0xf1, 0xf4, 0xf5, 0xff, 0x9f, 0xa0, 0x8f, 0x90, 0x00, 0xa9, 0x98]) for _ in range(n)]))
        valid = [list(t.encode("utf-8")) for t in texts[:60]]
        for v in valid:
            if v:
                for _ in range(3):
                    m = list(v)
                    m[rng.randrange(len(m))] = rng.randint(0, 255)
                    cases.append(Case("encoding", "text", m))
                    cases.append(Case("encoding", "text", v[:rng.randint(0, len(v))]))
        # exhaustive: every 1- and 2-byte sequence, and all 3-byte sequences with a lead byte from 0xe0..0xf4 and second byte on the boundaries
        for b1 in range(256):
            cases.append(Case("encoding", "text", [b1]))
        for b1 in (0x41, 0xc2, 0xdf, 0xe0, 0xe1, 0xed, 0xee, 0xf0, 0xf1, 0xf4, 0xf5):
            for b2 in (0x00, 0x41, 0x7f, 0x80, 0x8f, 0x90, 0x9f, 0xa0, 0xbf, 0xc0, 0xff):
                cases.append(Case("encoding", "text", [b1, b2]))
                for b3 in (0x41, 0x80, 0xbf, 0xc0):
                    cases.append(Case("encoding", "text", [b1, b2, b3]))
                    for b4 in (0x41, 0x80, 0xbf):
                        cases.append(Case("encoding", "text", [b1, b2, b3, b4]))
        # base64: round trip, all lengths, and an exhaustive sweep of short strings over a tricky alphabet
        for n in range(0, 40):
            data = [rng.randint(0, 255) for _ in range(n)]
            cases.append(Case("encoding", "base64", data))
            cases.append(Case("encoding", "unbase64", get_module("encoding")["base64"](data)))
        import itertools
        alphabet = "AQ=+é\n-"
        for length in range(0, 6):
            for combo in itertools.product(alphabet, repeat=length):
                cases.append(Case("encoding", "unbase64", "".join(combo)))
        for _ in range(300):
            length = rng.randint(1, 14)
            cases.append(Case("encoding", "unbase64", "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/==\n -_") for _ in range(length))))
        cases += [Case("encoding", "unbase64", s) for s in ["QUJD", "QUI=", "QU==", "QUJDRA==", "QUJDREU=", "QQQQ", "////", "+/+/", "QUJD QUJD", "é", "A" * 1000 + "==", "Zm9vYmFy"]]
        # wrong types
        for j in [5, None, True, 1.5, (1,), {"a": 1}, frozenset(), "abc", [256], [-1], [True], [1.0], ["a"], [None], [[1]], (1, 2)]:
            for f in ("utf8", "text", "base64", "unbase64"):
                cases.append(Case("encoding", f, j))
        # fixed width integers
        for _ in range(300):
            size = rng.randint(1, 8)
            signed = rng.random() < 0.5
            low, high = (-(1 << (size * 8 - 1)), (1 << (size * 8 - 1)) - 1) if signed else (0, (1 << (size * 8)) - 1)
            value = rng.choice([low, high, 0, 1, -1, rng.randint(low, high), rng.randint(low, high), high + 1, low - 1, rng.randint(low - 5, high + 5)])
            order = rng.choice(["little", "big"])
            cases.append(Case("encoding", "int_to_bytes", value, size, order, signed))
            cases.append(Case("encoding", "int_to_bytes", value, size, order))
            cases.append(Case("encoding", "int_to_bytes", value, size, signed=signed))
            data = [rng.randint(0, 255) for _ in range(rng.randint(0, 12))]
            cases.append(Case("encoding", "bytes_to_int", data, order, signed))
            cases.append(Case("encoding", "bytes_to_int", data, order))
            cases.append(Case("encoding", "bytes_to_int", data))
        for args in [(1, 0), (1, 9), (1, "a"), (1, True), (True, 1), (1.0, 1), (1, 2, "mid"), (1, 2, "little", 1), (1, 2, 5), (2 ** 64 - 1, 8, "big"), (2 ** 64, 8), (-2 ** 63, 8, "big", True),
                     (2 ** 63, 8, "big", True), ("a", 1), (None, 1), (1, None), (255, 1), (256, 1), (-1, 1, "little", True), (-129, 1, "little", True), (127, 1, "big", True), (128, 1, "big", True),
                     (1, 2, "little", None), (1, 2, "Little"), (10 ** 30, 8)]:
            cases.append(Case("encoding", "int_to_bytes", *args))
        for args in [([],), ([1], "mid"), ([256],), (5,), ([1], "little", 1), ([255] * 10, "big", True), ([0x80], "big", True), ([True],), ((1,),), ([255, 255], "big", True), ([0x7f, 0xff], "little", True),
                     ([1, 2, 3], "big", None), ([-1],), ("ab",), (None,), ([1], 5), ([0] * 30 + [128], "little", True), ([128] + [0] * 30, "big", True), ([255] * 40, "little", False)]:
            cases.append(Case("encoding", "bytes_to_int", *args))
        n, _ = differential(self, cases)
        self.assertGreater(n, 3000)


class PathPort(unittest.TestCase):
    @unittest.skipUnless(REFERENCE_HOST, "the reference answers (json error texts, Unicode tables, case mapping) depend on the host CPython version; the YumiScript port follows CPython 3.13 / Unicode 15.1")
    def test_path_differential(self):
        rng = random.Random(SEED + 10)
        pieces = ["a", "b", "..", ".", "", "x.txt", "archive.tar.gz", ".hidden", "name.", "Привет", "файл.тхт", "é.md", "😀.png", "with space", "a.b.c", "/", "//", "///", "...", "-", "~", "a\\b", "\x00"]
        paths = ["", "/", "//", "///", ".", "..", "a", "/a", "a/", "a//b", "a/./b", "a/../b", "../a", "/../a", "//a/../..", "///a", "./a/./b/../c//d/", "a/..", "a/../..", "a/b/c/../../..", ".bashrc", "x.", "x..", "a.b/c", "a/.b", "a/.b.c/", "a/./b.txt/."]
        for _ in range(900):
            n = rng.randint(1, 6)
            paths.append(rng.choice(["", "/", "//", "///"]) + rng.choice(["/", "//"]).join(rng.choice(pieces) for _ in range(n)) + rng.choice(["", "/", "//", "/."]))
        cases = []
        for p in paths:
            for f in ("name", "parent", "suffix", "normalize"):
                cases.append(Case("path", f, p))
        for _ in range(900):
            k = rng.randint(1, 8)
            cases.append(Case("path", "join", *[rng.choice(paths) for _ in range(k)]))
        cases += [Case("path", "join", "a", "b", "c", "d", "e", "f", "g", "h"), Case("path", "join", "a", ""), Case("path", "join", "", "b"), Case("path", "join", "a/", "/b", "c")]
        for j in [5, None, 1.5, True, ["a"], ("a",), {"a": 1}, frozenset()]:
            for f in ("name", "parent", "suffix", "normalize"):
                cases.append(Case("path", f, j))
            cases += [Case("path", "join", j), Case("path", "join", "a", j), Case("path", "join", "a", "b", j), Case("path", "join", j, "a"), Case("path", "join", "a", j, 5)]
        n, _ = differential(self, cases)
        self.assertGreater(n, 4000)


class SmallModulesPort(unittest.TestCase):
    def test_regex_and_validation_matches_differential(self):
        """std.regex (matches, find, groups, replace, escape) and std.validation.matches: a slice of the corpus of tests/test_std_regex.py
        (the full corpus, 760 patterns, is run by that file)."""
        import test_std_regex as regex_corpus
        good, bad = regex_corpus.corpus()
        cases = []
        for n, p in enumerate(good[:150] + bad[:70]):
            for t in regex_corpus.INPUTS[:4]:
                cases.append(Case("regex", "matches", p, t))
                cases.append(Case("regex", "find", p, t))
                cases.append(Case("regex", "whole", p, t))
                cases.append(Case("regex", "all", p, t))
                cases.append(Case("regex", "has", p, t))
            cases.append(Case("regex", "replace", p, regex_corpus.REPLS[n % 6], regex_corpus.INPUTS[4]))
            cases.append(Case("validation", "matches", p, regex_corpus.INPUTS[n % 4]))
            cases.append(Case("regex", "groups", p, regex_corpus.INPUTS[n % 9]))
        for p in ("(?P<year>\\d+)-(?P<month>\\d+)", "(?P<a>a)|(?P<b>b)", "(a)|(b)", "(?P<x>)", "a"):
            for t in ("2026-12 and 2027-01", "abba", "", "é"):
                cases.append(Case("regex", "groups", p, t))
        for t in ["a.b c-_\n é#&~", "", "[]{}()*+?.\\^$|", 5, None]:
            cases.append(Case("regex", "escape", t))
        for t in [5, None, ["a"]]:
            cases.append(Case("validation", "matches", "a", t))
            cases.append(Case("validation", "matches", t, "a"))
        # answers that changed in CPython 3.14 itself (see test_std_regex.host_diverges)
        cases = [c for c in cases if not (c.module in ("regex", "validation") and c.fn in ("matches", "find", "whole", "all", "has", "replace", "groups")
                                          and regex_corpus.host_diverges(({"groups": "find", "all": "find", "has": "find", "whole": "matches"}.get(c.fn, c.fn), c.args)))]
        n, _ = differential(self, cases)
        self.assertGreater(n, 1500)

    def test_cli_testing_errors_validation_differential(self):
        rng = random.Random(SEED + 11)
        nan = float("nan")
        cases = []
        words = ["--a=1", "--b", "x", "--", "--c", "-d", "-", "--=x", "--k=v=w", "---a", "--a", "--ключ=значение", "--e=", "--😀", "", "положительный", "--a=2", "--=", "--x y=z w"]
        for _ in range(500):
            cases.append(Case("cli", "parse", [rng.choice(words) for _ in range(rng.randint(0, 8))]))
        cases += [Case("cli", "parse", t) for t in [("--a", "b"), "ab", "--", {"--a": 1}, frozenset(["--x"]), (), [], {}, ["--a=1", "--a=2"], ["--"], ["--", "--"], ["--x", "--", "--x"], [1], ["--a", 1], ["a", None], 5, None, True, 1.5]]
        conditions = [0, 1, -1, 0.0, nan, 1.5, "", "a", [], [0], {}, {"a": 1}, (), (0,), frozenset(), frozenset([0]), None, True, False]
        messages = ["boom", "", "é\n\t'\"", 5, None, [1, "a"], {"a": (1, 2)}, 1.5, True, (1,), (), frozenset(), "x" * 40, [None, [True, 2.5, "ё", {"k": "v'"}]], ["\x00", " ", "😀", "\x7f", "​"]]
        for c in conditions:
            cases.append(Case("testing", "require", c))
            for m in messages:
                cases.append(Case("testing", "require", c, m))
            cases.append(Case("testing", "require", c, message="by name"))
        values = [0, 1, 1.0, True, False, 0.0, -0.0, nan, "a", "", [1], (1,), [1.0], {"a": 1, "b": 2}, {"b": 2, "a": 1}, {"a": 1}, None, frozenset([1]), frozenset([1.0]), [[1]], [[1.0]], "é", "é", "é"]
        for a in values:
            for b in values:
                cases.append(Case("testing", "equal", a, b))
        for m in messages:
            cases.append(Case("errors", "fail", m))
            cases.append(Case("errors", "make", "code", m))
            cases.append(Case("errors", "make", m, "message"))
        cases += [Case("errors", "make", "a", "b"), Case("errors", "make", "", ""), Case("errors", "make", "é", "😀")]
        ranged = [0, 1, 5, 10, -3, 2.5, 5.0, nan, "a", "b", "c", "é", [1], [0], [2], None, True, False, 10 ** 30]
        for _ in range(900):
            cases.append(Case("validation", "in_range", rng.choice(ranged), rng.choice(ranged), rng.choice(ranged)))
        for t in ["abc", "é1", "1a", "", "a b", "·", "a·", "℘", "á", "_", "__x__", "Привет", "привет_мир2", "😀", "a😀", "٠", "a٠", "ǅ", "ᾳ", "x-y", "a.b", "℘", "℮", "゛", "a゛", "︳", "a︳", "ᢅ", "aᢅ", "\U00010000", "\U0001d7ce", "a\U0001d7ce"] + [random_text(rng, 6) for _ in range(300)]:
            cases.append(Case("validation", "identifier", t))
        for j in [5, None, 1.5, True, ["a"], ("a",), {"a": 1}, frozenset()]:
            cases.append(Case("validation", "identifier", j))
        n, _ = differential(self, cases)
        self.assertGreater(n, 2500)

    @unittest.skipUnless(REFERENCE_HOST, "the reference answers (json error texts, Unicode tables, case mapping) depend on the host CPython version; the YumiScript port follows CPython 3.13 / Unicode 15.1")
    def test_identifier_every_code_point(self):
        """validation.identifier on every single code point, as a first and as a following character."""
        ref = get_module("validation")["identifier"]
        want = []
        for cp in range(0x110000):
            if 0xD800 <= cp <= 0xDFFF:
                continue
            c = chr(cp)
            a, b = ref(c), ref("a" + c)
            if a or b:
                want.append(f"{cp} {int(a)}{int(b)}")
        with tempfile.TemporaryDirectory(prefix="stdm-") as tmp:
            src = import_line(tmp, "validation", "v") + r'''
var cp = 0
while cp <= 1114111 {
    if cp < 55296 or cp > 57343 {
        let c = chr(cp)
        let a = v.identifier(c)
        let b = v.identifier("a" + c)
        if a or b {
            var x = "0"
            var y = "0"
            if a { x = "1" }
            if b { y = "1" }
            print(str(cp) + " " + x + y)
        }
    }
    cp = cp + 1
}
'''
            path = Path(tmp) / "main.yus"
            path.write_text(src, encoding="utf-8")
            done = subprocess.run([str(binary()), "run", str(path), "--max-steps", MAX_STEPS], capture_output=True, env={}, timeout=3000)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-1500:])
        self.assertEqual(done.stdout.decode("utf-8").split("\n")[:-1], want)

    def test_cli_args_and_program_forward_the_runtime_values(self):
        """cli.args / cli.program are primitive-backed: with arguments after `--` they return what the runtime knows, as the
        reference returns what set_program recorded; parse of those arguments is the pure part."""
        from yumiscript_core import stdlib
        stdlib.set_program("prog.yus", ["a", "--b=1", "--", "c"])
        ref = get_module("cli")
        self.assertEqual(ref["args"](), ["a", "--b=1", "--", "c"])
        with tempfile.TemporaryDirectory(prefix="stdm-") as tmp:
            src = import_line(tmp, "cli", "c") + HARNESS + '''
import std.cli as native_cli
print("ARGS " + show(c.args()))
print("SAME " + show(c.args() == native_cli.args() and c.program() == native_cli.program()))
print("PARSED " + show(c.parse(c.args())))
print("PROGRAM " + show(c.program() != null))
'''
            path = Path(tmp) / "main.yus"
            path.write_text(src, encoding="utf-8")
            done = subprocess.run([str(binary()), "run", str(path), "--", "a", "--b=1", "--", "c"], capture_output=True, env={}, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        lines = done.stdout.decode("utf-8").splitlines()
        self.assertEqual(lines[0], "ARGS " + show(["a", "--b=1", "--", "c"]))
        self.assertEqual(lines[1], "SAME True")
        self.assertEqual(lines[2], "PARSED " + show(ref["parse"](["a", "--b=1", "--", "c"])))
        self.assertEqual(lines[3], "PROGRAM True")

    def test_logging_format_matches_the_reference_line_and_write_uses_stdout(self):
        """The reference writes the line to STDERR; the port can only reach STDOUT (no stderr primitive): same line, other stream."""
        import io
        import contextlib
        ref = get_module("logging")["write"]
        cases = [("info", "hello"), ("debug", "Привет 😀"), ("warning", 5), ("error", [1, "a", None]), ("info", ""), ("info", 'q"\\\n'), ("error", {"a": 1.5}), ("info", None)]
        want = []
        for level, text in cases:
            buffer = io.StringIO()
            with contextlib.redirect_stderr(buffer):
                ref(level, text)
            want.append(buffer.getvalue().rstrip("\n"))
        with tempfile.TemporaryDirectory(prefix="stdm-") as tmp:
            src = import_line(tmp, "logging", "l") + "".join(f"l.write({lit(a)}, {lit(b)})\n" for a, b in cases)
            src += 'try { l.write("loud", "x") } catch e { print("ERR " + e) }\n'
            src += 'try { l.write(5, "x") } catch e { print("ERR " + e) }\n'
            path = Path(tmp) / "main.yus"
            path.write_text(src, encoding="utf-8")
            done = subprocess.run([str(binary()), "run", str(path), "--max-steps", MAX_STEPS], capture_output=True, env={}, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        lines = done.stdout.decode("utf-8").split("\n")[:-1]
        self.assertEqual(lines[:len(cases)], want)
        self.assertEqual(done.stderr, b"")                 # nothing on stderr: that is the documented difference
        for label, bad in (("loud", "x"), (5, "x")):
            try:
                ref(label, bad)
            except Exception as error:
                pass
        self.assertEqual(lines[len(cases):], ["ERR std.logging.write: unknown log level"] * 2)


# ================================================================= performance sanity (measured, not claimed)

def median_of(values):
    return statistics.median(values)


def python_time(fn, repeats=5):
    times, result = [], None
    for _ in range(repeats):
        started = time.perf_counter()
        result = fn()
        times.append(time.perf_counter() - started)
    return median_of(times), result


class PerformanceSanity(unittest.TestCase):
    """Times the YumiScript port (on the Rust VM), the runtime's own Rust builtin where there is one, and the Python
    reference (CPython, C-accelerated json/sorted/str methods) on larger inputs: 5 repeats, median.  The table is printed;
    the assertions only check that the results are identical -- no speed claim is made or asserted."""

    @classmethod
    def setUpClass(cls):
        cls.rows = []

    def test_performance_table(self):
        rng = random.Random(SEED + 12)
        ref = {name: get_module(name) for name in ("json", "string", "collections", "encoding", "path")}
        # ---- inputs (~1 MB of JSON, ~1 MB of text, 100k numbers)
        def doc_value(depth=0):
            r = rng.random()
            if depth > 4 or r < 0.5:
                return rng.choice([rng.randint(-10 ** 6, 10 ** 6), round(rng.random() * 1000, 3), f"str{rng.randint(0, 10 ** 6)} Жж text", True, None, "plain ascii text here \"quoted\"\n"])
            if r < 0.75:
                return [doc_value(depth + 1) for _ in range(rng.randint(1, 8))]
            return {f"key{i}": doc_value(depth + 1) for i in range(rng.randint(1, 8))}
        document = []
        while len(ref["json"]["encode"](document)) < 1_000_000:
            document.append(doc_value())
        json_text = ref["json"]["encode"](document)
        words = ["hello", "world", "Привет", "мир", "YumiScript", "straße", "ΑΣ", "data", "x"]
        text = " ".join(rng.choice(words) for _ in range(160_000))
        padded = "  \t" + text[:200_000] + " \n "
        numbers = [rng.randint(-10 ** 9, 10 ** 9) for _ in range(100_000)]
        strings = [f"{rng.randint(0, 10 ** 7):07d}{rng.choice('abcЖ')}" for _ in range(20_000)]
        blob = [rng.randint(0, 255) for _ in range(300_000)]
        b64 = ref["encoding"]["base64"](blob)
        paths = ["/".join(rng.choice(["a", "..", ".", "b", "", "cc"]) for _ in range(8)) for _ in range(20_000)]
        utf = list(text[:400_000].encode("utf-8"))
        # ---- operations: name -> (python callable, yumiscript expression list of [label, expression])
        ops = [
            ("json.parse (1 MB)", lambda: ref["json"]["parse"](json_text), "M.json.parse(json_text)", "N.json.parse(json_text)"),
            ("json.encode (1 MB)", lambda: ref["json"]["encode"](document), "M.json.encode(doc)", "N.json.encode(doc)"),
            ("string.upper (1 MB)", lambda: ref["string"]["upper"](text), "M.string.upper(text)", "N.string.upper(text)"),
            ("string.lower (1 MB)", lambda: ref["string"]["lower"](text), "M.string.lower(text)", "N.string.lower(text)"),
            ("string.split whitespace (1 MB)", lambda: ref["string"]["split"](text), "M.string.split(text)", "N.string.split(text)"),
            ("string.split ' ' (1 MB)", lambda: ref["string"]["split"](text, " "), "M.string.split(text, \" \")", "N.string.split(text, \" \")"),
            ("string.replace (1 MB)", lambda: ref["string"]["replace"](text, "o", "00"), "M.string.replace(text, \"o\", \"00\")", "N.string.replace(text, \"o\", \"00\")"),
            ("string.trim (200 KB)", lambda: ref["string"]["trim"](padded), "M.string.trim(padded)", "N.string.trim(padded)"),
            ("string.join (160k words)", lambda: ref["string"]["join"](",", ref["string"]["split"](text)), "M.string.join(\",\", words)", "N.string.join(\",\", words)"),
            ("collections.sorted (100k ints)", lambda: ref["collections"]["sorted"](numbers), "M.collections.sorted(numbers)", "N.collections.sorted(numbers)"),
            ("collections.sorted (20k strings)", lambda: ref["collections"]["sorted"](strings), "M.collections.sorted(strings)", "N.collections.sorted(strings)"),
            ("collections.unique (100k ints)", lambda: ref["collections"]["unique"](numbers), "M.collections.unique(numbers)", "N.collections.unique(numbers)"),
            ("encoding.base64 (300 KB)", lambda: ref["encoding"]["base64"](blob), "M.encoding.base64(blob)", None),
            ("encoding.unbase64 (400 KB text)", lambda: ref["encoding"]["unbase64"](b64), "M.encoding.unbase64(b64)", "N.encoding.unbase64(b64)"),
            ("encoding.utf8 (400 KB)", lambda: ref["encoding"]["utf8"](text[:400_000]), "M.encoding.utf8(text400)", "N.encoding.utf8(text400)"),
            ("encoding.text (400 KB)", lambda: ref["encoding"]["text"](utf), "M.encoding.text(utf)", "N.encoding.text(utf)"),
            ("path.normalize (20k paths)", lambda: [ref["path"]["normalize"](p) for p in paths], "M.path.normalize(p)", None),
        ]
        with tempfile.TemporaryDirectory(prefix="stdm-perf-") as tmp:
            tmp = Path(tmp)
            (tmp / "doc.json").write_text(json_text, encoding="utf-8")
            (tmp / "text.txt").write_text(text, encoding="utf-8")
            (tmp / "padded.txt").write_text(padded, encoding="utf-8")
            (tmp / "b64.txt").write_text(b64, encoding="utf-8")
            (tmp / "numbers.json").write_text(json.dumps(numbers), encoding="utf-8")
            (tmp / "strings.json").write_text(json.dumps(strings, ensure_ascii=False), encoding="utf-8")
            (tmp / "blob.json").write_text(json.dumps(blob), encoding="utf-8")
            (tmp / "paths.json").write_text(json.dumps(paths), encoding="utf-8")
            (tmp / "utf.json").write_text(json.dumps(utf), encoding="utf-8")
            imports = "".join(import_line(tmp, m, "m_" + m) for m in ("json", "string", "collections", "encoding", "path"))
            lines = [imports, '''
import std.files as files
import std.time as time
import std.json as native_json
import std.string as native_string
import std.collections as native_collections
import std.encoding as native_encoding
fn median(xs) {
    var ys = xs
    var i = 1
    while i < len(ys) {
        var j = i
        while j > 0 and ys[j - 1] > ys[j] {
            let t = ys[j]
            ys[j] = ys[j - 1]
            ys[j - 1] = t
            j = j - 1
        }
        i = i + 1
    }
    return ys[int(len(ys) / 2)]
}
fn bench(label, f) {
    var times = []
    var result = null
    for k in range(5) {
        let t0 = time.monotonic()
        result = f()
        times = append(times, time.monotonic() - t0)
    }
    print("T " + label + " " + str(median(times)))
    return result
}
fn emit(label, value) { files.write_text("OUT_" + label + ".json", native_json.encode(value)) }
let json_text = files.read_text("doc.json")
let text = files.read_text("text.txt")
let padded = files.read_text("padded.txt")
let b64 = files.read_text("b64.txt")
let numbers = native_json.parse(files.read_text("numbers.json"))
let strings = native_json.parse(files.read_text("strings.json"))
let blob = native_json.parse(files.read_text("blob.json"))
let paths = native_json.parse(files.read_text("paths.json"))
let utf = native_json.parse(files.read_text("utf.json"))
let doc = native_json.parse(json_text)
let text400 = m_string.slice(text, 0, 400000)
let words = native_string.split(text)
let M = {"json": m_json, "string": m_string, "collections": m_collections, "encoding": m_encoding, "path": m_path}
let N = {"json": native_json, "string": native_string, "collections": native_collections, "encoding": native_encoding}
''']
            names = []
            for i, (label, _, mexpr, nexpr) in enumerate(ops):
                names.append(label)
                # a module alias is a value: M.json is not valid, so rewrite M.mod.fn(...) to m_mod.fn(...)
                mcall = re.sub(r"\bM\.(\w+)\.", r"m_\1.", mexpr)
                if label.startswith("path.normalize"):
                    lines.append("fn run_paths() {\n    var out = []\n    for p in paths { out = append(out, m_path.normalize(p)) }\n    return out\n}\n")
                    lines.append(f'let _r{i} = bench("M {label}", run_paths)\n')
                else:
                    lines.append(f'let _r{i} = bench("M {label}", fn() => {mcall})\n')
                lines.append(f'emit("M{i}", _r{i})\n')
                if nexpr:
                    ncall = re.sub(r"\bN\.(\w+)\.", r"native_\1.", nexpr)
                    lines.append(f'let _n{i} = bench("N {label}", fn() => {ncall})\n')
            src = "".join(lines)
            (tmp / "main.yus").write_text(src, encoding="utf-8")
            started = time.perf_counter()
            done = subprocess.run([str(binary()), "run", str(tmp / "main.yus"), "--max-steps", MAX_STEPS], capture_output=True, env={}, timeout=3000, cwd=tmp)
            wall = time.perf_counter() - started
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-3000:])
            timings = {}
            for line in done.stdout.decode("utf-8").splitlines():
                if line.startswith("T "):
                    kind, rest = line[2], line[4:]
                    label, _, value = rest.rpartition(" ")
                    timings[(kind, label)] = float(value)
            # ---- correctness: the YumiScript result equals the reference result
            for i, (label, pyfn, _, _) in enumerate(ops):
                py_seconds, py_result = python_time(pyfn)
                got = json.loads((tmp / f"OUT_M{i}.json").read_text(encoding="utf-8"))
                if label.startswith("json.parse"):
                    self.assertEqual(got, py_result)
                elif label.startswith("string.split") or label.startswith("collections") or label.startswith("encoding") or label.startswith("path") or label.startswith("json.encode") or label.startswith("string"):
                    self.assertEqual(got, py_result, label)
                self.__class__.rows.append((label, py_seconds, timings.get(("N", label)), timings[("M", label)]))
        self.print_table(wall)

    @classmethod
    def print_table(cls, wall):
        lines = ["", f"[performance] {platform.platform()}, {os.cpu_count()} vCPU (shared), Python {platform.python_version()}, Rust VM {binary()}",
                 f"[performance] 5 repeats, median seconds; one YumiScript process ran everything in {wall:.1f}s wall (empty environment)",
                 "| operation | Python reference | Rust runtime builtin | YumiScript port | port / Python |", "|---|---|---|---|---|"]
        for label, py_s, native_s, yumiscript_s in cls.rows:
            lines.append(f"| {label} | {py_s * 1000:.2f} ms | " + (f"{native_s * 1000:.2f} ms" if native_s is not None else "n/a") + f" | {yumiscript_s * 1000:.1f} ms | {yumiscript_s / py_s:.0f}x slower |")
        print("\n".join(lines), file=sys.stderr)


def ini_text(rng):
    lines = []
    sections = ["a", "b", "Секция", "sec tion", "x.y", "DEFAULT", "with]bracket", " pad ", "😀"]
    keys = ["k", "key", "Key", "KEY", "ключ", "a b", "url", "x.y", "é"]
    values = ["v", "", "1", "value with spaces", "x = y", "a:b", "значение", "😀", "\"quoted\"", "v ; not a comment", "v # nor this", "=", ":", "tab\tinside", "trailing  "]
    if rng.random() < 0.85:
        lines.append("[" + rng.choice(["a", "b", "Секция", "sec tion", "DEFAULT"]) + "]")
    for _ in range(rng.randint(0, 14)):
        r = rng.random()
        if r < 0.12:
            lines.append("[" + rng.choice(sections) + "]" + rng.choice(["", "", "", " ", " trailing", "]"]))
        elif r < 0.55:
            ind = rng.choice(["", "", "", " ", "  ", "\t"])
            lines.append(ind + rng.choice(keys) + rng.choice(["=", " = ", ":", " : ", "  =", "=  ", ":="]) + rng.choice(values))
        elif r < 0.7:
            lines.append(rng.choice(["  ", "   ", "\t", " "]) + rng.choice(values + ["more", "#not", ";x"]))
        elif r < 0.78:
            lines.append(rng.choice(["", " ", "\t", "   "]))
        elif r < 0.88:
            lines.append(rng.choice(["", " ", "  "]) + rng.choice(["#", ";"]) + " comment " + rng.choice(["", "k=v", "[s]"]))
        elif r < 0.9:
            lines.append(rng.choice(["novalue", "[unclosed", "[]", "[", "]", "= x", ": y", "plain text"]))
        else:
            lines.append(rng.choice([" k=1", "k=1\x0b", "\x0c", "[a]\r"]))
    ends = rng.choice(["\n", "\r\n", "\n"])
    text = ends.join(lines)
    if rng.random() < 0.6:
        text += "\n"
    return text


class ConfigPort(unittest.TestCase):
    def test_config_differential(self):
        rng = random.Random(SEED + 13)
        texts = ["", "[a]\nk=v", "[a]\nk = v\n  cont\n\n  more\n\nz: 1", "k=v", "\n# c\n[a]\n", "[a]\n[a]\n", "[a]\nk=1\nk=2", "[a]\nnovalue", "[a]\n=x",
                 "[DEFAULT]\nd=1\n[a]\nk=2\n[b]\nd=3", "[DEFAULT]\nd=1\n[DEFAULT]\ne=2\n[a]", "[DEFAULT]\nd=1\n[DEFAULT]\nd=2", "[a]b]\nk=1", "[a] trailing\nk=1", "[]\nk=1", "[]]\nk=1",
                 "[a\nk=1", "[a]\nK=1\nk=2", "[a]\nk=\n  x\n", "[a]\nk=v\r\nj=2\r\n", "[ a b ]\n  k  :  v  \n", "[a]\nk=v\n  c1\n \n  c2\n#c\n  c3\n", "[a]\n k=1\nj=2\n  l=3",
                 "[a]\nk=1\n[b]\n  x=2", "[a]\n[b]\n", "[a]\nx=1\ny\nz\n", "﻿[a]\nk=1", "[a]\nk=é\n[ё]\nя=ю", "[a]\nk=1\n[a]\nj=2", "[a]\nk=v\n\n\n  tail\n\n\n", "[a]\nk==v\nj=:v\nq:=x",
                 "[a]\n= x\n: y", "\x0c[a]\nk=1", "[a]\nk=1\x0b\n", "[a]\n k=1\n", "a\n[b]", "[b]\n[a]\nz=1\nA=2", "[a]\nk=v\n \t\n  c", "[a]\nk=1\n  ;c\n  d"]
        texts += [ini_text(rng) for _ in range(3000)]
        cases = [Case("config", "parse", t) for t in texts]
        cases += [Case("config", "parse", j) for j in [None, 5, [1], True, 1.5, ("a",), {"a": 1}, frozenset()]]
        n, _ = differential(self, cases)
        self.assertGreater(n, 1500)

    def test_config_load(self):
        ref = get_module("config")["load"]
        with tempfile.TemporaryDirectory(prefix="stdm-") as tmp:
            good = Path(tmp) / "good.ini"
            good.write_text("[server]\nhost = example.org\nport: 8080\n[DEFAULT]\nmode = x\n", encoding="utf-8")
            bad = Path(tmp) / "bad.ini"
            bad.write_text("[a]\n[a]\n", encoding="utf-8")
            missing = Path(tmp) / "missing.ini"
            src = import_line(tmp, "config", "c") + HARNESS + f'''
try {{ print("OK " + show(c.load("{good}"))) }} catch err {{ print("ERR " + h_flat(err)) }}
try {{ print("OK " + show(c.load("{bad}"))) }} catch err {{ print("ERR " + h_flat(err)) }}
try {{ print("OK " + show(c.load("{missing}"))) }} catch err {{ print("ERR " + h_flat(err)) }}
'''
            path = Path(tmp) / "main.yus"
            path.write_text(src, encoding="utf-8")
            done = subprocess.run([str(binary()), "run", str(path)], capture_output=True, env={}, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
            lines = done.stdout.decode("utf-8").splitlines()
            self.assertEqual(lines[0], "OK " + show(ref(str(good))))
            with self.assertRaises(ValueError) as bad_error:
                ref(str(bad))
            self.assertEqual(lines[1], "ERR " + str(bad_error.exception).replace("\n", "\\n"))
            # a missing file fails on both sides; the texts differ (Python's OSError text vs the runtime's): only the prefix is common
            self.assertTrue(lines[2].startswith("ERR std.config.load: "), lines[2])
            with self.assertRaises(ValueError) as caught:
                ref(str(missing))
            self.assertTrue(str(caught.exception).startswith("std.config.load: "))


# ================================================================= documentation and coverage consistency

# modules written for the native profile: their names are compared with the reference by tests/test_native_<module>.py (differential, including error inputs)
# instead of Cases of the YumiScript VM (listed in TESTING.md)
NATIVE_TESTED_MODULES = {"tasks", "decimal", "datetime", "random", "compression", "network", "statistics", "config", "xml"}


class CoverageAndDocs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.coverage = coverage
        cls.rows = coverage.build()

    def test_every_claimed_name_exists_on_the_runtime(self):
        """coverage.py --verify: load every module on the Rust VM and look up every exported name."""
        self.assertEqual(self.coverage.verify(self.rows), [])

    def test_readme_embeds_the_current_coverage_table(self):
        table = self.coverage.markdown(self.rows)
        readme = (STD / "README.md").read_text(encoding="utf-8")
        self.assertIn(table, readme, "selfhost/std/README.md is out of date: paste the output of `python3 selfhost/std/coverage.py`")

    def test_ported_names_match_the_reference_signature_set(self):
        """Every reference name of a module that has a file is either exported here or listed as NOT PORTED with a reason."""
        for row in self.rows:
            if not row["file"]:
                continue
            for name in row["missing"]:
                self.assertIn((row["module"], name), self.coverage.NOT_PORTED_REASON, f"std.{row['module']}.{name} is neither ported nor explained")
            for name in row["extra"]:
                self.assertIn((row["module"], name), {("database", "notify"), ("database", "listen"), ("database", "next_notification"), ("database", "unlisten"), ("database", "close_listener"), ("database", "copy_from"), ("database", "copy_to"), ("database", "rename"), ("database", "drop"), ("database", "change"), ("database", "step"), ("database", "columns"), ("database", "tables")}, f"unexpected extra export std.{row['module']}.{name}")

    def test_every_ported_name_has_a_differential_case(self):
        """Static check on this file: each ported function appears as the function of at least one Case(...) of its module."""
        import ast
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        covered = set()
        for function in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef,))]:
            strings = {n.value for n in ast.walk(function) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            for call in [n for n in ast.walk(function) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "Case"]:
                if len(call.args) < 2 or not isinstance(call.args[0], ast.Constant):
                    continue
                module = call.args[0].value
                if isinstance(call.args[1], ast.Constant):
                    covered.add((module, call.args[1].value))
                elif isinstance(call.args[1], ast.Name):          # `for f in ("a", "b"): Case(m, f, ...)`
                    covered.update((module, s) for s in strings)
        missing = []
        for row in self.rows:
            for name in row["ported"] + row["backed"] + row["partial"]:
                if (row["module"], name) not in covered and row["module"] not in NATIVE_TESTED_MODULES and (row["module"], name) not in {("sqlite", "backup"), ("cli", "args"), ("cli", "program"), ("logging", "write"), ("config", "load"), ("math", "pi"), ("math", "e"),
                                                                                                                       ("sqlite", "execute"), ("sqlite", "query"), ("sqlite", "transaction"),
                    ("database", "open"), ("database", "close"), ("database", "kind"), ("database", "query"), ("database", "execute"), ("database", "transaction"), ("database", "atomic"), ("database", "find"), ("database", "get"), ("database", "count"), ("database", "insert"), ("database", "update"), ("database", "delete"),
                    ("database", "blob"), ("database", "model"), ("database", "save"), ("database", "load"), ("database", "all"), ("database", "remove"), ("database", "migrate"), ("database", "rollback"), ("database", "schema_version"), ("database", "migration_status"), ("database", "backup"), ("database", "restore"),
                    ("database", "any_of"), ("database", "none_of"), ("database", "is_not"), ("database", "more"), ("database", "less"), ("database", "at_least"), ("database", "at_most"), ("database", "like"), ("database", "ilike"),
                    ("database", "has"), ("database", "same"), ("database", "search"), ("database", "either"), ("database", "page"), ("database", "add"), ("database", "totals"), ("database", "linked"),  # tests/test_database_words.py, beside the reference
                                                                                                                       ("http", "request"), ("http", "json"), ("http", "quote"), ("http", "unquote"), ("http", "join"),
                                                                                                                       ("threading", "map"), ("async", "gather")}:  # sqlite, http, database: need std.net / the helper process, tests/test_native_sqlite.py, tests/test_native_http.py (http.join against urljoin: tests/apps/test_std_html_archive_chart.py), tests/test_native_database*.py (the whole database set is compared with the reference there); threading.map and async.gather take functions (a Case holds data only), tests/test_native_threading.py
                    missing.append(f"std.{row['module']}.{name}")
        self.assertEqual(missing, [])
