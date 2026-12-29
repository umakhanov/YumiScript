#!/usr/bin/env python3
"""fuzz_mutate.py [SEED [PROGRAMS]]: programs that people wrote (examples, tests, benchmarks, the pages), changed at random: operands and operators exchanged, numbers at the ends of their
kinds, empty and foreign texts, a statement wrapped into if, else if, match, try or a loop, an expression moved into a function with up to eight parameters, a second name for a value, statements in
another order, else if around what a loop does with its lists, a second value for a variable, a local made global and the other way round, kinds promised.  A change has to pass the parser; it may fail when it runs, then the error has to be the same.

Compared: what the Python reference prints, its exit status, the text and the place of the error and who called, against a native build, the same with the collector at every third allocation,
--no-opt or --check-elided in turn, and for every 25th program ARM64 (YUMI_QEMU_AARCH64) and WebAssembly (YUMI_NODE).  Every difference is made smaller by itself and printed once per kind.

A changed program can do anything that its words say, so programs with files, processes, the network, time or chance are not taken, and all runs happen in a box of `bwrap`: another user,
no network, no process of this machine, only a folder of its own to write in, with limits on memory and time.  Without the box the script stops.

--again FILE  compares one program (and makes it smaller with --small)      --corpus  only says which programs are taken
--hunt         how strong is this?  YUMI_SEED is a compiler with a known fault, YUMI_FUZZ_FIXED the one where it is repaired: says after how many programs the fault was found
YUMI_SEED: the compiler to test (default: the seed of the tree)      YUMI_FUZZ_KEEP=DIRECTORY keeps the small programs that differ"""
import os
import random
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(os.environ.get("YUMI_FUZZ_TREE") or Path(__file__).resolve().parents[2])
SEED = Path(os.environ.get("YUMI_SEED") or ROOT / "bootstrap" / "yumic-seed")
FIXED = os.environ.get("YUMI_FUZZ_FIXED")
QEMU, NODE = os.environ.get("YUMI_QEMU_AARCH64"), os.environ.get("YUMI_NODE")
sys.path[:0] = [str(ROOT), str(ROOT / "tests" / "docs")]

FOLDERS = ("examples", "tests/fixtures", "tests/features", "tests/platform/programs", "tests/g2_programs", "tests/fuzz", "benchmarks", "ecosystem", "selfhost/vm/corpus", "yumiscript_core/templates")
PURE = {"string", "collections", "math", "json", "regex", "statistics", "decimal", "csv", "testing"}          # library modules that neither touch the machine nor differ from run to run
FORBIDDEN = re.compile(r"\b(input|native_\w+|quit)\s*\(|\bimport\s+(?!std\.)")
MAX_LINES, OUTPUT = 260, 400_000


# ------------------------------------------------------------------------------------------------- the box
def enter_the_box():
    """the same command again as another user, without a network, with nothing to write in but a folder"""
    if os.environ.get("YUMI_FUZZ_BOX") == "1":
        return
    if os.geteuid() != 0 or not shutil.which("bwrap") or not shutil.which("setpriv"):
        sys.exit("fuzz_mutate: needs root, bwrap and setpriv: changed programs are run only in a box")
    keep = os.environ.get("YUMI_FUZZ_KEEP")
    python = Path(sys.executable).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="mutate_") as folder:
        os.chmod(folder, 0o755)
        for name in ("work", "keep"):
            (Path(folder) / name).mkdir()
            os.chown(Path(folder) / name, 65534, 65534)
        words = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                 "--ro-bind", "/usr", "/usr", "--ro-bind", str(ROOT), "/tree", "--ro-bind", str(SEED.resolve()), "/yumic", "--ro-bind", str(python), "/python", "--ro-bind", str(Path(__file__).resolve()), "/fuzz.py",
                 "--bind", folder + "/work", "/work", "--bind", folder + "/keep", "/keep", "--chdir", "/work"]
        for name in ("bin", "lib", "lib64"):
            words += ["--symlink", "usr/" + name, "/" + name]
        env = {"PATH": "/usr/bin:/bin", "YUMI_FUZZ_BOX": "1", "YUMI_FUZZ_TREE": "/tree", "YUMI_SEED": "/yumic", "YUMI_FUZZ_KEEP": "/keep" if keep else "", "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": "/work",
               "HOME": "/work", "LANG": "C.UTF-8"}
        for name, path, inside in (("YUMI_QEMU_AARCH64", QEMU, "/qemu"), ("YUMI_NODE", NODE, "/node"), ("YUMI_FUZZ_FIXED", FIXED, "/fixed")):
            if path:
                words += ["--ro-bind", str(Path(path).resolve()), inside]
                env[name] = inside
        given = []
        for word in sys.argv[1:]:
            if not word.startswith("-") and Path(word).is_file():
                words += ["--ro-bind", str(Path(word).resolve()), "/given.yus"]
                word = "/given.yus"
            given.append(word)
        for name, value in env.items():
            words += ["--setenv", name, value]
        code = subprocess.run(["setpriv", "--reuid", "65534", "--regid", "65534", "--clear-groups", "--bounding-set", "-all", *words, "/python/bin/python3", "-u", "/fuzz.py", *given]).returncode
        if keep:
            for file in (Path(folder) / "keep").iterdir():
                (Path(keep) / file.name).write_bytes(file.read_bytes())
    sys.exit(code)


# ------------------------------------------------------------------------------------------------- the places of a program
def token_end(text, at):
    from yumiscript_core import frontend as F
    if text.startswith(('"""', "'''"), at):
        end = at + 3
        while not text.startswith(text[at:at + 3], end):
            end += 2 if text[end] == "\\" else 1
        return end + 3
    if text[at] == "f" and text[at + 1:at + 2] in ('"', "'"):
        found = F.template_token(text, at, 1, 1, "")
        if found:
            return found[1]
    m = F.PATTERN.match(text, at)
    return m.end() if m else at + 1


class Places:
    """the text of a program with the places of its tokens, expressions, statements and blocks"""

    def __init__(self, text):
        from yumiscript_core import frontend as F
        self.text, places = text, self
        starts = [0]
        for line in text.split("\n"):
            starts.append(starts[-1] + len(line) + 1)
        self.exprs, self.statements, self.blocks, self.functions = [], [], [], []

        class Watcher(F.Parser):
            def expr(p, minimum=0):
                main, a = p.ts is places.tokens, p.i
                found = super().expr(minimum)
                if main and minimum != 99:
                    places.exprs.append((a, p.i, found.kind))
                return found

            def statement(p):
                main, a = p.ts is places.tokens, p.i
                found = super().statement()
                if main:
                    places.statements.append((a, p.i, p.ts[a].kind if p.ts[a].kind != "ID" else p.ts[a].value, found.kind, p.in_function))
                return found

            def block(p):
                main, a = p.ts is places.tokens, p.i
                found = super().block()
                if main:
                    places.blocks.append((a, p.i))
                return found
        parser = Watcher(text)
        self.tokens = parser.ts
        self.at = [starts[t.line - 1] + t.col - 1 for t in self.tokens]
        self.end = [token_end(text, a) if t.kind not in ("EOF", "NL") else a for t, a in zip(self.tokens, self.at)]
        self.program = parser.program()
        self.used = set(parser.std_used)
        self.exprs = [(self.at[a], self.end[b - 1], kind) for a, b, kind in dict.fromkeys(self.exprs) if b > a and self.tokens[b - 1].kind != "NL"]
        self.statements = [(self.at[a], self.end[b - 1], word, kind, inside) for a, b, word, kind, inside in dict.fromkeys(self.statements) if b > a and self.tokens[b - 1].kind != "NL"]
        self.blocks = [(self.at[a], self.end[b - 1]) for a, b in dict.fromkeys(self.blocks)]
        self.bound = parser.bound


def parses(text):
    try:
        return Places(text)
    except RecursionError:
        return None
    except Exception as problem:
        if type(problem).__name__ != "YumiScriptError":
            raise
        return None


def bad_names(text):
    """how many names are used that nothing declares, or declared twice: a build refuses such a program at once, so most changes that make one are thrown away"""
    from yumiscript_core.tooling import analyze
    return sum(issue.code.startswith("E1") for issue in analyze(text).issues)


def in_a_function(text):
    """the same program with everything that it does in the function go_, so that several of them can stand in one build (a built program carries out all its imports at its start).  Functions
    that need nothing of it stay outside"""
    p = parses(text)
    top = [s for s in sorted(p.statements) if not any(b[0] < s[0] and s[1] <= b[1] for b in p.blocks)]
    words = lambda s: {t.value for t, a in zip(p.tokens, p.at) if t.kind == "ID" and s[0] <= a < s[1]}       # noqa: E731
    outside = ("import", "class", "struct", "enum", "interface", "abstract", "@")
    inside = {}
    for s in top:
        m = re.match(r"(?:let|var|fn)\s+(.*?)(?:=|\(|:|$)", text[s[0]:s[1]].split("\n")[0]) if s[2] not in outside else None
        for name in re.findall(r"\w+", m[1]) if m else []:
            inside.setdefault(name, []).append(s)
    free = [s for s in top if s[2] == "fn"]
    while True:
        held = {name for name, where in inside.items() if any(s not in free for s in where)}
        still = [s for s in free if not (words(s) & held)]
        if still == free:
            break
        free = still
    piece = lambda some: "\n".join(text[s[0]:s[1]] for s in some)              # noqa: E731
    return "%s\nfn go_() {\n%s\n}\n" % (piece(s for s in top if s[2] in outside or s in free), piece(s for s in top if s[2] not in outside and s not in free))


# ------------------------------------------------------------------------------------------------- the changes
NUMBERS = ["0", "1", "-1", "2", "7", "2 ** 61", "2 ** 62", "2 ** 62 - 1", "2 ** 63", "2 ** 63 - 1", "-(2 ** 62)", "-(2 ** 63)", "2 ** 64", "4611686018427387904", "0.0", "0.5", "-0.0", "1.0", "2.0", "1.5", "0.1",
           "10.0 ** 308 * 10.0", "255", "256", "65536", "2 ** 31", "2 ** 32", "3", "10"]
TEXTS = ['""', '"é"', '"日本"', '"a"', '"abc"', '" "', '"ß𝄞"', '"0"', '"12"', '"-3.5"', '"a,b"', '"\\n"', '"x" * 40']
LISTS = ["[]", "[1]", "[1, 2, 3]", "[1.5, 2.5]", "[1, 2.5, 3]", '[1, "a", null]', "[true, false]", "[[1], [2, 3]]", '["b", "a"]', "[null]", "[2 ** 62, 1]", "range(3)", "(1, 2)", "@{1, 2}", "[0.0] * 5", "[1, true, 1.0]"]
MAPS = ["{}", '{"a": 1}', "{1: 2, 2: 3}", '{"a": 1.5}', '{"a": [1]}', "{true: 1, null: 2}"]
OTHER = ["null", "true", "false", "(fn(q) => q)", "(fn() => 1)"]
KINDS = ["int", "float", "str", "bool", "list[int]", "list[float]", "list[str]", "list", "map[str, int]", "map[int, int]", "any", "int?", "float?", "str?", "int | str"]
OPERATORS = [["+", "-", "*", "/", "%", "**", "div"], ["<", "<=", ">", ">=", "==", "!="], ["and", "or"], ["+=", "-=", "*="]]
GROUP = {word: group for group in OPERATORS for word in group}


class Mutator:
    def __init__(self, rng, others):
        self.rng, self.others, self.count = rng, others, 0

    def name(self, letter="z"):
        self.count += 1
        return "%s%d_" % (letter, self.count)

    def leaf(self, p=None):
        r = self.rng
        kind = r.random()
        if kind < 0.3:
            return r.choice(NUMBERS)
        if kind < 0.4:
            return r.choice(TEXTS)
        if kind < 0.55:
            return r.choice(LISTS)
        if kind < 0.6:
            return r.choice(MAPS)
        if kind < 0.67 or p is None or not p.exprs:
            return r.choice(OTHER)
        if kind < 0.75 and p.bound:
            return r.choice(sorted(p.bound))
        a, b, _ = r.choice(p.exprs)
        return "(" + p.text[a:b] + ")" if "\n" not in p.text[a:b] and b - a < 80 else "0"

    def change(self, text, p):
        """one change: the new text, or None when there was no place for it"""
        r = self.rng
        way = r.choice(self.WAYS)
        return way(self, text, p)

    # --- expressions
    def expr(self, p, limit=160, kinds=None):
        some = [e for e in p.exprs if e[1] - e[0] <= limit and (kinds is None or e[2] in kinds)]
        return self.rng.choice(some) if some else None

    def swap(self, text, p):
        one, two = self.expr(p), None
        if one:
            near = [e for e in p.exprs if (e[0] >= one[1] and e[0] - one[1] < 60) and e[1] - e[0] < 160]
            two = self.rng.choice(near) if near else None
        if two:
            return text[:one[0]] + text[two[0]:two[1]] + text[one[1]:two[0]] + text[one[0]:one[1]] + text[two[1]:]

    def operator(self, text, p):
        some = [i for i, t in enumerate(p.tokens) if t.kind in GROUP and (t.kind not in "+-" or i and p.tokens[i - 1].kind not in ("(", ",", "=", "[", "{", "return", "NL"))]
        if some:
            i = self.rng.choice(some)
            return text[:p.at[i]] + " " + self.rng.choice(GROUP[p.tokens[i].kind]) + " " + text[p.end[i]:]

    def token_of(self, p, kinds):
        some = [i for i, t in enumerate(p.tokens) if t.kind in kinds]
        return self.rng.choice(some) if some else None

    def number(self, text, p):
        i = self.token_of(p, ("NUMBER",))
        if i is not None:
            r = self.rng
            old = text[p.at[i]:p.end[i]]
            new = r.choice([r.choice(NUMBERS), old + " + 1", old + " - 1", old + ".0" if old.isdigit() else old, "-" + old, "len(%s)" % self.leaf(p), "len(%s) - 1" % self.leaf(p)])
            return text[:p.at[i]] + "(" + new + ")" + text[p.end[i]:]

    def words(self, text, p):
        i = self.token_of(p, ("STRING",))
        if i is not None:
            return text[:p.at[i]] + self.rng.choice(TEXTS[:-1]) + text[p.end[i]:]

    def instead(self, text, p):
        e = self.expr(p)
        if e:
            return text[:e[0]] + self.leaf(p) + text[e[1]:]

    def around(self, text, p):
        e = self.expr(p)
        if e:
            r, x, y = self.rng, text[e[0]:e[1]], self.leaf(p)
            new = r.choice(["(if %s == %s { %s } else { %s })" % (y, self.leaf(p), x, self.leaf(p)), "(%s ?? %s)" % (x, y), "[%s][0]" % x, "[%s, %s][-1]" % (y, x), "(fn() => %s)()" % x, "(fn(q) => q)(%s)" % x,
                            "(%s, %s)[0]" % (x, y), "{0: %s}[0]" % x, "(%s %s %s)" % (x, r.choice(["+", "-", "*", "/", "%", "div", "<", "==", "and", "or", "in", "??"]), y), "(-(%s))" % x, "(not (%s))" % x, "[%s]" % x,
                            "(%s)?[%s]" % (x, y), "(%s)[%s]" % (x, y), "len([%s, %s])" % (x, y), "(if true { %s } else if false { %s } else { null })" % (x, y), "float(%s)" % x, "int(%s)" % x, "str(%s)" % x])
            return text[:e[0]] + new + text[e[1]:]

    def out(self, text, p):
        """an expression becomes a function with the names it uses as parameters, and up to eight of them"""
        e = self.expr(p, 200)
        if not e:
            return None
        r, inside = self.rng, [i for i in range(len(p.tokens)) if e[0] <= p.at[i] < e[1]]
        known, names = {s[2] for s in self.outer(p)}, []
        for i in inside:
            t = p.tokens[i]
            if t.kind == "ID" and t.value in p.bound and t.value not in names and t.value not in known and p.tokens[i - 1].kind != "." and p.tokens[i + 1].kind != "=":
                names.append(t.value)
        if len(names) > 8:
            return None
        r.shuffle(names)
        params, given = list(names), list(names)
        for _ in range(r.choice([0, 0, 1, 2, 8])):
            if len(params) < 8:
                at = r.randint(0, len(params))
                params.insert(at, self.name("p"))
                given.insert(at, self.leaf(p))
        f, x = self.name("f"), text[e[0]:e[1]]
        shown = list(params)
        if r.random() < 0.3:
            shown = [n + ": " + r.choice(KINDS + ["any"] * 10) for n in params]
        body = r.choice(["return " + x, "let v_ = %s\n    return v_" % x, "if %s { return %s }\n    return %s" % (r.choice(["true", "false", self.leaf()]), x, x), "for i_ in range(1) { return %s }\n    return null" % x,
                         "try { return %s } finally { let w_ = 1 }" % x, "var v_ = null\n    for i_ in range(3) { v_ = %s }\n    return v_" % x])
        return "fn %s(%s) {\n    %s\n}\n" % (f, ", ".join(shown), body) + text[:e[0]] + "%s(%s)" % (f, ", ".join(given)) + text[e[1]:]

    def outer(self, p):
        """the functions and classes of the file: (start, end, name)"""
        found = []
        for a, b, word, kind, inside in p.statements:
            if word in ("fn", "class", "struct", "enum", "interface", "abstract") and not inside:
                m = re.match(r"(?:abstract\s+)?(?:fn|class|struct|enum|interface)\s+(\w+)", p.text[a:b])
                if m:
                    found.append((a, b, m[1]))
        return found

    # --- statements
    def statement(self, p, limit=700, simple=False):
        some = [s for s in p.statements if s[1] - s[0] <= limit and s[2] not in ("import", "@") and (not simple or s[2] not in ("fn", "class", "struct", "enum", "interface", "abstract", "let", "var"))]
        return self.rng.choice(some) if some else None

    def wrap(self, text, p):
        s = self.statement(p, simple=self.rng.random() < 0.8)
        if not s:
            return None
        r, x, c, d = self.rng, text[s[0]:s[1]], self.leaf(p), self.leaf(p)
        i = self.name("i")
        new = r.choice([
            "if %s { %s }" % (c, x), "if %s { %s } else { %s }" % (c, x, x), "if %s == %s { %s } else if %s { %s } else { %s }" % (c, d, x, d, x, x), "if %s { print(0) } else if %s != %s { %s }" % (c, d, c, x),
            "match %s {\n case %s { %s }\n case 1, 2 { %s }\n case _ { %s }\n}" % (c, r.choice(["int", "0", '"a"', "null", "list", "float", "int if %s" % d]), x, x, x),
            "try { %s } catch e_ { print(e_.message) }" % x, "try { %s } finally { print(1) }" % x, "try { %s\nthrow %s } catch e_ { print(e_.kind) }" % (x, c),
            "for %s in range(%s) { %s }" % (i, r.choice(["1", "2", "3", "0", "5, 0, -2"]), x), "for %s in %s { %s }" % (i, r.choice(LISTS), x),
            "for %s in range(4) { if %s == %s { break }\n%s }" % (i, i, r.choice(["0", "1", "3", "9"]), x), "for %s in range(4) { if %s %% 2 == 0 { continue }\n%s }" % (i, i, x),
            "var %s = 0\nwhile %s < 3 { %s += 1\n%s }" % (i, i, i, x), "while true { %s\nbreak }" % x,
            "for %s, %s in %s { %s\nprint(%s, %s) }" % (i, i + "b", r.choice(LISTS + MAPS), x, i, i + "b"), "if true { %s }" % x])
        return text[:s[0]] + new + text[s[1]:]

    # --- changes that keep to the names and lists of the place: a compiler decides by them what it may leave out
    def near(self, p, s):
        """a small expression that stands in the same block as `s`, or a neighbour of it: x[i] gives x[i + 1], or y[i] of another list"""
        r = self.rng
        around = sorted((b for b in p.blocks if b[0] < s[0] and s[1] <= b[1]), key=lambda b: b[0] - b[1])[-2:]
        home = around[0] if around else (0, len(p.text))
        some = [p.text[a:b] for a, b, kind in p.exprs if home[0] <= a and b <= home[1] and b - a < 40 and "\n" not in p.text[a:b] and kind in ("index", "index", "name", "binary", "member", "literal")]
        places = [e for e in some if re.fullmatch(r"\w+\[[^\[\]]+\]", e)]
        one = r.choice(places if places and r.random() < 0.7 else some or ["1"])
        m = re.fullmatch(r"(\w+)\[([^\[\]]+)\]", one)
        if m and r.random() < 0.6:
            lists = self.lists(p)
            one = "%s[%s%s]" % (r.choice(lists) if lists and r.random() < 0.4 else m[1], m[2], r.choice([" + 1", " - 1", "", " + 0"]))
        return one

    def lists(self, p):
        return sorted(set(re.findall(r"\b(?:let|var)\s+(\w+)[^=\n]*=\s*\[", p.text)) | {m for m in re.findall(r"\b(\w+)\[", p.text) if m in p.bound})

    def asked(self, p, s):
        r = self.rng
        one = "%s %s %s" % (self.near(p, s), r.choice(["<", ">", "==", "!=", ">=", "<="]), r.choice([self.near(p, s), "0", "3", "20", "1.5"]))
        return one if r.random() < 0.8 else "%s %s %s" % (one, r.choice(["and", "or"]), self.asked(p, s))

    def chain(self, text, p):
        """if ... else if ... around a statement, asked with what stands near it, and a look at the same place behind it"""
        r, inner = self.rng, [s for s in p.statements if s[2] not in ("fn", "class", "struct", "enum", "interface", "abstract", "let", "var", "import", "@") and s[1] - s[0] < 300]
        loops = [s for s in inner if any(k[2] in ("for", "while") and k[0] < s[0] and s[1] <= k[1] for k in p.statements)]
        if not inner:
            return None
        s = r.choice(loops if loops and r.random() < 0.8 else inner)
        x, one, two, u = text[s[0]:s[1]], self.asked(p, s), self.asked(p, s), self.name("u")
        seen = re.search(r"\w+\[[^\[\]]+\]", two)
        behind = "%s = %s" % (u, seen[0] if seen else self.near(p, s))
        new = r.choice(["if %s { %s } else if %s { %s }" % (one, x, two, r.choice(["%s = 1" % u, x])), "if %s { %s = 2 } else if %s { %s = 3 } else { %s }" % (one, u, two, u, x),
                        "if %s { %s = 2 } else { if %s { %s } }" % (one, u, two, x), "if %s { %s }\nif %s { %s = 1 }" % (one, x, two, u)]) + "\n" + behind + r.choice(["", "\n" + x])
        text = text[:s[0]] + new + text[s[1]:]
        loop = max((k for k in p.statements if k[2] in ("for", "while") and k[0] < s[0] and s[1] <= k[1]), default=None, key=lambda k: k[0])
        home = loop or s
        end = home[1] + len(new) - (s[1] - s[0])
        return text[:home[0]] + "var %s = 0\n" % u + text[home[0]:end] + "\nprint(%s)" % u + text[end:]

    def walk(self, text, p):
        """a loop over the places of a list of the program"""
        r, lists, s = self.rng, self.lists(p), self.statement(p, 300, simple=True)
        if not lists or not s:
            return None
        x, y, i, t, u = r.choice(lists), r.choice(lists), self.name("i"), self.name("t"), self.name("u")
        at = lambda name: "%s[%s%s]" % (name, i, r.choice(["", " + 1", " - 1", ""]))        # noqa: E731
        one, two, k = at(x), at(y), lambda: r.choice(["0", "1", "3", "20", "0.5", "-1"])
        body = r.choice(["if {one} > {a} {{ {t} += 1 }} else if {two} > {b} {{ {t} += 2 }}", "if {one} > {a} {{ {t} += 1 }} else {{ if {two} > {b} and {one} < {c} {{ {t} += 2 }} else if {two} == {c} {{ {t} += 3 }} }}",
                         "if {one} == {a} {{ continue }}", "if {one} > {a} and {two} > {b} {{ {t} += 1 }}", "{t} = {t} + {one}", "let v_ = {one}\nif v_ > {a} {{ {t} += v_ }}", "{x}[{i}] = {two}", "match {one} {{ case 1, 2 {{ {t} += 1 }}\ncase _ {{ {t} += {two} }} }}"])
        body = body.format(one=one, two=two, a=k(), b=k(), c=k(), t=t, x=x, i=i)
        new = "var %s = %s\nvar %s = 0\nfor %s in range(%s, %s) {\n%s\n%s = %s\n%s = %s * 2 + %s\n}\nprint(%s, %s)" % (
            t, r.choice(["0", "0.0"]), u, i, r.choice(["0", "0", "1"]), r.choice(["len(%s)" % x, "len(%s) - 1" % x, "3", "len(%s) - 1" % y]), body, u, two, t, t, r.choice([one, two, "1"]), t, u)
        return text[:s[1]] + "\n" + new + text[s[1]:]

    def again(self, text, p):
        """a variable gets a value of the same making with other numbers, or another one, behind its declaration; and somebody looks at it"""
        r = self.rng
        some = [s for s in p.statements if s[2] == "var" and re.match(r"var\s+\w+\s*(?::[^=\n]*)?=", text[s[0]:s[1]])]
        if not some:
            return None
        s = r.choice(some)
        m = re.match(r"var\s+(\w+)\s*(?::[^=\n]*)?=\s*", text[s[0]:s[1]])
        name, first = m[1], text[s[0] + m.end():s[1]]
        first = first if len(first) < 80 else "[1, 2, 3]"
        new = re.sub(r"(?<![\w.])\d+(?![\w.])", lambda n: r.choice([n[0], str(int(n[0]) + 2), str(int(n[0]) * 2), "1", "70"]), first)
        if r.random() < 0.35:
            new = r.choice(LISTS + ["[true] * 5", "[false] * 70", "[0] * 4", "[0.5] * 3", "0", "0.5", '"a"', first])
        home = self.same_block(p, s)
        after = r.choice([t for t in home if t[0] >= s[0]] or [s])
        look = r.choice(["", "\nprint(%s)" % name, "\nprint(%s[0])" % name, "\nprint(%s[-1], len(%s))" % (name, name), "\nif %s[0] { print(1) }" % name])
        made = text[:s[0]] if r.random() < 0.7 else None
        text = text[:after[1]] + "\n%s = %s%s" % (name, new, look) + text[after[1]:]
        if made is not None and r.random() < 0.3 and after != s:
            fill = r.choice(["[true] * 3", "[false] * 65", "[0] * 3", "[1.5] * 3", "[]"])
            text = made + "var %s = %s" % (name, fill) + text[s[1]:]
        return text

    def own(self, text, p):
        """a function with lists of its own in front of the program: written, given another length and kind, walked by places with `else if`, looked at.
        The programs of the collection seldom do this inside a function, where the compiler knows the most about a list"""
        r = self.rng
        kind = r.choice(["truth", "truth", "int", "int", "float"])
        item = lambda: r.choice({"truth": ["true", "false"], "int": ["0", "1", "5", "-3", "22", "i", "i * 2"], "float": ["0.0", "1.5", "-2.5", "22.0", "i / 2"]}[kind])        # noqa: E731
        plain = lambda: r.choice({"truth": ["true", "false"], "int": ["0", "1", "5", "22"], "float": ["0.0", "1.5", "22.0"]}[kind])        # noqa: E731
        made = lambda: r.choice(["[%s] * %s" % (plain(), r.choice(["n", "3", "5", "9", "64", "70"]))] * 3 + ["[%s, %s, %s]" % (plain(), plain(), plain())])        # noqa: E731
        # half of them ask a list only by its places and give it only what was made by `[item] * n`: such a list the compiler may keep in a form of its own
        close = r.random() < 0.5
        many = lambda: "[%s] * %s" % (plain(), r.choice(["n", "3", "5", "9", "64", "70", "n * 13"]))        # noqa: E731
        f, names = self.name("own"), ["a_", "b_"]
        place = lambda: "%s[%s]" % (r.choice(names + ["x", "y"]), r.choice(["i", "i", "i", "i + 1", "i - 1", "0", "-1", "2"]))        # noqa: E731

        def asked():
            one = place()
            return one if kind == "truth" else "%s %s %s" % (one, r.choice(["<", ">", "==", "!=", ">="]), plain())

        def body(deep):
            some = []
            for _ in range(r.randint(1, 3)):
                w = r.random()
                if w < 0.35:
                    chain = "if %s { s += 1 } else if %s { s += 2 }" % (asked(), asked())
                    some.append(chain + r.choice(["", " else { s += 3 }", " else if %s { s += 4 }" % asked()]))
                elif w < 0.45:
                    some.append("if %s and %s { s += 5 }" % (asked(), asked()))
                elif w < 0.65:
                    some.append("%s[%s] = %s" % (r.choice(names), r.choice(["i", "i", "0", "i + 1"]), r.choice([item(), place()])))
                elif w < 0.75:
                    some.append("if %s { %s }" % (asked(), r.choice(["continue", "break", "s += 7"])))
                elif w < 0.85 and not deep:
                    some.append("%s = %s" % (r.choice(names), many() if close else made()))
                else:
                    some.append("if %s { s += 11 }" % asked())
            return "\n".join(some + ["s = s % 99991 * 3" + ("" if kind == "truth" else " + " + place())])
        lines = ["var %s = %s" % (n, many() if close else r.choice([made(), made(), "x", "y"])) for n in names] + ["var s = 0", "var i = 0"]
        for _ in range(r.randint(2, 6)):
            w = r.random()
            if w < 0.35:
                lines.append("%s = %s" % (r.choice(names), many() if close else r.choice([made(), made(), "x", "a_", "a_ + b_"])))
            elif w < 0.5:
                lines.append("%s[%s] = %s" % (r.choice(names), r.choice(["0", "1", "-1", "n - 1"]), plain()))
            elif w < 0.85:
                lines.append("for i in range(%s, %s) {\n%s\n}" % (r.choice(["0", "0", "1"]), r.choice(["n", "n - 1", "len(a_)", "len(x) - 1", "3"]), body(0)))
            else:
                lines.append("print(s, %s, len(a_), %s)" % (place().replace("i + 1", "1").replace("i - 1", "0").replace("i", "0"), "len(b_)" if close else r.choice(names)))
        call = "%s([%s], [%s], %s)" % (f, ", ".join(plain() for _ in range(6)), ", ".join(plain() for _ in range(6)), r.choice(["3", "5", "6", "6"]))
        head = re.match(r"(?:\s*(?://[^\n]*|import [^\n]*)?\n)*", text).end()
        return text[:head] + "fn %s(x, y, n) {\n%s\nreturn [s, %s, a_[0], b_[-1]]\n}\nfor k_ in range(2) { try { print(%s) } catch e { print(e.message) } }\n" % (f, "\n".join(lines), "a_[len(a_) - 1], b_[len(b_) div 2]" if close else "a_, b_", call) + text[head:]

    def begin(self, text, p):
        """the first thing that a function does is something that needs none of its parameters"""
        r = self.rng
        some = [(m.end(), m[1]) for m in re.finditer(r"\bfn\s*\w*\(([^(){}]*)\)\s*(?:->\s*[^{\n]+)?\{", text)]
        if not some:
            return None
        at, params = r.choice([one for one in some if one[1]] or some)
        first = r.choice(['let k_ = "<" + "b" + ">"', "let k_ = [1] + [2]", "let k_ = str(12)", "let k_ = 4611686018427387903 + 4611686018427387903", 'print("a" + "b")', "let k_ = [0] * 3", "let k_ = {}", "let k_ = 7 / 2",
                          "let k_ = fn() => 1"])
        name = re.match(r"\s*(\w+)", params)
        return text[:at] + "\n" + first + (r.choice(["", "\nprint(k_, %s)" % name[1], "\nprint(%s)" % name[1]]) if name and "k_" in first else "") + "\n" + text[at:]

    def same_block(self, p, s):
        """the statements that stand beside `s`"""
        around = [b for b in p.blocks if b[0] < s[0] and s[1] <= b[1]]
        home = max(around) if around else (-1, len(p.text) + 1)
        return sorted(t for t in p.statements if home[0] < t[0] and t[1] <= home[1] and not any(b != home and home[0] < b[0] < t[0] and t[1] <= b[1] for b in p.blocks))

    def order(self, text, p):
        s = self.statement(p)
        if s:
            beside = self.same_block(p, s)
            at = beside.index(s) if s in beside else -1
            if 0 <= at < len(beside) - 1 and beside[at + 1][0] >= s[1]:
                n = beside[at + 1]
                return text[:s[0]] + text[n[0]:n[1]] + text[s[1]:n[0]] + text[s[0]:s[1]] + text[n[1]:]

    def twice(self, text, p):
        s = self.statement(p, 300, simple=True)
        if s:
            return text[:s[1]] + "\n" + text[s[0]:s[1]] + text[s[1]:]

    def gone(self, text, p):
        s = self.statement(p, 300)
        if s:
            return text[:s[0]] + ("print(%s)" % self.leaf(p) if self.rng.random() < 0.5 else "") + text[s[1]:]

    def show(self, text, p):
        s = self.statement(p, 300, simple=True)
        if s and p.bound:
            return text[:s[1]] + "\nprint(%s)" % self.rng.choice(sorted(p.bound)) + text[s[1]:]

    def alias(self, text, p):
        """let X = E, and a second name for X behind it that some of the later places use"""
        r = self.rng
        some = [s for s in p.statements if s[2] in ("let", "var") and re.match(r"(?:let|var)\s+\w+\s*(?::[^=\n]*)?=", text[s[0]:s[1]])]
        if not some:
            return None
        s = r.choice(some)
        old = re.match(r"(?:let|var)\s+(\w+)", text[s[0]:s[1]])[1]
        new, home = self.name("y"), self.same_block(p, s)
        end = home[-1][1]
        out, last = text[:s[1]] + "\n%s %s = %s" % (r.choice(["let", "var"]), new, old), s[1]
        for i, t in enumerate(p.tokens):
            if t.kind == "ID" and t.value == old and s[1] <= p.at[i] < end and p.tokens[i - 1].kind != "." and r.random() < 0.4:
                out += text[last:p.at[i]] + new
                last = p.end[i]
        return out + text[last:]

    def make_global(self, text, p):
        some = [s for s in p.statements if s[4] and s[2] in ("let", "var") and re.match(r"(?:let|var)\s+\w+\s*=", text[s[0]:s[1]])]
        if some:
            s = self.rng.choice(some)
            name = re.match(r"(?:let|var)\s+(\w+)", text[s[0]:s[1]])[1]
            return "var %s = %s\n" % (name, self.rng.choice(["null", "0", "0.0", '""', "[]", "{}"])) + text[:s[0]] + re.sub(r"^(?:let|var)\s+", "", text[s[0]:s[1]]) + text[s[1]:]

    def make_local(self, text, p):
        """what stands outside of functions moves into one"""
        top = [s for s in sorted(p.statements) if not any(b[0] < s[0] and s[1] <= b[1] for b in p.blocks)]
        head = "\n".join(text[s[0]:s[1]] for s in top if s[2] in ("import", "class", "struct", "enum", "interface", "abstract", "@"))
        rest = "\n".join(text[s[0]:s[1]] for s in top if s[2] not in ("import", "class", "struct", "enum", "interface", "abstract", "@"))
        f = self.name("main")
        return "%s\nfn %s() {\n%s\n}\n%s\n" % (head, f, rest, self.rng.choice(["%s()" % f, "%s()\n%s()" % (f, f), "for i_ in range(2) { %s() }" % f, "try { %s() } catch e_ { print(e_) }" % f]))

    def promise(self, text, p):
        r = self.rng
        kind = r.random()
        if kind < 0.5:
            some = [m.end(1) for m in re.finditer(r"\b(?:let|var)\s+(\w+)(?=\s*=)", text)]
        elif kind < 0.8:
            some = [m.end() for m in re.finditer(r"\bfn\s*\w*\(\w+", text)] + [m.end() for m in re.finditer(r"\bfn\s*\w*\([^(){}:]*,\s*\w+", text)]
        else:
            some = [m.end() for m in re.finditer(r"\bfn \w+\([^(){}]*\)", text)]
        if some:
            at = r.choice(some)
            return text[:at] + (": " if kind < 0.8 else " -> ") + r.choice(KINDS) + text[at:]

    WAYS = [swap] * 3 + [operator] * 3 + [number] * 3 + [words, instead, instead, instead] + [around] * 3 + [out] * 4 + [wrap] * 6 + [order] * 2 + [twice, gone, show, show] + [alias] * 3 + [make_global] * 2 + \
           [make_local, promise, promise] + [chain] * 5 + [walk] * 4 + [again] * 5 + [own] * 5 + [begin] * 3

    def program(self, text):
        p, bad = parses(text), bad_names(text)
        wanted, tries = self.rng.choice([1, 2, 3, 3, 4, 5, 6, 8]), 0
        while wanted and tries < 60:
            tries += 1
            new = self.change(text, p)
            if new and new != text and len(new) < 30000 and allowed(new):
                q = parses(new)
                if q and q.used <= PURE and (self.rng.random() < 0.01 or bad_names(new) <= bad):
                    text, p, wanted = new, q, wanted - 1
        return text


# ------------------------------------------------------------------------------------------------- the runs
def limits(memory, seconds):
    def set_them():
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds + 1))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (20 << 20, 20 << 20))
    return set_them


# what is known to be called differently in the reference and is no fault of a program (KNOWN_LIMITATIONS.md): the kinds of functions
FUNCTION = re.compile(r"\b(?:function|Function|builtin_function_or_method|RecordType|VMRecord|Closure|Method|method|BoundMethod)\b(?=' object|$|\W)")


def said(name):
    text = re.sub(re.escape(os.getcwd()) + r"/p\d*\.yus|\bp\d*\.yus(?=:)", "p.yus", Path(name).read_bytes()[:OUTPUT].decode("utf-8", "replace"))
    return FUNCTION.sub("function", text).replace("ListBuilder", "list_builder").replace("StringBuilder", "string_builder").replace("ByteBuffer", "byte_buffer")


def started(command, seconds, memory, env=None):
    """(stdout, status, stderr); the status "time" when it took too long"""
    with open("o", "wb") as o, open("e", "wb") as e:
        p = subprocess.Popen([str(c) for c in command], stdin=subprocess.DEVNULL, stdout=o, stderr=e, preexec_fn=limits(memory, seconds), start_new_session=True, env={**os.environ, **(env or {})})
        try:
            status = p.wait(seconds * 3)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            status = "time"
    if status in (-signal.SIGXCPU, -signal.SIGKILL):
        status = "time"
    return said("o"), status, said("e")


def reference(source):
    """`yumiscript.py run` in a copy of this process: the start of Python is paid once"""
    child = os.fork()
    if child == 0:
        status = 70
        try:
            os.setsid()
            for number, name in ((1, "o"), (2, "e")):
                os.dup2(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), number)
            os.dup2(os.open("/dev/null", os.O_RDONLY), 0)
            limits(3 << 30, 2)()
            sys.stdout = os.fdopen(1, "w", encoding="utf-8", closefd=False)
            sys.stderr = os.fdopen(2, "w", encoding="utf-8", closefd=False, buffering=1)
            import yumiscript
            status = yumiscript.main(["run", str(source)]) or 0
        except SystemExit as end:
            status = end.code if isinstance(end.code, int) else 1 if end.code else 0
        except BaseException:
            import traceback
            traceback.print_exc()
            status = 71
        finally:
            try:
                sys.stdout.flush()
                sys.stderr.flush()
            finally:
                os._exit(status)
    end = time.time() + 8
    while True:
        done, how = os.waitpid(child, os.WNOHANG)
        if done:
            status = os.waitstatus_to_exitcode(how)
            break
        if time.time() > end:
            os.killpg(child, signal.SIGKILL)
            os.waitpid(child, 0)
            status = "time"
            break
        time.sleep(0.002)
    if status in (-signal.SIGXCPU, -signal.SIGKILL):
        status = "time"
    return said("o"), status, said("e")


def reason(stderr):
    """the text and the place of an error and who called, without folders and the excerpt of the source"""
    lines = [line for line in stderr.split("\n") if not line.startswith("  go_ called at ")]
    kept = [line.replace("p.yus:", "") for i, line in enumerate(lines) if i == 0 or " called at " in line or line.startswith("  ... ")]
    return "\n".join(kept).strip()


ENDLESS = re.compile(r"recursion|nested too|too deep|stack overflow|out of memory|MemoryError|calls inside|Exceeds the limit|too large to|cannot fit|OverflowError|step limit|File too large|too long to iterate|: native: |\bcomplex\b|N?: expected an integer$|\d: expected an integer\n", re.I)


class Judge:
    """compares one program; `ways` are the builds and runs"""

    def __init__(self, folder):
        self.source = Path(folder) / "p.yus"
        self.compiler = "/yumic" if os.environ.get("YUMI_FUZZ_BOX") else SEED
        self.refused, self.left, self.begun = {}, {}, time.time()

    def built(self, target, *options):
        return started([self.compiler, "build", self.source, "-o", target, "--profile=v3", *options], 60, 6 << 30)

    def judge(self, text, seed=0, only=None):
        """[(name, got, want)] of what differs, or None when the program compares nothing"""
        self.source.write_text(text, encoding="utf-8")
        want = reference(self.source)
        if want[1] == "time" or len(want[0]) >= OUTPUT or ENDLESS.search(want[2]) or ENDLESS.search(want[0]):
            self.leave("endless or too large")
            return None
        if want[1] == 71 or "Traceback (most" in want[2]:
            return [("the reference falls over", ("", 71, want[2][-600:]), ("", 0, ""))]
        jobs = [("native", "b", [], [["./b"]], {}), ("collector", "b", None, [["./b"]], {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}), ("--no-opt", "n", ["--no-opt"], [["./n"]], {}),
                ("--check-elided", "c", ["--check-elided"], [["./c"]], {})]
        if only is None and seed % 3:
            del jobs[3 if seed % 3 == 1 else 2]
        if (seed % 25 == 0 or only) and QEMU:
            jobs.append(("ARM64", "a", ["--target=aarch64-linux"], [[QEMU, "./a"]], {}))
        if (seed % 25 == 0 or only) and NODE:
            jobs.append(("WebAssembly", "w", ["--target=wasm32"], [[NODE, ROOT / "selfhost/native/targets/wasm/host/run_node.js", "./w"]], {}))
        found = []
        for name, target, options, (command,), env in jobs:
            if only and name not in only and not (name == "native" and "collector" in only):
                continue
            if options is not None:
                b = self.built(target, *options)
                if b[1] != 0:
                    said = (b[0] + b[2]).strip()
                    first = reason(said)
                    if "native: unsupported: " in first or "unknown name: " in want[2] and b[1] == 1:
                        self.refused[re.sub(r"\d+|'[^']*'|\"[^\"]*\"", "N", first.split("unsupported: ")[-1])[:90]] = text
                        self.leave("refused by the build")
                        return None
                    if b[1] not in (1, 2, 3) or re.search(r"internal|native: |Traceback|index out of|Hint|not subscriptable|NoneType", first):
                        found.append((name + " build", (b[0], b[1], b[2]), want))
                    elif want[1] == 0:
                        self.refused[re.sub(r"\d+|'[^']*'|\"[^\"]*\"", "N", re.sub(r"^(?:YumiScript error: )?(?:\S*?\d+:\d+: )?", "", first).split("\n")[0])[:90]] = text
                        self.leave("refused by the build")
                        return found or None
                    return found
            slow = name in ("collector", "ARM64", "WebAssembly", "--check-elided")
            got = started(command, 8 if slow else 6, (64 << 30) if name in ("ARM64", "WebAssembly") else 6 << 30, env)
            if got[1] == "time" and slow or ENDLESS.search(got[2]) or ENDLESS.search(got[0]):
                self.leave("too slow or too large when built")
                continue
            if "unknown name: " in want[2] and (got[:2] != want[:2] or reason(got[2]) != reason(want[2])):
                self.leave("a name that is used above its declaration")
                return None
            if got[0] != want[0] or got[1] != want[1] or reason(got[2]) != reason(want[2]):
                found.append((name, got, want))
        return found

    def together(self, texts, number):
        """the same for several programs, each a file that one program imports: most of the time of a build goes into what every program needs.  {index: difference, None, or "alone"}: what this
        way cannot tell, and what differs, is looked at alone"""
        answers, wants = {}, {}
        for i, text in enumerate(texts):
            text = in_a_function(text)
            Path("p%d.yus" % i).write_text(text + "go_()\n", encoding="utf-8")
            want = reference(Path(os.getcwd()) / ("p%d.yus" % i))
            if want[1] == "time" or len(want[0]) >= OUTPUT or ENDLESS.search(want[2]) or ENDLESS.search(want[0]):
                self.leave("endless or too large")
                answers[i] = None
            elif want[1] == 71 or "Traceback (most" in want[2]:
                answers[i] = "alone"
            elif parses(text) is None or bad_names(text):
                answers[i] = "alone"
            else:
                Path("p%d.yus" % i).write_text(text, encoding="utf-8")
                wants[i] = want
        self.last = wants
        jobs = [("native", "b", [], ({}, {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"})), ("--no-opt", "n", ["--no-opt"], ({},)), ("--check-elided", "c", ["--check-elided"], ({},))]
        for name, target, options, ways in (jobs[0], jobs[1 + number % 2])[:1 if "--hunt" in sys.argv else 2]:
            while True:
                these = [i for i in wants if i not in answers]
                if not these:
                    return answers
                Path("m.yus").write_text("let which = cli.args()[0]\n" + "".join('import "p%d.yus" as p%d\nif which == "%d" { p%d.go_() }\n' % (i, i, i, i) for i in these), encoding="utf-8")
                b = started([self.compiler, "build", "m.yus", "-o", target, "--profile=v3", *options], 60, 6 << 30)
                if b[1] == 0:
                    break
                named = re.search(r"\bp(\d)\.yus:\d", Path("o").read_text(errors="replace") + Path("e").read_text(errors="replace"))
                self.tell("build %s: %s" % (target, said("o")[:200] + said("e")[:200]))
                if named is None or int(named[1]) not in these:
                    answers.update((i, "alone") for i in these)
                    return answers
                answers[int(named[1])] = "alone"
            for i in these:
                for env in ways:
                    got = started(["./" + target, str(i)], 8, 6 << 30, env)
                    if got[1] == "time" and env or ENDLESS.search(got[2]) or ENDLESS.search(got[0]):
                        self.leave("too slow or too large when built")
                    elif got[0] != wants[i][0] or got[1] != wants[i][1] or reason(got[2]) != reason(wants[i][2]):
                        answers[i] = "alone"
                        self.tell("%s %s\n  want %s\n  got  %s" % (name, env, wants[i], got))
        return answers

    def tell(self, text):
        if "--talk" in sys.argv:
            print("[%.1f] %s" % (time.time() - self.begun, text[:900]), flush=True)

    def leave(self, why):
        self.left[why] = self.left.get(why, 0) + 1


def kind_of(found):
    """what a difference looks like without its numbers: two programs with the same look are most likely one fault"""
    name, got, want = found[0]
    a, b = want[0].split("\n"), got[0].split("\n")
    i = next((i for i in range(max(len(a), len(b))) if a[i:i + 1] != b[i:i + 1]), None)
    plain = lambda s: re.sub(r"-?\d+(?:\.\d+)?|'[^']*'|\"[^\"]*\"", "N", s)[:80]         # noqa: E731
    if got[:2] == want[:2] and reason(want[2]).split("\n")[0] == reason(got[2]).split("\n")[0]:
        return "%s | who called" % name
    if got[1] != want[1] or i is None:
        return "%s | %s %s | %s %s" % ("+".join(f[0] for f in found), want[1], plain(reason(want[2]).split("\n")[0]), got[1], plain(reason(got[2]).split("\n")[0]))
    if want[1] == 0 or a[i:i + 1]:
        return "%s | line | %s | %s" % ("+".join(f[0] for f in found), plain("".join(a[i:i + 1])), plain("".join(b[i:i + 1])))
    return "%s | output" % name


# counted and not looked into: both programs stop at the same place, only the words differ
KNOWN = [(re.compile(r"\| 1 YumiScript error: N:N: (std\.|unhashable)[^|]*\| 1 "), "an argument of a wrong kind for a function of the library, or two mistakes in one map: which one is named"),
         (re.compile(r"\| 0  \| 1 YumiScript error: N:N: std\."), "a function of the library that takes less than the reference's"),
         (re.compile(r"\| 1 YumiScript error: N:N: .* has no (N|method N).*\| 1 YumiScript error: "), "a built program looks for the method after it has worked out the arguments (KNOWN_LIMITATIONS.md)"),
         (re.compile(r"line \| p\.yus:N:N: std\."), "an argument of a wrong kind for a function of the library: other words"),
         (re.compile(r"\| [^|]*\| [^|]*is immutable"), "a name that may not change, and a mistake in what it should get: which of the two is said first")]


def same_kind(one, two):
    """while a program is made smaller the numbers may change, the way it differs may not"""
    look = lambda found: (found[0][0], found[0][1][1] if isinstance(found[0][1][1], str) or found[0][1][1] < 0 else found[0][1][1] == found[0][2][1], found[0][1][0] == found[0][2][0])       # noqa: E731
    return bool(one) and bool(two) and look(one) == look(two)


def smaller(judge, text, found, seconds=80):
    """leaves out statements and puts simple things in the place of others as long as the difference stays"""
    end, only = time.time() + seconds, {found[0][0].replace(" build", "")}
    keeps = lambda new: allowed(new) and same_kind(judge.judge(new, 0, only), found)     # noqa: E731
    changed = True
    while changed and time.time() < end:
        changed = False
        p = parses(text)
        if p is None:
            return text
        tried = [(a, b, "") for a, b, *_ in sorted(set(p.statements), key=lambda s: s[0] - s[1])]
        for a, b, word, kind, _ in sorted(set(p.statements), key=lambda s: s[0] - s[1]):
            for x, y in p.blocks:
                if a < x and y <= b and word not in ("fn", "class", "struct", "enum", "interface", "abstract"):
                    tried.append((a, b, text[x + 1:y - 1].strip()))
        for a, b, kind in sorted(set(p.exprs), key=lambda e: e[0] - e[1]):
            if b - a > 1:
                tried += [(a, b, word) for word in ("0", "1", "null", "[]") if b - a > len(word)] + [(a, b, text[x:y]) for x, y, _ in set(p.exprs) if a <= x and y <= b and y - x < b - a and y - x > 1][:6]
        for a, b, new in tried:
            if time.time() > end:
                break
            candidate = re.sub(r"\n\s*\n+", "\n", text[:a] + new + text[b:])
            if len(candidate) < len(text) and parses(candidate) and keeps(candidate):
                text, changed = candidate, True
                break
    return text


# ------------------------------------------------------------------------------------------------- the programs
def allowed(text):
    from yumiscript_core.frontend import std_names
    if FORBIDDEN.search(text):
        return False
    named = set(re.findall(r"\bimport\s+std\.(\w+)", text)) | {m for m in re.findall(r"(?<![\w.\"'])([a-z_]\w*)\s*\.", text) if m in std_names()}
    return named <= PURE


def corpus():
    """[(name, text)]: every program of the tree of one file that touches nothing"""
    import doc_blocks
    found = {}
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.yus")):
            text = path.read_text(encoding="utf-8", errors="replace")
            if text.count("\n") <= MAX_LINES:
                found[str(path.relative_to(ROOT))] = text
    for page in doc_blocks.documents():
        for n, block in enumerate(doc_blocks.blocks(page)):
            if block.is_yumiscript and "error" not in block.info:
                found["%s:%d" % (page, n)] = block.text
    # loops that measure speed: a few rounds are enough here
    found = {name: re.sub(r"(?<![\w.])\d[\d_]{3,7}(?![\w.])", lambda m: "40", text) for name, text in found.items()}
    return [(name, text) for name, text in found.items() if len(text) > 25 and allowed(text) and (lambda p: p and p.used <= PURE)(parses(text))]


def main():
    words = [w for w in sys.argv[1:] if not w.startswith("--")]
    enter_the_box()
    os.chdir(os.environ.get("TMPDIR", "."))
    sys.setrecursionlimit(20000)
    import yumiscript  # noqa: F401        (loaded before the first fork)
    import yumiscript_core.bytecode, yumiscript_core.runtime, yumiscript_core.diagnostic  # noqa: E401, F401
    judge = Judge(os.getcwd())
    if "--again" in sys.argv:
        text = Path(words[0]).read_text(encoding="utf-8")
        found = judge.judge(text)
        if found and "--small" in sys.argv:
            text = smaller(judge, text, found, 900)
            print(text + "\n----")
            found = judge.judge(text)
        for name, got, want in found or []:
            print("== %s\nwant %s\ngot  %s" % (name, want, got))
        print("same" if found == [] else "compares nothing: %s %s" % (judge.left, list(judge.refused)) if found is None else "differs: " + kind_of(found))
        return 1 if found else 0
    programs = corpus()
    if "--corpus" in sys.argv:
        print("\n".join(name for name, _ in programs))
        print(len(programs), "programs")
        return 0
    first, count = int(words[0]) if words else 1, int(words[1]) if len(words) > 1 else 50
    kinds, known, compared, ran, lines, hits = {}, {}, 0, 0, 0, 0
    for start in range(first, first + count, 8):
        batch = []
        for seed in range(start, min(start + 8, first + count)):
            rng = random.Random(seed)
            name, text = rng.choice(programs)
            batch.append((seed, name, Mutator(rng, programs).program(text)))
        answers = judge.together([text for _, _, text in batch], start // 8)
        for i, want in judge.last.items():
            compared += 1
            ran += want[1] == 0
            lines += want[0].count("\n")
        for i, (seed, name, text) in enumerate(batch):
            only = {"native"} if "--hunt" in sys.argv else None
            found = judge.judge(text, seed, only) if answers.get(i) == "alone" or i in judge.last and seed % 8 == 0 and not only else []
            if not found and answers.get(i) == "alone":
                # what a function does with its own names is another way through the compiler than what a file does
                text = in_a_function(text) + "go_()\n"
                found = judge.judge(text, seed, only) if parses(text) else []
            if not found:
                continue
            if "--hunt" in sys.argv:
                judge.compiler = FIXED
                there = judge.judge(text, seed, only)
                judge.compiler = "/yumic"
                if there == [] or there and kind_of(there) != kind_of(found) and "unsupported" not in kind_of(there):
                    hits += 1
                    print("HIT %d: seed %d, %d compared, from %s\n    %s" % (hits, seed, compared, name, kind_of(found)), flush=True)
                    if hits == 1:
                        print(smaller(judge, text, found).strip(), flush=True)
                continue
            kind = next((words for look, words in KNOWN if look.search(kind_of(found))), kind_of(found))
            if any(kind == words for _, words in KNOWN):
                known[kind] = known.get(kind, 0) + 1
                continue
            kinds[kind] = kinds.get(kind, 0) + 1
            if kinds[kind] == 1:
                small = smaller(judge, text, found)
                again = judge.judge(small) or found
                name_, got, want = again[0]
                print("\n=== seed %d from %s\n    %s\n%s\n--- %s\n want %s | %s\n got  %s | %s" % (seed, name, kind, small.strip(), name_, want[1], (repr(want[0][-150:]) + reason(want[2]))[-400:], got[1], (repr(got[0][-150:]) + reason(got[2]))[-400:]), flush=True)
                if os.environ.get("YUMI_FUZZ_KEEP"):
                    Path(os.environ["YUMI_FUZZ_KEEP"], "seed%d.yus" % seed).write_text(small, encoding="utf-8")
                    Path(os.environ["YUMI_FUZZ_KEEP"], "seed%d.whole.yus" % seed).write_text(text, encoding="utf-8")
        if (start - first) % 200 == 0:
            print("... seed %d, %d compared, %d ran to their end, %d lines" % (start, compared, ran, lines), flush=True)
    print("\n%d changed programs from seed %d: %d compared, %d kinds of differences; left out: %s" % (count, first, compared, len(kinds), judge.left))
    print("%d ran to their end, %d lines printed" % (ran, lines))
    for kind, n in sorted(known.items()):
        print("%5d  known: %s" % (n, kind))
    for kind, n in sorted(kinds.items(), key=lambda k: -k[1]):
        print("%5d  %s" % (n, kind))
    for what in sorted(judge.refused):
        print("   the build refuses: " + what)
    return 1 if kinds else 0


if __name__ == "__main__":
    sys.exit(main())
