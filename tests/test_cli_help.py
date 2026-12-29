"""The help of `yumiscript` is made from one table (selfhost/cli/help.yus).  Here it is compared with what the sources really take: every command and every option stands in the help, and nothing
else does; the language; a command that does not exist; what `yumiscript check FILE` says to a person and to a script; the names of the program's own modules; what std.ui says about a wrong value.

The tools are built from this tree (as in test_hints_yumiscript.py)."""
import os
import pty
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_hints_yumiscript as built

ROOT = Path(__file__).resolve().parents[1]


def setUpModule():
    built.setUpModule()


def tearDownModule():
    getattr(built, "tearDownModule", lambda: None)()


def source(name):
    return (ROOT / "selfhost" / name).read_text(encoding="utf-8")


def part(text, head):
    """one function of a source"""
    start = text.index(head)
    return text[start:text.index("\n}\n", start)]


def options(text):
    """what a parser compares its arguments with: "--web", "--id=" ... """
    code = re.sub(r"//[^\n]*", "", text)
    # only comparisons: a == "-o", starts_with(a, "--id="), option_value(a, "--name", ...); options that are handed to another tool are none
    found = re.findall(r'(?:== |starts_with\(\w+, |option_value\(a, |is_prefix\(name, )"(--?[A-Za-z][\w-]*)', code)
    return set(found) - {"-h", "--help"}


class Table(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        text = source("cli/help.yus")
        rows = re.split(r'\n    (?=\{"name": )', text[text.index("let COMMANDS = ["):text.index("\n]\n")])[1:]
        cls.rows = {re.match(r'\{"name": "([\w-]+)"', row)[1]: row for row in rows}

    def shown(self, command):
        """the options that the help of a command explains, and those in the line how it is written"""
        row = self.rows[command]
        listed = re.findall(r'^        \["((?:-\w, )?--?[A-Za-z][\w-]*)', row, re.M)
        ways = re.search(r'"ways": (\[.*?\]), "options"', row)[1]
        return {o for one in listed for o in one.split(", ")}, set(re.findall(r"(?<![\w-])--?[A-Za-z][\w-]*", ways))

    def test_every_command_of_the_dispatch_is_in_the_help_and_no_other(self):
        main = part(source("cli/yumiscript.yus"), "fn main() {")
        taken = {c for c in re.findall(r'command == "([^"]+)"', main) if not c.startswith("-")}
        # `migrate-name` is named where somebody meets a file with the old name of the language, and nowhere else (tests/test_old_name.py)
        self.assertEqual(taken - {"migrate-name"}, set(self.rows))
        self.assertGreater(len(taken), 30)

    def test_every_command_has_a_group_and_both_languages(self):
        for name, row in self.rows.items():
            with self.subTest(name):
                self.assertRegex(row, r'"group": [0-3], "what": \["[^"]+", "[^"]*[а-яё][^"]*"\], "ways": \["%s' % name)
                for option in re.findall(r'^        \["-.*$', row, re.M):
                    self.assertRegex(option, r'^        \["[^"]+", "[^"]+", "[^"]*[а-яё][^"]*"\]')

    def test_every_option_is_explained(self):
        front, ypm = source("cli/yumiscript.yus"), source("ypm/project.yus")
        takes = {"run": options(part(front, "fn cmd_run(")), "build": options(part(front, "fn cmd_build(")), "compile": options(part(front, "fn cmd_compile(")), "dist": options(part(front, "fn cmd_dist(")),
                 "debug": set(re.findall(r'args == \["(--\w+)"\]', part(front, "fn cmd_debug("))), "test": options(part(front, "fn cmd_test(")),
                 "fmt": options(part(source("cli/edit.yus"), "fn parse_files(")), "fix": options(part(source("cli/edit.yus"), "fn cmd_fix(")), "api": options(part(source("cli/edit.yus"), "fn cmd_api(")),
                 "init": options(part(ypm, "fn run(command")) - {"--registry"}, "clean": {"--registry"}, "add": options(part(ypm, "fn run_deps(")), "remove": options(part(ypm, "fn run_deps(")) - {"--path"},
                 "deploy": options(part(source("ypm/releases.yus"), "fn parse_args(")), "rollback": options(part(source("ypm/releases.yus"), "fn parse_args(")),
                 "telegram-sim": options(source("cli/sim.yus"))}
        for name in ("install", "update", "publish"):
            takes[name] = takes["remove"]
        refused = {"build": {"--with"}}                      # it is answered with the reason why there is none
        for name in self.rows:
            with self.subTest(name):
                listed, written = self.shown(name)
                self.assertEqual(listed, takes.get(name, set()) - refused.get(name, set()))
                self.assertLessEqual(written, listed)
        self.assertGreater(len(takes["build"]), 15)

    def test_the_systems_and_the_templates(self):
        front = source("cli/yumiscript.yus")
        for name in ("build", "dist"):
            systems = set(re.findall(r'"--target=([\w-]+)"', part(front, "fn cmd_%s(" % name)))
            self.assertEqual(set(re.search(r'another system: ([^"]+)"', self.rows[name])[1].split(", ")), systems)
        kinds = re.search(r"--template \{([^}]+)\}", source("ypm/project.yus"))[1].split(",")
        self.assertIn("what to begin with: " + ", ".join(kinds) + '"', self.rows["init"])
        self.assertEqual(set(kinds), {p.name for p in (ROOT / "yumiscript_core/templates").iterdir() if p.is_dir() and not p.name.startswith("_")})


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="help-")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()

    def write(self, name, text):
        (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
        (self.dir / name).write_text(text, encoding="utf-8")

    def yumiscript(self, *args, **env):
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.dir), **{k: str(v) for k, v in env.items()}}
        r = subprocess.run([str(built.TOOLS / "yumiscript"), *args], cwd=self.dir, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr

    def at_a_terminal(self, *args, lang="en_US.UTF-8"):
        master, slave = pty.openpty()
        p = subprocess.Popen([str(built.TOOLS / "yumiscript"), *args], cwd=self.dir, env={"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "LANG": lang}, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        out = b""
        while True:
            try:
                piece = os.read(master, 65536)
            except OSError:
                break
            if not piece:
                break
            out += piece
        os.close(master)
        return p.wait(60), out.decode("utf-8").replace("\r\n", "\n")


class Help(Case):
    def test_the_list_and_every_page(self):
        code, listed, err = self.yumiscript("help")
        self.assertEqual((code, err), (0, ""))
        names = re.findall(r"^  ([\w-]+) +\S", listed, re.M)
        self.assertEqual(sorted(names), sorted(set(names)))
        self.assertGreater(len(names), 30)
        for word in ("-h", "--help"):
            self.assertEqual(self.yumiscript(word), (0, listed, ""))
        self.assertEqual(self.yumiscript(), (0, listed, ""))
        for name in names:
            with self.subTest(name):
                page = self.yumiscript("help", name)
                self.assertEqual((page[0], page[2]), (0, ""))
                self.assertTrue(page[1].startswith("usage: yumiscript " + name), page[1])
                self.assertLess(max(map(len, page[1].split("\n"))), 140)
                self.assertEqual(self.yumiscript(name, "--help"), page)
                self.assertEqual(self.yumiscript(name, "-h"), page)

    def test_the_language_is_that_of_the_person(self):
        for env in ({"LANG": "ru_RU.UTF-8"}, {"YUMI_LANG": "ru"}):
            self.assertIn("\nНачать\n  init          создать новый проект\n", self.yumiscript("help", **env)[1])
            self.assertIn("одна страница для браузера", self.yumiscript("help", "build", **env)[1])
        self.assertNotRegex(self.yumiscript("help", "build", LANG="ru_RU.UTF-8", YUMI_LANG="en")[1], "[а-я]")

    def test_a_command_that_does_not_exist(self):
        for word, right in (("new", "init"), ("chekc", "check"), ("biuld", "build"), ("telegram-sin", "telegram-sim"), ("instal", "install")):
            code, out, err = self.yumiscript(word, YUMI_HINTS=1)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("yumiscript: `%s` is no command of YumiScript\n" % word, err)
            self.assertIn("`yumiscript %s`" % right, err)
            self.assertIn("команды `%s` у YumiScript нет" % word, self.yumiscript(word, YUMI_HINTS=1, LANG="ru_RU.UTF-8")[2])
        code, out, err = self.yumiscript("new")
        self.assertEqual((code, out, err), (2, "", "yumiscript: `new` is no command of YumiScript, `yumiscript help` lists them\n"))
        self.assertNotIn("yet", err)
        self.assertEqual(self.yumiscript("help", "new")[0], 2)

    def test_a_command_that_is_written_wrongly_shows_only_itself(self):
        code, out, err = self.yumiscript("build", "a.yus", "b.yus")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("usage: yumiscript build "), err)
        self.assertNotIn("yumiscript test", err)
        self.assertIn("yumiscript help build", err)

    def test_output_has_its_long_name(self):
        self.write("a.yus", 'print("a")\n')
        self.assertEqual(self.yumiscript("build", "a.yus", "--output", "x")[:2], (0, "x\n"))


class OneLanguage(Case):
    def test_the_notes_of_a_finished_program(self):
        self.write("a.yus", 'let db = database.open("a.db")\nprint(1)\n')
        said = self.yumiscript("build", "a.yus", "--desktop", "-o", "out/a", YUMI_HINTS=1, LANG="ru_RU.UTF-8")
        self.assertEqual(said[0], 0, said)
        self.assertIn("замечание: программе нужен файл helpers/yhp-sqlite: отдавайте её вместе с папкой helpers", said[2])
        self.assertNotRegex(said[2], "замечание: [a-z]")

    def test_every_note_has_a_russian_text(self):
        russian = source("hints_ru.yus")
        count = 0
        for name in ("cli/yumiscript.yus", "cli/edit.yus", "cli/sim.yus", "cli/uibuild.yus", "ypm/main.yus"):
            for line in source(name).splitlines():
                said = re.search(r'err\(notice\((".*")\)\)', line)
                if not said:
                    continue
                pieces = re.split(r'" \+ [^"]+(?:"\w+"\])? \+ "', said[1][1:-1])
                wanted = pieces[0] + "".join("@%d%s" % (i, piece) for i, piece in enumerate(pieces[1:], 1))
                with self.subTest(wanted):
                    self.assertIn('["%s"' % wanted, russian)
                count += 1
        self.assertGreaterEqual(count, 4)


class Check(Case):
    def test_a_person_is_told_that_all_is_well(self):
        self.write("a.yus", "print(1)\n")
        self.write("b.yus", "print(1 + nope)\n")
        self.assertEqual(self.yumiscript("check", "a.yus"), (0, "", ""))
        self.assertEqual(self.at_a_terminal("check", "a.yus"), (0, "1 file: no errors, no warnings\n"))
        code, said = self.at_a_terminal("check", "a.yus", "b.yus")
        self.assertEqual(code, 1)
        self.assertTrue(said.endswith("\n2 files: 1 error, no warnings\n"), said)

    def test_a_name_of_the_programs_own_module(self):
        self.write("yumiscript.toml", '[package]\nentry = "src/main.yus"\nname = "x"\nversion = "0.1.0"\n')
        self.write("src/shop.yus", "class Item(name) {}\nfn cheapest(items) { return items[0] }\nfn _own() { return 1 }\n    fn inner() {}\n")
        self.write("src/main.yus", 'import "shop.yus" as shop\nprint(shop.cheapst([1]))\n')
        for args in (["check"], ["check", "src/main.yus"], ["run"], ["build", "src/main.yus", "-o", "m"]):
            with self.subTest(args):
                self.assertIn("did you mean `cheapest`?", self.yumiscript(*args, YUMI_HINTS=1)[2])
                self.assertIn("может быть, вы имели в виду `cheapest`?", self.yumiscript(*args, YUMI_HINTS=1, LANG="ru_RU.UTF-8")[2])
        self.write("src/main.yus", 'import "shop.yus" as shop\nprint(shop.nothing_like_it)\n')
        self.assertIn("shop.yus has: Item, cheapest\n", self.yumiscript("check", YUMI_HINTS=1)[2])


class Ui(Case):
    def test_a_wrong_value_is_named_in_the_words_of_ui(self):
        rows = [('ui.list(["a"], fn(x) => x)', 'a style is a map such as {"color": "red", "padding": 12}, not a function'),
                ('ui.text("a", "red")', "not a text"), ('ui.text("a", {"color": fn() => 1})', "a style cannot hold a function"),
                ('ui.text("a", {"hover": {"size": @{1}}})', "a style cannot hold a set"), ('ui.field("a", name = "n", rules = {"max": fn() => 1})', "`max` of ui.field cannot hold a function"),
                ('ui.field("a", name = "n", rules = {"type": "password"})', 'unknown rule "type", the rules are: complete, groups, high, hint, id, kind, low, max, min, note, options, quiet, required'),
                ('ui.text("a", {"colour": "red"})', 'unknown style "colour", the styles are: active, align, '), ('ui.slider("a", float("nan"), 0, 1)', "`value` of ui.slider cannot hold the number nan"),
                ('ui.button("a", fn() {}, enabled = fn() => true)', "`enabled` of ui.button cannot hold a function"),
                ('ui.keep("a", [1, {"b": fn() => 1}])', "ui.keep cannot hold a function"), ('ui.run(fn() => ui.text("a"), "a")', "is not callable|the second value is the function that gives the parts"),
                ('ui.run("a", ui.text("a"))', "the second value is the function that gives the parts"), ('ui.run("a", fn() => ui.text("a"), {"colour": "red"})', 'unknown theme name "colour", the names are: accent, ')]
        for expression, wanted in rows:
            with self.subTest(expression):
                self.write("a.yus", "fn work() {\n    return 1\n}\n%s\n" % expression)
                code, out, err = self.yumiscript("run", "a.yus")
                self.assertEqual(code, 1, out + err)
                self.assertRegex(err, "|".join(map(re.escape, wanted.split("|"))))
                self.assertNotIn("json", err)
                self.assertIn("a.yus:4:", err)

    def test_what_fits_still_fits(self):
        self.write("a.yus", 'print(ui.field("a", 1.5, name = "n", rules = {"max": 3, "hint": "x"})["p"]["max"], ui.text("a", {"hover": {"color": "red"}, "size": 1.5})["k"], ui.list([], null)["k"])\nui.keep("k", {"a": [1, null, true, 2.5]})\nprint(ui.kept("k"))\n')
        self.assertEqual(self.yumiscript("run", "a.yus")[:2], (0, "3 text list\n{a: [1, null, true, 2.5]}\n"))


if __name__ == "__main__":
    unittest.main()
