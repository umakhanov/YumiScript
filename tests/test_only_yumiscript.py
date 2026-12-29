"""J-11: the author of a program writes only .yus.  This test walks every template and every example and fails on a hand-written file of another language and on a piece of
HTML, CSS or JavaScript inside the text of a YumiScript program.

Every project is converted (docs/stages/j.md, the 13 of 2026-12-22), so there is no list of exceptions any more: NOT_YET must stay empty, and any finding is a failure.

Allowed beside .yus: texts (.md), settings and data (.toml, .json, .lock, env.example), pictures, sounds, films and fonts, and SQL migrations: SQL is the language of the database that the
program talks to, there is no YumiScript form of it.

Run:  cd tests && python3 -m unittest test_only_yumiscript"""
from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
PLACES = ("yumiscript_core/templates", "examples")
PLAIN = {".yus", ".md", ".toml", ".json", ".lock", ".sql", ".example", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp3", ".ogg", ".wav", ".webm", ".woff2"}
SKIPPED = {"build", "__pycache__", ".git"}       # what tools leave behind

NOT_YET = {}                                      # must stay empty: write the interface with std.ui instead of adding a line

# a tag that is data: what a broken server answers, what a visitor types into a form to break the page
DATA = {
    "examples/ai_imitators/anthropic.yus": 1, "examples/ai_imitators/gemini.yus": 1, "examples/ai_imitators/ollama.yus": 1, "examples/ai_imitators/openai_shape.yus": 1,
    "examples/reference_apps/shop/tests/test_shop.yus": 1, "examples/reference_apps/webapp/tests/test_rules.yus": 1,
}

STRING = re.compile(r'"""(?:\\.|[^\\])*?"""|"(?:\\.|[^"\\\n])*"', re.S)
COMMENT = re.compile(r"(?m)^\s*(?://|#).*$")
FOREIGN = [
    re.compile(r"</?(?:html|head|body|script|style|link|meta|div|span|p|h[1-6]|a|ul|ol|li|form|input|button|label|table|tr|td|canvas|svg|section|main|nav|header|footer|img|pre|br|small|strong|b|i)"
               r"(?:\s[^<>]*)?/?>", re.I),
    re.compile(r"[.#]?[a-z][\w-]*\s*\{\s*[a-z-]+\s*:[^{}]*[;}]", re.I),
    re.compile(r"\bfunction\s*\w*\s*\(|\bdocument\.|\bwindow\.|addEventListener|\bconst \w+ ?=|=>\s*\{|\bnew WebSocket"),
]


def pieces(text):
    """how many texts of a YumiScript program hold a piece of another language"""
    return sum(any(form.search(literal[0]) for form in FOREIGN) for literal in STRING.finditer(COMMENT.sub("", text)))


def findings(root, places):
    files, inside = {}, {}
    for place in places:
        for path in sorted((root / place).rglob("*")):
            name = path.relative_to(root).as_posix()
            if not path.is_file() or SKIPPED & set(path.relative_to(root).parts):
                continue
            if path.suffix.lower() not in PLAIN:
                files[name] = 1
            elif path.suffix == ".yus":
                n = pieces(path.read_text()) - DATA.get(name, 0)
                if n:
                    inside[name] = n
    return files, inside


class OnlyYumiScript(unittest.TestCase):
    def test_templates_and_examples(self):
        files, inside = findings(ROOT, PLACES)
        self.assertEqual((files, inside), ({}, {}), "another language in a template or an example; write it in YumiScript with std.ui and std.draw")

    def test_no_example_needs_the_exits(self):
        """ui.page_style and ui.page_script are for a page written elsewhere; the look of a site is ui.look"""
        for place in PLACES:
            for path in (ROOT / place).rglob("*.yus"):
                self.assertNotRegex(path.read_text(), r"\bpage_(style|script)\(", path)

    def test_the_list_of_exceptions_is_empty(self):
        self.assertEqual(NOT_YET, {}, "no exceptions: write the interface with std.ui")

    def test_applications_with_an_interface_are_clean(self):
        for name in ("yumiscript_core/templates/ui", "yumiscript_core/templates/desktop", "yumiscript_core/templates/mobile", "yumiscript_core/templates/game2d", "yumiscript_core/templates/game3d", "examples/ui"):
            self.assertTrue((ROOT / name).is_dir(), name)

    def test_the_guard_sees_what_it_must_see(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "examples" / "new").mkdir(parents=True)
            for name, text in {"a.js": "1", "b.html": "", "c.css": "", "d.kt": "", "e.svg": "", "f.py": "", "ok.toml": "", "ok.sql": ""}.items():
                (root / "examples/new" / name).write_text(text)
            good = 'let a = "1 < 2 and 3 > 2"\n// "<b>only a comment</b>"\nlet b = {"color": "#fff"}\nprint("a => b", "{name: value}")\n'
            (root / "examples/new/good.yus").write_text(good)
            for n, text in enumerate(('"<p>hi</p>"', '"""\n<div class=\\"x\\">\n"""', '"a{color:red}"', '"document.title"', '"items.map(x => { y })"')):
                (root / f"examples/new/bad{n}.yus").write_text(f"print({text})\n")
            files, inside = findings(root, ["examples"])
            self.assertEqual(sorted(Path(f).suffix for f in files), [".css", ".html", ".js", ".kt", ".py", ".svg"])
            self.assertEqual(sorted(Path(f).stem for f in inside), [f"bad{n}" for n in range(5)])


if __name__ == "__main__":
    unittest.main()
