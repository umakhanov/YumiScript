#!/usr/bin/env python3
"""Record the answers of the Python CLI (yumiscript.py, the oracle) for the command-line parity table (devtools: needed only to TAKE the recording, never shipped).

usage: record_cli_oracle.py --tools DIR [-o tests/manifests/cli_oracle.json]

DIR holds the native tools (yumiscript, yumiscript-ypm, yumiscript-edit, yumiscript-sim, yumic, yumiscript-vm).  The rows, the probes (arguments, fixture files, standard input), the
documented differences and the oracle's answers are taken from scripts/cli_parity.py, which stays as the reference implementation of the table; this script runs it
once with a FIXED scratch directory (/tmp/yumiscript-cli-parity/w: a path written into a file by a command is then the same when the YumiScript generator
selfhost/build/cli_parity.yus replays the probe on the native tool) and writes everything the YumiScript generator needs, so that the table is produced without Python.
Where the native tool says `not available` (exit status 3) the Python CLI is not run (as in the reference script): the probe has no oracle answer.
"""
import argparse
import base64
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cli_parity as cp  # noqa: E402

FIXED = Path("/tmp/yumiscript-cli-parity")
WORK = FIXED / "w"


def fresh(setup, subdir):
    if FIXED.exists():
        shutil.rmtree(FIXED)
    WORK.mkdir(parents=True)
    cp.prepare(WORK, setup)
    return WORK / subdir if subdir else WORK


def setup_tree():
    out = []
    for current, dirs, names in os.walk(WORK):
        for name in sorted(dirs + names):
            full = Path(current) / name
            rel = str(full.relative_to(WORK))
            if full.is_symlink():
                raise SystemExit("a fixture with a symbolic link: " + rel)
            if full.is_dir():
                out.append({"p": rel, "d": 1})
            else:
                out.append({"p": rel, "b64": base64.b64encode(full.read_bytes()).decode("ascii"), "m": full.stat().st_mode & 0o777})
    return sorted(out, key=lambda e: e["p"])


def record_probe(tools, key):
    args, setup, subdir, stdin, *rest = cp.PROBES[key]
    options = rest[0] if rest else {}
    cwd = fresh(setup, subdir)
    tree = setup_tree()
    before = cp.snapshot(WORK)
    if options.get("serve"):
        args = [str(cp.free_port()) if a == "{PORT}" else a for a in args]
        n_code, n_out, n_err = cp.serve_run(tools / "yumiscript", args, cwd, WORK, options["serve"])
    else:
        n_code, n_out, n_err = cp.native_run(tools / "yumiscript", args, cwd, stdin, WORK)
    entry = {"args": cp.PROBES[key][0], "subdir": subdir, "stdin": base64.b64encode(stdin).decode("ascii"), "serve": options.get("serve", 0), "setup": tree, "oracle": None}
    if n_code == 3 and "not available" in n_err:
        return entry
    cwd = fresh(setup, subdir)
    if options.get("serve"):
        p_code, p_out, p_err = cp.serve_run(sys.executable, [str(cp.YUMI_PY)] + args, cwd, WORK, options["serve"])
    else:
        p_code, p_out, p_err = cp.python_in(args, cwd, stdin, WORK)
    entry["oracle"] = {"code": p_code, "out": cp.masked(p_out, WORK), "err": cp.masked(p_err, WORK), "files": cp.snapshot(WORK)}
    return entry


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tools", type=Path, required=True)
    ap.add_argument("-o", default=str(ROOT / "tests" / "manifests" / "cli_oracle.json"))
    opts = ap.parse_args()
    commands, ids = cp.surface()
    cp.check_surface(commands, ids)
    probes = {key: record_probe(opts.tools, key) for key in cp.all_keys()}
    ypm_oracle = {}
    with tempfile.TemporaryDirectory(prefix="parity-py-") as empty:
        for word in cp.YPM_ONLY:
            code, _, err = cp.python_run([word], cwd=empty)
            ypm_oracle[word] = {"code": code, "no_such_file": "No such file or directory" in err}
    data = {
        "note": "recorded by devtools/record_cli_oracle.py from scripts/cli_parity.py and the Python CLI (yumiscript.py); selfhost/build/cli_parity.yus generates docs/CLI_PARITY.md from it",
        "fixed_dir": str(FIXED), "commands": commands, "ids": ids,
        "rows": {row: list(cp.row_keys(row)) for row in cp.ROWS}, "row_order": list(cp.ROWS),
        "tool_of": cp.TOOL_OF, "notes": cp.NOTES, "review": {k: list(v) for k, v in cp.REVIEW.items()}, "native_only": cp.NATIVE_ONLY,
        "ypm_only": {k: list(v) for k, v in cp.YPM_ONLY.items()}, "ypm_internal": cp.YPM_INTERNAL, "ypm_oracle": ypm_oracle, "probes": probes,
    }
    # Serialize the public loopback fixture as a standard JSON escape.
    # Readers still see the exact original bytes when comparing the CLI answer.
    serialized = json.dumps(data, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    serialized = serialized.replace("127.0.0.1", r"\u003127.0.0.1")
    Path(opts.o).write_text(serialized + "\n", encoding="utf-8")
    exit3 = sorted(k for k, p in probes.items() if p["oracle"] is None)
    print(opts.o, Path(opts.o).stat().st_size, "bytes;", len(probes), "probes,", len(exit3), "without an oracle answer (exit 3):", exit3[:6])


if __name__ == "__main__":
    main()
