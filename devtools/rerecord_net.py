#!/usr/bin/env python3
"""Record AGAIN the network sessions of some tests in an existing manifest of tests/manifests/net (devtools: needed only to TAKE a recording, never shipped).

usage: rerecord_net.py MANIFEST.json [--new] [--twice] [--native] [--chats] TEST [TEST ...]            (TEST: module.Class.method; --new: the tests have no session yet; the other three go to record_net.py)

devtools/record_net.py runs the unchanged module of the tests, which must pass; then only the sessions of the tests named here take the place of the old ones, under the old ids: the others were partly recorded
another way (--twice, verify_net.py) and still hold.  Refused, the manifest unchanged: a module that fails, another number of sessions or fewer connections of a test than before (on a loaded computer the
recorder can miss the first connection of a program: run it again on a quiet one), a session that cannot be replayed, a path of the recording computer in a session (also inside of the bytes)."""
import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARK = "\\u2063"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8").replace(MARK, ""))


def replayed(manifest, test):
    return [s for s in manifest["sessions"] if test in s["tests"] and s["replay"] and not s["unsupported"]]


def texts(value):
    """every text of a session, the base64 ones also decoded"""
    if isinstance(value, str):
        yield value
        try:
            yield base64.b64decode(value, validate=True).decode("latin-1")
        except ValueError:
            pass
    elif isinstance(value, dict):
        for v in value.values():
            yield from texts(v)
    elif isinstance(value, list):
        for v in value:
            yield from texts(v)


def main(argv):
    new = "--new" in argv
    how = [a for a in argv[1:] if a in ("--twice", "--native", "--chats")]
    names = [a for a in argv[1:] if a != "--new" and a not in how]
    if len(names) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    path, tests = Path(names[0]), names[1:]
    old = load(path)
    with tempfile.TemporaryDirectory(prefix="rerecord-net-") as tmp:
        out = Path(tmp) / path.name
        done = subprocess.run([sys.executable, str(ROOT / "devtools/record_net.py"), *how, "-o", str(out), *sorted({t.split(".")[0] for t in tests})], cwd=ROOT)
        if done.returncode != 0:
            print("rerecord_net: the module did not pass, nothing is changed", file=sys.stderr)
            return 1
        fresh = load(out)
    problems, used = [], set()
    for test in tests:
        before, after = replayed(old, test), replayed(fresh, test)
        if new and before:
            problems.append(test + ": it has a session already")
        if not after or (not new and len(before) != len(after)):
            problems.append("%s: %d sessions, before %d" % (test, len(after), len(before)))
            continue
        for k, s in enumerate(after):
            if not new and len(s["conns"]) < len(before[k]["conns"]):
                problems.append("%s: %d connections, before %d" % (test, len(s["conns"]), len(before[k]["conns"])))
            for text in texts(s):
                if any(p in text for p in (str(ROOT), tempfile.gettempdir() + "/", "/opt/", "/home/")):
                    problems.append("%s: a path of this computer: %r" % (test, text[-160:]))
                    break
            if new:
                s["id"] = path.stem.replace("test_", "", 1) + ".x" + s["id"].rsplit(".", 1)[1]
                old["sessions"].append(s)
                old["methods"].setdefault(test, fresh["methods"][test])["sessions"] = [x["id"] for x in after]
            elif before[k]["id"] not in used:
                used.add(before[k]["id"])
                s["id"] = before[k]["id"]
                old["sessions"][old["sessions"].index(before[k])] = s
                print("%s [%s]: %d connections (were %d)" % (s["id"], test, len(s["conns"]), len(before[k]["conns"])))
    if problems:
        print("rerecord_net: nothing is changed\n  " + "\n  ".join(problems), file=sys.stderr)
        return 1
    path.write_text(json.dumps(old, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return subprocess.run([sys.executable, str(ROOT / "devtools/defang_manifests.py"), str(path)], cwd=ROOT, env=dict(os.environ)).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv))
