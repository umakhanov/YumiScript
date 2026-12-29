#!/usr/bin/env python3
"""HISTORICAL REFERENCE (G.2): the table is now produced and checked by the YumiScript program selfhost/build/cli_parity.yus from the recording
tests/manifests/cli_oracle.json, which devtools/record_cli_oracle.py takes from this script; this script stays as the reference implementation of the probes.

Command-line parity of the Python CLI (yumiscript.py, the oracle) with the native tools `yumiscript`, `yumiscript-ypm` and `yumiscript-edit`.

    python3 scripts/cli_parity.py --write       regenerate docs/CLI_PARITY.md
    python3 scripts/cli_parity.py --check       exit 1 when the committed table differs from what the tools do now (tests/test_cli_parity.py)
    python3 scripts/cli_parity.py --tools DIR   use the tools in DIR instead of building them (all five must be there)

The rows come from the Python CLI itself: `python3 yumiscript.py --help` gives the commands, `python3 yumiscript.py COMMAND --help` gives the positional
arguments and the options (each choice of `init --template` is a row of its own); a command or option that has no probe in PROBES below makes the
script fail, and so does a probe for something the Python CLI does not have.  Nothing in the status column is written by hand: every row is a probe
(arguments, files in the working directory, standard input) that is run in two identical fresh directories,

  native first      `yumiscript ARGS`; when it exits with status 3 and says "not available" the row is `exit 3` and the reason is the first line of its
                    standard error (the Python CLI is not run: it would start servers, need a C compiler, and so on),
  then the oracle   `python3 yumiscript.py ARGS`; the exit status, standard output, standard error and the files written (names and bytes) are compared
                    (the directory name is masked): all equal is `identical`, anything else is `differs` and lists what differs.

A `differs` row must carry a documented reason (NOTES below); without one the script fails, so a difference cannot appear unexplained.  Rows served
by `yumiscript-ypm` or `yumiscript-edit` are also run through that tool directly and must give the same result as through `yumiscript`.  The commands that exist
only in the native tools are listed from `yumiscript help` and must be described in NATIVE_ONLY.
"""
import argparse
import difflib
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "CLI_PARITY.md"
SEED = ROOT / "bootstrap" / "yumic-seed"
YUMI_PY = ROOT / "yumiscript.py"

HELLO = 'import std.cli as cli\nprint("hello", cli.args())\n'
FAILING = 'import std.testing as test\nprint("before")\ntest.equal(1, 2)\n'
PASSING = 'import std.testing as test\ntest.equal(2 + 2, 4)\nprint("ran pass")\n'
MANIFEST = '[package]\nentry = "src/main.yus"\nname = "%s"\nversion = "%s"\n\n[dependencies]\n%s'

# ---------------------------------------------------------------------------------------------------------------------------------- fixtures


def write(base, name, text):
    path = Path(base) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def package(base, name, version, deps=None):
    lines = "".join('%s = "%s"\n' % item for item in (deps or {}).items())
    write(base, "yumiscript.toml", MANIFEST % (name, version, lines))
    write(base, "src/main.yus", 'fn %s_version() { return "%s" }\n' % (name, version))


def files_basic(d):
    write(d, "hello.yus", HELLO)
    write(d, "bad.yus", "let = 1\n")
    write(d, "loop.yus", "var i = 0\nwhile true { i = i + 1 }\n")
    write(d, "unformatted.yus", 'let   x=1\nif x==1 {\nprint( "a" )\n}\n')
    write(d, "formatted.yus", 'let x = 1\n')
    write(d, "lintme.yus", 'import std.math as math\nlet unused = 1\nprint(2)\n')
    write(d, "documented.yus", '// adds one\nfn inc(x) { return x + 1 }\nlet answer = 42\n')
    write(d, "tests/test_a.yus", PASSING)
    write(d, "tests/test_b.yus", PASSING)
    write(d, "one_test.yus", PASSING)
    write(d, "err.yus", "print(1 / 0)\n")
    write(d, "failing/test_a.yus", PASSING)
    write(d, "failing/test_b.yus", FAILING)
    write(d, "failing/test_c.yus", "let = 3\n")


SUBSET = "var n = 1\nvar total = 0\nwhile n < 6 {\n    if n == 3 { n = n + 1\n        continue }\n    total = total + n * n\n    print(n * n)\n    n = n + 1\n}\nprint(total > 20 and not (total == 7))\n"


def files_subset(d):
    """the integer / boolean subset that --web and --native accept"""
    files_basic(d)
    write(d, "subset.yus", SUBSET)


SCENARIO = '{"updates": [{"text": "hello", "chat": 5}], "expect": [{"reply_contains": "echo: hello", "chat": 5}]}'


def sim_scenario(d):
    write(d, "scenario.json", SCENARIO)
    write(d, "bad.json", "not json")


def sim_native_bot(d):
    """a bot that runs on both runtimes: it speaks the Bot API with std.http and std.json only (no ecosystem copy, no SQLite helper, so the probe does not depend on the machine)"""
    sim_scenario(d)
    write(d, "bots/echo.yus", (ROOT / "tests" / "g2_programs" / "sim_echo_http.yus").read_text(encoding="utf-8"))


def dev_project(d):
    package(d, "devapp", "0.1.0")
    write(d, "src/main.yus", 'print("dev ran")\n')


def project_app(d):
    package(d / "app", "app", "0.1.0")
    package(d / "lib", "libx", "1.2.0")


def project_app_with_path_dependency(d):
    package(d / "app", "app", "0.1.0", {"libx": "path:../lib"})
    package(d / "lib", "libx", "1.2.0")


def project_app_with_registry(d, py):
    package(d / "app", "app", "0.1.0")
    package(d / "lib", "libx", "1.2.0")
    py(["publish", "--registry", "../reg"], "lib")


def project_app_with_registry_dependency(d, py):
    package(d / "app", "app", "0.1.0", {"libx": "^1.0.0"})
    package(d / "lib", "libx", "1.2.0")
    py(["publish", "--registry", "../reg"], "lib")


def after_add(d, py):
    project_app(d)
    py(["add", "libx", "--path", "../lib"], "app")


def after_add_registry(d, py):
    project_app_with_registry(d, py)
    py(["add", "libx", "--registry", "../reg"], "app")


def after_install(d, py):
    project_app_with_path_dependency(d)
    py(["install"], "app")


def after_install_registry(d, py):
    project_app_with_registry_dependency(d, py)
    py(["install", "--registry", "../reg"], "app")


def one_package(d):
    package(d / "lib", "libx", "1.2.0")


def release_app(d):
    package(d / "app", "app", "0.1.0")
    write(d, "app/src/main.yus", 'print("release one")\n')


def deployed_once(d, py):
    release_app(d)
    py(["deploy", "--to", "../target"], "app")


def deployed_twice(d, py):
    deployed_once(d, py)
    write(d, "app/src/main.yus", 'print("release two")\n')
    py(["deploy", "--to", "../target"], "app")


def release_app_with_error(d):
    release_app(d)
    write(d, "app/src/main.yus", 'let numbers = [1, 2\nprint(numbers)\n')


def release_app_with_dependency(d, py):
    project_app_with_path_dependency(d)
    write(d, "app/src/main.yus", 'import pkg.libx as l\nprint("with a dependency")\n')
    py(["install"], "app")


def chosen_tests(d):
    write(d, "chosen.yus", 'fn test_sum() { testing.equal(2 + 2, 4) }\nfn test_wrong() { testing.equal(1, 2) }\n')


def a_project(d):
    package(d, "p", "0.1.0")
    write(d, "tests/test_a.yus", PASSING)


# ---------------------------------------------------------------------------------------------------------------------------------- probes
# key -> (arguments, setup(dir) or setup(dir, py), working subdirectory, standard input)
# `py(args, subdir)` runs the Python CLI in a directory: fixtures that only a command of the CLI itself can make (a registry) are made that way, in
# both directories, so both start from the same state.
PROBES = {
    "no-arguments": ([], None, "", b""),
    "top-help": (["--help"], None, "", b""),
    "top-version": (["--version"], None, "", b""),
    "file": (["hello.yus"], files_basic, "", b""),
    "inline": (["-c", "print(1 + 2)"], None, "", b""),
    "program-args": (["run", "hello.yus", "--", "a", "b"], files_basic, "", b""),
    "add-path": (["add", "libx", "--path", "../lib"], project_app, "app", b""),
    "add-version": (["add", "libx", "^1.0.0", "--registry", "../reg"], project_app_with_registry, "app", b""),
    "add-registry": (["add", "libx", "--registry", "../reg"], project_app_with_registry, "app", b""),
    "build": (["build", "hello.yus"], files_basic, "", b""),
    "build-output": (["build", "hello.yus", "-o", "out/prog"], files_basic, "", b""),
    "build-web": (["build", "subset.yus", "--web"], files_subset, "", b""),
    "build-native": (["build", "subset.yus", "--native"], files_subset, "", b""),
    "check": (["check", "hello.yus", "unformatted.yus"], files_basic, "", b""),
    "check-errors": (["check", "bad.yus"], files_basic, "", b""),
    "clean": (["clean"], after_install, "app", b""),
    "clean-registry": (["clean", "--registry", "../reg"], after_install_registry, "app", b""),
    "compile": (["compile", "hello.yus"], files_basic, "", b""),
    "compile-output": (["compile", "hello.yus", "-o", "out/h.ybc"], files_basic, "", b""),
    "compile-web": (["compile", "subset.yus", "--web"], files_subset, "", b""),
    "compile-native": (["compile", "subset.yus", "--native"], files_subset, "", b""),
    "debug": (["debug", "hello.yus"], files_basic, "", b"continue\n"),
    "deploy": (["deploy", "--to", "../target"], release_app, "app", b""),
    "deploy-again": (["deploy", "--to", "../target"], deployed_once, "app", b""),
    "deploy-new-release": (["deploy", "--to", "../target"], deployed_twice, "app", b""),
    "deploy-syntax-error": (["deploy", "--to", "../target"], release_app_with_error, "app", b""),
    "deploy-dependency": (["deploy", "--to", "../target"], release_app_with_dependency, "app", b""),
    "deploy-no-project": (["deploy", "--to", "target"], files_basic, "", b""),
    "deploy-inside-project": (["deploy", "--to", "out"], release_app, "app", b""),
    "dev": (["dev"], dev_project, "", b"", {"serve": 3}),
    "disasm": (["disasm", "hello.yus"], files_basic, "", b""),
    "doc": (["doc", "documented.yus"], files_basic, "", b""),
    "doctor": (["doctor"], None, "", b""),
    "fmt": (["fmt", "unformatted.yus", "formatted.yus"], files_basic, "", b""),
    "fmt-check": (["fmt", "--check", "unformatted.yus"], files_basic, "", b""),
    "init": (["init", "newapp"], None, "", b""),
    "init-here": (["init"], None, "", b""),
    "init-name": (["init", "newapp", "--name", "my_app"], None, "", b""),
    "install": (["install"], project_app_with_path_dependency, "app", b""),
    "install-registry": (["install", "--registry", "../reg"], project_app_with_registry_dependency, "app", b""),
    "lint": (["lint", "lintme.yus"], files_basic, "", b""),
    "lsp": (["lsp"], None, "", b""),
    "playground": (["playground"], None, "", b"", {"serve": 2}),
    "profile": (["profile", "hello.yus"], files_basic, "", b""),
    "publish": (["publish", "--registry", "../reg"], one_package, "lib", b""),
    "remove": (["remove", "libx"], after_add, "app", b""),
    "remove-registry": (["remove", "libx", "--registry", "../reg"], after_add_registry, "app", b""),
    "repl": (["repl"], None, "", b"print(1 + 2)\n"),
    "rollback": (["rollback", "--to", "../target"], deployed_twice, "app", b""),
    "rollback-no-previous": (["rollback", "--to", "../target"], deployed_once, "app", b""),
    "rollback-nothing-deployed": (["rollback", "--to", "target"], files_basic, "", b""),
    "run": (["run", "hello.yus"], files_basic, "", b""),
    "run-release": (["run", "--release", "../target"], deployed_twice, "app", b""),
    "run-release-nothing-deployed": (["run", "--release", "rel"], files_basic, "", b""),
    "run-release-and-file": (["run", "--release", "../target", "src/main.yus"], deployed_once, "app", b""),
    "run-vm": (["run", "--vm", "hello.yus"], files_basic, "", b""),
    "run-source-root": (["run", "--source-root", "sr", "hello.yus"], files_basic, "", b""),
    "run-cache": (["run", "--cache", "hello.yus"], files_basic, "", b""),
    "run-max-steps": (["run", "--vm", "--max-steps", "1000", "loop.yus"], files_basic, "", b""),
    "run-workers": (["run", "--workers", "2", "hello.yus"], files_basic, "", b""),
    "telegram-sim": (["telegram-sim", "--port", "{PORT}"], sim_scenario, "", b"", {"serve": 2}),
    "telegram-sim-scenario": (["telegram-sim", "scenario.json", "--port", "{PORT}"], sim_scenario, "", b"", {"serve": 2}),
    "telegram-sim-bad-scenario": (["telegram-sim", "bad.json"], sim_scenario, "", b""),
    "telegram-sim-port": (["telegram-sim", "--port", "x"], sim_scenario, "", b""),
    "telegram-sim-run": (["telegram-sim", "scenario.json", "--run", "bots/echo.yus"], sim_native_bot, "", b""),
    "telegram-sim-redeliver": (["telegram-sim", "scenario.json", "--run", "bots/echo.yus", "--redeliver"], sim_native_bot, "", b""),
    "telegram-sim-timeout": (["telegram-sim", "scenario.json", "--run", "bots/echo.yus", "--timeout", "7"], sim_native_bot, "", b""),
    "test": (["test"], a_project, "", b""),
    "test-target": (["test", "one_test.yus"], files_basic, "", b""),
    "test-names": (["test", "chosen.yus", "test_sum"], chosen_tests, "", b""),
    "test-names-wrong": (["test", "chosen.yus", "sum"], chosen_tests, "", b""),
    "update": (["update"], after_install, "app", b""),
    "update-registry": (["update", "--registry", "../reg"], after_install_registry, "app", b""),
    "version": (["version"], None, "", b""),
    "run-runtime-error": (["run", "err.yus"], files_basic, "", b""),
    "run-compile-error": (["run", "bad.yus"], files_basic, "", b""),
    "run-missing": (["run", "nothere.yus"], files_basic, "", b""),
    "compile-error": (["compile", "bad.yus"], files_basic, "", b""),
    "test-none": (["test"], None, "", b""),
    "test-failing": (["test", "failing"], files_basic, "", b""),
    "fmt-missing": (["fmt", "nothere.yus"], files_basic, "", b""),
    "init-existing": (["init", "taken"], lambda d: write(d, "taken/keep.txt", "x"), "", b""),
}
for _template in ("notes", "api", "website", "automation", "game", "ai", "telegram", "fullstack", "miniapp", "platform", "ui", "desktop", "mobile", "game2d", "game3d", "landing"):
    PROBES["init-template-" + _template] = (["init", "t_" + _template, "--template", _template], None, "", b"")
for _command in ("add", "build", "check", "clean", "compile", "debug", "deploy", "dev", "disasm", "doc", "doctor", "fmt", "init", "install", "lint",
                 "playground", "profile", "publish", "remove", "repl", "rollback", "run", "telegram-sim", "test", "update", "version"):
    PROBES["help-" + _command] = ([_command, "--help"], None, "", b"")

# row id -> probe key.  The id is what the Python CLI has: COMMAND, COMMAND ARGUMENT (a positional) or COMMAND --OPTION.
ROWS = {
    "(no arguments)": "no-arguments",
    "-h, --help": "top-help",
    "--version": "top-version",
    "FILE": "file",
    "-c CODE": "inline",
    "run FILE -- ARGS": "program-args",
    "add": "add-path",
    "add name": "add-path",
    "add version": "add-version",
    "add --path": "add-path",
    "add --registry": "add-registry",
    "build": "build",
    "build file": "build",
    "build --output": "build-output",
    "build --web": "build-web",
    "build --native": "build-native",
    "check": "check",
    "check files": "check-errors",
    "clean": "clean",
    "clean --registry": "clean-registry",
    "compile": ("compile", "compile-error"),
    "compile file": "compile",
    "compile --output": "compile-output",
    "compile --web": "compile-web",
    "compile --native": "compile-native",
    "debug": "debug",
    "debug file": "debug",
    "deploy": ("deploy", "deploy-again", "deploy-new-release", "deploy-syntax-error", "deploy-dependency", "deploy-no-project", "deploy-inside-project"),
    "deploy --to": "deploy",
    "dev": "dev",
    "disasm": "disasm",
    "disasm file": "disasm",
    "doc": "doc",
    "doc files": "doc",
    "doctor": "doctor",
    "fmt": "fmt",
    "fmt files": ("fmt", "fmt-missing"),
    "fmt --check": "fmt-check",
    "init": "init-here",
    "init directory": ("init", "init-existing"),
    "init --name": "init-name",
    "install": "install",
    "install --registry": "install-registry",
    "lint": "lint",
    "lint files": "lint",
    "lsp": "lsp",
    "playground": "playground",
    "profile": "profile",
    "profile file": "profile",
    "publish": "publish",
    "publish --registry": "publish",
    "remove": "remove",
    "remove name": "remove",
    "remove --registry": "remove-registry",
    "repl": "repl",
    "rollback": ("rollback", "rollback-no-previous", "rollback-nothing-deployed"),
    "rollback --to": "rollback",
    "run": ("run", "run-runtime-error"),
    "run file": ("run", "run-compile-error", "run-missing"),
    "run --release": ("run-release", "run-release-nothing-deployed", "run-release-and-file"),
    "run --vm": "run-vm",
    "run --source-root": "run-source-root",
    "run --cache": "run-cache",
    "run --max-steps": "run-max-steps",
    "run --workers": "run-workers",
    "telegram-sim": "telegram-sim",
    "telegram-sim scenario": ("telegram-sim-scenario", "telegram-sim-bad-scenario"),
    "telegram-sim --port": ("telegram-sim", "telegram-sim-port"),
    "telegram-sim --run": "telegram-sim-run",
    "telegram-sim --redeliver": "telegram-sim-redeliver",
    "telegram-sim --timeout": "telegram-sim-timeout",
    "test": ("test", "test-none"),
    "test target": ("test-target", "test-failing"),
    "test names": ("test-names", "test-names-wrong"),
    "update": "update",
    "update --registry": "update-registry",
    "version": "version",
}
ROWS["init --template"] = "init-template-notes"
for _template in ("notes", "api", "website", "automation", "game", "ai", "telegram", "fullstack", "miniapp", "platform", "ui", "desktop", "mobile", "game2d", "game3d", "landing"):
    ROWS["init --template " + _template] = "init-template-" + _template
for _command in ("add", "build", "check", "clean", "compile", "debug", "deploy", "dev", "disasm", "doc", "doctor", "fmt", "init", "install", "lint",
                 "playground", "profile", "publish", "remove", "repl", "rollback", "run", "telegram-sim", "test", "update", "version"):
    ROWS[_command + " --help"] = "help-" + _command

# the tool that does the work of a command (the row is also run through the tool directly); `yumiscript` itself is not listed
TOOL_OF = {"init": "yumiscript-ypm", "add": "yumiscript-ypm", "remove": "yumiscript-ypm", "install": "yumiscript-ypm", "update": "yumiscript-ypm",
           "publish": "yumiscript-ypm", "clean": "yumiscript-ypm", "fmt": "yumiscript-edit", "lint": "yumiscript-edit", "doc": "yumiscript-edit", "lsp": "yumiscript-edit"}

# why a `differs` row differs: one sentence per row id (keyed by the row's probe key, so that every row of the probe is explained once)
NOTES = {
    "test-names": "the native tool runs the chosen functions only (YEP-0024); the reference runs whole files, says so and exits with 1.",
    "no-arguments": "`yumiscript` without arguments prints its help on standard output and exits 0, like the reference; only the text differs, for the reason given at `top-help`.",
    "top-help": "the native help names the native tool's own version and its own command list (it has `dist`, `ypm` and `help`, which the reference does not).",
    "top-version": "the version string is the native toolchain's own (`YumiScript 0.6.0 (self-hosted: ...)`); the reference prints `YumiScript 0.6.0` (same number, different suffix).",
    "version": "same as `--version`: the native tool prints its own version line.",
    "build": "by design: the native `build` writes a static x86-64 executable to `./NAME` (INTERFACES.md, section 3); the reference writes bytecode to `build/NAME.ybc`.",
    "build-output": "by design: `-o PROGRAM` is a static executable here and a `.ybc` file in the reference, so the bytes written differ (the printed name and exit status are the same).",
    "debug": "by design: at a stop the native debugger shows the source text of the line (`FILE:LINE  SOURCE`); the reference shows the kind of its tree node (`FILE:LINE expr`), which exists only in its tree-walking interpreter: the native VM runs bytecode, where instructions carry lines, not node kinds. The prompts, the commands of the reference and the program output are the same; the native debugger adds next, out, locals, bt and print of any expression.",
    "profile": "program output is the same; the statistics differ by nature: VM steps per function (native) against `cProfile` of the Python interpreter (reference).",
    "doctor": "different report: the native one lists the toolchain directory and which tools are present and says that Python is not used; the reference prints the Python and platform versions.",
    "build-native": "the name, the printed path (`build/NAME.bin`) and the exit status are the reference's; the file is a static x86-64 executable of the native compiler (the reference writes the C code it compiled with gcc / clang). Beyond the bytes: the native build accepts the whole language (the reference only the integer / boolean subset), computes with unbounded integers (the reference stops with `integer overflow` at 64 bits) and has no unary `+`. tests/test_cli_web.py runs both executables and compares what they print.",
    "compile-native": "same as `build-native` (`compile --native` writes `NAME.bin` beside the source).",
    "lint": "the native `lint` also gives the warnings of the checker (YEP-0020), here `W401 nobody uses the import math`; the reference has the analyzer only and stays without the checker.",
}

# the commands of `yumiscript help` that the Python CLI does not have
NATIVE_ONLY = {
    "fix": "`yumiscript fix [--write] [files ...]` writes older ways of doing something in the new way (selfhost/fix.yus, the table selfhost/renames.yus); without `--write` it only shows the changes.",
    "api": "`yumiscript api generate SPEC [-o FILE] [-I DIRECTORY] [--strict]` writes a client in YumiScript for the web API that an OpenAPI 3.0 / 3.1 description (JSON file or address) describes, or the client and server side of the gRPC services of a .proto file; what it cannot express is listed (selfhost/cli/openapi.yus, selfhost/cli/protogen.yus).",
    "dist": "`yumiscript dist [SOURCE_TREE] -o DIRECTORY [--helpers DIR]` assembles a toolchain directory (the six tools and `templates`) from the sources with the tools next to it.",
    "ypm": "`yumiscript ypm resolve DIRECTORY NAME` is the package resolver that `yumiscript-vm` calls for `import pkg.NAME`; the other `ypm` commands are the top-level `init`, `add`, ... of `yumiscript-ypm`.",
    "help": "prints the version and the command list (the reference does this for `--help` and no arguments).",
}

# the commands of `yumiscript ypm` / `yumiscript-ypm` (the dispatch of selfhost/ypm/main.yus) that the Python CLI does not have.  The generator reads the dispatch, so a command that is added
# there without a line here (and a probe in `ypm_only_probe`) stops it.
YPM_ONLY = {
    "keygen": ("keygen PRIVATE PUBLIC", "writes an Ed25519 key pair (private and public key files) with the helper `yhp-sign` (system `openssl`) and prints the key's fingerprint."),
    "fingerprint": ("fingerprint PUBLIC", "prints the fingerprint (the SHA-256 of the public key file's key) that `yumiscript.lock` records as `signer`."),
    "sign": ("sign KEY ARCHIVE [SIG]", "signs the digest of a package archive; writes `ARCHIVE.sig` (or SIG) and prints `signed FINGERPRINT`."),
    "verify": ("verify PUBLIC ARCHIVE [SIG]", "checks the signature of a package archive against a public key: status 0 and `ok FINGERPRINT` on a good one, `YPM error: ...` and status 1 on a refusal."),
}
# commands the dispatch serves for the other native tools (called by `yumiscript run`, `yumiscript dev`, `yumiscript deploy`), not part of the Python CLI's surface
YPM_INTERNAL = {
    "resolve": "the package resolver that `yumiscript-vm` calls for `import pkg.NAME`",
    "entry": "the entry file of the project (`yumiscript run` without a file)",
    "project": "the project root and its entry file (`yumiscript dev`)",
    "release-entry": "the entry file of the selected release of a deployment (`yumiscript run` of a deployed directory)",
}

# G.5 review of the documented differences (2026-12-08): one entry per key of NOTES.  kind: `design` (a decision recorded in INTERFACES.md: the native tool is a different
# program on purpose), `nature` (the two programs measure different things), `identity` (the tool names itself).  fixable: why the difference is not an incompatibility a program
# or a script of the reference's users would hit (nothing a command-line caller parses is lost) and what would be needed to remove it.
REVIEW = {
    "test-names": ("design", "functions `test_...` are found by the native compiler; `yumiscript test FILE` gives the same answer in both"),
    "no-arguments": ("identity", "help text only; status 0 and the stream are the reference's"),
    "top-help": ("identity", "the list of commands is the tool's own; every command of the reference is in it (checked by the rows above)"),
    "top-version": ("identity", "same version number; the suffix names the implementation, which a bug report needs"),
    "version": ("identity", "same as `--version`"),
    "build": ("design", "the file written is the program (an executable); nothing in the reference's contract depends on `build/NAME.ybc` outside the reference's own `run`"),
    "build-output": ("design", "as `build`; the printed name and the exit status are the reference's"),
    "debug": ("design", "the stop line shows source text where the reference shows a tree node kind; prompts, commands and program output are the same; the node kind does not exist in bytecode"),
    "profile": ("nature", "VM steps against `cProfile`: different units; the program's output and status are the same"),
    "doctor": ("nature", "reports what this toolchain is made of; the Python line would be false"),
    "build-native": ("design", "same name, path and status; the file is an ELF the native compiler wrote instead of C code compiled by gcc (the native build accepts more programs, never fewer)"),
    "compile-native": ("design", "as `build-native`"),
    "lint": ("design", "every line of the reference is still there; a warning is one more line and, as every finding of `lint`, exit status 1. A second checker in the reference would only test itself"),
}
for _command in ("run-release-and-file", "test-names-wrong"):
    NOTES[_command] = "the same status and the same last line, what is wrong; the usage lines above it are those of selfhost/cli/help.yus."
    REVIEW[_command] = ("design", "how a command is written is told in one place for the help and for the errors")
for _command in [key for key in PROBES if key.startswith("help-")]:
    NOTES[_command] = "the same status and stream; the page is that of `yumiscript help` (selfhost/cli/help.yus), it names every option and speaks the language of the person."
    REVIEW[_command] = ("design", "the words of a help page are read by people; `tests/test_cli_help.py` holds the options in it to the sources")


# ---------------------------------------------------------------------------------------------------------------------------------- the surface
def python_run(args, cwd=None, stdin=b"", env=None):
    environment = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    environment.update(env or {})
    try:
        r = subprocess.run([sys.executable, str(YUMI_PY), *args], cwd=cwd or ROOT, input=stdin, capture_output=True, timeout=60, env=environment)
    except subprocess.TimeoutExpired:
        return -9, "", "timed out after 60 s\n"
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def surface():
    """the row ids of the Python CLI, from its own help"""
    code, out, _ = python_run(["--help"])
    commands = re.search(r"^Commands: (.*)$", out, re.M).group(1).split()
    ids = ["(no arguments)", "-h, --help", "--version", "FILE", "-c CODE", "run FILE -- ARGS"]
    for command in commands:
        ids.append(command)
        code, text, _ = python_run([command, "--help"])
        if not text.strip():
            # `lsp` has no argument parser: it starts the language server, whatever the arguments
            continue
        ids.append(command + " --help")
        section = None
        for line in text.splitlines():
            if line.startswith("positional arguments:"):
                section = "positional"
                continue
            if line.startswith("options:") or line.startswith("optional arguments:"):
                section = "options"
                continue
            if section and re.match(r"^  \S", line):
                first = re.split(r"\s{2,}", line.strip())[0]
                if section == "positional":
                    ids.append(command + " " + first.split()[0])
                else:
                    flags = re.findall(r"(?<![\w-])--?[A-Za-z][\w-]*", first)
                    if "-h" in flags:
                        continue
                    flag = [f for f in flags if f.startswith("--")] or flags
                    ids.append(command + " " + flag[0])
                    choices = re.search(r"\{([^}]*)\}", first)
                    if choices and flag[0] == "--template":
                        ids.extend(command + " " + flag[0] + " " + c for c in choices.group(1).split(","))
    return commands, ids


def row_keys(row):
    """the probes of a row: ROWS gives one probe key or a tuple of them (the row's status is the worst of its probes)"""
    value = ROWS[row]
    return (value,) if isinstance(value, str) else tuple(value)


def all_keys():
    return sorted({k for row in ROWS for k in row_keys(row)})


def combine(row, results):
    rs = [(k, results[k]) for k in row_keys(row)]
    for k, r in rs:
        if r["status"] == "exit 3":
            return "exit 3", [], r["reason"], []
    bad = [(k, r) for k, r in rs if r["status"] == "differs"]
    if bad:
        kinds = []
        for k, r in bad:
            kinds += [d for d in r["differs"] if d not in kinds]
        return "differs", kinds, "", [k for k, r in bad]
    return "identical", [], "", []


def check_surface(commands, ids):
    missing = [i for i in ids if i not in ROWS]
    extra = [i for i in ROWS if i not in ids]
    bad = [k for i in ROWS for k in row_keys(i) if k not in PROBES]
    unused = [k for k in PROBES if k not in set(all_keys())]
    problems = []
    if missing:
        problems.append("the Python CLI has rows with no probe (add them to ROWS and PROBES): %s" % missing)
    if extra:
        problems.append("ROWS has ids the Python CLI does not have: %s" % extra)
    if bad:
        problems.append("ROWS names probes that do not exist: %s" % sorted(set(bad)))
    if unused:
        problems.append("probes that no row uses: %s" % unused)
    if problems:
        raise SystemExit("\n".join(problems))


# ---------------------------------------------------------------------------------------------------------------------------------- running
def snapshot(base):
    out = {}
    for current, dirs, names in os.walk(base):
        for name in sorted(dirs + names):
            full = Path(current) / name
            rel = str(full.relative_to(base))
            if full.is_symlink():
                out[rel] = "link"
            elif full.is_dir():
                out[rel] = "dir"
            else:
                out[rel] = hashlib.sha256(full.read_bytes()).hexdigest()
    return out


def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def serve_run(binary, args, cwd, home, seconds):
    """a command that serves until it is stopped: run it for `seconds`, stop its process group with SIGTERM; the exit status is not compared (a
    signal), the standard output is, with the port masked"""
    import signal
    environment = {"PATH": "/usr/bin:/bin", "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "BROWSER": "true",
                   "YUMI_TEMPLATES": str(ROOT / "yumiscript_core" / "templates")}
    process = subprocess.Popen([str(binary), *args], cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment,
                               start_new_session=True)
    import time
    time.sleep(seconds)
    os.killpg(process.pid, signal.SIGTERM)
    out, err = process.communicate(timeout=30)
    text = lambda b: b.decode("utf-8", "replace")
    return 0, text(out), text(err)


def native_run(binary, args, cwd, stdin, home):
    environment = {"PATH": "/usr/bin:/bin", "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1", "YUMI_TEMPLATES": str(ROOT / "yumiscript_core" / "templates")}
    try:
        r = subprocess.run([str(binary), *args], cwd=cwd, input=stdin, capture_output=True, timeout=60, env=environment)
    except subprocess.TimeoutExpired:
        return -9, "", "timed out after 60 s\n"
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def python_in(args, cwd, stdin, home):
    return python_run(args, cwd=cwd, stdin=stdin, env={"HOME": str(home)})


def prepare(work, setup):
    if setup is None:
        return

    def py(args, subdir=""):
        cwd = Path(work) / subdir if subdir else Path(work)
        code, out, err = python_in(args, cwd, b"", work)
        if code:
            raise SystemExit("fixture command %r failed (%d): %s%s" % (args, code, out, err))
    if setup.__code__.co_argcount == 2:
        setup(Path(work), py)
    else:
        setup(Path(work))


def masked(text, work):
    text = text.replace(str(work), "<D>").replace(str(work.resolve()), "<D>")
    text = re.sub(r"127\.0\.0\.1:\d+", "127.0.0.1:PORT", text)
    # the playground prints its one-time token after the port
    return re.sub(r"(127\.0\.0\.1:PORT/)#[0-9A-Za-z_-]+", r"\1#TOKEN", text)


def run_probe(tools, key):
    """-> dict(status, reason, differs, native, python): both tools run in the same directory name, one after the other from the same fresh state, so
    that a path written into a file (bytecode, cache names) is the same on both sides"""
    args, setup, subdir, stdin, *rest = PROBES[key]
    options = rest[0] if rest else {}
    with tempfile.TemporaryDirectory(prefix="parity-") as tmp:
        work = Path(tmp).resolve() / "w"

        def fresh():
            if work.exists():
                shutil.rmtree(work)
            work.mkdir(parents=True)
            prepare(work, setup)
            return work / subdir if subdir else work

        cwd = fresh()
        before = snapshot(work)
        if options.get("serve"):
            args = [str(free_port()) if a == "{PORT}" else a for a in args]
            runner = lambda binary, a, c, i, h: serve_run(binary, a, c, h, options["serve"])
        else:
            runner = native_run
        n_code, n_out, n_err = runner(tools / "yumiscript", args, cwd, stdin, work)
        native = (n_code, masked(n_out, work), masked(n_err, work))
        n_files = snapshot(work)
        if n_code == 3 and "not available" in n_err:
            reason = masked(n_err, work).strip().splitlines()[0]
            return {"status": "exit 3", "reason": reason, "differs": [], "native": native, "python": None, "files": n_files == before}
        cwd = fresh()
        if options.get("serve"):
            p_code, p_out, p_err = serve_run(sys.executable, [str(YUMI_PY)] + args, cwd, work, options["serve"])
        else:
            p_code, p_out, p_err = python_in(args, cwd, stdin, work)
        python = (p_code, masked(p_out, work), masked(p_err, work))
        differs = []
        if native[0] != python[0] and not options.get("serve"):
            differs.append("exit status")
        if native[1] != python[1]:
            differs.append("stdout")
        if native[2] != python[2]:
            differs.append("stderr")
        if n_files != snapshot(work):
            differs.append("files")
        return {"status": "differs" if differs else "identical", "reason": "", "differs": differs, "native": native, "python": python,
                "files": True}


def build_tools(directory):
    def build(compiler, source, output):
        r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3", "--reproducible"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise SystemExit("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))
    stage = directory / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", directory / "yumic")
    build(stage, ROOT / "selfhost" / "vm" / "yumiscript_vm.yus", directory / "yumiscript-vm")
    build(stage, ROOT / "selfhost" / "ypm" / "main.yus", directory / "yumiscript-ypm")
    build(stage, ROOT / "selfhost" / "cli" / "edit.yus", directory / "yumiscript-edit")
    build(stage, ROOT / "selfhost" / "cli" / "sim.yus", directory / "yumiscript-sim")
    build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", directory / "yumiscript")
    stage.unlink()
    return directory


# ---------------------------------------------------------------------------------------------------------------------------------- the table
def results_for(tools, ids=None):
    """probe key -> result, for the keys the rows use; plus the direct-tool agreement of the rows with a tool"""
    keys = all_keys()
    results = {key: run_probe(tools, key) for key in keys}
    direct = {}
    for key in keys:
        command = PROBES[key][0][0] if PROBES[key][0] else ""
        tool = TOOL_OF.get(command)
        if tool and results[key]["status"] != "exit 3":
            again = run_probe_direct(tools, key, tool)
            direct[key] = again == results[key]["native"]
    return results, direct


def run_probe_direct(tools, key, tool):
    args, setup, subdir, stdin = PROBES[key]
    with tempfile.TemporaryDirectory(prefix="parity-") as tmp:
        work = Path(tmp) / "native" / "w"
        work.mkdir(parents=True)
        prepare(work, setup)
        cwd = work / subdir if subdir else work
        code, out, err = native_run(tools / tool, args[:], cwd, stdin, work)
        return code, masked(out, work), masked(err, work)


def ypm_dispatch():
    """the command names that selfhost/ypm/main.yus serves"""
    source = (ROOT / "selfhost" / "ypm" / "main.yus").read_text(encoding="utf-8")
    body = source.split("let command = a[0]", 1)[1]
    return sorted(set(re.findall(r'command == "([\w-]+)"', body)))


def ypm_only_probe(tools):
    """Run the YPM_ONLY commands, through `yumiscript ypm` and directly through `yumiscript-ypm`, in a scratch directory: the observed (status, what it printed) of each step, and the
    Python CLI's answer to the same word.  The steps are the documented behaviour; a different observation stops the generator."""
    seen = {}
    for label, argv in (("yumiscript", [tools / "yumiscript", "ypm"]), ("yumiscript-ypm", [tools / "yumiscript-ypm"])):
        with tempfile.TemporaryDirectory(prefix="parity-ypm-") as tmp:
            work = Path(tmp)
            env = {"PATH": "/usr/bin:/bin", "HOME": tmp}

            def run(*args):
                r = subprocess.run([str(a) for a in argv] + list(args), cwd=work, capture_output=True, text=True, timeout=120, env=env)
                return r.returncode, r.stdout.strip(), r.stderr.strip()
            (work / "a.ypkg").write_bytes(b"package bytes\n")
            steps = {}
            steps["keygen"] = run("keygen", "priv.key", "pub.key")
            steps["fingerprint"] = run("fingerprint", "pub.key")
            fp = steps["fingerprint"][1]
            steps["sign"] = run("sign", "priv.key", "a.ypkg")
            steps["verify"] = run("verify", "pub.key", "a.ypkg")
            (work / "a.ypkg").write_bytes(b"package bytes, changed\n")
            steps["verify-changed"] = run("verify", "pub.key", "a.ypkg")
            steps["usage"] = run("keygen")
            ok = (steps["keygen"][:2] == (0, fp) and re.fullmatch(r"[0-9a-f]{64}", fp) and steps["fingerprint"][0] == 0 and steps["sign"][:2] == (0, "signed " + fp)
                  and steps["verify"][0] == 0 and steps["verify-changed"][0] == 1 and steps["verify-changed"][2].startswith("YPM error:") and steps["usage"][0] == 2
                  and steps["usage"][2].startswith("usage: yumiscript ypm keygen"))
            if not ok:
                raise SystemExit("the native-only ypm commands do not behave as documented through %s: %s" % (label, steps))
            seen[label] = {k: (v[0], re.sub(r"[0-9a-f]{64}", "FINGERPRINT", v[1])) for k, v in steps.items()}
    if seen["yumiscript"] != seen["yumiscript-ypm"]:
        raise SystemExit("`yumiscript ypm ...` and `yumiscript-ypm ...` differ: %s" % seen)
    with tempfile.TemporaryDirectory(prefix="parity-py-") as empty:
        for word in YPM_ONLY:
            # the Python CLI takes an unknown first word for the name of a program file
            code, _, err = python_run([word], cwd=empty)
            if code == 0 or "No such file or directory" not in err:
                raise SystemExit("the Python CLI knows the word `%s` (status %d): it is not native-only any more (remove it from YPM_ONLY)\n%s" % (word, code, err))
    return seen["yumiscript"]


def check_ypm_commands(commands):
    """every command the native ypm dispatch serves is a Python command, a documented native-only command or a documented internal one"""
    served = ypm_dispatch()
    unknown = [c for c in served if c not in commands and c not in YPM_ONLY and c not in YPM_INTERNAL]
    if unknown:
        raise SystemExit("`yumiscript-ypm` serves commands that are neither Python commands nor in YPM_ONLY / YPM_INTERNAL: %s" % unknown)
    gone = [c for c in list(YPM_ONLY) + list(YPM_INTERNAL) if c not in served]
    if gone:
        raise SystemExit("YPM_ONLY / YPM_INTERNAL describe commands that `yumiscript-ypm` does not serve: %s" % gone)
    return served


def native_commands(tools):
    code, out, err = native_run(tools / "yumiscript", ["help"], ROOT, b"", ROOT)
    return re.findall(r"^  ([\w-]+) +\S", out, re.M)


def short(text, limit=240):
    text = text.replace("|", "\\|").replace("`", "'")
    return text if len(text) <= limit else text[:limit - 3] + "..."


def render(tools, listing=False):
    commands, ids = surface()
    check_surface(commands, ids)
    results, direct = results_for(tools)
    if listing:
        for i in ids:
            status, kinds, reason, keys = combine(i, results)
            print("%-34s %-9s %s %s %s" % (i, status, ",".join(kinds), short(reason), keys))
        for key, same in sorted(direct.items()):
            if not same:
                print("DIRECT TOOL DIFFERS:", key)
        return ""
    unexplained = [k for k, r in results.items() if r["status"] == "differs" and k not in NOTES]
    if unexplained:
        raise SystemExit("rows that differ without a documented reason (add them to NOTES in scripts/cli_parity.py): %s\n%s" % (
            unexplained, "\n".join("%s: %s" % (k, results[k]["differs"]) for k in unexplained)))
    unreviewed = sorted(set(NOTES) ^ set(REVIEW))
    if unreviewed:
        raise SystemExit("NOTES and REVIEW (the G.5 review of the differences) list different keys: %s" % unreviewed)
    stale = [k for k in NOTES if k not in results or results[k]["status"] != "differs"]
    if stale:
        raise SystemExit("NOTES for probes that no longer differ (remove them): %s" % stale)
    counts = {"identical": 0, "differs": 0, "exit 3": 0}
    for i in ids:
        counts[combine(i, results)[0]] += 1
    served = check_ypm_commands(commands)
    steps = ypm_only_probe(tools)
    native = native_commands(tools)
    only = [c for c in native if c not in commands]
    if sorted(only) != sorted(NATIVE_ONLY):
        raise SystemExit("`yumiscript help` lists commands that the Python CLI does not have: %s; NATIVE_ONLY describes %s" % (only, sorted(NATIVE_ONLY)))
    lines = [
        "# Command-line parity: the Python CLI against the native tools",
        "",
        "Generated by `selfhost/build/cli_parity.yus` (a YumiScript program, `--write`); `tests/test_native_cli_parity.py` regenerates it and fails when this file differs, so it cannot drift.  The answers of the Python CLI are the recording `tests/manifests/cli_oracle.json` (taken once by `devtools/record_cli_oracle.py`).",
        "The rows are the commands, positional arguments and options of `python3 yumiscript.py` (taken from its own `--help`); the status is what the tools",
        "did when each row was probed (method and the probes: the header and PROBES of `scripts/cli_parity.py`).  The oracle is the Python CLI; the native",
        "tools are `yumiscript` (this CLI), `yumiscript-ypm` (project and package commands), `yumiscript-edit` (`fmt`, `lint`, `doc`, `lsp`, `check`) and the tools they",
        "start (`yumic`, `yumiscript-vm`).",
        "",
        "* **identical** - same exit status, standard output, standard error and files written (names and bytes), directory name masked.",
        "* **differs** - the probe ran on both and something differs; the column says what, and the reason is documented in the notes below the table.",
        "* **exit 3** - the native tool says `not available` with status 3 and a reason, writes no file and does not call Python; the reason is its own text.",
        "",
        "| status | rows |",
        "|---|---|",
        "| identical | %d |" % counts["identical"],
        "| differs (documented) | %d |" % counts["differs"],
        "| exit 3 | %d |" % counts["exit 3"],
        "| total | %d |" % len(ids),
        "",
        "| row | status | what differs / reason | tool |",
        "|---|---|---|---|",
    ]
    for i in ids:
        status, kinds, reason, bad = combine(i, results)
        command = i.split()[0]
        tool = TOOL_OF.get(command, "yumiscript")
        used = [k for k in row_keys(i) if k in direct]
        if tool != "yumiscript" and used:
            tool += " (same result called directly)" if all(direct[k] for k in used) else " (DIFFERENT when called directly)"
        if status == "identical":
            detail = ""
        elif status == "differs":
            detail = ", ".join(kinds) + " - see " + ", ".join("`%s`" % k for k in bad)
        else:
            detail = short(reason)
        lines.append("| `%s` | %s | %s | %s |" % (i.replace("|", "\\|"), status, detail, tool))
    if NOTES:
        lines += ["", "## Documented differences", ""]
        for key in sorted(NOTES):
            lines.append("* `%s` (%s): %s" % (key, ", ".join("`%s`" % i for i in ROWS if key in row_keys(i)), NOTES[key]))
        lines += ["", "## Review of the documented differences (G.5)", "",
                  "Each difference above was reviewed for being a real incompatibility (something a caller of the reference's command line would lose) or a decision / a property of the tool.",
                  "`design` is a decision of the project, `nature` a difference of what is measured, `identity` the tool naming itself.  The generator refuses a difference without a review line.", "",
                  "| probe | kind | why it is not an incompatibility |", "|---|---|---|"]
        for key in sorted(NOTES):
            lines.append("| `%s` | %s | %s |" % (key, REVIEW[key][0], REVIEW[key][1]))
    lines += ["", "## Commands only the native tools have", "", "| command | what it does |", "|---|---|"]
    for command in sorted(NATIVE_ONLY):
        lines.append("| `yumiscript %s` | %s |" % (command, NATIVE_ONLY[command]))
    lines += ["", "## Commands only `yumiscript ypm` / `yumiscript-ypm` have", "",
              "The Python CLI does not know these words (it takes them for the name of a program file and stops with `No such file or directory`).  The generator runs each through `yumiscript ypm` and through `yumiscript-ypm` in a scratch directory (keygen, fingerprint, sign, verify, verify of a changed archive,",
              "no arguments) and stops when the two differ or when the behaviour is not the documented one.", "",
              "| command | what it does | observed (status; what it printed) |", "|---|---|---|"]
    observed = {"keygen": steps["keygen"], "fingerprint": steps["fingerprint"], "sign": steps["sign"], "verify": steps["verify"]}
    for command in sorted(YPM_ONLY):
        usage, text = YPM_ONLY[command]
        code, out = observed[command]
        extra = "; a changed archive: status %d" % steps["verify-changed"][0] if command == "verify" else ""
        lines.append("| `yumiscript ypm %s` | %s | status %d%s%s |" % (usage, text, code, ", prints `%s`" % out if out else ", prints nothing", extra))
    lines += ["", "Served by `yumiscript-ypm` for the other tools (not commands of a user): " + ", ".join("`%s` (%s)" % (c, YPM_INTERNAL[c]) for c in sorted(YPM_INTERNAL)) + ".",
              "All commands of the dispatch: " + ", ".join("`%s`" % c for c in served) + ".", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--tools", type=Path)
    parser.add_argument("--list", action="store_true", help="print the status of every row")
    parser.add_argument("--show", nargs="+", help="print what both sides did for these probe keys")
    opts = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="parity-tools-") as tmp:
        tools = opts.tools or build_tools(Path(tmp))
        if opts.show:
            for key in opts.show:
                r = run_probe(tools, key)
                print("=====", key, r["status"], r["differs"])
                print("native:", r["native"])
                print("python:", r["python"])
            return 0
        text = render(tools, opts.list)
    if opts.list:
        return 0
    if opts.write:
        OUT.write_text(text, encoding="utf-8")
        print("wrote", OUT)
        return 0
    if opts.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            sys.stdout.writelines(difflib.unified_diff(current.splitlines(True), text.splitlines(True), "committed", "now"))
            print("docs/CLI_PARITY.md differs: run python3 scripts/cli_parity.py --write", file=sys.stderr)
            return 1
        return 0
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
