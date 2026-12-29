#!/usr/bin/env python3
"""Record the Python reference's answers of the product methods of tests/test_independent_frontend.py for tests/g2_programs/test_independent_frontend_ports.yus
(devtools: needed only to TAKE the recording, never shipped).  G.3.

usage: python3 devtools/record_independent_frontend.py      writes tests/manifests/oracle_methods/independent_frontend.json

The Python methods compare the optional Rust command line (`yumiscript`, built by cargo) with the reference (`python3 yumiscript.py run [--vm]`) on programs that the methods
write (their tables and generators, imported from the test module, so the inputs are the method's own).  Here only the reference half runs: every program with the
reference's standard output, standard error and exit status; the temporary directory of a program is written {DIR}.  The YumiScript test runs the PRODUCT command line
(`yumiscript` built from this tree, selfhost/cli/yumiscript.yus) on the same programs and holds it to the method's assertions.
"""
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import test_independent_frontend as T  # noqa: E402

CLI = [sys.executable, str(ROOT / "yumiscript.py")]
OUT = ROOT / "tests" / "manifests" / "oracle_methods" / "independent_frontend.json"


def run_ref(path, cwd=None, vm=True, options=()):
    argv = CLI + ["run"] + (["--vm"] if vm else []) + [*options, str(path)]
    done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=300, cwd=cwd, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return done.stdout, done.stderr, done.returncode


def project(base, files):
    d = Path(tempfile.mkdtemp(dir=base)).resolve()
    for name, text in files.items():
        target = d / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return d


def answer(r, d):
    out, err, code = r
    # a path outside the project (the import "../x.yus" case) names the directory above it: {PARENT}
    up = lambda s: s.replace(str(d), "{DIR}").replace(str(d.parent), "{PARENT}")
    return {"out": up(out), "err": up(err), "code": code}


def twice(fn):
    a, b = fn(), fn()
    assert a == b, ("the reference's answer changed between two runs", a, b)
    return a


# case -> the name of the file in the words of the reference and of `yumiscript run`
SAID_PLAINLY = {
    "missing file": ("{DIR}/nofile.yus", "{DIR}/nofile.yus"),
    "outside the folder": ("{PARENT}/x.yus", "{DIR}/../x.yus"),
    "directory named like a module": ("{DIR}/d.yus", "{DIR}/d.yus"),
}


def main():
    base = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
    rec = {}
    # test_imports_match_the_reference: every IMPORT_CASES project, entry main.yus, run in its directory
    cases = []
    for name, files in T.IndependentFrontend.IMPORT_CASES.items():
        options = ["--max-steps", "1000000"] if "budget" in name else []        # as the method: there is no limit unless somebody asks for one
        def one():
            d = project(base, files)
            return answer(run_ref(d / "main.yus", cwd=d, options=options), d)
        case = {"name": name, "files": files, "options": options, **twice(one)}
        if name in SAID_PLAINLY:
            # `yumiscript run` says it in plain words since the night of 2026-12-29 (a45446e); the reference and the machine keep the words of the
            # system, which stay here as "reference_err" (docs/security/REFERENCE_CHANGES_1.0.0.md)
            case["reference_err"] = case["err"]
            old, new = SAID_PLAINLY[name]
            old = "[Errno 2] No such file or directory: '" + old + "'"
            assert case["err"].count(old) == 1 and "\n  Hint: " in case["err"], case["err"]
            case["err"] = case["err"].replace(old, "there is no file " + new + " to import").split("  Hint: ")[0]
        cases.append(case)
    rec["test_imports_match_the_reference"] = cases
    lib = T.IndependentFrontend.LIB
    # test_imports_do_not_depend_on_the_working_directory: sub/m.yus run from another directory
    files = {"lib.yus": lib, "sub/m.yus": 'import "../lib.yus" as l\nprint(l.answer)\n'}
    def cwd_case():
        d, e = project(base, files), project(base, {})
        return answer(run_ref(d / "sub" / "m.yus", cwd=e), d)
    rec["test_imports_do_not_depend_on_the_working_directory"] = [{"files": files, **twice(cwd_case)}]
    # test_imports_follow_symlinks_like_the_reference: link -> real
    files = {"real/lib.yus": lib, "main.yus": 'import "link/lib.yus" as a\nimport "real/lib.yus" as b\nprint(a == b)\n'}
    def link_case():
        d = project(base, files)
        os.symlink(d / "real", d / "link")
        return answer(run_ref(d / "main.yus"), d)
    rec["test_imports_follow_symlinks_like_the_reference"] = [{"files": files, "link": ["link", "real"], **twice(link_case)}]
    # test_files_match_the_reference: the method's five programs (its normalisation: the directory as DIR, a temporary name as /TMPNAME), the names left in the directory
    src = open(ROOT / "tests" / "test_independent_frontend.py", encoding="utf-8").read()
    block = src[src.index("    def test_files_match_the_reference(self):"):src.index("        for name, source in programs.items():", src.index("    def test_files_match_the_reference(self):"))]
    programs = eval(block[block.index("{"):block.rindex("}") + 1])
    cases = []
    for name, source in programs.items():
        def one():
            d = project(base, {"main.yus": source})
            out, err, code = run_ref(d / "main.yus", cwd=d)
            return {"out": re.sub(r"/tmp[a-z0-9_]{8}\b", "/TMPNAME", out.replace(str(d), "DIR")), "code": code, "names": sorted(p.name for p in d.iterdir())}
        cases.append({"name": name, "source": source, **twice(one)})
    rec["test_files_match_the_reference"] = cases
    # test_json_documents_round_trip_like_the_reference: the method's texts (fixed list + 60 generated with random.Random(7)), stdout and status
    i0 = src.index("    def test_json_documents_round_trip_like_the_reference(self):")
    body = src[i0:src.index("        for _ in range(60):", i0)]
    texts = eval(body[body.index("texts = ") + 8:].strip())
    rng = random.Random(7)
    for _ in range(60):
        texts.append(json.dumps(T.Generator.value(rng, 0)))
    cases = []
    d = project(base, {})
    for n, text in enumerate(texts):
        path = d / f"j{n}.yus"
        path.write_text(f"import std.json as j\ntry {{ let v = j.parse({json.dumps(text)})\n print(v)\n print(j.encode(v)) }} catch e {{ print(e) }}\n", encoding="utf-8")
        out, err, code = twice(lambda: run_ref(path))
        cases.append({"source": path.read_text(encoding="utf-8"), "out": out.replace(str(d), "{DIR}"), "code": code})
    rec["test_json_documents_round_trip_like_the_reference"] = cases
    # test_standard_library_matches_the_reference: std_programs() of the method (token_hex skipped, as there)
    obj = T.IndependentFrontend.__new__(T.IndependentFrontend)
    cases = []
    d = project(base, {})
    for n, source in enumerate(obj.std_programs()):
        if "token_hex" in source:
            continue
        path = d / f"s{n}.yus"
        path.write_text(source, encoding="utf-8")
        out, err, code = twice(lambda: run_ref(path))
        cases.append({"source": source, "out": out.replace(str(d), "{DIR}"), "code": code})
    rec["test_standard_library_matches_the_reference"] = cases
    # test_build_makes_one_executable_that_needs_nothing_else: the reference's answer for app.yus
    i0 = src.index("    def test_build_makes_one_executable_that_needs_nothing_else(self):")
    app = eval(src[src.index('{"app.yus": ', i0) + len('{"app.yus": '):src.index("})\n", i0)])
    def app_case():
        d = project(base, {"app.yus": app})
        return answer(run_ref(d / "app.yus"), d)
    rec["test_build_makes_one_executable_that_needs_nothing_else"] = [{"source": app, **twice(app_case)}]
    data = {"schema": 1, "recorder": "devtools/record_independent_frontend.py", "oracle": "python3 yumiscript.py run --vm (test_files_match_the_reference: the same)", "methods": rec}
    OUT.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print("wrote", OUT, {k: len(v) for k, v in rec.items()})


if __name__ == "__main__":
    main()
