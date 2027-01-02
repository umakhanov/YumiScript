"""files.walk, files.lines, csv.records, json.encode(value, indent), json.load, json.save and cli.options: the native program (selfhost/std/_more_NAME.yus) and the reference (yumiscript_core/stdlib_more.py) give
the same answers, and both are compared with Python's os.walk, csv.DictReader, json.dumps and with command lines written out here.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_std_more
"""
import csv
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"

GIVEN = '''import std.files as files
import std.json as json
import std.csv as csv
import std.cli as cli
fn try_it(work) { try { print(json.encode(work())) } catch e { print("ERR " + e) } }
for step in json.parse(files.read_text(cli.args()[0])) {
    if step[0] == "walk" { try_it(fn() => files.walk(step[1])) }
    if step[0] == "walk2" { try_it(fn() => files.walk(step[1], step[2])) }
    if step[0] == "lines" {
        try_it(fn() {
            var got = []
            for line in files.lines(step[1]) { got.add(line) }
            if step[2] { return [len(got), got == files.read_text(step[1]).lines()] }
            return got
        })
    }
    if step[0] == "csv" { try_it(fn() => csv.records(step[1])) }
    if step[0] == "load" { try_it(fn() => json.load(step[1])) }
    if step[0] == "save" { try_it(fn() => json.save(step[1], step[2])) }
    if step[0] == "save fn" { try_it(fn() => json.save(step[1], [1, try_it])) }
    if step[0] == "json" { try_it(fn() => json.encode(step[1], step[2])) }
}
'''

OPTIONS = '''import std.cli as cli
import std.json as json
let o = cli.options({"top": 3, "min": 1.5, "name": "", "loud": false, "dry_run": true, "tag": ["all"], "log": null}, "FILE [OUT...]")
print(json.encode(o))
'''


class Case(unittest.TestCase):
    maxDiff = 3000

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="yumiscript-more-")
        cls.dir = Path(cls.tmp.name)
        cls.built = {}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def commands(self, name, text):
        """the same program as a native binary and under the reference"""
        source = self.dir / (name + ".yus")
        if name not in self.built:
            source.write_text(text, encoding="utf-8")
            done = subprocess.run([str(SEED), "build", str(source), "-o", str(self.dir / name), "--profile=v3"], capture_output=True, text=True, timeout=600)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.built[name] = True
        return {"native": [str(self.dir / name)], "reference": [sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)]}

    def both(self, steps):
        (self.dir / "steps.json").write_text(json.dumps(steps), encoding="utf-8")
        out = {}
        for who, command in self.commands("given", GIVEN).items():
            done = subprocess.run([*command, *(["--"] if who == "reference" else []), str(self.dir / "steps.json")], capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, who + done.stderr[-1500:])
            out[who] = [re.sub(r"^ERR (\S+:\d+:\d+: )?(std\.[a-z_.]+: )?", "ERR ", line) for line in done.stdout.splitlines()]
            self.assertEqual(len(out[who]), len(steps), who)
        self.assertEqual(out["native"], out["reference"])
        return out["native"]


class WalkTests(Case):
    def test_a_tree(self):
        top = self.dir / "tree"
        for name in ("a.txt", "b/c.txt", "b/d/e.TXT", "b/d/f.txt.bak", "b-1/x.txt", "é/ж.txt", "b/.hidden.txt", "empty"):
            path = top / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.mkdir() if name == "empty" else path.write_text("x")
        os.symlink("..", top / "b" / "up")                 # a circle
        os.symlink("../a.txt", top / "b" / "link.txt")
        os.symlink("nowhere", top / "b" / "dead.txt")
        os.mkfifo(top / "pipe.txt")
        want = lambda front, ending: sorted(front + "/" + str(p.relative_to(top)) for p in top.rglob("*") if p.is_file() and p.name.endswith(ending))
        got = self.both([["walk", str(top)], ["walk2", str(top), ".txt"], ["walk2", str(top) + "//", ".txt"], ["walk2", str(top), ".zip"], ["walk", str(top / "empty")]])
        self.assertEqual([json.loads(x) for x in got], [want(str(top), ""), want(str(top), ".txt"), want(str(top), ".txt"), [], []])
        self.assertEqual(len(json.loads(got[1])), 6)

    def test_no_folder(self):
        for command in self.commands("given", GIVEN).values():
            (self.dir / "s.json").write_text(json.dumps([["walk", str(self.dir / "nothing")], ["walk", str(self.dir / "s.json")]]))
            done = subprocess.run([*command, str(self.dir / "s.json")], capture_output=True, text=True, timeout=100)
            self.assertEqual([line[:4] for line in done.stdout.splitlines()], ["ERR ", "ERR "], done.stderr)


class RemoveTreeTests(Case):
    """files.remove_tree.  What it says no to is tested on the text of the library with its removing calls replaced by a list: a test must not be able to remove anything outside of its folder"""
    def dry(self, home, work, names):
        text = (ROOT / "selfhost/std/_more_files.yus").read_text()
        text = text[text.index("// is `inner` the folder"):]
        text = re.sub(r"native\.remove(_dir)?\(([^()]*(\([^()]*\))?)\)", r"gone.add(\2)", text)
        self.assertNotIn("native.remove", text)
        (work / "dry.yus").write_text("import std.files as native\nvar gone = []\n" + text + "\nfor name in cli.args() {\n    gone = []\n    try {\n        remove_tree(name)\n"
                                       "        print(gone)\n    } catch e { print(e.message) }\n}\n")
        subprocess.run([str(SEED), "build", "dry.yus", "-o", "dry", "--profile=v3"], cwd=work, check=True, capture_output=True)
        native = subprocess.run(["./dry", *names], cwd=work, env={**os.environ, "HOME": str(home)}, capture_output=True, text=True, timeout=60).stdout.splitlines()
        reference = ("import sys; sys.path.insert(0, %r)\nfrom yumiscript_core import stdlib_more as more\nmore.shutil.rmtree = more.os.unlink = lambda path: None\n"
                     "for name in sys.argv[1:]:\n    try: more.remove_tree(name); print('removed')\n    except Exception as e: print('std.files.remove_tree: ' + str(e))\n" % str(ROOT))
        other = subprocess.run([sys.executable, "-c", reference, *names], cwd=work, env={**os.environ, "HOME": str(home)}, capture_output=True, text=True, timeout=60).stdout.splitlines()
        self.assertEqual(["removed" if line.startswith("[") else line for line in native], other)
        return native

    def test_what_it_says_no_to(self):
        top = Path(os.path.realpath(tempfile.mkdtemp(dir=self.dir)))
        home, work = top / "home/ann", top / "work"
        for folder in (home, work / "t/a", top / "keep"):
            folder.mkdir(parents=True)
        for folder in (top / "WORK", top / "home/ANN"):          # one folder with the small ones on a Mac and on Windows, another one here: refused everywhere
            folder.mkdir(exist_ok=True)
        (work / "t/a/f").write_text("1")
        (work / "file").write_text("1")
        os.symlink("../../keep", work / "t/link")
        os.symlink("../keep", work / "l")
        no = "std.files.remove_tree: "
        cases = {"t": '["t/link", "t/a/f", "t/a", "t"]', "l": '["l"]', "l/": '["l"]', "file": no + "file is no folder; files.remove removes a file", "nothing": no + "[Errno 2] No such file or directory: 'nothing'",
                 "": no + "the name of the folder is empty", "  ": no + "the name of the folder is empty", ".": no + ". is the folder where the program works", "..": no + ".. holds the folder where the program works",
                 "../work/": no + "../work is the folder where the program works", "l/../work": no + "l/../work is the folder where the program works", "../home": no + "../home holds the home folder",
                 "../home/ann": no + "../home/ann is the home folder", "../WORK": no + "../WORK is the folder where the program works",
                 "../home/ANN": no + "../home/ANN is the home folder", "/": no + "/ is the whole disk", "//": no + "/ is the whole disk"}
        self.assertEqual(self.dry(home, work, list(cases)), [text.replace('"', "") for text in cases.values()])

    def test_a_folder_goes_and_what_a_link_points_to_stays(self):
        for who in ("native", "reference"):
            top = Path(tempfile.mkdtemp(dir=self.dir))
            (top / "keep/deep").mkdir(parents=True)
            (top / "keep/deep/a.txt").write_text("x")
            (top / "t/é 1/b/c").mkdir(parents=True)
            for name in ("t/.hidden", "t/é 1/f", "t/é 1/b/c/g"):
                (top / name).write_text("1")
            os.symlink("../keep", top / "t/link")
            os.symlink("../../keep/deep/a.txt", top / "t/é 1/file link")
            os.symlink("nowhere", top / "t/dead")
            os.symlink("keep", top / "alone")
            os.mkfifo(top / "t/pipe")
            command = self.commands("remove", 'for name in cli.args() { print(files.remove_tree(name)) }\n')[who]
            done = subprocess.run([*command, *(["--"] if who == "reference" else []), "t/", "alone"], cwd=top, capture_output=True, text=True, timeout=100)
            self.assertEqual((done.returncode, done.stdout), (0, "null\nnull\n"), done.stderr)
            self.assertEqual(sorted(str(p.relative_to(top)) for p in top.rglob("*")), ["keep", "keep/deep", "keep/deep/a.txt"])

    def test_one_file(self):
        """files.remove: a file or a link, false when there is none; a folder is an error"""
        for who, command in self.commands("remove_one", 'for name in cli.args() { try { print(files.remove(name)) } catch e { print(e.message) } }\n').items():
            top = Path(tempfile.mkdtemp(dir=self.dir))
            (top / "folder").mkdir()
            (top / "a").write_text("x")
            (top / "b").write_text("x")
            os.symlink("b", top / "link")
            done = subprocess.run([*command, *(["--"] if who == "reference" else []), "a", "a", "a/b", "link", "folder"], cwd=top, capture_output=True, text=True, timeout=100)
            self.assertEqual(done.stdout, "true\nfalse\nfalse\ntrue\nstd.files.remove: [Errno 21] Is a directory: 'folder'\n", (who, done.stderr))
            self.assertEqual(sorted(p.name for p in top.iterdir()), ["b", "folder"])


class BitTests(Case):
    def test_the_bits_of_numbers(self):
        """math.bit_and, bit_or, bit_xor, bit_not, shift_left, shift_right: small, large and negative numbers and what is refused, as in Python"""
        want = (ROOT / "tests/fixtures/number_bits.txt").read_text()
        for who, command in self.commands("bits", (ROOT / "tests/fixtures/number_bits.yus").read_text()).items():
            for stress in ({}, {"YUMI_GC_STRESS": "1", "YUMI_HEAP_CHECK": "1"}):
                self.assertEqual(subprocess.run(command, capture_output=True, text=True, timeout=200, env={**os.environ, **stress}).stdout, want, who)
        rows = [line.split() for line in want.splitlines()[1:362]]
        self.assertEqual(rows, [[str(n) for n in (a, b, a & b, a | b, a ^ b)] for a, b in ((int(r[0]), int(r[1])) for r in rows)])


class NumberTests(Case):
    def test_the_functions_of_numbers(self):
        """math.tan ... math.hypot: the native program and the reference say the same to the last bit, and Python's own functions nearly so"""
        import math
        text, place = (ROOT / "tests/fixtures/number_functions.yus").read_text(), re.compile(r"^\S*?\.yus:\d+:\d+: ", re.M)
        said = {who: place.sub("", subprocess.run(command, capture_output=True, text=True, timeout=200, env=os.environ).stdout) for who, command in self.commands("numbers", text).items()}
        self.assertEqual(len(set(said.values())), 1, said)
        lines = next(iter(said.values())).splitlines()
        self.assertEqual(lines[0], "1.0 2.718281828459045 0.0 3.0 -3.0 3.0 -29.0 300.0 5.0 1.414213562373095e+200 0.0")
        self.assertEqual(lines[2], "1.0 0.0")
        for line in lines[-41:]:
            i, *got = map(float, line.split())
            want = [math.exp(i * 1.7), math.atan(i / 3), math.atan2(i, 7 - i), math.asin(i / 20), math.acos(i / 20), math.hypot(i, 0.1), math.log2(i + 21), math.degrees(i)]
            for a, b in zip(got, want):
                self.assertLessEqual(abs(a - b), 3 * math.ulp(b), line)


class LineTests(Case):
    def test_the_lines_of_a_file(self):
        rng = random.Random(88)
        big = "".join(rng.choice(["é", "x" * 1000, "дом", "\n", "\r\n", "\r", " ", "🙂"]) for _ in range(20000))      # several pieces, their ends in the middle of characters and of line ends
        cases = {"empty": "", "one": "a", "end": "a\n", "ends": "\n\na\n\n", "windows": "a\r\nb\r\n", "lone": "a\rb\n\r\n\r", "other": "a\x0bb\x0cc\u2028d\x85e\n", "piece": "x" * 262143 + "\né", "piece2": "x" * 262144 + "\r\né", "piece3": "x" * 262143 + "\r\né", "long": "é" * 400000, "big": big}
        for name, text in cases.items():
            (self.dir / name).write_bytes(text.encode())
        got = self.both([["lines", str(self.dir / name), name.startswith(("piece", "long", "big", "other"))] for name in cases])
        for (name, text), line in zip(cases.items(), got):
            want = re.split("\r?\n", text)
            want = want[:-1] if want[-1] == "" else want
            self.assertEqual(json.loads(line), [len(want), True] if name.startswith(("piece", "long", "big", "other")) else want, name)

    def test_what_is_wrong(self):
        (self.dir / "bad").write_bytes(b"good\nb\xffd\n")
        for command in self.commands("given", GIVEN).values():
            (self.dir / "s.json").write_text(json.dumps([["lines", str(self.dir / n), False] for n in ("nothing", ".", "bad")]))
            done = subprocess.run([*command, str(self.dir / "s.json")], capture_output=True, text=True, timeout=100)
            self.assertEqual([("std.files.lines: " in line, words in line) for line, words in zip(done.stdout.splitlines(), ("No such file or directory: '%s/nothing'" % self.dir, "Is a directory", "bad: this is no text in UTF-8"))], [(True, True)] * 3, done.stdout + done.stderr)

    def test_a_file_that_becomes_shorter(self):
        text = ('import std.files as files\nimport std.cli as cli\nlet at = cli.args()[0]\nvar n = 0\ntry { for line in files.lines(at) { n += 1\n    if n == 1 { files.write_text(at, "a\\n") } } } catch e { print(e.message) }\nprint(n > 1)\n')
        (self.dir / "shrinks").write_text("line\n" * 200000)
        self.commands("shrinks_app", text)
        done = subprocess.run([str(self.dir / "shrinks_app"), str(self.dir / "shrinks")], capture_output=True, text=True, timeout=100)
        self.assertEqual(done.stdout, "std.files.lines: %s became shorter while it was read\ntrue\n" % (self.dir / "shrinks"))


class RecordTests(Case):
    def test_records(self):
        good = ["", "a,b\n", "a,b\n1,2\n", "a,b\r\n1,2\r\n\r\n3,\"4,\n5\"\r\n", "\ufeffname,price\nTea,3\n", "a\n\"\"\n", "\n\nx,y\n1,2", "a, b\n1, 2\n", "é,ж\n1,2\n"]
        got = self.both([["csv", t] for t in good])
        for text, line in zip(good, got):
            self.assertEqual(json.loads(line), [dict(r) for r in csv.DictReader(io.StringIO(text.removeprefix("\ufeff").lstrip("\n"), newline=""))], text)

    def test_what_is_wrong_is_said(self):
        self.assertEqual(self.both([["csv", "a,b\n1\n"], ["csv", "a,b\n1,2\n\n1,2,3\n"], ["csv", "a,b,a\n1,2,3\n"]]),
                         ["ERR row 2 has 1 fields, the first row has 2", "ERR row 4 has 3 fields, the first row has 2", 'ERR the first row has the name "a" twice'])


class JsonTests(Case):
    def test_over_several_lines(self):
        rng = random.Random(4627)

        def value(depth):
            kind = rng.randrange(8 if depth < 4 else 5)
            if kind < 5:
                return [None, True, rng.randrange(-10**12, 10**12), rng.random(), rng.choice(["", "a\"b", "x: {[,]}", "\\", "\\\"", "é\n", "}"])][kind]
            if kind == 5:
                return []
            return [value(depth + 1) for _ in range(rng.randrange(4))] if kind == 6 else {rng.choice("abcdefgh") + "{\"": value(depth + 1) for _ in range(rng.randrange(4))}
        cases = [(value(0), rng.randrange(1, 9)) for _ in range(150)] + [({}, 2), ([[]], 2), ([{}], 2), ([1, [2, {"a": []}]], 2)]
        got = self.both([["json", v, n] for v, n in cases])
        for (v, n), line in zip(cases, got):
            self.assertEqual(json.loads(line), json.dumps(v, ensure_ascii=False, indent=n))
        self.assertEqual(set(self.both([["json", 1, n] for n in (0, 9, -1, "  ", None, 2.0, True)][:4])), {"ERR the second argument is the number of spaces of a level, 1 to 8"})

    def test_a_file(self):
        at = lambda name: str(self.dir / name)
        value = {"é": [1, 2.5, None, True, {}], "a": "x\ny"}
        for name, data in (("bad.json", b'{"a": 1,}'), ("empty.json", b""), ("utf.json", b'"\xff"'), ("nan.json", b"NaN")):
            (self.dir / name).write_bytes(data)
        got = self.both([["save", at("t.json"), value], ["load", at("t.json")], ["save fn", at("t.json")], ["load", at("t.json")], ["save", at("t.json"), 7], ["load", at("t.json")]])
        self.assertEqual([json.loads(got[i]) for i in (0, 1, 3, 4, 5)], [None, value, value, None, 7])
        self.assertEqual(got[2], "ERR %s: unsupported JSON value" % at("t.json"), "and the file is as it was")
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith("tmp")], [], "nothing is left beside it")
        for name in ("bad.json", "empty.json", "utf.json", "nan.json", "none.json", "."):
            self.assertIn(at(name).removesuffix("/."), self.both([["load", at(name)]])[0])
        for command in self.commands("given", GIVEN).values():
            (self.dir / "s.json").write_text(json.dumps([["save", at("nowhere/x.json"), 1]]))
            said = subprocess.run([*command, at("s.json")], capture_output=True, text=True, timeout=100).stdout.strip()
            self.assertIn("std.json.save: %s: [Errno 2] No such file" % at("nowhere/x.json"), said)

    OBJECTS = ('class User(name: str, age: int = 1) {}\nclass Login(user: str, key) {}\nclass Key(_v) {}\nlet at = cli.args()[0]\nfn trouble(f) { try { print("no error", f()) } catch e { print(e.kind, e.message) } }\n'
                'json.save(at, [User("Ann", 5)])\nprint(json.load(at, [User])[0].age)\ntrouble(fn() => json.load(at, User))\ntrouble(fn() => json.save(at, Login("x", Key("hidden"))))\nprint(files.read_text(at))\n'
                'files.write_text(at, "{\\"name\\": \\"Bo\\", \\"new\\": 1}")\nprint(json.load(at, User, extra = true).name)\ntrouble(fn() => json.load(at, User))\n')

    def test_a_file_with_objects(self):
        """docs/yep/YEP-0026-classes.md: load and save name the file; what cannot be written leaves the old file as it is"""
        self.objects(self.commands("objects", self.OBJECTS))

    def objects(self, commands):
        at = str(self.dir / "users.json")
        for who, command in commands.items():
            done = subprocess.run([*command, *(["--"] if who != "native" else []), at], capture_output=True, text=True, timeout=100)
            self.assertEqual(done.stdout.splitlines(), ["5", "data std.json.load: %s: $: expected User, got list" % at, "data std.json.save: %s: $.key: Key has only private fields, nothing of it can go into JSON" % at, '[{"name":"Ann","age":5}]', "Bo",
                                                        "data std.json.load: %s: $.new: User has no field new (extra = true leaves unknown keys out)" % at], who + done.stderr[-500:])

    def test_the_yumiscript_machine_has_it_too(self):
        source = self.dir / "lines.yus"
        source.write_text('import std.json as json\nprint(json.encode({"a": [1, {}], "b": "x"}, 2))\ntry { print(json.encode(1, 0)) } catch e { print("refused") }\n')
        machine = self.dir / "machine"
        for command in ([str(SEED), "build", str(ROOT / "selfhost/vm/yumiscript_vm.yus"), "-o", str(machine), "--profile=v3"], [str(SEED), "compile", str(source), "-o", str(self.dir / "lines.ybc")]):
            done = subprocess.run(command, capture_output=True, text=True, timeout=900)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        done = subprocess.run([str(machine), str(self.dir / "lines.ybc")], capture_output=True, text=True, timeout=100)
        self.assertEqual(done.stdout, json.dumps({"a": [1, {}], "b": "x"}, indent=2) + "\nrefused\n", done.stderr)
        text = self.dir / "users.yus"
        text.write_text("import std.json as json\nimport std.cli as cli\nimport std.files as files\n" + self.OBJECTS)
        self.assertEqual(subprocess.run([str(SEED), "compile", str(text), "-o", str(self.dir / "users.ybc")], capture_output=True).returncode, 0)
        self.objects({"machine": [str(machine), str(self.dir / "users.ybc")], **({"rust": [os.environ["YUMI_RUST_SOURCE"], "run", str(text)]} if os.environ.get("YUMI_RUST_SOURCE") else {})})


class OptionTests(Case):
    BASE = {"top": 3, "min": 1.5, "name": "", "loud": False, "dry_run": True, "tag": ["all"], "log": None, "file": "f", "out": []}
    USAGE = "usage: options%s [--top N] [--min NUMBER] [--name TEXT] [--loud] [--dry-run] [--tag TEXT...] [--log TEXT] FILE [OUT...]\n"

    def call(self, name, text, *words):
        seen = []
        for who, command in self.commands(name, text).items():
            done = subprocess.run([*command, *(["--"] if who == "reference" else []), *words], capture_output=True, text=True, timeout=100)
            seen.append((done.returncode, done.stdout, done.stderr.replace(name + ".yus", name)) if who == "native" else (done.returncode, done.stdout.replace(name + ".yus", name), done.stderr.replace(name + ".yus", name)))
        self.assertEqual(seen[0], seen[1], words)
        return seen[0]

    def test_values(self):
        for words, change in (([], {}), (["--top", "5"], {"top": 5}), (["--top=-5"], {"top": -5}), (["--top", "-5"], {"top": -5}), (["--min", "2"], {"min": 2.0}), (["--min=1e3"], {"min": 1000.0}), (["--loud"], {"loud": True}), (["--loud=false"], {"loud": False}),
                              (["--dry-run=false"], {"dry_run": False}), (["--name=a=b c"], {"name": "a=b c"}), (["--name="], {}), (["--tag", "x", "--tag=y"], {"tag": ["x", "y"]}), (["--log", "--top"], {"log": "--top"}), (["--top", "5", "--top", "6"], {"top": 6})):
            code, out, err = self.call("options", OPTIONS, *words, "f")
            self.assertEqual((code, err), (0, ""), words)
            self.assertEqual(json.loads(out), {**self.BASE, **change}, words)
        self.assertEqual(json.loads(self.call("options", OPTIONS, "-5", "a", "--loud", "-", "--", "--top")[1]), {**self.BASE, "file": "-5", "loud": True, "out": ["a", "-", "--top"]})

    def test_mistakes_end_with_code_2(self):
        for words, said in (([], "FILE is missing"), (["f", "--tpo", "3"], "there is no option --tpo"), (["f", "--top", "x"], '--top takes a whole number, not "x"'), (["f", "--top=1.5"], '--top takes a whole number, not "1.5"'), (["f", "--top"], "--top needs a value"), (["f", "--top="], '--top takes a whole number, not ""'),
                            (["f", "--top", "\u0663"], '--top takes a whole number, not "\u0663"'), (["f", "--min", "nan"], '--min takes a number, not "nan"'), (["f", "--min", "1e999"], '--min takes a number, not "1e999"'), (["f", "--loud=yes"], '--loud takes true or false, not "yes"'), (["-t", "f"], "there is no option -t")):
            code, out, err = self.call("options", OPTIONS, *words)
            self.assertEqual((code, out, err), (2, "", "options: " + said + "\n" + self.USAGE % ""), words)
        self.assertEqual(self.call("plain", 'import std.cli as cli\nlet o = cli.options({"n": 1})\n', "more"), (2, "", 'plain: "more" is one word too many\nusage: plain [--n N]\n'))

    def test_help(self):
        for flag in ("--help", "-h"):
            code, out, err = self.call("options", OPTIONS, flag)
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(out, self.USAGE % "" + "\n  --top N                 default 3\n  --min NUMBER            default 1.5\n  --name TEXT\n  --loud\n  --dry-run               on; --dry-run=false turns it off\n  --tag TEXT...           default [all]\n  --log TEXT\n  --help\n")

    def test_one_and_nought_are_numbers_in_the_help(self):
        text = 'import std.cli as cli\nlet o = cli.options({"one": 1, "nought": 0, "part": 0.0})\n'
        self.assertEqual(self.call("ones", text, "--help")[1], "usage: ones [--one N] [--nought N] [--part NUMBER]\n\n  --one N                 default 1\n  --nought N              default 0\n  --part NUMBER           default 0.0\n  --help\n")

    def test_a_program_that_asks_for_nonsense(self):
        lines = ["let cases = [" + ", ".join(json.dumps(u) for u in ("[A] B", "A... B", "A a", "N", "F-1", "[A", "A]", "..", "3", "A..")) + "]"]
        text = 'import std.cli as cli\n' + "\n".join(lines) + '\nfor c in cases { try { cli.options({"n": 1}, c)\n print("ok") } catch e { print(e) } }\ntry { cli.options({"n": {}}) } catch e { print(e) }\n'
        seen = [re.sub(r"(?m)^(\S+:\d+:\d+: )?(std\.cli\.options: )?", "", subprocess.run(c, capture_output=True, text=True, timeout=100).stdout).splitlines() for c in self.commands("nonsense", text).values()]
        self.assertEqual(seen[0], seen[1])
        self.assertEqual(len(seen[0]), 11)
        self.assertNotIn("ok", seen[0])


if __name__ == "__main__":
    unittest.main()
