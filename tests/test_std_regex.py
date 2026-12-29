"""Differential tests of std.regex written in YumiScript (selfhost/std/regex.yus) against Python's `re` through the reference
module (yumiscript_core.stdlib: regex.matches / find / replace / escape, errors wrapped as "std.regex.NAME: ...").

A generated corpus (hand-written patterns, error patterns and patterns drawn from a small grammar, seed fixed below) is run
with several inputs per pattern; every call is compared exactly: the value, or the text of the error.  The YumiScript side
runs on the Rust VM (`yumiscript run`, EMPTY environment: no Python available to it); many cases go into one process.

The same program text is reused by tests/test_native_regex.py (native compiler) and, when asked, by the YumiScript VM.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_std_regex
"""
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# The machine of std.regex stands in the native runtime since 2026-12-25, which the Rust VM does not have.  The VMs run the machine as it was written in YumiScript: the model that
# tests/test_regex_machine.py compares the new one with, 50 000 random pairs; tests/test_native_regex.py runs this corpus on the new one.
MODEL = ROOT / "tests" / "fixtures" / "regex_model.yus"

from yumiscript_core.stdlib import get_module  # noqa: E402

SEED = 20261206
MAX_STEPS = "4000000000"
REF = get_module("regex")


def binary():
    given = os.environ.get("YUMI_BIN")
    if given:
        return Path(given)
    return ROOT / "native_runtime" / "target" / "release" / "yumiscript"


def lit(v):
    """YumiScript source text of a str / int / bool / None / list value"""
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return 'float("%r")' % v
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
    raise TypeError(type(v).__name__)


# ---------------------------------------------------------------------------------------------------------- the corpus
INPUTS = ["", "a", "abc", "aab", "abcabc", "a b\nc", "ABC aBc", "123abc_ 45", "é à Ж٣", "aaaa", "ab12 cd34\nef\n", "xyzzy", "a.b*c", "b\n", "\n\n"]

HAND = [
    "a", "abc", "a|b", "a|ab", "ab|a", "(a|ab)(c|bcd)", "a*", "a+", "a?", "a*?", "a+?", "a??", "a{2}", "a{2,}", "a{,2}", "a{1,3}", "a{1,3}?",
    "a{0}", "a{,}", "a{", "a{x}", "a{1", "a{1,", "x{2,3}y", ".", ".*", ".+?", "(.)(.)", "^a", "a$", "^$", "^", "$", "\\Aa", "a\\Z", "a$\\n?",
    "\\d+", "\\D+", "\\w+", "\\W+", "\\s+", "\\S+", "\\bab", "ab\\b", "\\Bb", "\\b", "\\B", "[abc]", "[^abc]", "[a-c]+", "[^a-c]+", "[a-]", "[-a]", "[]a]",
    "[^]a]", "[\\d_]+", "[\\w.]+", "[\\s\\S]+", "[a\\-z]+", "[\\]]", "[\\\\]", "[.]", "[*+?]", "[a-cx-z]+", "[\\n]", "(a)", "(a)(b)(c)", "(?:a)(b)",
    "(?P<x>a)(?P=x)", "(a)\\1", "(a)\\1+", "(a*)\\1", "(\\w)\\1", "(a)|(b)", "((a)|(b))+", "(a*)*", "(a*)+", "(a|b)*c", "(a+)+b", "(?=a)a", "(?!b)a",
    "a(?=b)", "a(?!b)", "(?<=a)b", "(?<!a)b", "(?<=ab)c", "(?<=a|b)c", "(?<![a-c])d", "(?i)abc", "(?i)[a-c]+", "(?i:a)b", "a(?i:b)c", "(?s).", "(?s)a.b", "(?m)^a",
    "(?m)a$", "(?m)^$", "(?im)^a$", "(?-i:a)", "(?i)(?-i:a)b", "(?i)é", "(?i)Ж+", "\\x41", "\\u0041", "\\U00000041", "\\101", "\\0", "\\n", "\\t", "\\.",
    "\\(", "\\\\", "\\/", "\\-", "(?#comment)a", "a(?#c)b", "(?:)", "()", "(|a)", "(a|)", "|", "a||b", "(?>a+)b", "a*+b", "a++a", "a?+b", "(a)(?:b|c)+",
    "(?P<n>a)|(?P<m>b)", "\\d{2,3}", "\\w{2}\\s\\w{2}", "[a-z]+@[a-z]+\\.com", "^\\s*$", "^(\\d+)-(\\d+)$", "(\\d+)(?:px|em)", "(?:ab)+", "(?:ab){2}", "(ab){2,3}?",
    "\\b\\w+\\b", "\\w+(?=\\s)", "(?<=\\s)\\w+", "\\bcd\\d+", "[^\\n]+", "[\\x41-\\x43]+", "[\\u0430-\\u044f]+", "é+", "[é-ü]", "\\W*", "x*", "x*?", "(x)*", "(x)*?",
    "(a?)*", "(a|b?)*", "(?:a?)+?b", ".{2}", ".{0,2}x", "a.*c", "a.*?c", "a[^c]*c", "(?:a|b)+?c", "(a|b){2}", "(a)?b", "(a)??b", "((a)b)?", "(a)(?:(b)|c)",
    "^(?:a|b)*$", "^a|b$", "(^a)|(b$)", "a\\Z|b", "\\Ab|a", "(?<=^)a", "(?<=\\b)a", "(?=\\w)\\d", "(?=(a))\\1", "(?!(a))b", "(?:(?=(a)))a", "((?=a)a)+",
    "(a)?(?(1)b|c)", "(a)?(?(1)b)", "(a)?b(?(1)c|d)", "(?P<n>a)?(?(n)b|c)", "(?(1)a|b)(x)", "(x)?(?(1)(y)|(z))", "(a)|b(?(1)c|d)", "(<)?\\w+(?(1)>)", "(\\()?\\d+(?(1)\\))",
    "^(?:(a)|b)(?(1)c|d)$", "((a)|b)(?(2)x|y)", "(a)?(?(1)b|c)*", "(a)?(?(1)b|c)+?d", "(a)?(?(1)|c)", "(a)?(?(1)b|)", "(a)?(?(1)|)", "(?i)(a)?(?(1)b|c)", "(a)?(?(1)(?=b)|c)b?",
    "(a)?(?(1)(?<=a)|c)", "(a(?(1)b|c))", "(a)*(?(1)b|c)", "(?:(a)|(b))+(?(2)x|y)", "(a)?(?(1)(a)?(?(2)b|c)|d)",
    "(?a)\\w+", "(?a)\\W+", "(?a)\\d+", "(?a)\\D+", "(?a)\\s+", "(?a)\\S+", "(?a)\\bab", "(?a)ab\\b", "(?a)\\b", "(?a)\\B", "(?a)[\\w]+", "(?a)[^\\W]+", "(?a)[\\d_]+",
    "(?a)[\\s]+", "(?a)[\\S]+", "(?a)[^\\d]+", "(?a:\\w+)\\w", "(?a)(?i)abc", "(?ai)[a-c]+", "(?ia)abc", "(?ai)é", "(?ai)Ж+", "(?a)é+", "(?a)[é-ü]", "(?a)[à-ÿ]+", "(?ai)[à-ÿ]+",
    "(?a)(\\w)\\1", "(?ai)(\\w)\\1", "(?a)(?i)(é)\\1", "(?a)\\w+(?-i:\\w)", "(?a-i:a)", "(?i)(?a:\\w+)", "(?a)(?<=\\w)\\w", "(?a)(?<!\\w)é", "(?a)(?=\\W)é", "(?a)\\bé", "(?a)é\\b",
    "(?a)\\w+@\\w+", "(?a)(?:\\d+)(?:\\s+)\\w+", "(?a)(?s:.)", "(?a)(?m)^\\w+$", "(?a)(?:(?u:\\w)+)", "(?u:\\w+)(?a:\\w+)",
]

ERRORS = [
    "(", "((a)", "(a", "a)", ")", "(()", "[", "[a", "[a-", "[]", "[^", "*", "+", "?", "a**", "a*+*", "a+*", "a?*", "+a", "|*", "(*)", "(?:*)", "^*", "\\b*", "$+",
    "a{2}{3}", "a{2}*", "\\", "a\\", "\\q", "\\y", "\\e", "\\z", "[\\q]", "\\8", "\\2(a)", "(a)\\2", "(\\1)", "\\x", "\\x1", "\\xg1", "\\u12", "\\U1234", "\\u123", "[z-a]",
    "[\\d-z]", "[a-\\d]", "[b-a]x", "a{2,1}", "a{5,3}?", "(?P<1>a)", "(?P<a-b>a)", "(?P<>a)", "(?P<n", "(?P<n>a)(?P<n>b)", "(?P=x)", "(?P=", "(?P>a)", "(?Pa)", "(?<a>b)", "(?<",
    "(?", "(?z)", "(?#", "(?#abc", "(?i", "(?i:a", "(?-i)", "(?-)", "(?i-)", "a(?i)", "(a)(?i)", "(?i)a(?s)", "(?<=a+)b", "(?<=a*)b", "(?<=a|bc)d", "(?<!a?)b", "(?<=(a))\\1",
    "(?:", "(?=", "(?!a", "(?<=a", "(?>a", "(?L)a", "(?P<n>a)\\g<n>", "a\nb(", "a\n(b\n*", "x{99999999999}", "[\\8]", "[\\b-a]",
    "\\777", "[\\777]", "(?i)(?i)a",
    "(?a)\\w+(?-a:\\w+)", "(?au)x", "(?ua)x", "(?au:x)", "(?-a:x)", "(?a-a:x)", "(?-u:x)", "(?-a)", "(?ia-a)", "(?au-a:x)", "(?a-au:x)", "(?-ua)", "(?ai-a)", "(?a-i)", "(?a-:x)", "a(?a)", "(?:(?a)x)", "(?aL)x",
    "(?(", "(?()a)", "(?(1", "(?(1)", "(?(1)a", "(?(1)a|b|c)", "(?(2)a)", "(a)(?(2)b)", "(?(0)a)", "(?(<x>)a)", "(?(1a)b)", "(?(x)a)", "(?(n)a)(?P<n>b)", "(?(-1)a)", "(?(1)a|b|c|d)",
    "(?\\4-)", "(?\\d)", "(?\\x)", "a(?\\n)", "(?\\\\)", "(?\\é)", "(?\\", "(?;)",
]


def random_pattern(rnd, depth=0, groups=None):
    """a pattern drawn from a small grammar; `groups` counts the capturing groups opened so far (back-references use them)"""
    if groups is None:
        groups = [0]
    parts = []
    for _ in range(rnd.choice([1, 2, 2, 3, 4])):
        r = rnd.random()
        if r < 0.28:
            atom = rnd.choice(["a", "b", "c", "a", "b", "1", " ", "_", "-", "é", "A", "x"])
        elif r < 0.40:
            atom = rnd.choice(["\\d", "\\w", "\\s", "\\D", "\\W", "\\S", "."])
        elif r < 0.50:
            atom = rnd.choice(["[a-c]", "[^ab]", "[\\d_]", "[abc]", "[^\\s]", "[a-cA-C]", "[\\w-]", "[^a-c1-3]", "[ -~]"])
        elif r < 0.56:
            atom = rnd.choice(["^", "$", "\\b", "\\B", "\\A", "\\Z"])
        elif r < 0.64 and groups[0] > 0:
            atom = "\\%d" % rnd.randint(1, groups[0])
        elif depth < 3:
            kind = rnd.choice(["cap", "cap", "non", "non", "named", "la", "nla", "lb", "nlb", "alt"])
            if kind in ("cap", "named"):
                groups[0] += 1
                number = groups[0]
                inner = random_pattern(rnd, depth + 1, groups)
                atom = "(" + inner + ")" if kind == "cap" else "(?P<g%d>%s)" % (number, inner)
            elif kind == "non":
                atom = "(?:" + random_pattern(rnd, depth + 1, groups) + ")"
            elif kind == "la":
                atom = "(?=" + random_pattern(rnd, depth + 1, groups) + ")"
            elif kind == "nla":
                atom = "(?!" + random_pattern(rnd, depth + 1, groups) + ")"
            elif kind == "lb":
                atom = "(?<=" + rnd.choice(["a", "b", "ab", "\\d", "[abc]", "\\s", "a|b"]) + ")"
            elif kind == "nlb":
                atom = "(?<!" + rnd.choice(["a", "b", "ab", "\\d", "[abc]", "\\s", "a|b"]) + ")"
            else:
                atom = "(?:" + random_pattern(rnd, depth + 1, groups) + "|" + random_pattern(rnd, depth + 1, groups) + ")"
        else:
            atom = rnd.choice(["a", "b", "c"])
        if atom not in ("^", "$", "\\b", "\\B", "\\A", "\\Z") and rnd.random() < 0.45:
            q = rnd.choice(["*", "+", "?", "{2}", "{1,2}", "{0,2}", "{2,}", "*", "+", "?"])
            atom += q
            if rnd.random() < 0.25:
                atom += "?"
        parts.append(atom)
    text = "".join(parts)
    if depth == 0 and rnd.random() < 0.2:
        text += "|" + random_pattern(rnd, 1, groups)
    if depth == 0 and rnd.random() < 0.12:
        text = rnd.choice(["(?i)", "(?s)", "(?m)", "(?im)", "(?is)"]) + text
    return text


def corpus(count=420):
    """(patterns, error_patterns): list of unique patterns that Python compiles / refuses"""
    rnd = random.Random(SEED)
    good, bad = [], list(ERRORS)
    seen = set()
    for p in HAND:
        good.append(p)
        seen.add(p)
    while len(good) < count + len(HAND):
        p = random_pattern(rnd)
        if p in seen:
            continue
        seen.add(p)
        try:
            re.compile(p)
        except (re.error, OverflowError, RecursionError):
            bad.append(p)
            continue
        good.append(p)
    return good, bad


REPLS = ["<\\g<0>>", "-", "[\\1]", "\\n|", "", "x\\\\y"]


def host_diverges(case):
    """True for a call whose answer changed in CPython 3.14 itself (the reference on that host): `\\z` became a valid escape,
    `\\B` now matches an empty subject, and a non-string pattern gives another error. The module follows CPython 3.10-3.13 on
    these; they are skipped on a 3.14 host (documented in docs/stages/g.md), everything else is compared as before."""
    import sys
    if sys.version_info < (3, 14):
        return False
    op, args = case[0], case[1]
    pattern = args[0]
    if not isinstance(pattern, str):
        return True
    text = args[2] if op == "replace" else (args[1] if len(args) > 1 else None)
    return "\\z" in pattern or ("\\B" in pattern and text == "")


def cases_for(patterns, inputs=INPUTS, repls=REPLS, texts_per=None):
    """[(op, args)] : matches / find for every input, replace with a replacement chosen by position"""
    out = []
    for n, p in enumerate(patterns):
        for i, t in enumerate(inputs):
            out.append(("matches", (p, t)))
            out.append(("find", (p, t)))
        for i, t in enumerate(inputs[:6]):
            out.append(("replace", (p, repls[(n + i) % len(repls)], t)))
        out.append(("replace", (p, repls[n % len(repls)], inputs[min(4, len(inputs) - 1)], 2)))
    return out


# flag x (verbose): compared with Python's re.VERBOSE through the inline forms (the harness passes no flags argument)
VERBOSE = [
    "(?x)a b", "(?x) a b c ", "(?x)a b # comment\nc", "(?x)a#b", "(?x)#only a comment", "(?x)a #c\n b", "(?x)a\\ b", "(?x)a\\#b", "(?x)[a b]+", "(?x)[ #]+", "(?x)a +", "(?x)a + ?",
    "(?x)a * b", "(?x)(a) +", "(?x)(?: a | b ) +", "(?x)a {2}", "(?x)a{ 2}", "(?x)a{2 }", "(?x)a{2, 3}", "(?x)a {1,2}", "(?x)\\d + \\s * \\w", "(?x)( ?:a)", "(?x)(? :a)",
    "(?x)(?P<n> a ) (?P=n)", "(?x)(?P< n>a)", "(?x)a\tb\n\rc\x0bd\x0ce", "(?ix)A B", "(?xi)A B", "(?x)(?i:A B) c", "(?x-i:a b)", "(?i)(?x: a b )c d", "(?x)(?-x: a b )c d",
    "(?x: a b )c d", "(?x)a (?# inline ) b", "(?x)a #(\nb", "(?x)a #)\nb", "(?x)^ a $", "(?x)(?m)^ b $", "(?x)(?s) a . b", "(?x)a | b | c", "(?x)a |# c\n b", "(?x)(?= a ) a", "(?x)(?<= a ) b",
    "(?x)\\bab\\b", "(?x) \\b a b \\b ", "(?x)a\n  b  # trailing\n  c", "(?x)(a) (?(1) b | c )", "(?x)(a)? (?(1) b | c )", "(?x)a  b  ", "(?x)\\\\ a", "(?x)a \\\n b", "(?x)é à", "(?x)\u00a0a",
    "(?x)a #x\\\nb", "(?x)a #x\\nb\nc", "(?x)a #x\\\\\nb", "(?x)a #\\\\", "a (?x) b", "(?x) (?i) a b", "(?x)(?i) a b", "(?x)\n(?i)a", "(?i) (?x)a", "(?x)\\ +", "(?x)\\# *", "(?x)[a-z #]+ [0-9 ]+",
]
VERBOSE_ERRORS = ["(?x)* a", "(?x) + a", "(?x)a + +", "(?x)a +?+", "(?x)a * *", "(?x)(", "(?x)a )", "(?x)[ a", "(?x)a{3,2}", "(?x)a {3, 2}", "(?x-x)a", "(?x-:a)", "(?x", "(?xx)a b", "(?xa)b", "(?xL)a",
                  "(?x)\\", "(?x)a #\\", "(?-x)a b", "(?x) (?P<n>a)(?P<n>b)", "(?x)(?P= n)"]
VINPUTS = ["", "ab", "a b", "a  b", "a#b", "ab c", "abc", "aab", "a\nb", "a\tb", "A B", "AB", "ab  # c", "a  b # c\n d", "b", "ab ab", "a1 22", "x y", "é à", "éà", "  a", "a+", "a +"]

HARNESS = r'''
import "%(module)s" as regex
import std.json as native_json
import std.string as native_string

fn run_case(i, op, a, b, c, d, n) {
    try {
        var v = null
        if op == "matches" {
            v = regex.matches(a, b)
            if regex.whole(a, b) != v { throw "whole is not matches" }
        }
        if op == "find" {
            v = regex.find(a, b)
            if regex.all(a, b) != v or regex.has(a, b) != (len(v) > 0) { throw "all or has is not find" }
        }
        if op == "replace" {
            if n == 3 { v = regex.replace(a, b, c) } else { v = regex.replace(a, b, c, d) }
        }
        if op == "escape" { v = regex.escape(a) }
        print("OK " + str(i) + " " + native_json.encode(v))
    } catch problem {
        print("ERR " + str(i) + " " + native_string.replace(native_string.replace(str(problem), "\\", "\\\\"), "\n", "\\n"))
    }
}
'''


def program(module_path, cases, start=0):
    lines = [HARNESS % {"module": module_path}]
    for k, (op, args) in enumerate(cases):
        a = list(args) + [None] * (4 - len(args))
        if op == "replace":
            call = "run_case(%d, %s, %s, %s, %s, %s, %d)" % (start + k, lit(op), lit(a[0]), lit(a[1]), lit(a[2]), lit(a[3]), len(args))
        else:
            call = "run_case(%d, %s, %s, %s, null, null, 0)" % (start + k, lit(op), lit(a[0]), lit(a[1]))
        lines.append(call)
    return "\n".join(lines) + "\n"


POSITION = re.compile(r"^(?:[^\s:]+:\d+:\d+: )?(?:uncaught exception: )?")


def unescape(message):
    """the harness writes a backslash as two and a line break as backslash + n (one line per result)"""
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), message)


def parse_output(text):
    """{index: ("ok", value) | ("err", message)} from the harness output"""
    results = {}
    for line in text.splitlines():
        if line.startswith("OK "):
            _, i, payload = line.split(" ", 2)
            results[int(i)] = ("ok", json.loads(payload))
        elif line.startswith("ERR "):
            _, i, message = line.split(" ", 2)
            results[int(i)] = ("err", POSITION.sub("", unescape(message)))
    return results


def expected(case):
    op, args = case
    try:
        return ("ok", REF[op](*args))
    except ValueError as e:
        return ("err", str(e))


def run_rust(cases, start=0, timeout=3000):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "case.yus"
        rel = os.path.relpath(MODEL, tmp)
        path.write_text(program(rel, cases, start), encoding="utf-8")
        done = subprocess.run([str(binary()), "run", str(path), "--max-steps", MAX_STEPS], capture_output=True, env={}, timeout=timeout)
    out = done.stdout.decode("utf-8", "replace")
    return parse_output(out), done


SEED_COMPILER = ROOT / "bootstrap" / "yumic-seed"
_YUMI_VM = {}


def yumiscript_vm():
    """selfhost/vm/yumiscript_vm.yus built from this tree (the seed builds yumic, yumic builds the VM); None when the seed is missing"""
    if "path" not in _YUMI_VM:
        if not SEED_COMPILER.exists() or not binary().exists():
            _YUMI_VM["path"] = None
        else:
            tmp = tempfile.mkdtemp(prefix="regex-vm-")
            subprocess.run([str(SEED_COMPILER), "build", str(ROOT / "selfhost" / "yumic.yus"), "-o", tmp + "/stage", "--profile=v3"], check=True, capture_output=True, cwd=ROOT)
            subprocess.run([tmp + "/stage", "build", str(ROOT / "selfhost" / "vm" / "yumiscript_vm.yus"), "-o", tmp + "/yumiscript-vm", "--profile=v3"], check=True, capture_output=True, cwd=ROOT)
            _YUMI_VM["path"] = tmp + "/yumiscript-vm"
    return _YUMI_VM["path"]


def run_yumiscript_vm(cases, start=0, timeout=3000):
    """the same program, compiled to bytecode by the Rust tool and run by the VM written in YumiScript (selfhost/vm)"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "case.yus"
        rel = os.path.relpath(MODEL, tmp)
        path.write_text(program(rel, cases, start), encoding="utf-8")
        built = subprocess.run([str(binary()), "compile", str(path), "-o", str(Path(tmp) / "case.ybc")], capture_output=True, env={}, timeout=timeout)
        if built.returncode:
            return {}, built
        done = subprocess.run([yumiscript_vm(), "--max-steps", MAX_STEPS, str(Path(tmp) / "case.ybc")], capture_output=True, env={}, timeout=timeout)
    return parse_output(done.stdout.decode("utf-8", "replace")), done


def compare(cases, results, start=0):
    """list of mismatch descriptions"""
    bad = []
    for k, case in enumerate(cases):
        if host_diverges(case):
            continue
        want = expected(case)
        got = results.get(start + k)
        if got != want:
            bad.append("%r\n   expected %r\n   got      %r" % (case, want, got))
    return bad


CHUNK = 14


class RegexCorpus(unittest.TestCase):
    """>= 500 patterns x inputs: good patterns with matches / find / replace, and error patterns"""

    maxDiff = None

    def run_patterns(self, patterns, inputs=INPUTS):
        cases = cases_for(patterns, inputs)
        bad = []
        for lo in range(0, len(patterns), CHUNK):
            part = cases_for(patterns[lo:lo + CHUNK], inputs)
            results, done = run_rust(part)
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
            bad += compare(part, results)
        self.assertEqual(bad[:6], [], "%d of %d calls differ" % (len(bad), len(cases)))
        return len(cases)

    def test_corpus_has_enough_patterns(self):
        good, bad = corpus()
        self.assertGreaterEqual(len(good) + len(bad), 500)
        self.assertGreaterEqual(len(bad), 90)

    def test_hand_written_patterns(self):
        n = self.run_patterns(HAND)
        print("hand written: %d patterns, %d calls" % (len(HAND), n))

    def test_generated_patterns(self):
        good, _ = corpus()
        generated = good[len(HAND):]
        n = self.run_patterns(generated, INPUTS[:9])
        print("generated: %d patterns, %d calls" % (len(generated), n))

    def test_verbose_flag_x(self):
        n = self.run_patterns(VERBOSE, VINPUTS)
        cases = []
        for p in VERBOSE_ERRORS:
            cases.append(("matches", (p, "a")))
            cases.append(("find", (p, "ab")))
            cases.append(("replace", (p, "x", "a")))
        results, done = run_rust(cases)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
        bad = compare(cases, results)
        self.assertEqual(bad[:6], [], "%d of %d error calls differ" % (len(bad), len(cases)))
        print("verbose: %d patterns, %d calls, %d error calls" % (len(VERBOSE), n, len(cases)))

    def test_error_patterns(self):
        _, bad = corpus()
        cases = []
        for p in bad:
            cases.append(("matches", (p, "a")))
            cases.append(("find", (p, "ab")))
            cases.append(("replace", (p, "x", "a")))
        mism = []
        for lo in range(0, len(cases), 90):
            part = cases[lo:lo + 90]
            results, done = run_rust(part, lo)
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
            mism += compare(part, results, lo)
        self.assertEqual(mism, [], "%d of %d error calls differ" % (len(mism), len(cases)))
        print("errors: %d patterns, %d calls" % (len(bad), len(cases)))


UNSUPPORTED = ["\\N{DIGIT ONE}"]    # (?ix)a and (?x)a b were here until the flag x was implemented (TESTING.md): they are compared with Python in VERBOSE below

ARGUMENTS = [
    ("matches", (5, "x")), ("matches", ("a", 5)), ("matches", ("a", None)), ("matches", (None, "a")), ("matches", ("(", 5)), ("matches", ([], "a")), ("matches", (True, "a")),
    ("find", ("a", None)), ("find", (5, "a")), ("find", ("a", ["a"])), ("find", ("a", 1)), ("find", ("(", None)),
    ("replace", ("a", "b", 5)), ("replace", ("a", 5, "aaa")), ("replace", ("a", None, "aaa")), ("replace", (5, "b", "a")), ("replace", ("a", "b", "aaa", 2)),
    ("replace", ("a", "b", "aaa", -1)), ("replace", ("a", "b", "aaa", 0)), ("replace", ("a", "b", "aaa", True)), ("replace", ("a", "b", "aaa", "x")), ("replace", ("a", "b", "aaa", 1.5)),
    ("replace", ("a", "b", "aaa", 100)), ("replace", ("a", "b", "aaa", None)), ("replace", ("(", "b", "aaa")), ("replace", ("a", "\\q", "aaa")), ("replace", ("a", "\\1", "aaa")),
    ("replace", ("(a)", "\\2", "aaa")), ("replace", ("(a)", "\\g<1>\\g<1>", "aaa")), ("replace", ("(?P<x>a)", "\\g<x>-", "aaa")), ("replace", ("(?P<x>a)", "\\g<y>", "aaa")),
    ("replace", ("a", "\\g", "aaa")), ("replace", ("a", "\\g<", "aaa")), ("replace", ("a", "\\g<>", "aaa")), ("replace", ("a", "\\g<1x>", "aaa")), ("replace", ("a", "\\", "aaa")),
    ("replace", ("a", "\\0", "aaa")), ("replace", ("a", "\\012", "aaa")), ("replace", ("a", "\\777", "aaa")), ("replace", ("a", "\\.", "aaa")), ("replace", ("a", "\\n\\t\\r\\\\", "aaa")),
    ("replace", ("(a)(b)?", "[\\2]", "ab a")), ("replace", ("x*", "-", "abxd")), ("replace", ("", "-", "abc")), ("replace", ("\\b", "|", "ab cd")), ("replace", ("a*", "-", "baac")),
    ("replace", ("a", "b", "xxx")), ("replace", ("^", ">", "a\nb")), ("replace", ("(?m)^", ">", "a\nb\n")), ("replace", ("$", "<", "a\nb\n")), ("replace", ("a|", "-", "bab")),
    ("escape", ("a.b c-_\n é#&~",)), ("escape", ("",)), ("escape", (5,)), ("escape", (None,)), ("escape", ("[]{}()*+?.\\^$|",)), ("escape", ("\t\x0b\x0c\r",)),
    ("find", ("", "abc")), ("find", ("x*", "axxb")), ("find", ("|a", "a")), ("find", ("a|", "a")), ("find", ("(?m)^", "a\nb\n")), ("find", ("\\b", "ab cd")), ("find", ("(?=a)", "aa")),
    ("find", ("a*?", "aa")), ("find", ("(a)|b", "ab")), ("find", ("", "")), ("matches", ("", "")), ("matches", ("", "a")), ("matches", ("a*", "")), ("matches", ("a|ab", "ab")),
    ("matches", ("(a|ab)(c|bcd)", "abcd")), ("matches", ("(?s).*", "a\nb")), ("matches", (".*", "a\nb")), ("matches", ("a$", "a\n")), ("matches", ("a\\Z", "a\n")), ("matches", ("(?i)straße", "STRASSE")),
    ("matches", ("(?i)k", "K")), ("matches", ("\\d", "٣")), ("matches", ("\\w+", "é_Ж9")), ("matches", ("\\s", " ")), ("matches", ("\\s", "\x1c")), ("matches", ("[\\s]", " ")),
    ("matches", ("(?ai)k", "\u212a")), ("matches", ("(?i)k", "\u212a")), ("matches", ("(?ai)É", "é")), ("matches", ("(?i)É", "é")), ("matches", ("(?a)\\s", "\x1c")), ("matches", ("\\s", "\x1c")),
    ("matches", ("(?a)\\s", "\x0b")), ("matches", ("(?ai)ſ", "s")), ("matches", ("(?ai)s", "ſ")), ("find", ("(?a)\\w+", "aé b")),
    ("find", ("(?a)\\W+", "aé b")), ("replace", ("(?a)\\W", "_", "aé b")), ("replace", ("(?a)\\b", "|", "aé b")), ("replace", ("(?a)\\B", "|", "aé b")), ("find", ("(?a)\\bé\\b", "é")),
    ("matches", ("(?a)[\\w]+", "é")), ("matches", ("(?a)[^\\w]+", "é")), ("matches", ("(?a)[^\\W]+", "é")), ("matches", ("(?a)\\D+", "٣")), ("matches", ("\\D+", "٣")),
    ("matches", ("[^\\W\\d]+", "ab_é")), ("matches", ("(?i)[à-ÿ]+", "ÀÉ")), ("matches", ("(?i)Ж", "ж")), ("matches", ("(?i)é", "É")),
]


class RegexArguments(unittest.TestCase):
    maxDiff = None

    def test_argument_checks_and_edge_cases(self):
        results, done = run_rust(ARGUMENTS)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
        bad = compare(ARGUMENTS, results)
        self.assertEqual(bad, [], "%d calls differ" % len(bad))

    def test_constructs_that_are_refused_say_so(self):
        # these are valid in Python and not implemented here: the answer is a clear error, never a different result
        cases = [("matches", (p, "a")) for p in UNSUPPORTED]
        results, done = run_rust(cases)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
        for k, case in enumerate(cases):
            kind, message = results[k]
            self.assertEqual(kind, "err", case)
            self.assertTrue(message.startswith("std.regex.matches: unsupported "), message)

    def test_step_limit_is_an_error_not_a_hang(self):
        cases = [("matches", ("(a+)+$", "a" * 40 + "b")), ("find", ("(a|aa)+$", "a" * 60 + "b")), ("matches", ("(x+x+)+y", "x" * 50))]
        results, done = run_rust(cases)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
        for k in range(len(cases)):
            kind, message = results[k]
            self.assertEqual(kind, "err", cases[k])
            self.assertIn("std.regex.%s: backtracking step limit exceeded" % cases[k][0], message)

    def test_deep_nesting_and_long_input_do_not_need_call_depth(self):
        deep = "(" * 90 + "a" + ")" * 90
        cases = [("matches", (deep, "a")), ("find", (deep, "aaa")), ("matches", ("(?:" * 70 + "a" + ")" * 70 + "+", "aaa")),
                 ("matches", ("a*", "a" * 3000)), ("find", ("\\w", "x" * 3000)), ("replace", ("a", "bb", "a" * 2000))]
        results, done = run_rust(cases)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
        self.assertEqual(compare(cases, results), [])


@unittest.skipUnless(SEED_COMPILER.exists() and binary().exists(), "needs bootstrap/yumic-seed and the Rust yumiscript binary (native_runtime/target/release/yumiscript): not a pass")
class RegexOnYumiScriptVM(unittest.TestCase):
    """the same corpus on the VM written in YumiScript (selfhost/vm): slower, so a slice of the patterns; values and error texts must be equal"""

    maxDiff = None

    def check(self, patterns, inputs, chunk=10):
        bad = []
        total = 0
        for lo in range(0, len(patterns), chunk):
            part = cases_for(patterns[lo:lo + chunk], inputs)
            results, done = run_yumiscript_vm(part)
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
            bad += compare(part, results)
            total += len(part)
        self.assertEqual(bad[:5], [], "%d of %d calls differ" % (len(bad), total))
        return total

    def test_hand_written_patterns(self):
        print("yumiscript-vm hand written: %d calls" % self.check(HAND, INPUTS[:5]))

    def test_generated_patterns(self):
        good, _ = corpus()
        print("yumiscript-vm generated: %d calls" % self.check(good[len(HAND):len(HAND) + 150], INPUTS[:4]))

    def test_error_patterns_and_arguments(self):
        _, bad = corpus()
        cases = []
        for p in bad:
            cases += [("matches", (p, "a")), ("replace", (p, "x", "a"))]
        cases += ARGUMENTS
        results, done = run_yumiscript_vm(cases)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])
        self.assertEqual(compare(cases, results), [])


if __name__ == "__main__":
    unittest.main()
