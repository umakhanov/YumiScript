#!/usr/bin/env python3
"""Make the recorded file trees independent of the repository's own sources.

A test copies repository files (selfhost/build/procs.yus, ...) into its scratch directory and the tool leaves most of them untouched.  The recorded `after` tree holds a hash of
every file, so a later edit of such a source would turn the replay red although the tool did nothing wrong.  This script rewrites the `after` of every step: a file whose
signature is the same as it was right BEFORE the run (the previous `after`, changed by the step's `setup`) becomes "=" ("unchanged by the tool"); only what the tool
changed or created keeps its signature.  replay_tools computes the same "before" signatures from the directories it has just prepared.

usage: relative_after.py DIR [--git-ref HEAD]    (rewrites DIR/*.json in place; blobs that are references are read from the given git revision, the one the manifests were recorded at)
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def blob_sig(body, mode, ref_rev):
    if "tool" in body:
        return "x:%o:%s" % (mode, body["tool"])
    if "ref" in body:
        data = subprocess.run(["git", "show", "%s:%s" % (ref_rev, body["ref"])], cwd=ROOT, capture_output=True, check=True).stdout
        try:
            return "t:%o:%s" % (mode, hashlib.sha256(data.decode("utf-8").encode()).hexdigest()[:20])
        except UnicodeDecodeError:
            return "b:%o:%s" % (mode, hashlib.sha256(data).hexdigest()[:20])
    if "t" in body:
        return "t:%o:%s" % (mode, hashlib.sha256(body["t"].encode()).hexdigest()[:20])
    import base64
    return "b:%o:%s" % (mode, hashlib.sha256(base64.b64decode(body["b64"])).hexdigest()[:20])


def process(path, rev):
    data = json.loads(path.read_text(encoding="utf-8").replace("\\u2063", ""))
    for s in data["sessions"]:
        prev = {}   # root -> {path: sig}
        for step in s["steps"]:
            before = {r: dict(v) for r, v in prev.items()}
            for op in step["setup"]:
                root = before.setdefault(str(op["root"]), {})
                if op["op"] == "write":
                    body = {"tool": op["tool"]} if "tool" in op else data["blobs"][op["blob"]]
                    root[op["path"]] = blob_sig(body, op["m"], rev)
                elif op["op"] == "mkdir":
                    root[op["path"]] = "d"
                elif op["op"] == "symlink":
                    root[op["path"]] = "l"
                elif op["op"] == "remove":
                    for k in [k for k in root if k == op["path"] or k.startswith(op["path"] + "/")]:
                        del root[k]
            full = {r: dict(v) for r, v in step["after"].items()}
            new = {}
            for r, tree in step["after"].items():
                new[r] = {}
                for p, sig in tree.items():
                    b = before.get(r, {}).get(p)
                    if sig.startswith("l:"):
                        sig = "l"
                    new[r][p] = "=" if (b is not None and b == sig and sig != "d") else sig
            step["after"] = new
            prev = {r: {p: ("l" if v.startswith("l:") else v) for p, v in tree.items()} for r, tree in full.items()}
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")


def main():
    rev = "HEAD"
    args = sys.argv[1:]
    if "--git-ref" in args:
        rev = args[args.index("--git-ref") + 1]
        args = [a for a in args if a not in ("--git-ref", rev)]
    for path in sorted(Path(args[0]).glob("*.json")):
        process(path, rev)
        print("rewritten", path.name)


if __name__ == "__main__":
    main()
