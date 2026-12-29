#!/usr/bin/env python3
"""Why is a Python test method NOT replayed without Python?  Writes docs/TEST_REMAINING.md (generated; `--check` fails when it is stale).

A method is covered when its id is in a manifest (tests/manifests/reference_runs.json: reference runs; tests/manifests/tools/*.json: tool sessions).  Every other
method (its own source, the helpers it calls, and its class' setUp) is put into the FIRST group that matches, in this order, so that the numbers add up:

  python-internals   calls the Python implementation of the language itself (yumiscript_core, the parser, the Python VM): it tests the reference, which stays Python
  network            needs a peer: sockets, http servers, websocket, a registry over http
  browser/emulator   playwright, chromium, qemu, wine
  processes/timing   Popen, signals, sleeps, threads, timeouts: races and clocks, to be written as YumiScript programs (std.process, std.net)
  python-reference   runs the Python reference (`sys.executable ... yumiscript.py`) next to a tool and compares: needs the recording of that run
  tool-from-temp     builds a program from a source written by the test into a temporary directory (not a repository source)
  python-product     tests Python code of the repository (scripts/, ecosystem/ on the Python side) that is not a YumiScript product
  unclassified       none of the above: listed by module

It is a heuristic over source text and names the FIRST reason only; it is not a measurement.

G.3 (processes/timing, python-reference, tool-from-temp): a method that has an equivalent test written in YumiScript is listed in tests/manifests/equiv.json (the YumiScript program, the
cases in it).  It is counted as "executed by an equivalent YumiScript test" (a row of its own, NOT in "replayed without Python": the Python method is not replayed, a YumiScript test of the
same property runs instead; `--check` verifies that the program and every case named there exist).  The three groups are then split into classes (CLASSES below) that say
whether the method tests the Python reference (stays a Python test) or a YumiScript product (needs independent coverage), with the reason written next to each class.

G.3 has two metrics (MASTER_PLAN.md 2.2, the owner's split): (1) the total historical coverage over all 1919 methods (the denominator never shrinks), and (2) the coverage of the
MANDATORY requirements: 1919 minus the methods that tests/manifests/reference_only.json marks REFERENCE_ONLY after a method-by-method audit (a REFERENCE_ONLY method tests only the
Python reference or Python-side recording tooling, and the product behaviour it touches is covered natively by the entries of its `native` list or is not part of the native
product).  `--check` (and `--write`) verify every `native` entry (a covered / equivalent method, a YumiScript test program and its mt.test case, a text that must be absent, a file
that must not exist, a documented difference), that every id is a real method and that no REFERENCE_ONLY method is covered (the two metrics stay disjoint).
"""
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "TEST_REMAINING.md"
GROUPS = [
    ("python-internals", re.compile(r"yumiscript_core|get_module\(|from yumiscript import|import yumiscript\b|compile_source|parse_source|Interpreter\(|YumiScriptVM|bytecode\.|import yumiscript_|from yumiscript_|selfhost_py|yumiscript\.[a-z_]+\(")),
    ("network", re.compile(r"socket\.|http\.server|HTTPServer|serve_forever|urlopen|http\.client|websocket|--registry|https?://|127\.0\.0\.1|localhost|telegram_sim|ThreadingTCP|asyncio")),
    ("browser/emulator", re.compile(r"playwright|chromium|qemu|wine\b|WINE|psql|pg_server|binfmt")),
    ("processes/timing", re.compile(r"Popen|signal\.|time\.sleep|threading|Thread\(|os\.kill|\.kill\(|\.terminate\(|start_new_session|os\.fork|multiprocessing|perf_counter|time\.time\(")),
    ("python-reference", re.compile(r"sys\.executable|YUMI_PY|\"yumiscript\.py\"|'yumiscript\.py'|run_python|reference\(")),
    ("tool-from-temp", re.compile(r"SEED|build_v3|nativebuild|\.build\(|compile_native|yumic")),
    ("python-product", re.compile(r"^$")),
]


def covered():
    ids = set()
    manifests = sorted((ROOT / "tests" / "manifests").glob("reference_runs*.json")) + sorted((ROOT / "tests" / "manifests" / "tools").glob("*.json"))
    for path in manifests:
        data = json.loads(path.read_text(encoding="utf-8").replace("\\u2063", ""))
        for case in data.get("cases", []) + data.get("sessions", []):
            for t in case["tests"]:
                if "." in t and not t.startswith("corpus:"):
                    ids.add(t)
    # network sessions (devtools/record_net.py, replayed by selfhost/build/replay_net.yus): a method counts only when its status is "replayed" (not "partial": an RST sent as
    # a close, not "unsupported": TLS and the like)
    for path in sorted((ROOT / "tests" / "manifests" / "net").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8").replace("\\u2063", ""))
        for t, info in data["methods"].items():
            if info["status"] == "replayed":
                ids.add(t)
    # native sessions (devtools/record_native_diff.py, replayed by selfhost/build/replay_native.yus): a method counts only when its status is "replayed" (not "partial": a part of
    # it is Python that the recording does not hold, or its session did not reproduce)
    for path in sorted((ROOT / "tests" / "manifests" / "native").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8").replace("\\u2063", ""))
        for t, info in data["methods"].items():
            if info["status"] == "replayed":
                ids.add(t)
    return ids


EQUIV = ROOT / "tests" / "manifests" / "equiv.json"


def equivalents():
    """{method id: (status, program)} from tests/manifests/equiv.json; the program and every case have to exist (otherwise an AssertionError: a stale mapping is red)."""
    if not EQUIV.exists():
        return {}
    data = json.loads(EQUIV.read_text(encoding="utf-8"))
    found = {}
    for entry in data["equivalents"]:
        program = ROOT / entry["yus"]
        assert program.is_file(), "equiv.json: %s does not exist" % entry["yus"]
        source = program.read_text(encoding="utf-8")
        # a test program that does not exit with the result of mt.run() is always "green" for the runner: such an equivalent is red
        assert "system.exit(mt.run())" in source or ("= mt.run()" in source and "system.exit(code)" in source), "equiv.json: %s does not exit with the result of mt.run()" % entry["yus"]
        for case in entry["cases"]:
            assert 'mt.test("%s", %s)' % (case, case) in source, "equiv.json: %s has no test %s" % (entry["yus"], case)
        for t in entry["tests"]:
            found[t] = (entry["status"], entry["yus"])
    return found


REFONLY = ROOT / "tests" / "manifests" / "reference_only.json"
DECISIONS = ("REFERENCE_ONLY", "MANDATORY")


def _native_entry_holds(entry, done, equiv):
    """one entry of the `native` list of a REFERENCE_ONLY method (see the module docstring)"""
    if entry.startswith("absent:"):
        place, text = entry[len("absent:"):].split(":", 1)
        base = ROOT / place
        assert base.exists(), "reference_only.json: %s does not exist" % place
        files = [base] if base.is_file() else [p for p in sorted(base.rglob("*")) if p.is_file()]
        return not any(text in p.read_text(encoding="utf-8", errors="replace") for p in files)
    if entry.startswith("nofile:"):
        return not (ROOT / entry[len("nofile:"):]).exists()
    if entry.startswith("doc:"):
        place, text = entry[len("doc:"):].split(":", 1)
        return (ROOT / place).is_file() and text in (ROOT / place).read_text(encoding="utf-8")
    if "::" in entry:
        place, case = entry.split("::", 1)
        return (ROOT / place).is_file() and ('mt.test("%s"' % case) in (ROOT / place).read_text(encoding="utf-8")
    return entry in done or equiv.get(entry, ("",))[0] == "equivalent"


def reference_only(all_ids, done, equiv):
    """{method id: entry} from tests/manifests/reference_only.json, verified (an AssertionError when an entry is stale or wrong: the metric is then red)"""
    if not REFONLY.exists():
        return {}
    data = json.loads(REFONLY.read_text(encoding="utf-8"))
    assert data.get("schema") == 1, "reference_only.json: schema must be 1"
    methods = data["methods"]
    for mid, e in methods.items():
        assert mid in all_ids, "reference_only.json: %s is not a test method" % mid
        assert e["decision"] in DECISIONS, "reference_only.json: %s: unknown decision %r" % (mid, e["decision"])
        assert e.get("reason") and e.get("evidence"), "reference_only.json: %s needs a reason and evidence" % mid
        if e["decision"] == "REFERENCE_ONLY":
            assert mid not in done and equiv.get(mid, ("",))[0] != "equivalent", "reference_only.json: %s is covered now: it cannot be REFERENCE_ONLY (drop the entry)" % mid
            assert e.get("native"), "reference_only.json: %s: a REFERENCE_ONLY method names its native evidence" % mid
            for entry in e["native"]:
                assert _native_entry_holds(entry, done, equiv), "reference_only.json: %s: the evidence %r does not hold" % (mid, entry)
        else:
            assert e.get("family"), "reference_only.json: %s: a MANDATORY method names the family that would cover it" % mid
    return methods


# G.3 classes of the three groups; first match.  stays = the method tests the Python implementation or a property of this machine: it stays a Python test (the reason is written);
# otherwise it tests a YumiScript product and needs an independent YumiScript test or a recording (TODO until equiv.json / a manifest has it).
PYIMPL = re.compile(
    r"test_(decimal|yumiscript|release|delivery|database|database_pool|auth_store|telegram|telegram_sim|workflow|recipes|templates|interop|cli_web|web_schema|workers|std_coverage|ypm|bytecode|analyzer_names|vm_projects|protocol_recorder)$")
CLASSES = [
    ("reference-internals", True, "the test is of the Python implementation (a module of the Python reference: parser, VM, std in Python, Python services): there is no YumiScript product to test, it stays Python"),
    ("speed-of-this-machine", True, "wall-clock speed against the reference (perf_counter, linear-time or `not worse` checks): a number of THIS machine, not a property of the product; the YumiScript tests check only lower bounds and large ceilings"),
    ("product", False, "a YumiScript product or tool (native binary, std.* of the runtime, selfhost tool): needs coverage that does not use Python"),
]


# G.3 (rest): the same split for the groups python-internals, network, browser/emulator and the module group recording-infrastructure.  Classes:
#   reference-internals  the subject of the test is the Python implementation (a module of yumiscript_core, the Python servers: the development server, Uvicorn, tracemalloc of the reference)
#   harness              the test is of this repository's recorder / manifests (shape, secret scanner) or only starts a YumiScript test program: the YumiScript side is the program itself
#   browser              a YumiScript product seen through a real browser (Chromium driven by Playwright); needs a browser driver written without Python: NOT MEASURED, not a pass
#   product              a YumiScript product or tool (native binary, std.*, selfhost tool, template, helper); AMBIGUOUS is product
EXT_GROUPS = ("python-internals", "network", "browser/emulator", "recording-infrastructure")
EXT_REFERENCE = re.compile(
    r"test_(stdlib|bytecode|vm_objects|vm_projects|sessions|workers|decimal|auth_store|database_pool|delivery|interop|ypm|resources|analyzer_names|telegram_sim|web_schema|templates|workflow|database|release|yumiscript|"
    r"telegram|recipes|cli_web|std_coverage|protocol_recorder|web|stability)$")
EXT_CLASSES = [
    ("reference-internals", True, "the subject is the Python implementation (a module of yumiscript_core, the Python development server and Uvicorn, tracemalloc of the reference, the Python package manager, the Python simulator): there is no YumiScript product in the test, it stays Python"),
    ("harness", True, "the test is of this repository's recorder / manifests (shape, secret scanner) or only starts a YumiScript test program (the YumiScript side is that program: tests/g2_programs/test_*_dynamic.yus, test_replay_all.yus)"),
    ("browser", False, "a YumiScript product seen through a real browser (Chromium driven by Playwright in the Python test); the YumiScript side drives Chromium with its own DevTools client (tests/g2_programs/cdp_lib.yus): without a browser it is NOT MEASURED, not a pass"),
    ("product", False, "a YumiScript product or tool (native binary, std.*, selfhost tool, template, helper, a differential test whose oracle is Python); ambiguous is product"),
]
HARNESS = re.compile(r"ManifestShape|test_native_nopython\.Dynamic")


def class_ext(reason, mid, module):
    if reason == "browser/emulator":
        return "browser"
    if reason.startswith("recording-infrastructure"):
        return "harness" if HARNESS.search(mid) else "product"
    if EXT_REFERENCE.match(module):
        return "reference-internals"
    return "product"


def class_of(text, module):
    if PYIMPL.match(module) or module == "test_cli_parity":   # test_cli_parity: scripts/cli_parity.py (Python) compares the native CLIs with the Python CLI, which is the oracle
        return CLASSES[0][0]
    if re.search(r"perf_counter|performance_is_not_worse|linear_time", text):
        return CLASSES[1][0]
    return CLASSES[2][0]


def methods(path):
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    helpers = {n.name: ast.get_source_segment(source, n) or "" for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and not n.name.startswith("test_")}
    module_head = "\n".join(l for l in source.splitlines() if l.startswith(("import ", "from ")))
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            setup = " ".join(helpers.get(n, "") for n in ("setUp", "setUpClass"))
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name.startswith("test_"):
                    body = ast.get_source_segment(source, item) or ""
                    called = " ".join(h for n, h in helpers.items() if re.search(r"\b%s\(" % re.escape(n), body) and n not in ("setUp", "setUpClass"))
                    deep = " ".join(h for n, h in helpers.items() if re.search(r"\b%s\(" % re.escape(n), called))
                    yield "%s.%s.%s" % (path.stem, node.name, item.name), body + "\n" + called + "\n" + deep + "\n" + setup, module_head


ORACLE = "yumiscript-tool-oracle-is-a-python-library (b: a tool run compared with zipfile/gzip/hashlib/openssl; what is recorded or has an equivalent YumiScript test is counted above, the rest is explained in the table `why`)"

# what no text rule matched is sorted by MODULE; every module name was read (docstring, imports), the reason is the one written here
MODULE_GROUPS = [
    ("python-implementation (a: the test is of the Python reference, not of a YumiScript product)", re.compile(
        r"test_(decimal|yumiscript|native|release|delivery|database|database_pool|auth_store|telegram|telegram_sim|workflow|recipes|templates|interop|cli_web|web_schema|workers|platform|std_coverage|ypm|bytecode|release_wheel|std_regex|resources|analyzer_names|vm_projects|selfhost_analyzer|stability|large_sources)$")),
    ("recording-infrastructure (a: mutates the manifests with Python; its YumiScript side is tests/g2_programs/test_replay_all.yus)", re.compile(r"test_native_(manifest|manifest_tools|manifest_net|diff_manifest|nopython)$")),
    (ORACLE, re.compile(
        r"test_(zipreader_yumiscript|native_zip_deflate|release_artifacts|bootstrap_tools|toolchain_layout|independence_yumiscript|testrun_native|cicheck_yumiscript|native_ypm_signing|native_kdf|cli_parity|native_compression)$")),
    ("native-differential (b: a program compiled by the native backend compared with the Python oracle; the programs are inline in the test; TODO record_reference of the helper)", re.compile(r"test_native.*$")),
]


# methods that test a Python TEST GENERATOR (random programs written by the test itself): there is no YumiScript product in them, the programs they generate are run by other methods
PYTHON_TEST_HELPER = ("python-test-helper (a: the test of the Python generator of random programs; the programs it generates are run by other methods)", {
    "test_native_backend_v2.V2RandomProgramTests.test_generator_is_deterministic",
    "test_native_memory.RandomizedTests.test_the_generator_is_deterministic_and_nontrivial",
})


def reason_of(text, head, module, mid=""):
    if mid in PYTHON_TEST_HELPER[1]:
        return PYTHON_TEST_HELPER[0]
    if module == "test_native_diff_manifest":  # the checks of the native manifests (Python drives the YumiScript replay): recording infrastructure
        return MODULE_GROUPS[1][0]
    r = reason_of_text(text, head)
    if r != "unclassified":
        return r
    for name, pattern in MODULE_GROUPS:
        if pattern.match(module):
            return name
    return "unclassified"


def reason_of_text(text, head):
    for name, pattern in GROUPS:
        if name == "python-product":
            continue
        # the module's imports count for the internals group only when the method itself mentions the module
        if pattern.search(text):
            return name
    if re.search(r"^(import|from) (yumiscript|yumiscript_core)", head, re.M) and "yumiscript" in text:
        return "python-internals"
    return "unclassified"


# G.3, tool-from-temp and the oracle group: WHY a `product` method has neither a manifest session nor an equivalent YumiScript test.  The facts come from measuring (devtools/record_tools.py on
# 2026-12-08, with the Rust VM `native_runtime/target/release/yumiscript` of the tree where the test needs it) and from replaying the recordings (the `excluded` lists of the manifests).
# A method that is in none of these is "not recorded (TODO)".
COMPILED_BY_PYTHON = re.compile(r"build_v3\(|compile_program\(|compiler_command|run_reference\(|NativeCase|nativebuild")
MEASURED = {
    "test_native_backend": "record_tools saw 0 tool runs in 36 tests: the compiler is run by `python3 yumiscript.py run selfhost/native/native_main.yus` (the Python host), the binary is made by it",
    "test_native_kl": "record_tools saw 0 tool runs in 11 tests: the compiler is run by the Python host (`python3 yumiscript.py run selfhost/native/native_main.yus`) or the reference",
    "test_release": "record_tools saw 0 tool runs in 21 tests: they run scripts/release.py (Python)",
    "test_source_extension": "record_tools saw 0 tool runs in 20 tests (6 skipped): the runs are `python3 yumiscript.py` and the Rust VM",
    "test_std_yumiscript": "record_tools saw 0 tool runs in 25 tests: they run the Rust VM binary (cargo-built `yumiscript`) on std.* programs",
    "test_bootstrap_tools": "record_tools saw 0 tool runs: the tests run scripts/bootstrap_probe.py, which runs the Rust VM binary",
    "test_std_regex": "the tests run the Rust VM binary on a program; 41 runs seen, none is a tool built by the tree",
    "test_selfhost_analyzer": "SKIPPED here (27 of 27): needs cargo and the Rust VM; NOT MEASURED",
    "test_independent_frontend": "SKIPPED here (23 of 23): needs cargo and the Rust VM; NOT MEASURED",
    "test_yumic": "SKIPPED here (13 of 13): needs cargo and the Rust VM; NOT MEASURED",
}
PYTHON_HOSTED_SAME_HELPER = "the same helper as test_native_backend (NativeCase.build_v3 -> compile_program: the compiler is run by the Python host); not run separately, NOT MEASURED"


def excluded_reasons():
    """{method id: reason} from the `excluded` lists of the tool manifests: recorded, replayed and NOT reproduced (or a golden of the tree)"""
    found = {}
    for path in sorted((ROOT / "tests" / "manifests" / "tools").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8").replace("\\u2063", ""))
        for e in data.get("excluded", []):
            for t in e["tests"]:
                found.setdefault(t, e["reason"])
    return found


def bucket_of_excluded(reason):
    if "repository's own sources" in reason:
        return "recorded; the result is a function of the repository's own sources (a golden of the tree: red with every commit)"
    if "__pycache__" in reason or ".pyc" in reason or "python" in reason.lower():
        return "recorded; does not reproduce without Python: the tool's tree holds Python bytecode caches or the output depends on a Python interpreter"
    if "random" in reason or "keygen" in reason or "yhp_sign" in reason or "token" in reason:
        return "recorded; the output holds random keys, names or time (not reproducible by construction)"
    return "recorded; does not reproduce in a clean directory (the first mismatch is in the `excluded` list of the manifest)"


INFRASTRUCTURE = re.compile(r"test_native_(manifest|manifest_tools|manifest_net|nopython)$")
CARGO = "needs the Rust toolchain built by cargo (`nativebuild.binaries()`): the runs are the Rust VM / yumiscript-rt binaries, not tools built by the tree; the measured modules of this kind ran 0 tool runs (or were skipped); NOT MEASURED here"
SPECIAL = {
    "test_independence_yumiscript": "the whole independence run of the tree (G.2 script, minutes): the report names the tree, the date and every file; a recording of it is a golden of the tree (tried: 0 sessions reproduce); its YumiScript side is the run itself",
    "test_toolchain_layout": "`dist` copies and rebuilds the whole tree (every session names {ROOT}): a golden of the tree (tried: the sessions that do not name the tree are recorded)",
}


def why_of(mid, text, module, excluded, source=""):
    if mid in excluded:
        return bucket_of_excluded(excluded[mid])
    if INFRASTRUCTURE.match(module):
        return "recording infrastructure: a test of the replay harness itself (it mutates the manifests); its YumiScript side is tests/g2_programs/test_replay_all.yus"
    if module in SPECIAL:
        return "measured: " + SPECIAL[module]
    if module in MEASURED:
        return "measured: " + MEASURED[module]
    if re.search(r"^import nativebuild|^from nativebuild", source, re.M):
        return "not recorded: " + CARGO
    if COMPILED_BY_PYTHON.search(text):
        return "not recorded: " + PYTHON_HOSTED_SAME_HELPER
    return "not recorded (TODO): a YumiScript test or a recording is not there yet"


def build():
    done = covered()
    equiv = equivalents()
    total, cov, eq, eq_partial = 0, 0, 0, 0
    reasons, per_module = {}, {}
    g3 = ("processes/timing", "python-reference", "tool-from-temp", ORACLE)
    split = {}
    why, why_modules = {}, {}
    excluded = excluded_reasons()
    ext_split = {}
    all_ids = set()
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        for mid, text, head in methods(path):
            total += 1
            all_ids.add(mid)
            if mid in done:
                cov += 1
                continue
            r = reason_of(text, head, path.stem, mid)
            ext = r.split(" (")[0] if r.split(" (")[0] in EXT_GROUPS else None
            if mid in equiv:
                if equiv[mid][0] == "equivalent":
                    eq += 1
                    if r in g3:
                        split.setdefault(r, {}).setdefault("equivalent YumiScript test", 0)
                        split[r]["equivalent YumiScript test"] += 1
                    if ext:
                        ext_split.setdefault(ext, {}).setdefault("equivalent YumiScript test", 0)
                        ext_split[ext]["equivalent YumiScript test"] += 1
                    continue
                eq_partial += 1
            if ext:
                c = class_ext(ext, mid, path.stem)
                ext_split.setdefault(ext, {}).setdefault(c, 0)
                ext_split[ext][c] += 1
            if r in g3:
                c = class_of(text, path.stem)
                split.setdefault(r, {}).setdefault(c, 0)
                split[r][c] += 1
                if c == "product" and r in ("tool-from-temp", ORACLE):
                    w = why_of(mid, text, path.stem, excluded, path.read_text(encoding="utf-8"))
                    why[w] = why.get(w, 0) + 1
                    why_modules.setdefault(w, {}).setdefault(path.stem, 0)
                    why_modules[w][path.stem] += 1
            reasons[r] = reasons.get(r, 0) + 1
            per_module.setdefault(r, {}).setdefault(path.stem, 0)
            per_module[r][path.stem] += 1
    lines = ["# Why a Python test method is not replayed without Python (generated, do not edit)", "",
             "`python3 devtools/classify_remaining.py --write` regenerates this file; `--check` fails when it is stale. First matching reason only; a heuristic over source text, not a measurement.", "",
             "| | methods |", "|---|---|", "| in a manifest (replayed without Python) | %d |" % cov,
             "| executed by an equivalent YumiScript test (tests/manifests/equiv.json; the Python method is not replayed) | %d |" % eq]
    for name, _ in GROUPS:
        if name in reasons:
            lines.append("| not replayed: %s | %d |" % (name, reasons[name]))
    for name in [g[0] for g in MODULE_GROUPS] + [PYTHON_TEST_HELPER[0]]:
        if name in reasons:
            lines.append("| not replayed: %s | %d |" % (name, reasons[name]))
    lines.append("| not replayed: unclassified | %d |" % reasons.get("unclassified", 0))
    lines.append("| **all** | **%d** |" % total)
    audit = reference_only(all_ids, done, equiv)
    ref_only = sorted(m for m, e in audit.items() if e["decision"] == "REFERENCE_ONLY")
    mandatory_open = sorted(m for m, e in audit.items()
                            if e["decision"] == "MANDATORY" and m not in done
                            and (m not in equiv or equiv[m][0] != "equivalent"))
    families = {}
    for m in mandatory_open:
        families[audit[m]["family"]] = families.get(audit[m]["family"], 0) + 1
    covered_all = cov + eq
    denominator = total - len(ref_only)
    lines += ["", "## G.3 metrics: total historical and mandatory", "",
              "MASTER_PLAN.md 2.2: modules that check the internals of the Python reference stay as optional reference tests.  The total metric keeps every method; the mandatory",
              "metric leaves out only the methods that tests/manifests/reference_only.json marks REFERENCE_ONLY after a method-by-method audit, each with a reason and native",
              "evidence that `--check` verifies (rule: docs/TEST_CLASSIFICATION.md, section `REFERENCE_ONLY and MANDATORY`).  A method counts as covered only through a manifest or",
              "an `equivalent` entry of equiv.json, in both metrics.", "",
              "| metric | covered | denominator | not covered |", "|---|---|---|---|",
              "| (1) total historical | %d | %d | %d |" % (covered_all, total, total - covered_all),
              "| (2) mandatory G.3 requirements (%d - %d REFERENCE_ONLY) | %d | %d | %d |" % (total, len(ref_only), covered_all, denominator, denominator - covered_all), "",
              "Audited (reference_only.json): %d methods, %d REFERENCE_ONLY, %d MANDATORY (not covered natively yet).  The other %d not-covered methods were not part of this audit and count as mandatory." % (
                  len(audit), len(ref_only), len(mandatory_open), denominator - covered_all - len(mandatory_open)), "",
              "| MANDATORY family (how the audited methods would be covered) | methods |", "|---|---|"]
    for fam, n in sorted(families.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append("| %s | %d |" % (fam, n))
    lines += ["", "Of the rows above, %d methods have an `equiv.json` entry with status `partial` (the YumiScript test checks only part of the method): they stay in their reason row." % eq_partial,
              "", "## Split of processes/timing, python-reference and tool-from-temp (G.3)", "",
              "A class says what the method tests.  `reference-internals` and `speed-of-this-machine` stay Python tests (reason in the list below); `product` needs independent coverage:",
              "`equivalent YumiScript test` = executed by a YumiScript program of tests/g2_programs listed in equiv.json; the remaining `product` methods are TODO (a YumiScript test or a recording is not there yet).", "",
              "| group | reference-internals | speed-of-this-machine | product, equivalent YumiScript test | product, TODO | all (not in a manifest) |", "|---|---|---|---|---|---|"]
    for g in g3:
        row = split.get(g, {})
        lines.append("| %s | %d | %d | %d | %d | %d |" % (g, row.get("reference-internals", 0), row.get("speed-of-this-machine", 0), row.get("equivalent YumiScript test", 0), row.get("product", 0), sum(row.values())))
    lines += [""] + ["- **%s** (%s): %s" % (n, "stays Python" if st else "needs YumiScript coverage", reason) for n, st, reason in CLASSES]
    lines += ["", "### Why the `product` methods of tool-from-temp and of the oracle group have no manifest session and no equivalent YumiScript test", "",
              "Measured, not guessed: `devtools/record_tools.py` ran the modules (a method that ran a tool built by the tree is recorded; `merge_tools.py` + `replay_tools` decide what reproduces).", "",
              "| why | methods |", "|---|---|"]
    for w, n in sorted(why.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append("| %s | %d |" % (w, n))
    for w, mods in sorted(why_modules.items(), key=lambda kv: (-sum(kv[1].values()), kv[0])):
        lines += ["", "- %s: %s" % (w, ", ".join("%s %d" % kv for kv in sorted(mods.items(), key=lambda kv: (-kv[1], kv[0]))))]
    lines += ["", "## Split of python-internals, network, browser/emulator and recording-infrastructure (G.3, rest)", "",
              "The same idea for four more groups; a class says what the method tests (module table EXT_REFERENCE in devtools/classify_remaining.py; AMBIGUOUS is `product`).",
              "`product, equivalent YumiScript test` = executed by a YumiScript program of tests/g2_programs listed in equiv.json; `product, TODO` = no YumiScript test or recording yet (for `browser`: the YumiScript DevTools client tests/g2_programs/cdp_lib.yus drives a headless Chromium; without a browser NOT MEASURED).", "",
              "| group | reference-internals | harness | browser (NOT MEASURED) | product, equivalent YumiScript test | product, TODO | all (not in a manifest) |", "|---|---|---|---|---|---|---|"]
    for g in EXT_GROUPS:
        row = ext_split.get(g, {})
        lines.append("| %s | %d | %d | %d | %d | %d | %d |" % (g, row.get("reference-internals", 0), row.get("harness", 0), row.get("browser", 0), row.get("equivalent YumiScript test", 0), row.get("product", 0), sum(row.values())))
    tot = {k: sum(ext_split.get(g, {}).get(k, 0) for g in EXT_GROUPS) for k in ("reference-internals", "harness", "browser", "equivalent YumiScript test", "product")}
    lines.append("| **all four** | **%d** | **%d** | **%d** | **%d** | **%d** | **%d** |" % (tot["reference-internals"], tot["harness"], tot["browser"], tot["equivalent YumiScript test"], tot["product"], sum(tot.values())))
    lines += [""] + ["- **%s** (%s): %s" % (n, "stays Python" if st else "needs YumiScript coverage", why) for n, st, why in EXT_CLASSES]
    for name in [g[0] for g in GROUPS] + [g[0] for g in MODULE_GROUPS] + [PYTHON_TEST_HELPER[0], "unclassified"]:
        if name in per_module:
            top = sorted(per_module[name].items(), key=lambda kv: (-kv[1], kv[0]))
            lines += ["", "## %s (%d)" % (name, reasons[name]), "", ", ".join("%s %d" % kv for kv in top)]
    return "\n".join(lines) + "\n"


def main():
    text = build()
    if "--write" in sys.argv:
        OUT.write_text(text, encoding="utf-8")
    elif "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("docs/TEST_REMAINING.md is stale: run devtools/classify_remaining.py --write")
            return 1
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
