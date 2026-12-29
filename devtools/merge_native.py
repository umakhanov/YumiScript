#!/usr/bin/env python3
"""Prepare native recordings (record_native_diff.py) for the repository, and drop the sessions that a replay did not reproduce.

usage:
  merge_native.py --outdir DIR IN.json [IN.json ...]
      masks elapsed times in the recorded output (replay_native masks the same pattern in the real output) and writes DIR/<name>.json, one manifest per input
      (a manifest has to stay under the 8 MiB that std.files.read_text reads: the recordings are made per test module)
  merge_native.py --outdir DIR2 --replay-log LOG --from DIR IN-names...
      reads the output of `replay_native DIR/*.json ...` and writes DIR2/<name>.json without the sessions that failed; they stay under `excluded` with the first line of the
      reason, and the methods of those sessions become `partial` (they are not counted as replayed): a session that does not reproduce in a clean directory (it depends on a
      random name, the time, a process that the recording does not contain, ...) is not a test of anything, and the honest figure is "recorded and reproduced".
"""
import argparse
import json
import re
import sys
from pathlib import Path

TIME = re.compile(r"[0-9]+\.[0-9]+(?:e-[0-9]+)? s|[0-9]+ ms")


def mask_times(text):
    text = re.sub(r"\(\d{4,} times\)", "(MANY times)", text)       # how deep a runaway recursion comes depends on the environment (replay_native.yus masks it too)
    return "\n".join(TIME.sub("<TIME>", line) if (" s" in line or " ms" in line) and len(line) < 20000 else line for line in text.split("\n"))


def dump(path, data):
    if isinstance(data.get("methods"), dict):
        data["methods"].pop("?", None)  # a step run outside any test method (setUpClass): no method to count
    Path(path).write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")


TMPDIR = __import__("os").environ.get("YUMI_DEV_TMP", "/tmp/yumiscript-dev")


def bare_tmp(text):
    """the temporary directory itself (a program that prints TMPDIR) is `{TMP}`; the scratch directories below it were normalised by the recorder"""
    return text.replace(TMPDIR, "{TMP}")


def mark_in_repo(data):
    """a program that imports by a relative path (`import "../selfhost/..."`) was written by the test next to the sources of the checkout: the replay builds it where it wrote it"""
    for p in data["programs"].values():
        if "files" in p and any(re.search(r'import\s+"\.\./', t) for t in p["files"].values()):
            p["in_repo"] = True


def prune(data):
    used_blobs = {op["blob"] for s in data["sessions"] for st in s["steps"] for op in st["setup"] if "blob" in op}
    data["blobs"] = {k: v for k, v in data["blobs"].items() if k in used_blobs}
    used = {k for s in data["sessions"] for k in s["tools"] if k.startswith("@")} | {st["build"] for s in data["sessions"] for st in s["steps"] if "build" in st}
    data["programs"] = {k: v for k, v in data["programs"].items() if k in used}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--replay-log")
    parser.add_argument("--from", dest="source")
    parser.add_argument("inputs", nargs="+")
    options = parser.parse_args()
    out = Path(options.outdir)
    out.mkdir(parents=True, exist_ok=True)
    log = Path(options.replay_log).read_text(encoding="utf-8") if options.replay_log else None
    bad = {}
    if log:
        for m in re.finditer(r"^(?:FAIL|ERROR): (\S+:s\d+) \[[^\n]*\]\n-+\n(.*?)\n\n", log, re.S | re.M):
            bad[m.group(1)] = m.group(2).strip().splitlines()[-1][:300] if m.group(2).strip() else ""
    total = [0, 0, 0, 0]
    for name in options.inputs:
        stem = Path(name).stem
        data = json.loads(Path(options.source + "/" + stem + ".json" if options.source else name).read_text(encoding="utf-8").replace("\\u2063", ""))
        data.setdefault("excluded", [])
        keep = []
        data["examples"] = []
        for s in data["sessions"]:
            dump_ir = [st["build"] for st in s["steps"] if "build" in st and "--dump-ir" in data["programs"].get(st["build"], {}).get("flags", [])]
            if log is None and dump_ir:
                for t in s["tests"]:
                    data["methods"][t]["status"] = "partial"
                    data["methods"][t]["notes"] = data["methods"][t]["notes"] + ["asks the Python-hosted driver for its IR text (--dump-ir): the compiler of the tree has no such option"]
            if log is None and any(data["methods"][t]["status"] != "replayed" for t in s["tests"]):
                # a session of a method that stays partial is not part of the evidence (an external tool such as strace, a limit set in the child, a recording that stopped)
                data["excluded"].append({"tests": s["tests"], "steps": len(s["steps"]), "reason": "; ".join(data["methods"][s["tests"][0]]["notes"])})
                for t in s["tests"]:
                    data["methods"][t].pop("session", None)
            elif log is None:
                if stem == "test_native_sqlite":
                    s["needs"] = ["sqlite3"]
                for step in s["steps"]:
                    step["stdout"], step["stderr"] = bare_tmp(mask_times(step["stdout"])), bare_tmp(mask_times(step["stderr"]))
                    step["argv"] = [bare_tmp(a) for a in step["argv"]]
                    step["env"] = {k: bare_tmp(v) for k, v in step["env"].items()}
                    if step["stdin"] is not None:
                        step["stdin"] = bare_tmp(step["stdin"])
                keep.append(s)
            elif "%s:%s" % (stem, s["id"]) in bad:
                reason = bad["%s:%s" % (stem, s["id"])]
                data["excluded"].append({"tests": s["tests"], "steps": len(s["steps"]), "reason": reason})
                for t in s["tests"]:
                    m = data["methods"].get(t)
                    if m:
                        m["status"] = "partial"
                        m["notes"] = m["notes"] + ["the replay does not reproduce it: " + reason]
                        m.pop("session", None)
            else:
                keep.append(s)
        data["sessions"] = keep
        mark_in_repo(data)
        if log is None:
            for k, b in data["blobs"].items():
                if "t" in b:
                    b["t"] = bare_tmp(b["t"])
        prune(data)
        if keep or data["excluded"]:
            dump(out / (stem + ".json"), data)
        total[0] += len(keep)
        total[1] += sum(len(s["steps"]) for s in keep)
        total[2] += len(data["excluded"])
        total[3] += sum(1 for m in data["methods"].values() if m["status"] == "replayed")
    print("manifests in %s: %d sessions, %d steps, %d excluded, %d methods replayed" % (out, total[0], total[1], total[2], total[3]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
