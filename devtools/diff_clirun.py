#!/usr/bin/env python3
"""Show how the native `yumiscript` and the Python reference differ on one recorded CLI run (a debugging aid for divergences found by the CLI replay).

usage: diff_clirun.py MANIFEST.json RUN_INDEX NATIVE_YUMISCRIPT
Writes the run's files into a fresh directory, runs `python3 yumiscript.py ARGS` and `NATIVE_YUMISCRIPT ARGS` there and prints a unified diff of stdout and stderr.
"""
import base64
import difflib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv):
    data = json.loads(Path(argv[1]).read_text())
    run = data["runs"][int(argv[2])]
    native = os.path.abspath(argv[3])
    top = Path(tempfile.mkdtemp(prefix="diffrun-"))
    tokens = {"{TOP}": str(top), "{TMP}": str(top), "{REPO}": str(ROOT)}
    cwd = top / run.get("cwd", ".") if not run.get("repo") else ROOT
    tokens["{CWD}"] = str(cwd)

    def sub(text):
        for k, v in tokens.items():
            text = text.replace(k, v)
        return text
    for entry in run["files"]:
        p = top / entry["p"]
        if "d" in entry:
            p.mkdir(parents=True, exist_ok=True)
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        raw = base64.b64decode(entry["b64"])
        if entry.get("x"):
            raw = sub(raw.decode()).encode()
        p.write_bytes(raw)
    cwd.mkdir(parents=True, exist_ok=True)
    args = [sub(a) for a in run["args"]]
    stdin = run.get("stdin") or ""
    outs = []
    for cmd in ([sys.executable, str(ROOT / "yumiscript.py")], [native]):
        r = subprocess.run(cmd + args, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=600)
        outs.append(r)
        print("==", cmd[-1], "exit", r.returncode)
    for name in ("stdout", "stderr"):
        a = getattr(outs[0], name).splitlines()
        b = getattr(outs[1], name).splitlines()
        for line in difflib.unified_diff(a, b, "python " + name, "native " + name, lineterm="", n=1):
            print(line[:400])


main(sys.argv)
