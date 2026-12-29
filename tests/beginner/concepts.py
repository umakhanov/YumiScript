"""The language of the first day (docs/FIRST_DAY_RU.md, docs/FIRST_DAY_EN.md): fifteen ideas, and which idea every piece of a program belongs to.

`ideas_of(text)` parses a program with the reference parser and gives {idea: how often}.  A construct, a built-in function or an operator that no idea covers raises Later with its
place: it belongs to "later", not to the first day."""
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from yumiscript_core.frontend import Node, Parser  # noqa: E402

IDEAS = {
    1: "print, a text and a number", 2: "let and var", 3: "calculating", 4: "$ and the methods of a text", 5: "input", 6: "if", 7: "while", 8: "lists", 9: "for", 10: "maps", 11: "fn", 12: "ready modules", 13: "try", 14: "a function as a value",
    15: "values by name",
}
KINDS = {
    "declare": 2, "assign": 2, "template": 4, "if": 6, "choose": 6, "while": 7, "break": 7, "list": 8, "index": 8, "index_assign": 8, "for": 9, "map": 10, "fn": 11, "return": 11, "call": 0, "std_import": 12,
    "member": 12, "try": 13, "lambda": 14, "function": 14, "named_call": 15, "name": 0, "expr": 0, "block": 0, "change": 0,
}
OPERATORS = {"+": 3, "-": 3, "*": 3, "/": 3, "%": 3, "div": 3, "==": 6, "!=": 6, "<": 6, ">": 6, "<=": 6, ">=": 6, "and": 6, "or": 6, "not": 6, "in": 6, "not in": 6}
BUILTINS = {"print": 1, "input": 5, "int": 5, "float": 5, "str": 5, "len": 8, "range": 9, "round": 3, "abs": 3, "min": 3, "max": 3, "sum": 8}
# the parser writes some short forms with names of its own that begin with \\x01
INNER = {"\x01form": 4, "\x01div": 3}
METHODS = {"split": 8, "join": 8, "add": 8, "insert": 8, "remove": 8, "sort": 8, "reverse": 8, "first": 8, "last": 8, "find": 4, "has": 6, "trim": 4, "upper": 4, "lower": 4, "replace": 4, "starts": 4, "ends": 4,
           "lines": 8, "get": 10, "keys": 10, "values": 10, "items": 10, "map": 14, "keep": 14}


class Later(Exception):
    pass


def ideas_of(text, name="program.yus"):
    found = collections.Counter()
    tree = Parser(text, name).program()
    own = {node.args[0] for node in tree if node.kind == "fn"}
    modules = {node.args[1] for node in tree if node.kind == "std_import"}
    # an import that the parser added for a module used without one is no line of the program
    written = {line.split()[1].split(".")[-1].rstrip(",") for line in text.splitlines() if line.strip().startswith("import ")}

    def later(node, what):
        raise Later("%s:%s:%s: %s is not in the language of the first day" % (name, node.token.line, node.token.col, what))

    def walk(x):
        if isinstance(x, (list, tuple)):
            for item in x:
                walk(item)
        elif isinstance(x, dict):
            for item in x.values():
                walk(item)
        elif isinstance(x, Node):
            visit(x)

    def visit(node):
        kind = node.kind
        if kind == "std_import":
            if node.args[1] in written:
                found[12] += 1
            return
        if kind == "literal":
            value = node.args[0]
            if isinstance(value, bool):
                found[6] += 1
            elif isinstance(value, (int, float, str)):
                found[1] += 1                        # a number and a text in quotes stand in the first example already
            else:
                later(node, "null")
            return
        if kind in ("binary", "unary", "logical", "compare"):
            sign = node.args[0]
            if sign not in OPERATORS:
                later(node, "the operator " + str(sign))
            found[OPERATORS[sign]] += 1
            return walk(node.args[1:])
        if kind == "name":
            word = node.args[0]
            if word in INNER:
                found[INNER[word]] += 1
            elif word.startswith("\x01"):
                if word != "\x01r":
                    later(node, "the short form " + word[1:])
            elif word in BUILTINS:
                found[BUILTINS[word]] += 1
            elif word in own:
                found[14] += 1                       # handed over without brackets
            return
        if kind == "call" and node.args[0].kind == "name" and node.args[0].args[0] in own:
            found[11] += 1
            return walk(node.args[1:])
        if kind == "member":
            thing, word = node.args[0], node.args[1]
            if thing.kind == "name" and thing.args[0] in modules:
                found[12] += 1
            elif word in METHODS:
                found[METHODS[word]] += 1
            else:
                found[12] += 1
            return walk(thing)
        if kind == "declare" and node.args[3] is not None:
            later(node, "a type")
        if kind in ("fn", "lambda", "function") and isinstance(node.args[0] if kind == "lambda" else node.args[1], dict):
            if any(v is not None for v in (node.args[0] if kind == "lambda" else node.args[1]).values()):
                later(node, "a type")
        if kind not in KINDS:
            later(node, kind)
        if KINDS[kind]:
            found[KINDS[kind]] += 1
        walk(node.args)

    walk(tree)
    return dict(sorted(found.items()))


if __name__ == "__main__":
    for file in sys.argv[1:]:
        print(file, {IDEAS[k]: n for k, n in ideas_of(Path(file).read_text(encoding="utf-8"), file).items()})
