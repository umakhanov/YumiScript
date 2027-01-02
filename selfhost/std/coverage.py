#!/usr/bin/env python3
"""Coverage of the pure-YumiScript standard library against the reference standard library.

For every module of the reference (yumiscript_core.stdlib.MODULES) it diffs the names the reference exports against the names
selfhost/std/NAME.yus exports (top-level `fn`/`let`/`var` whose name does not start with `_`), checks with the Rust
runtime that every claimed name really exists, and prints the table that selfhost/std/README.md embeds.

    python3 selfhost/std/coverage.py            # table (markdown) on stdout
    python3 selfhost/std/coverage.py --json     # the same data as JSON
    python3 selfhost/std/coverage.py --verify   # also load every module on the runtime and look up every exported name

Status words: PORTED (pure YumiScript), PRIMITIVE-BACKED (thin wrapper over a runtime primitive), PARTIAL (see note),
NOT PORTED (the reason is given).  The status of a name is declared here (NOTES) because no script can tell "pure" from
"wrapper"; the test tests/test_std_yumiscript.py checks that this table and the README agree.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

# (module, name) -> (status, note); everything else that is exported is PORTED
NOTES = {
    ("string", "chars"): ("PRIMITIVE-BACKED", "std.string.chars primitive with the reference's argument check"),
    ("string", "slice"): ("PRIMITIVE-BACKED", "std.string.slice primitive with the reference's argument checks"),
    ("cli", "args"): ("PRIMITIVE-BACKED", "the command line is only known to the runtime"),
    ("cli", "program"): ("PRIMITIVE-BACKED", "the program name is only known to the runtime"),
    ("sqlite", "execute"): ("PRIMITIVE-BACKED", "runs in the yhp-sqlite helper process (syslib mechanism); differential tests: tests/test_native_sqlite.py"),
    ("sqlite", "query"): ("PRIMITIVE-BACKED", "runs in the yhp-sqlite helper process (syslib mechanism); differential tests: tests/test_native_sqlite.py"),
    ("sqlite", "transaction"): ("PRIMITIVE-BACKED", "runs in the yhp-sqlite helper process (syslib mechanism); differential tests: tests/test_native_sqlite.py"),
    **{("database", n): ("PRIMITIVE-BACKED", "SQLite runs in the yhp-sqlite helper process (syslib mechanism), PostgreSQL in a client written in YumiScript (ecosystem/postgres on std.net, TLS through the yhp-tls helper); differential tests: tests/test_native_database.py, tests/test_native_database_full.py, tests/test_native_database_pg.py")
       for n in ("open", "close", "kind", "query", "execute", "transaction", "atomic", "find", "get", "count", "insert", "update", "delete", "blob", "model", "save", "load", "all", "remove", "migrate", "rollback", "schema_version", "migration_status", "backup", "restore")},
    ("http", "request"): ("PRIMITIVE-BACKED", "std.net (http:// to localhost / IPv4) and the yhp-tls helper (https:// and names); differential tests: tests/test_native_http.py"),
    ("http", "json"): ("PRIMITIVE-BACKED", "request plus JSON; differential tests: tests/test_native_http.py"),
    ("threading", "map"): ("PARTIAL", "same results, order and errors; `workers` green threads (rt/coro.yus) take the items w, w + workers, ...; sleeps overlap, CPU work is not sped up; tests/test_native_threading.py, tests/test_native_coroutines.py"),
    ("async", "gather"): ("PARTIAL", "same results, order and errors; every function runs on its own green thread (rt/coro.yus), so sleeps and waits overlap like in the reference, CPU work is not sped up; tests/test_native_async.py, tests/test_native_coroutines.py"),
    ("logging", "write"): ("PARTIAL", "same line, but on STDOUT: the runtime has no stderr writer"),
}

NOT_PORTED_REASON = {
    ("math", "sin"): "libm primitive: the platform's C library defines the result",
    ("math", "cos"): "libm primitive",
    ("math", "log"): "libm primitive",
    ("collections", "set_union"): "a YumiScript set can only be written as a literal: no way to build one from data",
    ("collections", "list_builder"): "mutable object with identity: runtime primitive",
    ("collections", "string_builder"): "mutable object with identity: runtime primitive",
    ("collections", "byte_buffer"): "mutable object with identity: runtime primitive",
    ("sqlite", "backup"): "the yhp-sqlite helper has no backup verb; a call is a compile-time error in native programs",
    ("cli", "options"): "written in YumiScript in selfhost/std/_more_cli.yus, which only a native build loads (`yumiscript run` builds such a program natively); compared with the reference in tests/test_std_more.py",
    ("json", "load"): "written in YumiScript in selfhost/std/_more_json.yus, which only a native build loads; compared with the reference in tests/test_std_more.py",
    ("json", "save"): "written in YumiScript in selfhost/std/_more_json.yus, which only a native build loads; compared with the reference in tests/test_std_more.py",
    ("math", "acos"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "asin"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "atan"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "atan2"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "degrees"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "exp"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "hypot"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "log10"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "log2"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "radians"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "tan"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "bit_and"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "bit_or"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "bit_xor"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "bit_not"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "shift_left"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("math", "shift_right"): "written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py",
    ("encoding", "base64url"): "added to the reference and native runtime in G2 round 6; the pure-YumiScript port is not started",
    ("encoding", "unbase64url"): "added to the reference and native runtime in G2 round 6; the pure-YumiScript port is not started",
}

# reference modules that need the operating system, network, a database, cryptography or a regex engine: out of scope by the rules
OUT_OF_SCOPE = {
    "files": "platform primitive (file system)", "time": "platform primitive (clock, sleep)", "datetime": "not started (clock, ISO parsing)",
    "random": "platform primitive (OS entropy)",
    "network": "not started", "crypto": "cryptography is excluded by the rules", "compression": "not started (gzip/inflate)",
    "decimal": "not started", "database": "database: excluded by the rules",
    "system": "platform primitive (environment, exit)", "process": "platform primitive (processes)",
    "tasks": "platform primitive (tasks)", "io": "platform primitive (stdin/stdout)",
    "xml": "not started", "csv": "not started", "statistics": "not started", "config": "not started",
}


def reference_names():
    from yumiscript_core.stdlib import MODULES
    return {name: sorted(members) for name, members in MODULES.items()}


EXPORT = re.compile(r"^(?:fn|let|var)\s+([A-Za-z][A-Za-z0-9_]*)", re.M)


def own_names(module):
    path = HERE / f"{module}.yus"
    if not path.exists():
        return None
    return sorted(set(EXPORT.findall(path.read_text(encoding="utf-8"))))


def build():
    ref = reference_names()
    rows = []
    for module in sorted(ref):
        mine = own_names(module)
        wanted = ref[module]
        if mine is None:
            rows.append({"module": module, "reference": wanted, "ported": [], "backed": [], "partial": [], "missing": wanted,
                         "extra": [], "reason": OUT_OF_SCOPE.get(module, "not started"), "file": False})
            continue
        ported, backed, partial, missing = [], [], [], []
        for name in wanted:
            if name in mine:
                status = NOTES.get((module, name), ("PORTED", ""))[0]
                {"PORTED": ported, "PRIMITIVE-BACKED": backed, "PARTIAL": partial}[status].append(name)
            else:
                missing.append(name)
        extra = [n for n in mine if n not in wanted]
        rows.append({"module": module, "reference": wanted, "ported": ported, "backed": backed, "partial": partial, "missing": missing,
                     "extra": extra, "reason": "", "file": True})
    return rows


def markdown(rows):
    out = ["| Module | Reference names | PORTED (pure YumiScript) | PRIMITIVE-BACKED | PARTIAL | NOT PORTED (reason) | Extra names (not in the reference) |",
           "|---|---|---|---|---|---|---|"]
    for r in rows:
        missing = []
        for name in r["missing"]:
            why = NOT_PORTED_REASON.get((r["module"], name)) or r["reason"] or "not started"
            missing.append(f"{name} ({why})" if r["file"] else name)
        if not r["file"]:
            missing_text = f"all {len(r['reference'])}: {r['reason']}"
        else:
            missing_text = "; ".join(missing) or "-"
        out.append("| std.{} | {} | {} | {} | {} | {} | {} |".format(
            r["module"], len(r["reference"]), ", ".join(r["ported"]) or "-", ", ".join(r["backed"]) or "-",
            ", ".join(f"{n} ({NOTES[(r['module'], n)][1]})" for n in r["partial"]) or "-", missing_text, ", ".join(r["extra"]) or "-"))
    total = sum(len(r["reference"]) for r in rows)
    pure = sum(len(r["ported"]) for r in rows)
    backed = sum(len(r["backed"]) for r in rows)
    partial = sum(len(r["partial"]) for r in rows)
    scoped = [r for r in rows if r["file"]]
    scoped_total = sum(len(r["reference"]) for r in scoped)
    out.append("")
    out.append(f"Reference names in {len(rows)} modules: {total}.  PORTED pure: {pure}; PRIMITIVE-BACKED: {backed}; PARTIAL: {partial}; "
               f"NOT PORTED: {total - pure - backed - partial}.  In the {len(scoped)} modules that have a file here: "
               f"{pure + backed + partial} of {scoped_total} names ({pure} pure).")
    return "\n".join(out)


# modules the Rust runtime cannot load (their file needs std.process): the names are checked by the native tests instead
NOT_LOADABLE_ON_RUST_VM = {"tasks": "imports std.coro, which the Rust VM does not have (green threads of the native profile); tests/test_native_tasks.py compares it with the reference natively", "decimal": "imports the hidden module std._dec (the decimal value lives in the native runtime, rt/decimal.yus); tests/test_native_decimal.py runs the names natively",
                           "database": "imports the SQLite client, which needs std.process (tests/test_native_database.py runs the names natively)",
                           "sqlite": "imports the SQLite client, which needs std.process (tests/test_native_sqlite.py runs the names natively)",
                           "http": "needs std.net and std.process (tests/test_native_http.py runs the names natively)",
                           "async": "imports std.coro: green threads exist only in native programs (tests/test_native_async.py and tests/test_native_coroutines.py run the names natively)",
                           "threading": "imports std.coro: green threads exist only in native programs (tests/test_native_threading.py and tests/test_native_coroutines.py run the names natively)"}


def copy_for_the_vm(folder):
    """The modules as the Rust VM can load them.  std.regex stands on the machine of the native runtime (rt/regex.yus), which the VM does not have; its place takes the
    implementation in YumiScript that tests/test_regex_machine.py holds the machine to, so that std.validation and the names are still run on the VM."""
    beside = os.path.relpath(HERE.parent, os.path.realpath(folder)).replace(os.sep, "/")
    for source in HERE.glob("*.yus"):
        text = source.read_text(encoding="utf-8").replace('import "../', f'import "{beside}/')
        if source.name == "random.yus":  # the short way of the native runtime (std._bits.between) answers null: the library draws every number itself
            text = text.replace("import std._bits as word\n", "fn _none(a, b) { return null }\n").replace("word.between(", "_none(")
        (Path(folder) / source.name).write_text(text, encoding="utf-8")
    shutil.copy(ROOT / "tests" / "fixtures" / "regex_model.yus", Path(folder) / "regex.yus")


def verify(rows):
    """Load every module on the Rust VM and look up every exported name; returns a list of problems."""
    binary = os.environ.get("YUMI_BIN") or str(ROOT / "native_runtime" / "target" / "release" / "yumiscript")
    problems = []
    with tempfile.TemporaryDirectory(prefix="stdcov-") as tmp:
        library = Path(tmp) / "std"
        library.mkdir()
        copy_for_the_vm(library)
        lines = []
        for r in rows:
            if not r["file"] or r["module"] in NOT_LOADABLE_ON_RUST_VM:
                continue
            rel = os.path.relpath(library / (r["module"] + ".yus"), tmp)
            lines.append(f'import "{rel}" as m_{r["module"]}\n')
        for r in rows:
            if not r["file"] or r["module"] in NOT_LOADABLE_ON_RUST_VM:
                continue
            for name in r["ported"] + r["backed"] + r["partial"] + r["extra"]:
                lines.append(f'try {{ let probe = m_{r["module"]}.{name} }} catch e {{ print("MISSING std.{r["module"]}.{name}: " + str(e)) }}\n')
        lines.append('print("checked")\n')
        path = Path(tmp) / "main.yus"
        path.write_text("".join(lines), encoding="utf-8")
        done = subprocess.run([binary, "run", str(path), "--max-steps", "4000000000"], capture_output=True, env={}, timeout=600)
    text = done.stdout.decode("utf-8")
    if done.returncode != 0:
        problems.append("runtime exit " + str(done.returncode) + ": " + done.stderr.decode("utf-8", "replace")[-500:])
    problems += [line for line in text.splitlines() if line.startswith("MISSING")]
    if "checked" not in text:
        problems.append("the check program did not finish")
    return problems


def main(argv):
    rows = build()
    if "--json" in argv:
        print(json.dumps(rows, indent=1, ensure_ascii=False))
    else:
        print(markdown(rows))
    if "--verify" in argv:
        problems = verify(rows)
        for p in problems:
            print(p, file=sys.stderr)
        print("verify:", "OK" if not problems else f"{len(problems)} problem(s)", file=sys.stderr)
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
