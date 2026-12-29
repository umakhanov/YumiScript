#!/usr/bin/env python3
"""Record AGAIN some methods of an existing program-run or CLI-run recording (devtools: needed only to TAKE a recording, never shipped).

usage: rerecord_programs.py [--family prog|cli] DIR [--rust-native] METHOD [METHOD ...]

DIR is tests/manifests/progruns/NAME (family prog, devtools/record_programs.py) or tests/manifests/cliruns/NAME (family cli, devtools/record_clis.py).  The recorder
runs each given method by itself (the unchanged Python test, twice; a method is kept only when it passed both times and both passes agree) into a temporary directory, and
the file of each method replaces the old one in DIR.  The other methods of DIR, its _notes.json and the generated test program are not touched (the method ids, and
therefore the test names, are the same).  A method that is not recorded again keeps its old file and makes the exit status 1 (the recorder's reason is printed): a method is
never dropped silently; the others are replaced.  A recording over 7 MB is split: the runs that do not fit continue in DIR/_parts/NAME.2.json ... (the replay reads at most 8 MiB per
file; tests/g2_programs/cliruns_lib.yus reads the parts in order).  --rust-native: the batch was recorded with that option (r1..r4; see the header of record_programs.py).
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "devtools"))


LIMIT = 7_000_000   # bytes of one file: std.files.read_text / read_bytes read at most 8 MiB (the replay and the release hygiene scan read every file)


def write_parts(target, name, data):
    """DIR/NAME.json, and when it would be over LIMIT, the runs that do not fit in DIR/_parts/NAME.2.json, NAME.3.json ... (tests/g2_programs/cliruns_lib.yus
    `manifest` reads them in order); old parts of the method are removed first"""
    stem = name[:-len(".json")]
    parts_dir = target / "_parts"
    for old in parts_dir.glob(stem + ".*.json") if parts_dir.exists() else []:
        old.unlink()
    dump = lambda d: json.dumps(d, ensure_ascii=True, indent=1, sort_keys=True) + "\n"
    chunks, current, size = [], [], 0
    for run in data["runs"]:
        text = json.dumps(run, ensure_ascii=True, indent=1, sort_keys=True)
        own = len(text) + 2 * text.count("\n") + 4   # the run is nested two levels deeper in the file
        if current and size + own > LIMIT:
            chunks.append(current)
            current, size = [], 0
        current.append(run)
        size += own
    chunks.append(current)
    (target / name).write_text(dump({"schema": 1, "method": data["method"], "runs": chunks[0]}), encoding="utf-8")
    for k, chunk in enumerate(chunks[1:], 2):
        parts_dir.mkdir(exist_ok=True)
        (parts_dir / ("%s.%d.json" % (stem, k))).write_text(dump({"schema": 1, "method": data["method"], "part": k, "runs": chunk}), encoding="utf-8")
    if len(chunks) > 1:
        print("rerecord_programs: %s split into %d files (over %d bytes)" % (name, len(chunks), LIMIT))


def main(argv):
    family = "prog"
    if len(argv) > 2 and argv[1] == "--family":
        family, argv = argv[2], [argv[0]] + argv[3:]
    if len(argv) < 3 or family not in ("prog", "cli"):
        print(__doc__, file=sys.stderr)
        return 2
    target = Path(argv[1])
    rest = argv[2:]
    rust = "--rust-native" in rest
    methods = [m for m in rest if m != "--rust-native"]
    recorder = {"prog": "record_programs.py", "cli": "record_clis.py"}[family]
    module = __import__({"prog": "record_programs", "cli": "record_clis"}[family])
    # one recorder run per method: in one run of several methods, a run made between two tests (a class set-up, the end of the test before) can be counted
    # to the wrong method (seen: runs of test_dead_pure_code_is_removed_but_trapping_code_stays in the recording of test_traps_are_identical_...)
    with tempfile.TemporaryDirectory(prefix="rerecord-%s-" % family) as tmp:
        made, failed = {}, []
        for n, m in enumerate(methods):
            out = Path(tmp) / ("out%d" % n)
            cmd = [sys.executable, str(ROOT / "devtools" / recorder), "-o", str(out)] + (["--rust-native"] if rust else []) + [m]
            done = subprocess.run(cmd, cwd=str(ROOT))
            name = module.manifest_name(m) + ".json"
            if not (out / name).exists():
                notes = json.loads((out / "_notes.json").read_text(encoding="utf-8")).get("not_replayable", {}) if (out / "_notes.json").exists() else {}
                print("rerecord_programs: %s was not recorded again: %s" % (m, "; ".join(notes.get(m, ["no run recorded (exit %d; skipped?)" % done.returncode]))[:600]), file=sys.stderr)
                failed.append(m)
                continue
            made[m] = out / name
        for m in made:
            name = module.manifest_name(m) + ".json"
            old = target / name
            before = len(json.loads(old.read_text(encoding="utf-8"))["runs"]) if old.exists() else 0
            new = json.loads(made[m].read_text(encoding="utf-8"))
            write_parts(target, name, new)
            fewer = "  FEWER RUNS: review (a smaller tree listing, or runs of another method that the old recording held)" if len(new["runs"]) < before else ""
            print("rerecord_programs: %s/%s: %d runs (were %d)%s" % (target.name, m, len(new["runs"]), before, fewer))
    if failed:
        print("rerecord_programs: %d of %d methods not recorded again (their old recordings are kept): %s" % (len(failed), len(methods), ", ".join(failed)), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
