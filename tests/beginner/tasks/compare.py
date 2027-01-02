#!/usr/bin/env python3
"""A hundred small tasks, solved in YumiScript and in Python: how much there is to write.  tasks.txt holds the task and the program in YumiScript, python/NNN.py the one in Python.

Counted: lines that are not empty; pieces, which are what the tokenizer of Python makes of a program (names, numbers, texts, signs; a text is one piece, a ${...} or {...} in it is not looked into) and
the same rule for YumiScript; signs without spaces at the ends of the lines.  For the sites 095-100 the HTML and CSS of the Python programs stand in texts, so their pieces are few and only the lines and
the signs say something.

The tasks and the programs in YumiScript are by its authors, who also chose them: 87 of the 94 with an output ran at the first try, the others were corrected (a name of a function guessed wrongly; text.reverse
was added to the language because of them).  The programs in Python were written afterwards by somebody who saw only the tasks and was asked for what a good teacher would show.
That less is written does NOT show that more is remembered: kits/beginners is for that.

usage: compare.py [--table]"""
import io
import re
import statistics
import sys
import tokenize
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from yumiscript_core.frontend import lex  # noqa: E402

GROUPS = [("numbers, conditions, loops", 1, 25), ("texts", 26, 37), ("lists and dictionaries", 38, 58), ("errors, classes, files, dates and the rest", 59, 90), ("databases, several things at once", 91, 94), ("sites", 95, 100)]


def ours():
    found = {}
    for part in re.split(r"^@ ", (HERE / "tasks.txt").read_text(encoding="utf-8"), flags=re.M)[1:]:
        head, code = part.split("\n", 1)
        found[int(head[:3])] = (head[4:], code)
    return found


def sizes(code, pieces):
    lines = [l.rstrip() for l in code.splitlines() if l.strip()]
    return len(lines), pieces, sum(len(l.strip()) for l in lines)


def measure():
    rows = []
    for n, (title, code) in sorted(ours().items()):
        python = (HERE / "python" / ("%03d.py" % n)).read_text(encoding="utf-8")
        skip = (tokenize.NEWLINE, tokenize.NL, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER, tokenize.COMMENT, tokenize.ENCODING)
        depth = pieces = 0
        for t in tokenize.generate_tokens(io.StringIO(python).readline):
            if t.type == tokenize.FSTRING_START:
                pieces += not depth
                depth += 1
            elif t.type == tokenize.FSTRING_END:
                depth -= 1
            elif not depth and t.type not in skip:
                pieces += 1
        rows.append((n, title, sizes(code, sum(t.kind not in ("NL", "EOF") for t in lex(code))), sizes(python, pieces)))
    return rows


def main():
    rows = measure()
    print("| tasks | YumiScript: lines, pieces, signs | Python: lines, pieces, signs | fewer signs in YumiScript | in Python |")
    print("|---|---|---|---|---|")
    for name, low, high in [*GROUPS, ("all without the sites", 1, 94), ("all", 1, 100)]:
        mine = [r for r in rows if low <= r[0] <= high]
        a, b = ([sum(r[i][k] for r in mine) for k in range(3)] for i in (2, 3))
        print("| %s (%d) | %d, %d, %d | %d, %d, %d | %d | %d |" % (name, len(mine), *a, *b, sum(r[2][2] < r[3][2] for r in mine), sum(r[2][2] > r[3][2] for r in mine)))
    print("\nthe median of signs, YumiScript to Python, without the sites: %.2f" % statistics.median(r[2][2] / r[3][2] for r in rows if r[0] <= 94))
    if "--table" in sys.argv:
        for n, title, a, b in rows:
            print("%03d %3d %3d %4d | %3d %3d %4d  %s" % (n, *a, *b, title[:70]))


if __name__ == "__main__":
    main()
