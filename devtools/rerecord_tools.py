#!/usr/bin/env python3
"""Record AGAIN the tool sessions of some tests in an existing tools manifest (devtools: needed only to TAKE a recording, never shipped).

usage: rerecord_tools.py MANIFEST.json TEST_ID [TEST_ID ...]

A tool session whose result is a function of the tree (a copy of selfhost/ in the test's directory, the bytes or the size of a compiler built from the tree, the hash
of a tree file) goes stale when the tree changes, although the tool still does what the Python test asserts.  This script runs devtools/record_tools.py on exactly the
given test methods (the unchanged Python tests, which must PASS: record_tools records only passing tests), masks the times like devtools/merge_tools.py, and puts each new
session in the place of the old one in MANIFEST (same session id, same test).  The blobs that no session uses any more are dropped, then the manifest is defanged
(devtools/defang_manifests.py).  It refuses (exit 1, the manifest unchanged) when a test has no session in MANIFEST, when the new recording of a test is missing, is only
a prefix where the old one was complete, or has fewer steps than the old one: a re-recording may never check less than the recording it replaces.  An old session that was only a
prefix (the recording stopped at a run it could not record) is replaced by the same number of steps of the new one, still marked as a prefix.  Each test is recorded
by its own run of record_tools.py (in one run of several tests, the tool runs of a class set-up are counted to the test before it).  Whether the new
sessions reproduce is decided by replaying them (selfhost/build/replay_tools.yus; devengine/rerecord_tree.sh does that).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "devtools"))
import merge_tools  # noqa: E402

MARK = "\\u2063"
# the interpreter of the recording: the tool manifests were recorded with the system Python (a test writes sys.executable into a fixture, e.g. the
# interpreter wrapper of test_cicheck_yumiscript), so the same one is used; RERECORD_TOOLS_PYTHON overrides it
PYTHON = os.environ.get("RERECORD_TOOLS_PYTHON") or ("/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable)
# a path of the recording machine in a new session (the release hygiene test refuses such a manifest)
LEAK = re.compile(r"(?:/opt/[A-Za-z0-9_.-]+|/home/[A-Za-z0-9_.-]+/|" + re.escape(str(ROOT)) + r")[^\s\"'),;:]*")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8").replace(MARK, ""))


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    # --fewer=TEST_ID:N : this one test has N steps now, fewer than its recording, because the test itself asks for less; the reason belongs into docs/security/REFERENCE_CHANGES_*.md
    fewer = dict(a[len("--fewer="):].rsplit(":", 1) for a in argv[2:] if a.startswith("--fewer="))
    manifest, tests = Path(argv[1]), [a for a in argv[2:] if not a.startswith("--")]
    data = load(manifest)
    where = {}
    for i, s in enumerate(data["sessions"]):
        for t in s["tests"]:
            where[t] = i
    missing = [t for t in tests if t not in where]
    if missing:
        print("rerecord_tools: no session of %s in %s" % (", ".join(missing), manifest), file=sys.stderr)
        return 1
    # one recorder run per test: in one run of several tests, the tool runs of a class set-up are counted to the test that ran before it
    fresh, blobs = {}, {}
    with tempfile.TemporaryDirectory(prefix="rerecord-tools-") as tmp:
        for n, t in enumerate(tests):
            raw = Path(tmp) / ("raw%d.json" % n)
            done = subprocess.run([PYTHON, str(ROOT / "devtools" / "record_tools.py"), "-o", str(raw), t], cwd=str(ROOT))
            if done.returncode != 0 or not raw.exists():
                print("rerecord_tools: record_tools.py failed for %s (exit %d): the test did not pass, nothing is changed" % (t, done.returncode), file=sys.stderr)
                return 1
            new = load(raw)
            blobs.update(new["blobs"])
            for s in new["sessions"]:
                if t in s["tests"]:
                    fresh[t] = s
    for t in tests:
        old = data["sessions"][where[t]]
        s = fresh.get(t)
        if s is None:
            print("rerecord_tools: the new recording has no session of %s" % t, file=sys.stderr)
            return 1
        if s.get("prefix_only") and not old.get("prefix_only"):
            print("rerecord_tools: the new session of %s is only a prefix (the old one was complete)" % t, file=sys.stderr)
            return 1
        if old.get("prefix_only") and len(s["steps"]) > len(old["steps"]):
            # the old recording was a valid prefix (it stopped at a run that could not be recorded): the same prefix is kept, so the replay checks what it checked
            s = dict(s)
            s["steps"] = s["steps"][:len(old["steps"])]
            s["prefix_only"] = True
        if len(s["steps"]) < len(old["steps"]) and fewer.get(t) != str(len(s["steps"])):
            print("rerecord_tools: the new session of %s has %d steps, the old one %d" % (t, len(s["steps"]), len(old["steps"])), file=sys.stderr)
            return 1
        if merge_tools.volatile(s) and not merge_tools.volatile(old):
            print("rerecord_tools: the new session of %s reads the repository's own sources (%s)" % (t, merge_tools.volatile(s)), file=sys.stderr)
            return 1
        used = {op["blob"] for st in s["steps"] for op in st["setup"] if "blob" in op}
        leak = LEAK.search(json.dumps(s["steps"]) + json.dumps([blobs[b] for b in sorted(used)]))
        if leak:
            print("rerecord_tools: the new session of %s names a path of the recording machine (%s): record it with the interpreter the manifest was recorded with (RERECORD_TOOLS_PYTHON)" % (t, leak.group(0)[:80]), file=sys.stderr)
            return 1
        for step in s["steps"]:
            step["stdout"] = merge_tools.order_progress(merge_tools.mask_times(step["stdout"]))
            step["stderr"] = merge_tools.order_progress(merge_tools.mask_times(step["stderr"]))
        s = dict(s)
        s["id"] = old["id"]
        data["sessions"][where[t]] = s
        for k in s["steps"]:
            for op in k["setup"]:
                if "blob" in op:
                    data["blobs"][op["blob"]] = blobs[op["blob"]]
        print("rerecord_tools: %s %s: %d steps (were %d)" % (manifest.name, old["id"], len(s["steps"]), len(old["steps"])))
    used = {op["blob"] for s in data["sessions"] for st in s["steps"] for op in st["setup"] if "blob" in op}
    data["blobs"] = {k: v for k, v in data["blobs"].items() if k in used}
    size = len((json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8"))
    if size > merge_tools.LIMIT:
        print("rerecord_tools: %s would be %d bytes: more than one manifest holds (split it with merge_tools.py); nothing is changed" % (manifest, size), file=sys.stderr)
        return 1
    merge_tools.dump(manifest, data)
    subprocess.run([sys.executable, str(ROOT / "devtools" / "defang_manifests.py"), str(manifest)], check=True, cwd=str(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
