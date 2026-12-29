#!/usr/bin/env python3
"""Record AGAIN the sessions of some tests in an existing native manifest (devtools: needed only to TAKE a recording, never shipped).

usage: rerecord_native.py MANIFEST.json TEST_ID [TEST_ID ...]

As devtools/rerecord_tools.py for tests/manifests/tools: devtools/record_native_diff.py runs exactly the given test methods (the Python tests as they are, which must PASS and
compare with the reference themselves), devtools/merge_native.py prepares the recording, and each new session takes the place of the old one (same session id, same test).
A manifest with a session of a class set-up (test "?") gets that one again too, from the recording of the first given test.  It refuses (exit 1, the manifest unchanged)
when a test has no session, does not pass, is no longer fully recorded, or has fewer steps than before: a re-recording may never check less than the recording it replaces.
Whether the new sessions reproduce is decided by replaying them (selfhost/build/replay_native.yus).
"""
import json
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "devtools"))
import merge_native  # noqa: E402


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8").replace("\\u2063", ""))


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    manifest, tests = Path(argv[1]), argv[2:]
    data = load(manifest)
    where = {t: i for i, s in enumerate(data["sessions"]) for t in s["tests"]}
    missing = [t for t in tests if t not in where]
    if missing:
        print("rerecord_native: no session of %s in %s" % (", ".join(missing), manifest), file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="rerecord-native-") as tmp:
        for n, test in enumerate(tests):
            raw = Path(tmp, "raw%d" % n, manifest.name)
            raw.parent.mkdir()
            prefix = "r%05d" % (zlib.crc32(test.encode()) % 100000)
            done = subprocess.run([sys.executable, str(ROOT / "devtools/record_native_diff.py"), "-o", str(raw), "--prefix", prefix, test], cwd=ROOT)
            if done.returncode != 0 or not raw.exists():
                print("rerecord_native: %s did not pass; nothing is changed" % test, file=sys.stderr)
                return 1
            subprocess.run([sys.executable, str(ROOT / "devtools/merge_native.py"), "--outdir", str(Path(tmp, "out%d" % n)), str(raw)], check=True, cwd=ROOT)
            new = load(Path(tmp, "out%d" % n, manifest.name))
            fresh = {t: s for s in new["sessions"] for t in s["tests"]}
            for t in [test] + (["?"] if n == 0 and "?" in where else []):
                old, s = data["sessions"][where[t]], fresh.get(t)
                if s is None or (s["prefix_only"] and not old["prefix_only"]) or len(s["steps"]) < len(old["steps"]):
                    print("rerecord_native: the new recording of %s is missing or holds less than the old one (%d steps); nothing is changed" % (t, len(old["steps"])), file=sys.stderr)
                    return 1
                s["id"] = old["id"]
                if "needs" in old:
                    s["needs"] = old["needs"]
                data["sessions"][where[t]] = s
                if t in new["methods"]:
                    data["methods"][t] = dict(new["methods"][t], session=old["id"])
                print("rerecord_native: %s %s %s: %d steps (were %d)" % (manifest.name, old["id"], t, len(s["steps"]), len(old["steps"])))
            data["programs"].update(new["programs"])
            data["blobs"].update(new["blobs"])
    merge_native.prune(data)
    merge_native.dump(manifest, data)
    subprocess.run([sys.executable, str(ROOT / "devtools/defang_manifests.py"), str(manifest)], check=True, cwd=ROOT)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
