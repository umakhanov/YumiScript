#!/usr/bin/env python3
"""Merge recordings made by record_reference.py into one manifest and drop the runs
where the Python oracle is not a valid reference for a native build.

Dropped runs are kept in the manifest under "excluded" with a reason, so the counter
of what is not covered stays honest:
  environment : the program needs a network, a helper binary, or writes files (examples/apps/*, recipes/sqlite)
  oracle-limit: the oracle itself fails where the native build is meant to work or refuse
                (recursion depth, a standard module the VM lacks, programs named native_only_* / unsupported_*)

usage: merge_reference.py -o OUT [--base MANIFEST] [--skip-test ID ...] IN.json [IN.json ...]

  --base MANIFEST   start from an existing merged manifest: its kept cases keep their ids and its "excluded" list is kept; the new recordings are appended (a run that
                    the base already has only gains the test ids)
  --skip-test ID    drop a test id from the new recordings (a test that was red while it was recorded); a case that only that test used is left out
"""
import argparse
import json
import re
import sys
from pathlib import Path

LIMITS = ("unknown standard module", "maximum nesting or recursion depth")


ROOT = str(Path(__file__).resolve().parent.parent)
RELATIVE_ROOT = re.compile(r"(?:\.\./)+" + re.escape(ROOT.lstrip("/")))


def unroot(text):
    """a recording is independent of where the repository was checked out: its path becomes {ROOT}"""
    return RELATIVE_ROOT.sub("{RELROOT}", text).replace(ROOT, "{ROOT}")


def reason(case):
    path = case.get("path") or ""
    name = Path(path).name
    if path.startswith("examples/apps/") or path == "examples/recipes/sqlite.yus":
        return "environment"
    if path.startswith("examples/native/system/"):
        return "environment"  # needs a prepared working directory or environment variables that the recording does not capture
    if name.startswith(("native_only", "unsupported_")):
        return "oracle-limit"
    if any("test_special_cases_match_the_reference" in t and "PowFloat" in t for t in case["tests"]):
        return "oracle-limit"  # the oracle returns a complex number where the native build refuses by design
    if any("SystemExecutable.test_native_returns_the_path" in t for t in case["tests"]):
        return "environment"  # prints the path of the running binary
    if any(item in case.get("stderr1", "") for item in LIMITS):
        return "oracle-limit"
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("--base")
    parser.add_argument("--skip-test", action="append", default=[])
    parser.add_argument("inputs", nargs="+")
    options = parser.parse_args()
    cases, excluded, modules, corpus, calls = {}, [], [], [], 0
    base_kept = []
    if options.base:
        base = json.loads(Path(options.base).read_text(encoding="utf-8").replace("\\u2063", ""))
        modules += base.get("modules", [])
        corpus += base.get("corpus", [])
        calls += base.get("calls", 0)
        excluded += base.get("excluded", [])
        base_kept = base["cases"]
        for case in base_kept:
            key = json.dumps([case.get("path"), case.get("files"), case.get("main"), case["args"], case["stdin"]], sort_keys=True)
            cases[key] = None
    for name in options.inputs:
        data = json.loads(Path(name).read_text(encoding="utf-8").replace("\\u2063", ""))
        modules += [m for m in data.get("modules", []) if m not in modules]
        corpus += [c for c in data.get("corpus", []) if c not in corpus]
        calls += data.get("calls", 0)
        for case in data["cases"]:
            case["tests"] = [t for t in case["tests"] if t not in options.skip_test]
            if not case["tests"]:
                continue
            key = json.dumps([case.get("path"), case.get("files"), case.get("main"), case["args"], case["stdin"]], sort_keys=True)
            if key in cases and cases[key] is None:
                known = next(c for c in base_kept if json.dumps([c.get("path"), c.get("files"), c.get("main"), c["args"], c["stdin"]], sort_keys=True) == key)
                known["tests"] += [t for t in case["tests"] if t not in known["tests"]]
                continue
            if key in cases:
                for t in case["tests"]:
                    if t not in cases[key]["tests"]:
                        cases[key]["tests"].append(t)
                continue
            cases[key] = case
    kept = list(base_kept)
    for case in [c for c in cases.values() if c is not None]:
        for key in ("stdout", "stderr1"):
            case[key] = unroot(case[key])
        if "files" in case:
            case["files"] = {k: unroot(v) for k, v in case["files"].items()}
        why = reason(case)
        if why:
            excluded.append({"tests": case["tests"], "path": case.get("path") or case.get("main"), "reason": why})
        else:
            kept.append(case)
    if options.base:
        top = max(int(c["id"][1:]) for c in base_kept)
        for i, case in enumerate([c for c in kept if c not in base_kept], top + 1):
            case["id"] = "r%04d" % i
    else:
        for i, case in enumerate(kept, 1):
            case["id"] = "r%04d" % i
    manifest = {"format": 1, "oracle": "python3 yumiscript.py run", "modules": modules, "corpus": corpus, "calls": calls,
                "cases": kept, "excluded": excluded}
    if options.base:
        manifest["calls"] = calls
    Path(options.output).parent.mkdir(parents=True, exist_ok=True)
    Path(options.output).write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("manifest: %d cases kept, %d excluded (%s)" % (len(kept), len(excluded), ", ".join(sorted({e["reason"] for e in excluded}))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
