"""editors/vscode: the static files are valid and agree with the real language (lexer, parser, builtins).

Run:  python3 -m unittest discover -s tests/editors -t tests/editors -v      (from the repository root)

* package.json: every file it names exists, the language id and the extension .yus are the same everywhere;
* grammar: the keyword lists equal the lexer's hard keywords + the parser's contextual words (+ true/false/null), the
  builtin list equals tooling.BUILTINS; a small TextMate-style tokenizer run over examples/** finds exactly the
  keyword tokens that the lexer finds (so comments and strings are delimited the same way);
* snippets: every snippet, with its placeholders filled in, parses as a YumiScript program.
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
EDITOR = ROOT / "editors" / "vscode"

from yumiscript_core import frontend  # noqa: E402
from yumiscript_core.tooling import BUILTINS  # noqa: E402


def load(rel):
    return json.loads((EDITOR / rel).read_text(encoding="utf-8"))


def words(grammar, scope):
    for rule in grammar["patterns"]:
        if rule.get("name") == scope:
            return set(re.search(r"\((.*?)\)", rule["match"]).group(1).split("|"))
    raise AssertionError("no rule " + scope)


def contextual_words():
    src = (ROOT / "yumiscript_core" / "frontend.py").read_text(encoding="utf-8")
    found = set(re.findall(r"(?:word|clause)\('(\w+)'\)", src))
    for m in re.finditer(r"value in \(([^)]*)\)", src):
        found |= set(re.findall(r"'(\w+)'", m.group(1)))
    return found - {"std", "pkg"}   # std and pkg are module roots, not keywords


class PackageTests(unittest.TestCase):
    def test_package_json_points_at_existing_files(self):
        pkg = load("package.json")
        c = pkg["contributes"]
        self.assertEqual(pkg["main"], "./extension.js")
        paths = [pkg["main"], c["languages"][0]["configuration"], c["grammars"][0]["path"]] + [s["path"] for s in c["snippets"]]
        for p in paths:
            self.assertTrue((EDITOR / p).is_file(), p)
        lang = c["languages"][0]["id"]
        self.assertEqual(c["grammars"][0]["language"], lang)
        self.assertEqual(c["snippets"][0]["language"], lang)
        self.assertIn(".yus", c["languages"][0]["extensions"])
        self.assertIn("onLanguage:" + lang, pkg["activationEvents"])
        self.assertEqual(load("syntaxes/yumiscript.json")["scopeName"], c["grammars"][0]["scopeName"])

    def test_language_configuration(self):
        cfg = load("language.json")
        self.assertEqual(cfg["comments"]["lineComment"], "//")
        for pair in (["{", "}"], ["[", "]"], ["(", ")"]):
            self.assertIn(pair, cfg["brackets"])
        for key in ("increaseIndentPattern", "decreaseIndentPattern"):
            re.compile(cfg["indentationRules"][key])
        self.assertTrue(re.fullmatch(cfg["wordPattern"], "snake_case_1"))


class GrammarTests(unittest.TestCase):
    def setUp(self):
        self.g = load("syntaxes/yumiscript.json")

    def test_every_pattern_compiles(self):
        for rule in self.g["patterns"]:
            for key in ("match", "begin", "end"):
                if key in rule:
                    re.compile(rule[key])

    def test_keywords_are_the_languages_keywords(self):
        hard = set(frontend.KEYWORDS) - {"true", "false", "null"}
        expected = hard | contextual_words()
        self.assertEqual(words(self.g, "keyword.control.yumiscript"), expected,
                         "grammar keywords differ from the lexer's hard keywords plus the parser's contextual words")
        self.assertEqual(words(self.g, "constant.language.yumiscript"), {"true", "false", "null"})

    def test_selfhosted_lexer_has_the_same_hard_keywords(self):
        text = (ROOT / "selfhost" / "lexer.yus").read_text(encoding="utf-8")
        block = re.search(r"^let KEYWORDS = \{(.*?)\}", text, re.M).group(1)
        self.assertEqual(set(re.findall(r'"(\w+)": true', block)), set(frontend.KEYWORDS))

    def test_builtins_are_the_tooling_builtins(self):
        self.assertEqual(words(self.g, "support.function.builtin.yumiscript"), set(BUILTINS))

    def test_whole_word_matching(self):
        kw = re.compile([r for r in self.g["patterns"] if r.get("name") == "keyword.control.yumiscript"][0]["match"])
        for word in ("letter", "iffy", "format", "classy", "matcher", "in_x"):
            self.assertIsNone(kw.search(word), word)
        for word in sorted(words(self.g, "keyword.control.yumiscript")):
            self.assertIsNotNone(kw.search(" %s " % word), word)

    def test_numbers(self):
        num = re.compile([r for r in self.g["patterns"] if r.get("name") == "constant.numeric.yumiscript"][0]["match"])
        for text in ("0", "42", "3.14", "0x1F", "0b101", "0XfF"):
            self.assertEqual(num.fullmatch(text) and text, text)

    def test_tokenizer_finds_the_same_keywords_as_the_lexer(self):
        files = sorted((ROOT / "examples").rglob("*.yus"))
        self.assertGreater(len(files), 10)
        checked = 0
        for f in files:
            text = f.read_text(encoding="utf-8")
            try:
                tokens = frontend.lex(text, str(f))
            except frontend.YumiScriptError:
                continue
            want = sorted((t.line, t.col) for t in tokens if t.kind in frontend.KEYWORDS and t.kind not in ("true", "false", "null"))
            got = sorted(self.scoped(text, "keyword.control.yumiscript", hard=True))
            self.assertEqual(got, want, f.name)
            checked += 1
        self.assertGreater(checked, 10)

    def scoped(self, text, scope, hard):
        """positions (line, col, 1-based) of tokens with `scope`, found like a TextMate engine does: earliest match wins,
        ties go to the first rule; begin/end rules swallow their text (also over line breaks)"""
        rules = [r for r in self.g["patterns"] if "match" in r or "begin" in r]
        hard_words = set(frontend.KEYWORDS) - {"true", "false", "null"}
        out = []
        pos = 0
        starts = [0]
        for i, c in enumerate(text):
            if c == "\n":
                starts.append(i + 1)

        def where(p):
            line = max(i for i, s in enumerate(starts) if s <= p)
            return line + 1, p - starts[line] + 1

        while pos < len(text):
            best = None
            for rule in rules:
                m = re.compile(rule.get("match") or rule["begin"], re.M).search(text, pos)
                if m and m.end() > m.start() and (best is None or m.start() < best[1].start()):
                    best = (rule, m)
            if best is None:
                break
            rule, m = best
            if "begin" in rule:
                end = re.compile(rule["end"], re.M)
                esc = re.compile(r"\\.", re.S)
                p = m.end()
                while p < len(text):
                    e, s = end.match(text, p), esc.match(text, p)
                    if s:
                        p = s.end()
                    elif e:
                        p = e.end()
                        break
                    else:
                        p += 1
                pos = p
                continue
            if rule.get("name") == scope and m.group(0) in hard_words:
                out.append(where(m.start()))
            elif "captures" in rule:
                for idx, cap in rule["captures"].items():
                    if cap["name"] == scope and m.group(int(idx)) in hard_words:
                        out.append(where(m.start(int(idx))))
            pos = m.end()
        return out


class SnippetTests(unittest.TestCase):
    def test_snippets_parse(self):
        snippets = load("snippets/yumiscript.json")
        self.assertGreaterEqual(len(snippets), 8)
        for name, s in snippets.items():
            with self.subTest(snippet=name):
                body = "\n".join(s["body"]).replace("\t", "    ")
                body = re.sub(r"\$\{\d+:((?:[^{}]|\{[^}]*\})*)\}", r"\1", body).replace("$0", "")
                body = body.replace("\\\"", "\"")
                frontend.Parser(body + "\n", name + ".yus").program()


if __name__ == "__main__":
    unittest.main()
