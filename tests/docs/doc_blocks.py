"""Extraction and execution of the code blocks of the Markdown documentation (shared by test_doc_blocks.py and scripts).

A fenced block whose info string starts with `yumiscript` (or `yus`) is YumiScript source.  Words after it say how it is checked:

    ```yumiscript                 a complete program: must run with the Python reference (exit 0) and must build with the
                              native compiler and print the same text
    ```yumiscript check           must pass `yumiscript check` of the reference (names and imports resolve) but is not run
                              (it needs a database, a network, files that the page does not create)
    ```yumiscript fragment        a piece of a program: must only parse with the reference parser
    ```yumiscript native          a program over a part of the library that only the native compiler has (std.ui applications, std.draw):
                              must pass `yumic check` and must build; it is run only when expect="..." says what it prints (the others open a window
                              or serve)
    ```yumiscript error           must be refused by `yumiscript check` of the reference (a documented error example)
    ```yumiscript expect="text"   the standard output of the run must be exactly this text (one trailing newline ignored)
    ```yumiscript file=NAME       the block is also written to NAME next to the other blocks of the same page, so that later
                              blocks can `import "NAME"`; the mode words above still apply (default: run)

Blocks of the same page run in order in one temporary directory.  Other tags (sh, text, json, toml, python, rust, ...)
are not YumiScript.  A block with no tag that parses as a YumiScript program is an error: tag it.
"""
import re
import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
GLOBS = ["*.md", "docs/**/*.md", "ecosystem/**/*.md", "examples/**/*.md", "platform/**/*.md", "selfhost/**/*.md", "editors/**/*.md"]
SKIP_PARTS = {"native_runtime", "build", "reports", "node_modules", ".git", "vendor"}
MODES = {"run", "check", "fragment", "error", "native"}
FENCE = re.compile(r"^```([^\n]*)\n(.*?)^```[ \t]*$", re.S | re.M)
CODE_WORD = re.compile(r"\b(let|var|fn|import|print|for|while|if|return)\b")


class Block:
    def __init__(self, doc, line, info, text):
        self.doc, self.line, self.info, self.text = doc, line, info.strip(), text
        try:
            words = shlex.split(self.info)
        except ValueError:
            words = self.info.split()
        self.tag = words[0] if words else ""
        self.is_yumiscript = self.tag in ("yumiscript", "yus")
        self.mode, self.file, self.expect, self.problems = "run", None, None, []
        for w in words[1:] if self.is_yumiscript else []:
            if w in MODES:
                self.mode = w
            elif w.startswith("file="):
                self.file = w[5:]
            elif w.startswith("expect="):
                self.expect = w[7:]
            else:
                self.problems.append("unknown word %r in the info string" % w)

    @property
    def id(self):
        return "%s:%d" % (self.doc, self.line)


def documents():
    seen = set()
    for pattern in GLOBS:
        for p in sorted(ROOT.glob(pattern)):
            rel = p.relative_to(ROOT)
            if p.is_file() and not (set(rel.parts) & SKIP_PARTS) and rel not in seen:
                seen.add(rel)
                yield rel


def blocks(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    return [Block(str(rel), text[:m.start()].count("\n") + 2, m.group(1), m.group(2)) for m in FENCE.finditer(text)]


def all_blocks():
    return [b for rel in documents() for b in blocks(rel)]
