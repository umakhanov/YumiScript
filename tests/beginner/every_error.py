"""All texts of errors that a person can see, taken out of the sources: a list of (where from, text with * for what is put in), for test_every_error.py."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# [files, functions that tell an error, the place of the text among their arguments (-1: the last), the name of the part]
CALLS = [
    (["parser.yus", "lexer.yus"], ["fail", "failure", "bad", "error"], 0, "syntax"),
    (["native/ir3.yus"], ["wrong", "unsupported"], 0, "build"),
    (["native/rt/*.yus"], ["rt_fail"], 0, "run"),
    (["native/rt/*.yus"], ["rt_sfail"], 1, "run"),
    (["std/*.yus"], ["py.fail", "_fail", "fail"], 1, "library"),
    (["cli/*.yus", "ypm/*.yus", "yumic.yus", "native/driver.yus"], ["fail", "refuse", "system.exit"], 0, "tools"),
]
CODE = re.compile(r'"[EW]\d{3}", *"((?:[^"\\]|\\.)*)"')
TEXT = re.compile(r'"((?:[^"\\]|\\.)*)"')


def inside(text, at):
    """what stands in the bracket that opens at `at`"""
    depth, quoted, i = 0, False, at
    while i < len(text):
        c = text[i]
        if quoted:
            if c == "\\":
                i += 1
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return text[at + 1:i]
        i += 1
    return ""


def parts(text):
    out, depth, quoted, start, i = [], 0, False, 0, 0
    while i < len(text):
        c = text[i]
        if quoted:
            if c == "\\":
                i += 1
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            out.append(text[start:i])
            start = i + 1
        i += 1
    return out + [text[start:]]


def shape(expression):
    """`"no such file: " + name + " here"` -> "no such file: * here" """
    glue = re.compile(r"[\s+,()]|rt_concat")
    out, last, expression = "", 0, expression.strip()
    for m in TEXT.finditer(expression):
        between = expression[last:m.start()]
        if glue.sub("", between) not in ("", "f"):
            out += "*"
        out += re.sub(r"\$\{[^}]*\}|\$\w+", "*", m[1]) if between.endswith("f") else m[1]
        last = m.end()
    if glue.sub("", expression[last:]):
        out += "*"
    return re.sub(r"\*+", "*", out.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")).strip()


def is_a_text(text):
    """something for a person and not only a piece that is put together elsewhere: words with a space between them, more than names of tools and places"""
    plain = text.replace("*", " ")
    return len(re.findall(r"[A-Za-z]{2,}", plain)) >= 2 and " " in text.strip("* ") and not re.match(r"^\*?(?:usage: |yumiscript |YumiScript error: |Hint: |<browser>|\\x)", text) and "YUMI_" not in text.split(" ")[0]


def all_texts():
    found = {}
    for patterns, functions, place, part in CALLS:
        for file in sorted({f for pattern in patterns for f in (ROOT / "selfhost").glob(pattern)}):
            source = "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in file.read_text(encoding="utf-8").split("\n"))
            for name in functions:
                for m in re.finditer(r"(?<![\w.])%s\(" % re.escape(name), source):
                    if source[max(0, m.start() - 3):m.start()] == "fn ":
                        continue
                    given = parts(inside(source, m.end() - 1))
                    at = place if place < len(given) else 0        # `_fail` of some modules takes the text alone
                    if '"' in given[at]:
                        found.setdefault(shape(given[at]), f"{part}: {file.name}:{source[:m.start()].count(chr(10)) + 1}")
            for m in re.finditer(r'\bthrow (?=["\w])([^\n}]*)', source):
                if '"' in m[1] and part != "build":
                    found.setdefault(shape(m[1]), f"{part}: {file.name}:{source[:m.start()].count(chr(10)) + 1}")
    for file in sorted([*(ROOT / "selfhost").glob("analyzer*.yus"), *(ROOT / "selfhost").glob("check*.yus")]):
        text = file.read_text(encoding="utf-8")
        for m in CODE.finditer(text):
            found.setdefault(m[1].replace('\\"', '"') + "*", f"check: {file.name}:{text[:m.start()].count(chr(10)) + 1}")
    return {text: where for text, where in found.items() if is_a_text(text)}
