"""The texts of selfhost/hints.yus as patterns: `"use " + name + "."` is `use @1.`  hints_ru.yus has a Russian text for every one of them (test_russian.py)."""
import re

TOKEN = re.compile(r'\s+|//[^\n]*|"(?:\\.|[^"\\])*"|[A-Za-z_]\w*|\d+(?:\.\d+)?|[=!<>]=|=>|.', re.S)
ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}
# what is compared with a message or with the program and is never shown
ASKING = {"starts_with", "ends_with", "contains", "has", "split", "replace", "trim", "slice", "getenv", "realpath", "words_of", "read_lines", "first_word"}


def patterns(source):
    """[(line, pattern)] of every text that is shown to a person: a chain of + with a written text in it, at least two words long"""
    tokens, line = [], 1
    for t in TOKEN.findall(source):
        if not t.isspace() and not t.startswith("//"):
            tokens.append((t, line))
        line += t.count("\n")
    out = []

    def chain(i, end):
        """tokens[i:end] is the inside of one bracket or one line; it is cut at commas and at everything that is no +"""
        part, start = [], i

        def flush():
            text, holes = "", 0
            if any(p[0] == "text" for p in part):
                for kind, value in part:
                    if kind == "text":
                        text += value
                    else:
                        holes += 1
                        text += f"@{holes}"
                if len(re.findall(r"[A-Za-z]{2,}", re.sub(r"@\d+", " ", text))) >= 2 and " " in text.strip():
                    out.append((line_of, text))
            part.clear()
        line_of, wants = 0, True
        while i < end:
            t, at = tokens[i]
            if t.startswith('"') and len(t) > 1:
                line_of = line_of if part else at
                if not wants:
                    flush()
                    line_of = at
                part.append(("text", re.sub(r"\\(.)", lambda m: ESCAPES.get(m[1], m[1]), t[1:-1])))
                wants, i = False, i + 1
            elif t == "+":
                wants, i = True, i + 1
            elif re.match(r"[A-Za-z_\d]", t) and t not in ("return", "let", "var", "if", "else", "and", "or", "not", "in", "for", "while", "try", "catch", "fn", "break", "continue", "throw", "true", "false", "null"):
                if not wants:
                    flush()
                line_of = line_of if part else at
                last, i = t, i + 1
                while i < end and tokens[i][0] in ("(", "[", "."):
                    if tokens[i][0] == ".":
                        last, i = tokens[i + 1][0], i + 2
                        continue
                    close = closing(i)
                    if tokens[i][0] == "(" and last not in ASKING:
                        chain(i + 1, close)
                    i = close + 1
                part.append(("hole", None))
                wants = False
            elif t in "([{":
                flush()
                close = closing(i)
                chain(i + 1, close)
                i, wants = close + 1, True
            else:
                flush()
                wants, i = True, i + 1
        flush()

    def closing(i):
        depth = 0
        while True:
            t = tokens[i][0]
            depth += (t in ("(", "[", "{")) - (t in (")", "]", "}"))
            if depth == 0:
                return i
            i += 1
    chain(0, len(tokens))
    return out


def literal(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
