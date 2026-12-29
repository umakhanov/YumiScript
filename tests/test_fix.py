"""`yumiscript fix` and the warnings W501, W502 (selfhost/renames.yus, fix.yus): the older ways of doing something are told by check and written anew by fix.

  * every row of the table with a program: what stands there afterwards, and that the program prints the same before and after;
  * what fix leaves alone: texts, comments, blanks, line ends, names that mean something else, places whose meaning is not certain (they are listed);
  * the command: shows first, writes with --write, a second run has nothing to do.

Run:  cd tests && PYTHONPATH=.. YUMI_TOOLS_DIR=DIRECTORY python3 -m unittest test_fix      (YUMI_TOOLS_DIR: the tools, by default they are built from this tree)"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
TOOLS = {"yumiscript": "cli/yumiscript.yus", "yumic": "yumic.yus", "yumiscript-vm": "vm/yumiscript_vm.yus", "yumiscript-edit": "cli/edit.yus"}
S = "import std.string\n"
C = "import std.collections\n"

DB = 'import std.database\nlet db = database.open("f.db")\ndatabase.execute(db, "CREATE TABLE IF NOT EXISTS t (id INTEGER, a INTEGER, b INTEGER, c TEXT)")\n'

CONDITIONS = {
    DB + 'print(database.count(db, "t", {"a": [">", 1], "b": ["in", [1, 2]]}), database.get(db, "t", {"a": ["!=", 1 + 1], "b": ["=", 3]}))\nprint(database.find(db, "t", {"a": ["IS NOT", null], "c": ["not in", ["x"]]}, "id"))':
        DB + 'print(database.count(db, "t", {"a": database.more(1), "b": database.any_of([1, 2])}), database.get(db, "t", {"a": database.is_not(1 + 1), "b": 3}))\nprint(database.find(db, "t", {"a": database.is_not(null), "c": database.none_of(["x"])}, "id"))'
}

# before -> after; both print the same
WRITTEN = {
    # actions of a text
    S + 'let s = " Ab,c "\nprint(string.upper(s), string.lower(s), string.trim(s), string.split(s, ","))': 'let s = " Ab,c "\nprint(s.upper(), s.lower(), s.trim(), s.split(","))',
    S + 'print(string.replace("a-b", "-", "+"), string.starts_with("ab", "a"), string.ends_with("ab", "a"))': 'print("a-b".replace("-", "+"), "ab".starts("a"), "ab".ends("a"))',
    S + 'let xs = ["a", "b"]\nprint(string.join("-", xs), string.join("", ["x"]))': 'let xs = ["a", "b"]\nprint(xs.join("-"), ["x"].join(""))',
    S + 'print(string.slice("abcdef", 0, 2), string.slice("abcdef", 1, 1 + 2))': 'print("abcdef"[:2], "abcdef"[1:1 + 2])',
    S + 'let s = "abc"\nprint(string.slice(s, 1, len(s)), string.slice(s, 0, len(s) - 1))': 'let s = "abc"\nprint(s[1:], s[:len(s) - 1])',
    # one inside the other, several lines, a value that needs brackets
    S + 'let s = " A "\nprint(string.upper(string.trim(s)) + "!")': 'let s = " A "\nprint(s.trim().upper() + "!")',
    S + 'print(string.split("a,b,c", ",", 1), string.trim("xax", "x"), string.replace("aa", "a", "b", 1))': 'print("a,b,c".split(",", 1), "xax".trim("x"), "aa".replace("a", "b", 1))',
    S + 'let s = "a"\nprint(string.upper(s + "b"), string.trim(if s == "a" { " x " } else { "" }))': 'let s = "a"\nprint((s + "b").upper(), (if s == "a" { " x " } else { "" }).trim())',
    S + 'print(string.replace(\n    "a.b",\n    ".",\n    "!"\n))': 'print("a.b".replace(".", "!"))',
    # the name of the module may be another one
    'import std.string as text\nlet s = "a"\nprint(text.upper(s))': 'let s = "a"\nprint(s.upper())',
    # inside a text with values
    S + 'let s = "a"\nprint(f"<${string.upper(s)}> ${1.5:.2f} $${string.upper(s)}")': 'let s = "a"\nprint(f"<${s.upper()}> ${1.5:.2f} $${string.upper(s)}")',
    # maps and lists
    C + 'let m = {"a": 1}\nprint(collections.contains(m, "a"), not collections.contains(m, "a"), collections.contains([1, 2], 1 + 1))': 'let m = {"a": 1}\nprint("a" in m, "a" not in m, 1 + 1 in [1, 2])',
    C + 'let m = {"a": 1}\nif collections.contains(m, "a") and not collections.contains(m, "b") { print("yes") }\nprint(collections.contains(m, "a") == true)':
        'let m = {"a": 1}\nif "a" in m and "b" not in m { print("yes") }\nprint(("a" in m) == true)',
    C + 'let m = {"a": 1}\nprint(collections.get(m, "a", 0), collections.get(m, "b", 7))\nfor k, v in collections.items(m) { print(k, v) }': 'let m = {"a": 1}\nprint(m.get("a", 0), m.get("b", 7))\nfor k, v in m.items() { print(k, v) }',
    C + 'print(collections.sorted([2, 1]), collections.reversed([1, 2]))': 'print([2, 1].sort(), [1, 2].reverse())',
    # other modules
    'import std.regex\nprint(regex.matches("a+", "aa"), regex.find("[0-9]", "a1b2"))': 'import std.regex\nprint(regex.whole("a+", "aa"), regex.all("[0-9]", "a1b2"))',
    'import std.validation\nlet n = 5\nprint(validation.in_range(n, 1, 9), not validation.in_range(n, 1, 9))': 'let n = 5\nprint(1 <= n <= 9, not (1 <= n <= 9))',
    'import std.threading\nprint(threading.map(fn(x) => x * 2, [1, 2]))': 'print(tasks.map([1, 2], fn(x) => x * 2))',
    'import std.tasks\nprint(tasks.map(fn(x) => x * 2, [1, 2], 2))': 'import std.tasks\nprint(tasks.map([1, 2], fn(x) => x * 2, 2))',
    'import std.parallel as p\nprint(p.map(fn(x) => x * 2, [1, 2]))': 'import std.parallel as p\nprint(p.map([1, 2], fn(x) => x * 2))',
    'import std.telegram as tg\nlet store = tg.auth_store()\nprint(tg.revoke_session("0123456789abcdef", store, "junk"))': 'import std.telegram as tg\nlet store = tg.auth_store()\nprint(tg.revoke_session("0123456789abcdef", "junk", store))',
    'import std.files\nfiles.mkdir_p("made/here")\nprint(files.list_dir("made"))': 'import std.files\nfiles.mkdir("made/here")\nprint(files.list("made"))',
    'import std.web\nlet app = web.app()\nweb.route(app, "GET", "/x/:id", fn(req) => web.text("x"))\nprint("ok")': 'import std.web\nlet app = web.app()\nweb.get(app, "/x/:id", fn(req) => web.text("x"))\nprint("ok")',
    # append(xs, x): a new list; behind `xs =` the list itself grows
    'var xs = [1]\nxs = append(xs, 2)   // two\nlet ys = append(xs, 3)\nif len(ys) == 3 { xs = append(xs, len(xs) + 1) }\nprint(xs, ys, append(append(xs, 4), 5), append(xs, 9)[0], len(append(xs, 1)))':
        'var xs = [1]\nxs.add(2)   // two\nlet ys = xs + [3]\nif len(ys) == 3 { xs.add(len(xs) + 1) }\nprint(xs, ys, xs + [4] + [5], (xs + [9])[0], len(xs + [1]))',
    # find gives null when there is nothing (it gave -1 before 0.9: the two programs are compared in PLACES)
    # an import that something else still needs stays
    S + 'let s = "b"\nprint(string.upper(s), string.chars(s))': S + 'let s = "b"\nprint(s.upper(), string.chars(s))',
}

# what find gave before 0.9; the old text and the new one mean the same, each with the find of its time
PLACES = {
    'let xs = [1, 2]\nif xs.find(3) == -1 { print("none") }\nlet at = xs.find(2)\nif at >= 0 and at != -1 { print(xs[at]) }': 'let xs = [1, 2]\nif xs.find(3) == null { print("none") }\nlet at = xs.find(2)\nif at != null and at != null { print(xs[at]) }',
    'let s = "abc"\nprint(s.find("z") < 0, s.find( "a" )>-1, not (s.find("b") == -1))\nlet text = f"${s.find("c") >= 0}"\nprint(text)': 'let s = "abc"\nprint(s.find("z") == null, s.find( "a" )!= null, not (s.find("b") == null))\nlet text = f"${s.find("c") != null}"\nprint(text)',
    S + 'let s = "ab"\nif string.upper(s).find("B") != -1 { print(1) }': 'let s = "ab"\nif s.upper().find("B") != null { print(1) }',
}

# nothing is written: the program is right as it is, or a person has to look
STAYS = [
    # texts and comments
    'import std.string\n// string.upper(s)\nprint("string.upper(s)", string.chars("a"))   # string.trim(x)',
    # the name is something else here
    'fn append(a, b) { return b }\nprint(append([1], 2))',
    'class T(n) {\n    fn upper(s) { return "mine" }\n}\nlet string = T(1)\nprint(string.upper("a"))',
    'fn f(collections) { return collections.get("a", 1) }\nprint(f({}))',
    # the new way already
    'import std.tasks\nimport std.regex\nprint(tasks.map([1], str), regex.whole("a", "a"), "a".upper(), 1 in [1])',
    # a route whose function does not take the request in the plain way has another meaning in web.get
    'import std.web\nlet app = web.app()\nweb.route(app, "OPTIONS", "/", fn(req) => web.text("x"))\nprint("ok")',
]

# told, and left for a person: the place and the reason
BY_HAND = {
    C + 'fn f(xs) { return collections.sorted(xs) }\nprint(f([2, 1]))': "p.yus:2:19: collections.sorted: now list.sort()",
    S + 'try { print(string.slice("abc", 2, 1)) } catch { print("no") }': "p.yus:2:13: string.slice: now text[from:to]",
    S + 'let s = "a"\nprint(string.upper(s /* the text */))'.replace("/* the text */", "// the text\n"): "p.yus:3:7: string.upper: now text.upper()",
    C + 'fn a() { print("a") ; return [1] }\nfn b() { print("b") ; return 1 }\nprint(collections.contains(a(), b()))': "p.yus:4:7: collections.contains: now item in place",
    'let s = "ab"\nif s.find("a") { print(1) } else { print(2) }': "p.yus:2:4: find gives null when there is nothing: compare with null",
    'let s = "ab"\nif -1 == s.find("z") { print(1) } else { print(2) }': "p.yus:2:4: find gives null when there is nothing: compare with null",
    'import std.errors\ntry { errors.fail("x", "y") } catch { print("caught") }': 'p.yus:2:7: errors.fail: now throw "..."',
}


class Fix(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="fix-"))
        cls.bin = Path(os.environ["YUMI_TOOLS_DIR"]) if os.environ.get("YUMI_TOOLS_DIR") else cls.dir / "bin"
        if not os.environ.get("YUMI_TOOLS_DIR"):
            cls.bin.mkdir()
            for name, source in TOOLS.items():
                subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / source), "-o", str(cls.bin / name), "--profile=v3"], check=True, capture_output=True, timeout=600)
        cls.env = {k: v for k, v in os.environ.items() if k not in ("YUMI_HINTS", "YUMI_NATIVE_VM")}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        self.at = Path(tempfile.mkdtemp(dir=self.dir))

    def yumiscript(self, *args):
        return subprocess.run([str(self.bin / "yumiscript"), *map(str, args)], cwd=self.at, capture_output=True, text=True, timeout=300, env=self.env, stdin=subprocess.DEVNULL)

    def fixed(self, text):
        file = self.at / "p.yus"
        file.write_bytes((text + "\n").encode("utf-8"))
        r = self.yumiscript("fix", "--write", "p.yus")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return file.read_bytes().decode("utf-8")[:-1], r.stdout

    def printed(self, text):
        file = self.at / "run.yus"
        file.write_text(text + "\n", encoding="utf-8")
        r = self.yumiscript("run", "run.yus")
        shutil.rmtree(self.at / "made", ignore_errors=True)
        return r.returncode, r.stdout, re.sub(r":\d+:\d+:", ":", r.stderr)

    def test_the_table(self):
        for before, after in WRITTEN.items():
            with self.subTest(before):
                got, said = self.fixed(before)
                self.assertEqual(got, after, said)
                self.assertNotIn("By hand", said)
                was = self.printed(before)
                self.assertEqual(was[0], 0, was[2])
                self.assertEqual(self.printed(after), was)
                again = self.yumiscript("fix", "p.yus")
                self.assertEqual(again.stdout, "\nnothing to write\n")
                self.assertNotIn("W50", self.yumiscript("check", "p.yus").stdout)

    def test_conditions_of_a_database(self):
        """[">", 5] is an error now (SEC-54), so only the new text is run"""
        (before, after), = CONDITIONS.items()
        got, said = self.fixed(before)
        self.assertEqual(got, after, said)
        self.assertEqual(self.yumiscript("fix", "p.yus").stdout, "\nnothing to write\n")
        self.assertEqual(self.printed(after)[:2], (0, "0 null\n[]\n"))
        # a list that is none of these stays, and so does one that is not in a call of the database
        for text in (DB + 'print(database.find(db, "t", {"a": ["near", 5]}))', DB + 'let keys = {"a": ["in", [1]]}\nprint(keys)'):
            self.assertEqual(self.fixed(text)[0], text)

    def test_the_answer_of_find(self):
        for before, after in PLACES.items():
            with self.subTest(before):
                got, said = self.fixed(before)
                self.assertEqual(got, after, said)
                self.assertNotIn("W408", self.yumiscript("check", "p.yus").stdout)
                self.assertEqual(self.printed(after)[0], 0)

    def test_every_row_is_tried(self):
        table = (ROOT / "selfhost" / "renames.yus").read_text(encoding="utf-8").split("let OLD = {", 1)[1].split("\n}\n", 1)[0]
        rows = dict(re.findall(r'"([a-z_]+(?:\.[a-z_]+)?)": \{"now": "(?:[^"\\]|\\.)*", "how": "([a-z]+)"', table))
        self.assertGreater(len(rows), 40)
        texts = "\n".join(WRITTEN)
        names = {"text": "string", "p": "parallel", "tg": "telegram"}
        tried = ({"append"} if "append(" in texts else set()) | {names.get(a, a) + "." + b for a, b in re.findall(r"\b([a-z_]+)\.([a-z_]+)\(", texts)}
        # tasks.gather is the same function under another name, async.gather needs a program of its own; validation.matches: below
        missing = {name for name, how in rows.items() if how != "hand"} - tried - {"async.gather", "validation.matches"}
        self.assertEqual(missing, set())

    def test_a_function_that_moved_to_another_module(self):
        got, said = self.fixed('import std.validation\nimport std.async\nprint(validation.matches("aa", "a+"), async.gather([fn() => 1, fn() => 2]))')
        self.assertEqual(self.printed(got), self.printed('import std.validation\nimport std.async\nprint(validation.matches("aa", "a+"), async.gather([fn() => 1, fn() => 2]))'), got)
        self.assertNotIn("async.gather", got)
        self.assertNotIn("validation", got)

    def test_what_stays(self):
        for text in STAYS:
            with self.subTest(text):
                got, said = self.fixed(text)
                self.assertEqual((got, said), (text, "\nnothing to write\n"))
                self.assertNotIn("W50", self.yumiscript("check", "p.yus").stdout)

    def test_what_is_left_for_a_person(self):
        for text, line in BY_HAND.items():
            with self.subTest(text):
                got, said = self.fixed(text)
                self.assertEqual(got, text)
                self.assertIn("\nBy hand:\n" + line + "\n", said)
                self.assertIn("nothing to write; 1 place by hand", said)
                self.assertRegex(self.yumiscript("check", "p.yus").stdout, "W50[12]|W408")

    def test_everything_else_stays_letter_for_letter(self):
        text = '  \nimport std.string\r\nlet   s="жук 🙂"  // string.upper(s)\r\n\r\nprint( string.upper(s) ,string.chars(s) )\t# end\r\nlet t = """\nstring.trim(s)\n"""'
        got, _ = self.fixed(text)
        self.assertEqual(got, text.replace("print( string.upper(s)", "print( s.upper()"))

    def test_first_shown_then_written(self):
        (self.at / "a.yus").write_text(S + 'let s = "a"\nprint(string.upper(s))\n')
        (self.at / "sub").mkdir()
        (self.at / "sub" / "b.yus").write_text(C + 'let m = {}\nprint(collections.contains(m, 1))\n')
        before = (self.at / "a.yus").read_text()
        r = self.yumiscript("fix", "a.yus", "sub")
        self.assertEqual((self.at / "a.yus").read_text(), before)
        self.assertIn("a.yus:3: - print(string.upper(s))\n", r.stdout)
        self.assertIn("a.yus:2: + print(s.upper())\n", r.stdout)
        self.assertIn("\n2 places in 2 files; nothing is written yet: yumiscript fix --write\n", r.stdout)
        r = self.yumiscript("fix", "--write", "a.yus", "sub")
        self.assertIn("\nwritten: 2 places in 2 files\n", r.stdout)
        self.assertEqual((self.at / "sub" / "b.yus").read_text(), 'let m = {}\nprint(1 in m)\n')
        self.assertEqual(self.yumiscript("fix", "a.yus", "sub").stdout, "\nnothing to write\n")

    def test_a_project_and_wrong_words(self):
        (self.at / "yumiscript.toml").write_text('[package]\nname = "x"\nversion = "1.0.0"\n')
        (self.at / "src").mkdir()
        (self.at / "src" / "main.yus").write_text(S + 'print(string.upper("a"))\n')
        self.assertEqual(self.yumiscript("fix", "--write").returncode, 0)
        self.assertEqual((self.at / "src" / "main.yus").read_text(), 'print("a".upper())\n')
        self.assertEqual(self.yumiscript("fix", "--wrong").returncode, 2)
        self.assertEqual(self.yumiscript("fix", "nowhere.yus").returncode, 1)
        self.assertIn("yumiscript fix", self.yumiscript("fix", "--help").stdout)

    def test_a_file_that_cannot_be_read_stays(self):
        got, said = self.fixed(S + "print(string.upper(")
        self.assertEqual(got, S + "print(string.upper(")
        self.assertIn("this file cannot be read", said)

    def test_one_line_for_each_name(self):
        (self.at / "p.yus").write_text(S + 'let s = "a"\nprint(string.upper(s), string.upper(s))\nprint(string.trim(s))\n')
        r = self.yumiscript("check", "p.yus")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "p.yus:3:7: W501 string.upper is an older way, now: text.upper() (2 places); `yumiscript fix` writes it\n"
                                   "p.yus:4:7: W501 string.trim is an older way, now: text.trim(); `yumiscript fix` writes it\n")


if __name__ == "__main__":
    unittest.main()
