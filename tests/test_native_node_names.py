"""Names of a program that are also the keys of the compiler's syntax tree (node, args, line, col, type, name, fn, literal, call ...): parameters, defaults, named arguments, fields,
methods, map keys, variables.  The compiler keeps maps from names to types and values inside the tree and must not take them for nodes (selfhost/values.yus, is_node).

Every program prints the same in the reference and as a native program, optimized or not.

Run:  cd tests && python3 -m unittest test_native_node_names
"""
import itertools
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
NAMES = ["node", "args", "line", "col", "type", "name", "literal", "call", "kind", "binary", "member", "lambda", "record", "key", "value"]      # `fn` is a word of the language
GROUPS = [["node"], ["args"], ["node", "args"], ["args", "node"], ["node", "line", "col"], ["node", "args", "line", "col"], ["type", "args"], NAMES]


def program(names):
    """functions, defaults of every kind, methods, literals, named arguments, closures and loops, all with these names"""
    last = names[-1]
    typed = ", ".join(n + (": str" if i % 2 == 0 else ": list[int]") for i, n in enumerate(names))
    given = ", ".join('"t%d"' % i if i % 2 == 0 else "[%d]" % i for i in range(len(names)))
    kinds = ['"binary"', "[1, 2]", "3", '{"node": "name", "args": ["x"]}', "null", "true and 1 < 2", "[4, 5].keep(fn(x) => x > 4)", 'if 1 < 2 { "call" } else { "name" }']
    defaults = ", ".join("%s = %s" % (n, kinds[i % len(kinds)]) for i, n in enumerate(names))
    named = ", ".join("%s = %s" % (n, kinds[(i + 3) % len(kinds)]) for i, n in enumerate(names))
    listed = "[" + ", ".join(names) + "]"
    literal = "{" + ", ".join('"%s": %s' % (n, kinds[(i + 1) % len(kinds)]) for i, n in enumerate(names)) + "}"
    lines = [
        "fn plain(q, %s) { q.push(1)\n    return len(q) }" % ", ".join(names),
        "fn typed(%s) { return %s }" % (typed, listed),
        "fn filled(%s) { return %s }" % (defaults, listed),
        "fn inner(%s) {\n    var %s_ = 0\n    let f = fn(%s) => %s\n    fn g(%s) { return [%s, %s_] }\n    for %s in [7, 8] { %s_ = %s_ + 1 }\n    return [f(%s), g(), g(%s)]\n}" % (
            ", ".join(names), last, ", ".join(names), listed, defaults, ", ".join(names), last, "z" + last, last, last, ", ".join(names), ", ".join(names)),
        "class Box(%s) {\n    fn all(%s) { return [self.%s, %s] }\n    fn own() { return [%s] }\n}" % (", ".join(names), defaults, last, ", ".join(names), ", ".join("self." + n for n in names)),
        "class Typed(%s) { fn first() { return self.%s } }" % (typed, names[0]),
        "print(plain(list_of(), %s))" % ", ".join(str(i) for i in range(len(names))),
        "print(typed(%s))" % given,
        "print(filled())",
        "print(filled(%s))" % named,
        "print(inner(%s))" % ", ".join(str(i) for i in range(len(names))),
        "let box = Box(%s)" % ", ".join(str(i) for i in range(len(names))),
        "print(box.own(), box.all(), box.all(%s))" % named,
        "print(Typed(%s).first())" % given,
        "var m = %s" % literal,
        "m[\"%s\"] = [m, 1]" % last,
        "print(m)",
        "for k in m { print(k, m[k]) }",
        "try { typed(5%s) } catch e { print(\"wrong\") }" % "".join(", 5" for _ in names[1:]),
    ]
    lines.insert(0, "import std.collections as collections\nfn list_of() { return collections.list_builder() }")
    return "\n".join(lines) + "\n"


class NodeNames(unittest.TestCase):
    def check(self, source, name):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "p.yus")
            path.write_text(source, encoding="utf-8")
            wanted = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path)], capture_output=True, text=True, timeout=120)
            self.assertEqual(wanted.returncode, 0, wanted.stderr + source)
            for options in ([], ["--no-opt"]):
                with self.subTest(names=name, options=options):
                    built = subprocess.run([YUMIC, "build", str(path), "-o", str(Path(d, "p")), "--profile=v3", *options], capture_output=True, text=True, timeout=120)
                    self.assertEqual(built.returncode, 0, built.stdout + built.stderr + source)
                    seen = subprocess.run([str(Path(d, "p"))], capture_output=True, text=True, timeout=120)
                    self.assertEqual((seen.returncode, seen.stdout), (0, wanted.stdout), seen.stderr)

    def test_the_report(self):
        self.check('fn f(q, node) { q.push(1) }\nprint("ok")\n', "report")

    def test_groups(self):
        for names in GROUPS:
            self.check(program(names), names)

    def test_pairs(self):
        for pair in itertools.permutations(["node", "args", "line", "type"], 2):
            self.check(program(list(pair)), pair)

    def test_defaults_that_need_a_place_of_their_own(self):
        """the value of `true and x` or of an `if` has a local of its own: it must not lie where a later argument arrives"""
        for value in ("true and 1 < 2", 'if 1 < 2 { "yes" } else { "no" }', "[4, 5].keep(fn(x) => x > 4)", "1 + 0.5"):
            for count in (2, 3, 9):
                names = ["a%d" % i for i in range(count)]
                head = ", ".join("%s = %s" % (n, value) for n in names)
                self.check("fn f(%s) { return [%s] }\nclass C(%s) { fn m(%s) { return [%s] } }\nprint(f(), f(1), f(a1 = 2), C().m(), C(3).a1)\nlet g = fn(%s) => %s\nprint(g())\n" % (
                    head, ", ".join(names), head, head, ", ".join(names), head, names[-1]), (value, count))

    def test_names_of_functions_and_variables(self):
        for name in NAMES:
            self.check("fn %s(x = [1]) { return x }\nprint(%s(), %s(x = 2))\n" % (name, name, name), name)
            self.check("let %s = {\"%s\": \"literal\", \"args\": [1]}\nvar t = [%s]\nt[0][\"node\"] = 5\nprint(%s, t, %s[\"%s\"])\n" % (name, name, name, name, name, name), name)


if __name__ == "__main__":
    unittest.main()
