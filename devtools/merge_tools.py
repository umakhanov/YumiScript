#!/usr/bin/env python3
"""Prepare tool recordings (record_tools.py) for the repository, and drop the sessions that a replay did not reproduce.

usage:
  merge_tools.py --outdir DIR IN.json [IN.json ...]
      masks elapsed times in the recorded output (replay_tools masks the same pattern in the real output) and writes DIR/<name>.json, one manifest per input
      (a manifest has to stay under the 8 MiB that std.files.read_text reads).
  merge_tools.py --outdir DIR2 --replay-log LOG --from DIR IN-names...
      reads the output of `replay_tools DIR/*.json ...` and writes DIR2/<name>.json without the sessions that failed; they stay under `excluded` with the first line of the
      reason, so that nothing disappears from the count: a session that does not reproduce in a clean directory (it depends on a random name, the time, a process that
      the recording does not contain, ...) is not a test of anything, and the honest figure is "recorded and reproduced".
"""
import argparse
import json
import re
import sys
from pathlib import Path

TIME = re.compile(r"[0-9]+\.[0-9]+(?:e-[0-9]+)? s|[0-9]+ ms|in [0-9]+\.[0-9]+s")


def mask_times(text):
    return "\n".join(TIME.sub("<TIME>", line) if (" s" in line or " ms" in line or " in " in line) and len(line) < 20000 else line for line in text.split("\n"))


VOLATILE = re.compile(r"^(?:\{ROOT\}/)?(?:selfhost|ecosystem|bootstrap|scripts|docs|native_runtime|devtools)/|^\{ROOT\}$")


def volatile(session):
    """a session whose result is a function of the repository's own sources (a listing, a hash or a lint of selfhost/..., the seed) changes with every commit: it is a golden
    file of the tree, not a test of the tool, and it is left out (kept under `excluded`)"""
    for step in session["steps"]:
        argv = step["argv"]
        for i, a in enumerate(argv[1:], 1):
            if VOLATILE.match(a) or (a == "--root" and i + 1 < len(argv) and argv[i + 1] == "{ROOT}") or a.startswith("--root={ROOT}"):
                return a
    return None


PARALLEL = re.compile(r"SUMMARY testrun, (\d+) jobs, (\d+) at a time")


def order_progress(text):
    """testrun prints a progress line when a job ends: with two or more jobs at a time the ORDER of those lines depends on the timing (the summary below them is sorted).  The lines
    above the first `SUMMARY testrun, N jobs, M at a time` line are sorted in the recording and, the same way, in the replay (selfhost/build/replay_tools.yus order_progress);
    the set of lines, their text and the summary are still compared"""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("SUMMARY testrun, "):
            m = PARALLEL.match(line)
            if m and int(m.group(1)) >= 2 and int(m.group(2)) >= 2:
                return "\n".join(sorted(lines[:i]) + lines[i:])
            return text
    return text


MACHINE = re.compile(r"(?:/opt/[A-Za-z0-9_.-]+|/root|/home/[A-Za-z0-9_.-]+|" + re.escape(str(Path(__file__).resolve().parents[1])) + r")[^\s\"'),;:]*")


def scrub(text):
    """a reason or an example is a message about the recording: it must not name the machine that made it"""
    return MACHINE.sub("<path>", text)


LIMIT = 7_000_000   # bytes of one manifest file: std.files.read_text reads at most 8 MiB (and a manifest is escaped JSON)


def size_of(session, blobs):
    """the bytes that a session adds to a manifest: its steps and the blobs its setup writes"""
    used = {op["blob"] for st in session["steps"] for op in st["setup"] if "blob" in op}
    return len(json.dumps(session["steps"], ensure_ascii=False, separators=(",", ":"))) + sum(len(json.dumps(blobs[b], ensure_ascii=False, separators=(",", ":"))) + 20 for b in used), used


def split(data):
    """[(sessions, blobs)] parts that each stay under LIMIT; a session that alone does not fit is returned in `too_big`"""
    parts, too_big = [], []
    current, used, total = [], set(), 0
    for s in data["sessions"]:
        own, blobs = size_of(s, data["blobs"])
        if own > LIMIT:
            too_big.append((s, own))
            continue
        extra = sum(len(json.dumps(data["blobs"][b], ensure_ascii=False, separators=(",", ":"))) + 20 for b in blobs - used) + len(json.dumps(s["steps"], ensure_ascii=False, separators=(",", ":")))
        if current and total + extra > LIMIT:
            parts.append((current, used))
            current, used, total = [], set(), 0
            extra = own
        current.append(s)
        used |= blobs
        total += extra
    if current:
        parts.append((current, used))
    return parts, too_big


def dump(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--replay-log")
    parser.add_argument("--from", dest="source")
    parser.add_argument("--existing", help="a directory of manifests (tests/manifests/tools): a session whose tests are all in a manifest there is dropped, and the output of a module that has a manifest there is named <module>_more.json")
    parser.add_argument("inputs", nargs="+")
    options = parser.parse_args()
    out = Path(options.outdir)
    out.mkdir(parents=True, exist_ok=True)
    log = Path(options.replay_log).read_text(encoding="utf-8") if options.replay_log else None
    bad = {}
    if log:
        for m in re.finditer(r"^(?:FAIL|ERROR): (\S+:s\d+) \[[^\n]*\]\n-+\n(.*?)\n\n", log, re.S | re.M):
            bad[m.group(1)] = m.group(2).strip().splitlines()[-1][:300] if m.group(2).strip() else ""
    total = [0, 0, 0]
    have = set()
    have_stems = set()
    if options.existing:
        for p in Path(options.existing).glob("*.json"):
            have_stems.add(p.stem)
            for s in json.loads(p.read_text(encoding="utf-8").replace("\\u2063", "")).get("sessions", []):
                have.update(s["tests"])
    for name in options.inputs:
        stem = Path(name).stem
        data = json.loads(Path(options.source + "/" + stem + ".json" if options.source else name).read_text(encoding="utf-8").replace("\\u2063", ""))
        data.setdefault("excluded", [])
        keep = []
        if options.existing and log is None:
            data["sessions"] = [s for s in data["sessions"] if not all(t in have for t in s["tests"])]
            data["excluded"] = [e for e in data["excluded"] if not all(t in have for t in e["tests"])]
            if stem in have_stems:
                stem = stem + "_more"
        for s in data["sessions"]:
            if log is None and volatile(s):
                data["excluded"].append({"tests": s["tests"], "steps": len(s["steps"]), "reason": "the result depends on the repository's own sources (" + volatile(s) + ")"})
            elif log is None:
                for step in s["steps"]:
                    step["stdout"], step["stderr"] = order_progress(mask_times(step["stdout"])), order_progress(mask_times(step["stderr"]))
                keep.append(s)
            elif "%s:%s" % (stem, s["id"]) in bad:
                data["excluded"].append({"tests": s["tests"], "steps": len(s["steps"]), "reason": bad["%s:%s" % (stem, s["id"])]})
            else:
                keep.append(s)
        data["sessions"] = keep
        data["examples"] = [scrub(e) for e in data.get("examples", [])]
        for e in data["excluded"]:
            e["reason"] = scrub(e["reason"])
        parts, too_big = ([(keep, None)], []) if log else split(data)
        for s, own in too_big:
            data["excluded"].append({"tests": s["tests"], "steps": len(s["steps"]), "reason": "the recorded session is %d bytes: more than one manifest holds (the files that the test writes are in it)" % own})
        if not parts:
            parts = [([], set())]
        for n, (sessions, used) in enumerate(parts):
            part = dict(data)
            part["sessions"] = sessions
            if used is None:
                used = {op["blob"] for s in sessions for st in s["steps"] for op in st["setup"] if "blob" in op}
            part["blobs"] = {k: v for k, v in data["blobs"].items() if k in used}
            if n > 0:
                part["excluded"] = []
                part["examples"] = []
            if sessions or part["excluded"]:
                dump(out / (stem + ("" if n == 0 else "_%d" % (n + 1)) + ".json"), part)
        total[0] += len(keep)
        total[1] += sum(len(s["steps"]) for s in keep)
        total[2] += len(data["excluded"])
    print("manifests in %s: %d sessions, %d steps, %d excluded" % (out, total[0], total[1], total[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
