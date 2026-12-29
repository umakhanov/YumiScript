#!/usr/bin/env python3
"""Register the methods of a reference-answer recording (tests/manifests/oracle_methods/GROUP.json, devtools/record_frontend_oracle.py --methods /
devtools/record_analyzer_oracle.py --methods) in tests/manifests/equiv.json.

usage: add_oracle_equiv.py GROUP YUS_FILE

A method is added only when the YumiScript program has a test of its name (or Class_name) and the method is not registered yet; a recorded method without a
test (a product gap: see the comments of the program) is listed and left out.  Register only after the program passed and a corrupted recording made each
of its tests fail (the mutation check).
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
NOTES = {
    "vm": ("The programs the Python method gave the reference (compare() snippets, compile_source + run_program pairs with their step budget, two-file programs) were "
           "recorded with the Python reference's answers while the method passed: the bytecode's sha-256, the standard output and the error line (a compared variable "
           "printed by appended print / json.encode); the YumiScript test compiles each program with the seed's compiler (same bytes required) and runs it on the YumiScript VM "
           "(selfhost/vm/yumiscript_vm.yus built natively) (devtools/record_frontend_oracle.py --methods vm, tests/g2_programs/oracle_lib.yus)"),
    "frontend": ("The inputs of the Python method (its source tables, generators, the repository's sources by path and sha-256) were recorded with the Python "
                 "reference's answers (bytecode sha-256, error detail / position, the whole `YumiScript error:` text); the YumiScript test runs the NATIVE tools built from "
                 "this tree on them (selfhost/compile_main.yus, `yumiscript compile` of selfhost/cli/yumiscript.yus, selfhost/yumic.yus, the seed's `compile`, the YumiScript "
                 "VM for the generated programs) and requires the reference's answer (devtools/record_frontend_oracle.py --methods frontend, tests/g2_programs/oracle_lib.yus)"),
    "analyzer": ("The analyzer inputs of the Python method (every codes() call, the files meant to fail, the member table, the typed lets, the two-file project) were "
                 "recorded with the Python reference's answers; the YumiScript test runs the self-hosted analyzer and the editor commands (selfhost/analyze_main.yus, "
                 "selfhost/cli/edit.yus) built natively and requires the same issues / output; the false-positive sweep walks the tree itself "
                 "(devtools/record_analyzer_oracle.py --methods, tests/g2_programs/oracle_lib.yus)"),
    "std": ("The programs the Python method builds for the YumiScript-written std port (imports made relative again) were recorded with the Python reference's answer "
            "for every call (test_std_yumiscript.reference / test_std_regex.expected); the YumiScript test builds them natively with the seed (the regex programs: seed "
            "compile + YumiScript VM) and compares every result line (devtools/record_frontend_oracle.py --methods std, tests/g2_programs/oracle_lib.yus)"),
}


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    group, yus = argv[1], argv[2]
    recorded = json.loads((ROOT / "tests/manifests/oracle_methods" / (group + ".json")).read_text(encoding="utf-8"))["methods"]
    cases = set(re.findall(r'^mt\.test\("([^"]+)", ', (ROOT / yus).read_text(encoding="utf-8"), re.M))
    path = ROOT / "tests/manifests/equiv.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    have = {t for e in data["equivalents"] for t in e["tests"]}
    added = 0
    for mid in sorted(recorded):
        _, cls, name = mid.split(".")
        found = [c for c in (name, cls + "_" + name) if c in cases]
        if not found:
            print("no YumiScript test (left out):", mid)
            continue
        if mid in have:
            continue
        data["equivalents"].append({"yus": yus, "cases": [found[0]], "tests": [mid], "status": "equivalent", "note": NOTES[group]})
        added += 1
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("added", added)
    return 0


sys.exit(main(sys.argv))
