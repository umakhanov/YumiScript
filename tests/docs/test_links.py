"""Links of the documentation (H9): a link must lead somewhere, and docs/README_DOCS.md must name every tutorial.

* every relative Markdown link `[text](target)` of the pages (the same set of pages as test_doc_blocks.py, without the history pages) points to a file
  or folder that exists; a `#fragment` must be a heading of the target page (GitHub rules for the anchor);
* docs/README_DOCS.md has a Russian and an English part, and each part links to every tutorial that the repository has (a file named TUTORIAL*.md
  in the root or in docs/) and to every template README.

Run:  python3 -m unittest discover -s tests/docs -t tests/docs -p 'test_links.py' -v     (from the repository root)
"""
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import doc_blocks  # noqa: E402

LINK = re.compile(r"(?<!\!)\[[^\]\n]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE = re.compile(r"^```.*?^```[ \t]*$", re.S | re.M)
HISTORY = {"CHANGELOG.md", "HANDOFF.md", "DEVELOPMENT_STATUS.md"}


def pages():
    for rel in doc_blocks.documents():
        s = str(rel)
        if s not in HISTORY and not s.startswith(("docs/FINDINGS", "docs/stages", "docs/history", "docs/yep", "docs/security")):
            yield rel


def anchors(path):
    """the anchors of the headings of a Markdown page, as GitHub makes them"""
    text = FENCE.sub("", path.read_text(encoding="utf-8"))
    found = set()
    for line in text.split("\n"):
        m = re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            title = re.sub(r"[`*_]", "", m.group(1)).lower()
            slug = re.sub(r"[^\w\- ]", "", title, flags=re.U).replace(" ", "-")
            found.add(slug)
    return found


class Links(unittest.TestCase):
    def test_relative_links_lead_to_existing_files_and_headings(self):
        bad = []
        checked = 0
        for rel in pages():
            page = ROOT / rel
            text = FENCE.sub("", page.read_text(encoding="utf-8"))
            text = re.sub(r"`[^`\n]*`", "", text)  # a link inside a code span is an example
            for m in LINK.finditer(text):
                target = m.group(1)
                if re.match(r"[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("//"):
                    continue
                path, _, fragment = target.partition("#")
                path = path.split("?")[0]
                dest = page if not path else (page.parent / path)
                checked += 1
                if not dest.exists():
                    bad.append((str(rel), target, "no such file"))
                elif fragment and dest.is_file() and dest.suffix == ".md" and fragment.lower() not in anchors(dest):
                    bad.append((str(rel), target, "no such heading"))
        self.assertGreater(checked, 20, "the check found too few links: is the pattern wrong?")
        self.assertEqual(bad, [], "links that lead nowhere")


class DocsMap(unittest.TestCase):
    def parts(self):
        text = (ROOT / "docs" / "README_DOCS.md").read_text(encoding="utf-8")
        self.assertIn("## По-русски", text)
        self.assertIn("## In English", text)
        ru, _, en = text.partition("## In English")
        return ru, en

    @staticmethod
    def targets(text):
        return {m.group(1).split("#")[0] for m in LINK.finditer(text)}

    def resolve(self, targets):
        return {(ROOT / "docs" / t).resolve() for t in targets if t}

    def test_every_tutorial_is_listed_in_both_languages(self):
        tutorials = {p.resolve() for p in list(ROOT.glob("TUTORIAL*.md")) + list((ROOT / "docs").glob("TUTORIAL*.md"))}
        self.assertGreaterEqual(len(tutorials), 5)
        for name, part in zip(("Russian", "English"), self.parts()):
            listed = self.resolve(self.targets(part))
            missing = sorted(str(t.relative_to(ROOT)) for t in tutorials - listed)
            self.assertEqual(missing, [], "the %s part of docs/README_DOCS.md does not link to a tutorial" % name)

    def test_every_template_is_listed_in_both_languages(self):
        readmes = {p.resolve() for p in (ROOT / "yumiscript_core" / "templates").glob("*/README.md")}
        self.assertGreaterEqual(len(readmes), 10)
        for name, part in zip(("Russian", "English"), self.parts()):
            listed = self.resolve(self.targets(part))
            missing = sorted(str(t.relative_to(ROOT)) for t in readmes - listed)
            self.assertEqual(missing, [], "the %s part of docs/README_DOCS.md does not link to a template README" % name)

    def test_the_install_and_error_help_is_named(self):
        for part in self.parts():
            for word in ("GETTING_STARTED.md", "YUMI_HINTS", "yumiscript doctor", "KNOWN_LIMITATIONS.md"):
                self.assertIn(word, part)


if __name__ == "__main__":
    unittest.main()
