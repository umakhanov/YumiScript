#!/usr/bin/env python3
"""Classifies the Python unittest corpus (tests/test_*.py) by what each test method does, to say which tests a manifest of reference runs can stand for.

    python3 devtools/classify_tests.py --write     regenerate docs/TEST_CLASSIFICATION.md
    python3 devtools/classify_tests.py --check     exit 1 when the committed table is stale

A HEURISTIC over the source text (no test is run), stated as such in the output.  Per test method (a `def test_*` of a class, counted once, subTests not expanded):
  oracle-run  the method (or a helper it calls, one level) runs the oracle on a program: `run_reference`, `yumiscript.py run`  -> a recorded reference run can replay it
  environment the method needs a network peer, a browser, a database server, an emulator or Wine: a recording cannot replace it
  internals   the method calls functions of the Python implementation directly (`yumiscript_core`, `get_module`, the Python parser / VM): it checks the oracle's own inside
  other       everything else: it starts tools and checks files, hashes or output shapes of the YumiScript tools themselves (native-to-native tests, build tools, ypm, release)
The numbers say how many tests CALL the oracle on a program, not that a recorded run equals the test: a test with other assertions around the run keeps those.
"""
import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "TEST_CLASSIFICATION.md"
ORACLE = re.compile(r"run_reference|[\"']yumiscript\.py[\"'][^\n]{0,40}[\"']run[\"']|YUMI_PY[^\n]{0,60}[\"']run[\"']")
ENVIRONMENT = re.compile(r"playwright|chromium|qemu|wine\b|WINE|psql|pg_server|socket\.|http\.server|ThreadingHTTPServer|asyncio|websocket|ssh|telegram_sim")
INTERNALS = re.compile(r"yumiscript_core|get_module\(|from yumiscript import|import yumiscript\b|compile_source|parse_source|Interpreter\(|YumiScriptVM|bytecode\.")


def analyse(path):
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    helpers = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("test_"):
            helpers[node.name] = ast.get_source_segment(source, node) or ""
    oracle_helpers = {n for n, body in helpers.items() if ORACLE.search(body)}
    # one more level: helpers that call oracle helpers
    for _ in range(2):
        for n, body in helpers.items():
            if n not in oracle_helpers and any(re.search(r"\b%s\(" % re.escape(h), body) for h in oracle_helpers):
                oracle_helpers.add(n)
    counts = {"oracle-run": 0, "environment": 0, "internals": 0, "other": 0}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test_"):
                    body = ast.get_source_segment(source, item) or ""
                    if ORACLE.search(body) or any(re.search(r"\b%s\(" % re.escape(h), body) for h in oracle_helpers):
                        counts["oracle-run"] += 1
                    elif ENVIRONMENT.search(body):
                        counts["environment"] += 1
                    elif INTERNALS.search(body):
                        counts["internals"] += 1
                    else:
                        counts["other"] += 1
    return counts


def build():
    rows = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        counts = analyse(path)
        rows.append((path.name, sum(counts.values()), counts))
    total = {k: sum(r[2][k] for r in rows) for k in ("oracle-run", "environment", "internals", "other")}
    all_tests = sum(total.values())
    lines = ["# Classification of the Python unittest corpus (generated, do not edit)", "",
             "`python3 devtools/classify_tests.py --write` regenerates this file; `--check` fails when it is stale. A heuristic over source text (see the script): it counts",
             "test methods (`def test_*` in a class; subTests and generated cases are not expanded), no test is run.", "",
             "| class | tests | meaning |", "|---|---|---|",
             "| oracle-run | %d | the test (or a helper it calls) runs the oracle `python3 yumiscript.py run` on a program: a recorded reference run can replay the run part (`devtools/record_reference.py`, `selfhost/build/replay.yus`) |" % total["oracle-run"],
             "| environment | %d | needs a network peer, browser, database server, emulator or Wine: stays a test of its own |" % total["environment"],
             "| internals | %d | calls the Python implementation directly (`yumiscript_core`, `get_module`, parser, VM): checks the oracle's inside; stays an optional oracle test |" % total["internals"],
             "| other | %d | tests of the YumiScript tools themselves (build tools, ypm, release, native-to-native); not oracle runs |" % total["other"],
             "| **all** | **%d** | in %d modules |" % (all_tests, len(rows)), "",
             "| module | tests | oracle-run | environment | internals | other |", "|---|---|---|---|---|---|"]
    for name, n, c in sorted(rows, key=lambda r: (-r[1], r[0])):
        lines.append("| %s | %d | %d | %d | %d | %d |" % (name, n, c["oracle-run"], c["environment"], c["internals"], c["other"]))
    lines += [""] + RULE
    return "\n".join(lines) + "\n", total, all_tests


# the rule of the two G.3 metrics (the numbers are in docs/TEST_REMAINING.md, written by devtools/classify_remaining.py)
RULE = [
    "## REFERENCE_ONLY and MANDATORY (the two G.3 metrics)", "",
    "MASTER_PLAN.md 2.2 (authorised by the owner): modules that check the internals of the Python reference stay as optional reference tests; product functionality must",
    "be covered without Python.  G.3 is therefore reported twice in docs/TEST_REMAINING.md:", "",
    "1. **total historical coverage**: covered methods / all 1919 methods.  The denominator never changes;",
    "2. **mandatory coverage**: covered methods / (1919 - REFERENCE_ONLY methods).", "",
    "A method is covered only through a manifest (tests/manifests/reference_runs*.json, tools/, net/, native/) or an `equivalent` entry of tests/manifests/equiv.json, in",
    "both metrics; a skip is never a pass.  tests/manifests/reference_only.json holds the decision for each audited method, written after reading the test code, never",
    "from the module name alone:", "",
    "* **REFERENCE_ONLY**: the method tests only the Python reference implementation or Python packaging (the wheel of the Python reference, yumiscript.py / yumiscript_core",
    "  internals, the Python bytecode compiler and VM, the Python parser, the retired Python C emitter, std.python) or Python-side recording tooling (manifest shape,",
    "  devtools tables, a Python launcher of a YumiScript test program), AND the product behaviour it touches is either covered natively or is not part of the native",
    "  product.  The entry gives a one-line technical reason, the evidence, and a `native` list that `devtools/classify_remaining.py --check` verifies: a covered or",
    "  `equivalent` method id, `FILE::case` (a YumiScript test program and its `mt.test` case), `absent:PATH:TEXT` (no file under PATH has the text), `nofile:PATH`, or",
    "  `doc:FILE:TEXT` (a documented difference of the native module).  A REFERENCE_ONLY method that becomes covered is an error (the metrics stay disjoint);",
    "* **REFERENCE_ONLY, Rust reference** (extension approved by the lead on 2026-12-11 under the owner's protocol of 2026-12-11: historical Python / Rust / Cargo checks",
    "  may remain optional reference tests; MASTER_PLAN.md treats the Python reference and the Rust VM alike as references a YumiScript product must not need, and the",
    "  independence proof excludes Rust): the method measures only the Rust reference itself (native_runtime/: the Rust VM `yumiscript-rt` and the Rust CLI `yumiscript`), such",
    "  as its speed, the limits of its subset or its own usage text.  The same `native` list applies; where the same behaviour exists in a YumiScript tool, the list names",
    "  the covered YumiScript test of that behaviour (for example the native `yumiscript` help, the native refusal of `build FILE.ybc`, std.regex running natively).  A method",
    "  whose assertion is about behaviour a YumiScript tool shows stays MANDATORY.  The methods: docs/G3_RUST_REFERENCE_ONLY.md;",
    "* **MANDATORY**: the method checks behaviour the native product must have (std.decimal, std.database, the auth store, the telegram framework, the YumiScript tools such",
    "  as cicheck, the replay tools' mutation sensitivity, language semantics) and that behaviour is not covered natively yet.  `evidence` names the native test that",
    "  is needed and `family` how it would be written: apiruns (devtools/record_api.py), progruns, cliruns, vmruns, frontend_oracle, analyzer_oracle, harness.",
    "  A product gap (a feature the native module refuses, such as auth_store or telegram upload) is MANDATORY, not reference-only.", "",
    "Methods outside the audit (the other remaining groups) count as mandatory until they are audited.",
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    text, total, all_tests = build()
    if options.write:
        OUT.write_text(text, encoding="utf-8")
    if options.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("docs/TEST_CLASSIFICATION.md is stale: run devtools/classify_tests.py --write")
            return 1
    print("tests %d: oracle-run %d, environment %d, internals %d, other %d" % (all_tests, total["oracle-run"], total["environment"], total["internals"], total["other"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
