#!/usr/bin/env python3
"""Register the replayed Rust-VM runs of a manifest directory in tests/manifests/equiv.json.

Every method file `<method id>.json` of the directory (written by record_vmruns.py)
has one YumiScript test of the same name in the generated tests/g2_programs/test_vmruns_*.yus.
The entry is added only when it is not there yet.  Methods listed in _notes.json
stay Python (they are not touched here).

usage: add_vmruns_equiv.py MANIFEST_DIR YUS_FILE [YUS_FILE ...]   (each method goes to the file that holds its case)
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
NOTE = ("The programs that the Python method ran on the Rust VM were recorded (program, "
        "arguments, input, exit status, sha256 of the output) while the Python test was "
        "the oracle; the YumiScript test builds each program with the seed compiler, runs it "
        "natively and compares the exit status and the sha256 of the output with the "
        "recording (devtools/record_vmruns.py, tests/g2_programs/vmruns_lib.yus)")


NOTE_CLI = ("The runs of the Python CLI (yumiscript.py) that the Python method made in temporary directories were recorded (arguments, input, the files of the directory, exit status, "
            "sha-256 of both outputs and of every file afterwards) while the Python test was the oracle; the YumiScript test writes the directory again, runs the NATIVE `yumiscript` with the same "
            "arguments and compares all of it with the recording (devtools/record_clis.py, tests/g2_programs/cliruns_lib.yus); database files are compared by existence only")


NOTE_PROG = ("The runs of YumiScript programs that the Python method made (the seed compiler, tools built from this tree, native builds of the test programs and the executables "
             "they produced) were recorded (directory, arguments, input, environment, exit status, sha-256 of both outputs and of every file afterwards) while the Python test "
             "passed twice; the YumiScript test rebuilds every tool and program from source, runs them with the same input and compares all of it "
             "(devtools/record_programs.py, tests/g2_programs/progruns_lib.yus); the Python reference runs (`yumiscript.py run`, scripts) were the oracle")


NOTE_API = ("The calls that the Python method made into the reference standard library in process (functions, module values, operators of decimal values) were recorded "
            "with their arguments and outcomes while the Python test passed twice; the generated YumiScript test makes every call with the NATIVE standard library and requires "
            "the recorded value (display and equality), decimal display, or error message (devtools/record_api.py, tests/g2_programs/apiruns_lib.yus)")
NOTE_RUST = ("The Python method compared the optional Rust reference (yumiscript-rt / the Rust `yumiscript`, docs/TOOLCHAIN_BOUNDARY.md zone reference-rust) with the Python reference; "
             "its runs were recorded with devtools/record_programs.py --rust-native while the Python test passed twice, each call of a Rust binary MAPPED to the native tool of the "
             "same contract (yumiscript-rt FILE.ybc -> yumiscript-vm: exit status, stdout, first error line; the Rust yumiscript ARGS -> the native yumiscript: exit status, both outputs, files; "
             "a tool the Rust CLI built from a source of this tree -> the native build of that source); the YumiScript test runs the native tools with the same program, input and "
             "directory and compares the answer the test checked against the reference (tests/g2_programs/progruns_lib.yus)")


def rust_mapped(f):
    runs = json.loads(f.read_text(encoding="utf-8")).get("runs", [])
    return any(r.get("prog", {}).get("kind") in ("vm", "rcli") or r.get("prog", {}).get("from") == "rust-build" for r in runs) or any(
        e.get("tool", {}).get("from") == "rust-build" for r in runs for e in r.get("files", []))


NOTE_SNIP = ("The Python method gave program text to the reference in process; devtools/snippet_cases.py holds the same programs as files whose output, exit status and "
             "error text carry every assertion of the method (the recorder checks the reference's answer against the method's own assertion), recorded from the Python CLI; "
             "the YumiScript test runs each with the NATIVE `yumiscript run` (YumiScript VM) and builds it with the native `yumiscript build`, and compares status, output and error text "
             "(devtools/record_snippets.py, tests/g2_programs/snippets_lib.yus)")


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    mdir = (ROOT / argv[1]).resolve()
    files = {}
    for yus in argv[2:]:
        text = (ROOT / yus).read_text(encoding="utf-8")
        files[yus] = set(re.findall(r'^mt\.test\("([^"]+)", ', text, re.M))
    path = ROOT / "tests/manifests/equiv.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    have = {(e["yus"], tuple(e["cases"]), tuple(e["tests"])) for e in data["equivalents"]}
    have_tests = {t for e in data["equivalents"] for t in e["tests"]}
    added = 0
    for f in sorted(mdir.glob("*.json")):
        if f.name.startswith("_"):
            continue
        mid = json.loads(f.read_text(encoding="utf-8"))["method"]
        mod, cls, name = mid.split(".")
        found = [(m, c) for m, cs in files.items() for c in (name, cls + "_" + name) if c in cs]
        if not found:
            print("NO CASE for", mid)
            continue
        yus, case = found[0]
        key = (yus, (case,), (mid,))
        if key in have or mid in have_tests:
            continue
        data["equivalents"].append({"yus": yus, "cases": [case], "tests": [mid],
                                    "status": "equivalent", "note": NOTE_SNIP if "snippets" in argv[1] else NOTE_API if "apiruns" in argv[1] else NOTE_RUST if rust_mapped(f) else NOTE_PROG if "progruns" in argv[1] else (NOTE_CLI if "cliruns" in argv[1] else NOTE)})
        added += 1
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("added", added)
    return 0


sys.exit(main(sys.argv))
