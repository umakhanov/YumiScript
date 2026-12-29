"""The machine of std.regex in the runtime (selfhost/native/rt/regex.yus) against the one that stood in the library before (tests/fixtures/regex_model.yus) and against Python's re.

Random patterns (groups, names, classes, greedy, lazy and possessive repeats, anchors, looks ahead and behind, back-references, conditions, either case) over random texts (empty, ASCII,
several alphabets, line ends): has, whole, all, groups and replace give the same answers and the same errors.  YUMI_REGEX_PAIRS says how many (default 50 000), YUMI_REGEX_SEED which.
Run:  cd tests && python3 -m unittest -v test_regex_machine"""
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = os.environ.get("YUMIC") or str(ROOT / "bootstrap/yumic-seed")
PAIRS = int(os.environ.get("YUMI_REGEX_PAIRS", "50000"))
NUMBER = int(os.environ.get("YUMI_REGEX_SEED", "20261225"))
DRIVER = '''import "%s" as model
fn told(f) { try { return f() } catch e { return "error: " + e.message } }
var differ = 0
var answers = []
for one in json.load("cases.json") {
    let p = one[0]
    let t = one[1]
    let r = one[2]
    let mine = [told(fn() => regex.has(p, t)), told(fn() => regex.whole(p, t)), told(fn() => regex.all(p, t)), told(fn() => regex.groups(p, t)), told(fn() => regex.replace(p, r, t, one[3], one[4]))]
    if one[5] {
        let old = [told(fn() => model.has(p, t)), told(fn() => model.whole(p, t)), told(fn() => model.all(p, t)), told(fn() => model.groups(p, t)), told(fn() => model.replace(p, r, t, one[3], one[4]))]
        if mine != old {
            differ += 1
            if differ < 20 { print("DIFFERENT", json.encode([one, mine, old])) }
        }
    }
    answers.add(mine)
}
json.save("answers.json", answers)
print("differ:", differ)
'''
LETTERS = "abcAB01 _-\n" + "éЖжßσΣς٣€𝄞"
CLASSES = [r"\d", r"\w", r"\s", r"\D", r"\W", r"\S"]


class Maker:
    def __init__(self, r):
        self.r, self.groups, self.closed = r, 0, []

    def char(self):
        c = self.r.choice(LETTERS if self.r.random() < 0.3 else "abAB01 _")
        return "\\n" if c == "\n" else re.escape(c) if c in "-" else c

    def set(self):
        r, out = self.r, ""
        for _ in range(r.randint(1, 3)):
            k = r.random()
            if k < 0.25:
                a, b = sorted((r.choice("abcABé0Ж"), r.choice("bcdBCжz9")))
                out += f"{a}-{b}"
            elif k < 0.5:
                out += r.choice(CLASSES)
            else:
                out += self.char()
        return "[" + ("^" if r.random() < 0.3 else "") + out + "]"

    def atom(self, depth):
        r = self.r
        k = r.random()
        if depth > 0 and k < 0.22:
            self.groups += 1
            number = self.groups
            head = f"(?P<g{number}>" if r.random() < 0.2 else "("
            inside = self.alt(depth - 1)
            self.closed.append(number)
            return head + inside + ")"
        if depth > 0 and k < 0.28:
            return r.choice(["(?:", "(?i:", "(?s:", "(?m:", "(?a:"]) + self.alt(depth - 1) + ")"
        if depth > 0 and k < 0.33:
            return r.choice(["(?=", "(?!", "(?>"]) + self.alt(depth - 1) + ")"
        if depth > 0 and k < 0.36:
            return r.choice(["(?<=", "(?<!"]) + "".join(self.char() if r.random() < 0.6 else self.set() for _ in range(r.randint(1, 2))) + ")"
        if self.closed and k < 0.40:
            return "\\" + str(r.choice(self.closed)) + "(?:)"               # a digit behind it would belong to the number
        if self.groups and k < 0.42:
            return f"(?({r.randint(1, self.groups)}){self.char()}|{self.char()})"
        if k < 0.50:
            return r.choice(["^", "$", r"\b", r"\B", r"\A", r"\Z"])
        if k < 0.60:
            return "."
        if k < 0.72:
            return self.set()
        if k < 0.80:
            return r.choice(CLASSES)
        return self.char()

    def seq(self, depth):
        out = ""
        for _ in range(self.r.randint(1, 4)):
            a = self.atom(depth)
            if a not in ("^", "$", r"\b", r"\B", r"\A", r"\Z") and self.r.random() < 0.4:
                a += self.r.choice(["*", "+", "?", "*?", "+?", "??", "{2}", "{1,3}", "{,2}", "{2,}?", "*+", "++", "?+"])
            out += a
        return out

    def alt(self, depth):
        return "|".join(self.seq(depth) for _ in range(1 if self.r.random() < 0.7 else self.r.randint(2, 3)))


def made(count, seed):
    r = random.Random(seed)
    out = []
    while len(out) < count:
        m = Maker(r)
        pattern = m.alt(2)
        if r.random() < 0.08:
            pattern = "(?" + r.choice(["i", "s", "m", "a", "im", "x"]) + ")" + pattern
        if r.random() < 0.02:
            pattern = pattern[: r.randrange(len(pattern) + 1)]          # a pattern that is broken off: the error is compared
        for _ in range(3):
            alphabet = LETTERS if r.random() < 0.5 else "ab01 "
            text = "".join(r.choice(alphabet) for _ in range(r.choice([0, 1, 2, 5, 9, 14])))
            repl = r.choice(["", "-", "<\\1>", "\\g<0>!", "é", "\\2", "[\\g<1>]"])
            out.append([pattern, text, repl, r.choice([0, 0, 0, 1, 2, -1]), r.choice([0, 0, 0, 2, 8, 16])])
    return out[:count]


def python(case):
    pattern, text, repl, count, flags = case

    def told(work):
        try:
            return work()
        except (re.error, IndexError, OverflowError):
            return "error"
    try:
        p = re.compile(pattern)
    except (re.error, OverflowError):
        return None
    groups = told(lambda: [m.groupdict() if p.groupindex else list(m.groups()) for m in p.finditer(text)]) if p.groups else "error"
    return [p.search(text) is not None, p.fullmatch(text) is not None, [m[0] for m in p.finditer(text)], groups, told(lambda: re.sub(pattern, repl, text, count=max(count, 0), flags=flags))]


def comparable(pattern, text, flags):
    """where the library promises the same as Python (the head of selfhost/std/regex.yus lists the exceptions)"""
    whole = pattern + text
    if "(?a:" in pattern and "[" in pattern:
        return False               # Python 3.13 forgets (?a:...) inside of [ ]; the library does not
    if ("(?i" in pattern or "im)" in pattern or flags == 2) and re.search("[ßσΣς]", whole):
        return False
    return not re.search("[²³¹]", whole)


class RegexMachine(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="regex_"))
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        (cls.dir / "driver.yus").write_text(DRIVER % os.path.relpath(ROOT / "tests/fixtures/regex_model.yus", os.path.realpath(cls.dir)), encoding="utf-8")

    def build(self, name, *options):
        done = subprocess.run([SEED, "build", "driver.yus", "-o", name, "--profile=v3", *options], cwd=self.dir, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return str(self.dir / name)

    def ask(self, program, cases, model=True, **env):
        (self.dir / "cases.json").write_text(json.dumps([[*c, model] for c in cases], ensure_ascii=False), encoding="utf-8")
        done = subprocess.run([program], cwd=self.dir, capture_output=True, text=True, timeout=1500, env={**os.environ, **env})
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
        self.assertEqual(done.stdout.splitlines()[-1], "differ: 0", done.stdout[:6000])
        return json.loads((self.dir / "answers.json").read_text(encoding="utf-8"))

    def test_the_same_as_the_model_and_as_python(self):
        cases = made(PAIRS, NUMBER)
        answers = self.ask(self.build("driver"), cases)
        self.assertEqual(len(answers), len(cases))
        compared, different, empty = 0, [], 0
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for case, mine in zip(cases, answers):
                if any(isinstance(m, str) and "step limit" in m for m in mine) or not comparable(case[0], case[1], case[4]):
                    continue
                theirs = python(case)
                if theirs is None:
                    if not all(isinstance(m, str) and m.startswith("error: ") for m in mine):
                        different.append((case, mine, "a wrong pattern"))
                    continue
                compared += 1
                for k, (a, b) in enumerate(zip(mine, theirs)):
                    if k == 4 and case[3] < 0:          # Python replaces nothing for a count below zero; what it says about a wrong template then is no rule
                        continue
                    if b == "error" and isinstance(a, str) and a.startswith("error: "):
                        continue
                    if a != b and re.search(r"\)[*+?{]", case[0]) and (k > 2 or re.search(r"\\\d|\(\?\(", case[0])):
                        empty += 1            # a group that is repeated and can be empty: which of its empty rounds the capture remembers, and what \\1 and (?(1)..) make of it (known, see the head of regex.yus)
                        break
                    if a != b:
                        different.append((case, k, a, b))
                        break
        self.assertEqual(different[:25], [], len(different))
        self.assertGreater(compared, len(cases) * 0.6)
        self.assertLess(empty, compared / 1000)
        print(f"{len(cases)} pairs, {compared} beside Python, {empty} times another empty round", end=" ... ", flush=True)

    def test_under_the_checks_of_the_memory(self):
        """a collection at every 7th allocation and the poison of freed memory; and the build that checks every place it had left unchecked"""
        cases = made(1500, NUMBER + 1)
        plain = self.ask(self.build("driver"), cases)
        self.assertEqual(self.ask(self.build("driver"), cases, False, YUMI_GC_STRESS="7", YUMI_HEAP_CHECK="1"), plain)
        self.assertEqual(self.ask(self.build("checked", "--check-elided"), cases), plain)

    def test_hard_patterns_end(self):
        """the two limits are those of the model, and what they allow takes little time"""
        cases = [[p, t, "-", 0, 0] for p, t in [("(a+)+$", "a" * 40 + "!"), ("(a|a)*b", "a" * 60), ("(a*)*b", "a" * 50), ("(?:a+)+b", "a" * 40), ("(x+x+)+y", "x" * 40), ("a.*b.*c.*d", "ab" * 3000), ("(.*)(.*)(.*)(.*)z", "é" * 200)]]
        answers = self.ask(self.build("driver"), cases)
        self.assertTrue(any("steps for one start position" in str(a) for a in answers))
        began = time.process_time()
        before = os.times()
        self.ask(str(self.dir / "driver"), cases, False)
        after = os.times()
        self.assertLess(after.children_user - before.children_user, 5, "all of them together")
        self.assertLess(time.process_time() - began, 5)

    def test_many_patterns_do_not_fill_the_memory(self):
        """a visitor may send patterns: only the last ones are kept"""
        (self.dir / "many.yus").write_text('''var n = 0
for i in range(200000) { if regex.has(f"^[a-z]+$i(x|y)", f"abc${i}y") { n += 1 } }
print(n)
print(files.read_text("/proc/self/status").lines().keep(fn(l) => l.starts("VmHWM"))[0].split(" ").keep(fn(w) => w != "")[1])
''')
        done = subprocess.run([SEED, "build", "many.yus", "-o", "many", "--profile=v3"], cwd=self.dir, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        said = subprocess.run([str(self.dir / "many")], capture_output=True, text=True, timeout=300)
        self.assertEqual(said.returncode, 0, said.stderr)
        count, peak = said.stdout.split()
        self.assertEqual(count, "200000")
        self.assertLess(int(peak), 60000, "KiB")


if __name__ == "__main__":
    unittest.main()
