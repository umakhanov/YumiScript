#!/usr/bin/env python3
"""The intended changes between two releases, each as a small program:  changes.py OLDTOOLS NEWTOOLS   (directories of tools.py)

Prints what both releases say; exit status 1 when a program no longer shows the change that docs/COMPAT_0.8.0.md describes."""
import subprocess
import sys
import tempfile
from pathlib import Path

# name -> [program, what the old one prints or a part of its error, the same for the new one]
CHANGES = {
    "chain": ["print(3 == 3 == 3, 1 == 2 == false)\n", "false true", "true false"],
    "money sign": ['let price = 5\nprint(f"${price}")\n', "${price}", "5"],
    "builder by trying": ['fn kind(v) {\n    try {\n        v.get("a")\n        return "has get"\n    } catch e { return "no get" }\n}\nprint(kind({"a": 1}))\n', "no get", "has get"],
    "contract of an item": ['var xs: list[int] = [1]\nxs[0] = "a"\nprint(xs)\n', '[a]', "expects list[int]"],
    "kind of an error": ['try { int("x") } catch e {\n    try { print(e.kind) } catch other { print("a text has no fields") }\n}\n', "a text has no fields", "number"],
    "testing.equal": ["import std.testing as testing\ntesting.equal(1, 2)\n", "values are not equal\n", "values are not equal: got 1, expected 2"],
    "module without import": ["try { print(math.sqrt(4.0)) } catch e { print(e) }\n", "unknown name math", "2.0"],
}


def said(tools, text):
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "p.yus"
        source.write_text(text, encoding="utf-8")
        b = subprocess.run([f"{tools}/yumic", "build", str(source), "-o", f"{folder}/p", "--profile=v3"], capture_output=True, text=True, timeout=300)
        if b.returncode != 0:
            return b.stdout + b.stderr
        r = subprocess.run([f"{folder}/p"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        return r.stdout + r.stderr


wrong = 0
for name, (text, old, new) in CHANGES.items():
    got = [said(tools, text) for tools in sys.argv[1:3]]
    fine = old in got[0] and new in got[1]
    wrong += not fine
    print("as described" if fine else "OTHER", name, *[repr(g[-160:]) for g in got], sep=" | ")
sys.exit(wrong > 0)
