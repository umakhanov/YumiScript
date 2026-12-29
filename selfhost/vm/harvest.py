#!/usr/bin/env python3
"""Collect YumiScript programs that the project's own tests pass as string literals (first argument of check/same/snippet/...)
and write them as .yus files, so the differential runner can use them as a corpus.  Usage: harvest.py OUTDIR"""
import ast, os, sys, glob

SOURCES = {
    "tests/test_native_runtime.py": {"same"},
    "tests/test_native_v3.py": {"check", "snippet"},
    "tests/test_native_numeric.py": {"check_program", "snippet"},
    "tests/test_native_unicode.py": {"snippet", "check"},
    "tests/test_vm_objects.py": {"compare"},
    "tests/test_native_backend.py": {"build_text"},
    "tests/test_native_backend_v2.py": {"build_v2_text", "check_against_reference"},
}


def harvest(root, out):
    os.makedirs(out, exist_ok=True)
    n = 0
    for rel, names in SOURCES.items():
        path = os.path.join(root, rel)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as src:
            tree = ast.parse(src.read())
        stem = os.path.basename(rel)[5:-3]
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and node.args:
                f = node.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                a = node.args[0]
                if name in names and isinstance(a, ast.Constant) and isinstance(a.value, str) and len(a.value) > 12:
                    n += 1
                    with open(os.path.join(out, "%s_%03d.yus" % (stem, n)), "w", encoding="utf-8") as fh:
                        fh.write(a.value)
    return n


if __name__ == "__main__":
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    print(harvest(root, sys.argv[1]))
