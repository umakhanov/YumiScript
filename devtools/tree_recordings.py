#!/usr/bin/env python3
"""List the recordings whose recorded answer is a function of the TREE or of the SEED (devtools: used by devengine/rerecord_tree.sh, never shipped).

usage: tree_recordings.py            one line per group to record again (read by devengine/rerecord_tree.sh):
                                       tools MANIFEST TEST...              devtools/rerecord_tools.py MANIFEST TEST...
                                       progruns DIR [--rust-native] METHOD...   devtools/rerecord_programs.py DIR [--rust-native] METHOD...
                                       cliruns DIR METHOD...               devtools/rerecord_programs.py --family cli DIR METHOD...
                                       snippets SUITE...                   devtools/record_snippets.py SUITE...
                                       reference MANIFEST ID...            devtools/record_reference.py --again MANIFEST ID...
                                       native MANIFEST TEST...             devtools/rerecord_native.py MANIFEST TEST...
       tree_recordings.py --check    also look for recordings that hold the sha-256 of a tracked file of the tree and are not in the list (exit 1 when there is one)

A recording depends on the tree when its answer pins bytes that change with a commit although the behaviour the Python test asserts does not: the hash, the size or a
listing of tree files, the bytes of a compiler or of an executable built by the tree's compiler, the seed.  Found STRUCTURALLY (so a recording that already went stale
is found too):
  tools     a session that copies a tree file into its directory (a blob {"ref": path}), names the seed, prints a compiler size ("(N bytes", "N bytes each"), or
            leaves an executable (an after entry "b:7..": the bytes of the tree's code generator)
  progruns  a method whose runs name a path of the tree ({REPO}/X with X other than the working-directory marker {REPO}/tests): a listing, a disassembly, a lint, the
            seed, a bundle of the tree's sources, an example compiled by the tree's compiler; and a method with a build (the native driver, the seed, a tool
            running `build`): the bytes of the executable are compared (seen: pr/y1 native_web "differs web_api" after a code generator change); and a method
            with a run in the repository that names a tracked file by a relative path (p2 ypm_commands `doc ecosystem/http/http.yus`)
  reference a run of the oracle whose program imports the compiler's own files (selfhost/...): it prints what these files say or make of themselves
  native    a session of native programs in which one imports the compiler's own files (as above), or which makes the wheel of the tree (its name, its size)
and, where only the HASH of a tree file tells it (the content of yumiscript_core/templates or of an example, read by the program at run time), from the list FIXED below,
taken on 2026-12-11 with --check (a hash of the current tree is found only while it is current, so the list is kept by hand: --check reports a new one).
The oracles that always hold the tree's sources (tests/manifests/oracle_methods/frontend.json, tests/manifests/selfhost_oracle.json, tests/manifests/cli_oracle.json)
and docs/TOOLCHAIN_BOUNDARY.md (the number and zones of the tracked files) are recorded again by devengine/rerecord_tree.sh itself.
"""
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARK = "\\u2063"

# hash-only dependencies (2026-12-11, --check): the program reads the tree file at run time, the recording holds its hash
FIXED_TOOLS = {
    "test_ypm_commands.json": ["test_ypm_commands.InitTests.test_init_every_template", "test_ypm_commands.InitTests.test_init_template_in_current_directory_and_with_name",
                              # 0.7.0: the error text holds the LINE of std.io.read_exact in selfhost/cli/edit.yus (a change above it shifts it)
                              "test_ypm_commands.LspTests.test_framing_edge_cases"],
    # 0.8.0: the first line of `yumiscript version` holds the version of the tree
    "test_cli_yumiscript.json": ["test_cli_yumiscript.MiscTests.test_version_help_and_unknown_commands", "test_cli_yumiscript.ToolCommandTests.test_disasm_prints_the_same_listing_as_the_python_cli"],
    "test_toolchain_layout.json": ["test_toolchain_layout.FromTheCopy.test_version_and_hello_world"],
}
# sessions that hold bytes of an executable but are not taken again, and why their old recording still holds
HELD_TOOLS = {
    # 0.8.0: its input (examples built by the compiler of the tree) is larger than a manifest may be now, so the recorder refuses it.  The old recording carries its own input: it asks
    # `release gzip` and `gunzip` for the same bytes as before and does not depend on the tree
    "test_native_zip_deflate.GzipOfTheArchive.test_release_gzip_of_a_tar_like_elf_examples",
}
FIXED_PROGRUNS = {
    # 0.8.0: the version and the usage text of yumic
    "r1": ["test_yumic.Yumic.test_version", "test_yumic.Yumic.test_usage_errors_exit_2"],
    "y1": ["test_native_system.FilesWriteTests.test_write_bytes_cases_match_the_reference"],
    "r2": ["test_selfhost_analyzer.SelfHostedAnalyzer.test_project_sources_are_analysed_identically", "test_independent_frontend.IndependentFrontend.test_run_matches_the_reference"],
    "r4": ["test_cli_yumiscript.CompileCheckTests.test_compile_writes_the_same_bytes_as_the_rust_yumiscript", "test_cli_yumiscript.RunTests.test_imports_resolve_relative_to_the_file_not_to_the_directory"],
}
FIXED_CLIRUNS = {
    "s1": ["test_telegram_sim.CommandTests.test_bad_scenario_file_is_a_readable_error_not_a_traceback", "test_templates.TemplateTests.test_every_required_template_is_complete_and_clean",
           "test_workflow.WorkflowTests.test_scaffolds",
           # 0.8.0: the error text holds the line of the `throw` in selfhost/native/native_main.yus
           "test_native_backend.CompileErrorTests.test_usage_error_without_arguments"],
}
FIXED_SNIPPETS = ["delivery", "platform", "source_extension"]
WHOLE = ["tests/manifests/oracle_methods/frontend.json", "tests/manifests/selfhost_oracle.json", "tests/manifests/cli_oracle.json"]

SIZE = re.compile(r"\(\d{6,} bytes|\d{6,} bytes each")
REPO_PATH = re.compile(r"\{REPO\}/[^\"\s\\]*")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8").replace(MARK, ""))


def tool_sessions():
    groups = {}
    for m in sorted(glob.glob(str(ROOT / "tests/manifests/tools/*.json"))):
        data = load(m)
        name = os.path.basename(m)
        for s in data["sessions"]:
            if any(t in HELD_TOOLS for t in s["tests"]):
                continue
            text = json.dumps(s["steps"])
            refs = any(isinstance(data["blobs"].get(op.get("blob")), dict) and "ref" in data["blobs"][op["blob"]] for st in s["steps"] for op in st["setup"])
            elf = any(isinstance(v, str) and v.startswith("b:7") for st in s["steps"] for a in st["after"].values() for v in a.values())
            if refs or elf or SIZE.search(text) or "yumic-seed" in text or any(t in FIXED_TOOLS.get(name, []) for t in s["tests"]):
                groups.setdefault("tests/manifests/tools/" + name, []).extend(s["tests"])
    return groups


def rust_native(directory):
    """the batches r1..r4 were recorded with record_programs.py --rust-native (devtools/run_queue.py --rust-native), the others without"""
    return re.fullmatch(r"r[0-9]+", os.path.basename(directory)) is not None


def program_methods(family, fixed):
    groups = {}
    for d in sorted(glob.glob(str(ROOT / "tests/manifests" / family / "*"))):
        for f in sorted(glob.glob(d + "/*.json")):
            if os.path.basename(f).startswith("_"):
                continue
            data = json.loads(Path(f).read_text(encoding="utf-8"))
            if "runs" not in data:
                continue
            paths = {p for r in data["runs"] for a in r.get("args", []) for p in REPO_PATH.findall(str(a))}
            # an executable built by the tree's code generator and runtime (a `build` run of the native driver, the seed, or a tool running `build`): its
            # bytes are compared, so a change of selfhost/native or of the runtime bundle changes the recording although the program behaves the same
            builds = family == "progruns" and any(r["prog"]["kind"] in ("build", "seed") or (r["prog"]["kind"] == "tool" and r.get("args", [])[:1] == ["build"]) for r in data["runs"])
            # a run in the repository that names a tracked file by a relative path (`ypm doc ecosystem/http/http.yus` with cwd {REPO}): its answer is a function
            # of that file
            relative = family == "progruns" and any(str(r.get("cwd", "")).startswith("{REPO}") and any(isinstance(a, str) and not a.startswith("-") and "/" in a and
                       (ROOT / str(r.get("cwd")).replace("{REPO}", "").lstrip("/") / a).is_file() for a in r.get("args", [])) for r in data["runs"])
            tree = family == "progruns" and (builds or relative or any(p.rstrip("/") != "{REPO}/tests" for p in paths))
            if tree or data["method"] in fixed.get(os.path.basename(d), []):
                key = (os.path.relpath(d, ROOT), family == "progruns" and rust_native(d))
                groups.setdefault(key, []).append(data["method"])
    return groups


COMPILER_FILES = re.compile(r"(\{RELROOT\}|\{ROOT\}|\.\.)/selfhost/(?!std/)")


def native_sessions():
    groups = {}
    for m in sorted(glob.glob(str(ROOT / "tests/manifests/native/*.json"))):
        data = load(m)
        own = {k for k, p in data["programs"].items() if COMPILER_FILES.search("".join(p["files"].values()) if "files" in p else (ROOT / p["path"]).read_text(encoding="utf-8"))}
        for s in data["sessions"]:
            if own & {st.get("build") for st in s["steps"]} or "yumiscript_language-" in json.dumps(s["steps"]):
                groups.setdefault("tests/manifests/native/" + os.path.basename(m), []).extend(t for t in s["tests"] if t != "?")
    return groups


def reference_runs():
    groups = {}
    for name in ("reference_runs.json", "reference_runs_g3.json"):
        for c in load(ROOT / "tests/manifests" / name)["cases"]:
            text = "".join(c["files"].values()) if "files" in c else (ROOT / c["path"]).read_text(encoding="utf-8")
            if COMPILER_FILES.search(text):
                groups.setdefault("tests/manifests/" + name, []).append(c["id"])
    return groups


def listing():
    lines = []
    for m, tests in tool_sessions().items():
        lines.append(["tools", m] + tests)
    for (d, rust), methods in program_methods("progruns", FIXED_PROGRUNS).items():
        lines.append(["progruns", d] + (["--rust-native"] if rust else []) + methods)
    for (d, _), methods in program_methods("cliruns", FIXED_CLIRUNS).items():
        lines.append(["cliruns", d] + methods)
    lines.append(["snippets"] + FIXED_SNIPPETS)
    for m, ids in reference_runs().items():
        lines.append(["reference", m] + ids)
    for m, tests in native_sessions().items():
        lines.append(["native", m] + tests)
    return lines


def check(lines):
    """recordings that hold the sha-256 (or its first 20 hex digits) of a tracked file of at least 64 bytes and are not covered"""
    covered = set(WHOLE)
    for line in lines:
        if line[0] == "tools":
            covered.add(line[1] + "::" + "|".join(sorted(line[2:])))
    files = subprocess.run(["git", "ls-files"], cwd=str(ROOT), capture_output=True, text=True).stdout.split()
    full, short = {}, {}
    for f in files:
        if f.startswith("tests/manifests/") or not (ROOT / f).is_file():
            continue
        b = (ROOT / f).read_bytes()
        if len(b) >= 64:
            h = hashlib.sha256(b).hexdigest()
            full[h] = f
            short[h[:20]] = f
    listed_methods = {m for line in lines if line[0] in ("progruns", "cliruns") for m in line[2:] if not m.startswith("--")}
    listed_tests = {t for line in lines if line[0] == "tools" for t in line[2:]} | HELD_TOOLS
    suites = set(FIXED_SNIPPETS)
    bad = []
    hexre = re.compile(r"[0-9a-f]{20,64}")
    for dp, _dn, fn in os.walk(ROOT / "tests/manifests"):
        for n in fn:
            p = Path(dp) / n
            rel = os.path.relpath(p, ROOT)
            if rel in WHOLE or not n.endswith(".json") or n.startswith("_"):
                continue
            text = p.read_text(encoding="utf-8", errors="replace").replace(MARK, "")
            if rel.startswith("tests/manifests/tools/"):
                data = json.loads(text)
                for s in data["sessions"]:
                    hits = {short[h] for h in re.findall(r"[tbm]:\d+:([0-9a-f]{20})", json.dumps(s["steps"])) if h in short}
                    if hits and not all(t in listed_tests for t in s["tests"]):
                        bad.append("%s %s: %s" % (rel, s["id"], ", ".join(sorted(hits)[:3])))
                continue
            hits = {full[h] for h in set(hexre.findall(text)) if h in full}
            if not hits:
                continue
            parts = rel.split("/")
            if parts[2] in ("progruns", "cliruns"):
                method = json.loads(text).get("method")
                if method in listed_methods:
                    continue
            if parts[2] == "snippets" and len(parts) > 4 and parts[3] in suites:
                continue
            bad.append("%s: %s" % (rel, ", ".join(sorted(hits)[:3])))
    return bad


def main(argv):
    lines = listing()
    for line in lines:
        print(" ".join(line))
    if "--check" in argv:
        bad = check(lines)
        for b in bad:
            print("NOT LISTED (holds the hash of a tree file):", b, file=sys.stderr)
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
