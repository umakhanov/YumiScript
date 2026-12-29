#!/usr/bin/env python3
"""A work queue for the recorders (devtools: used only to TAKE recordings, never shipped).  G.3.

usage: run_queue.py --family cli|vm|prog --ids FILE --name NAME [--workers 12] [--chunk 6] [--timeout 2400] [--rust-native]

--rust-native (family prog only) passes --rust-native to record_programs.py (the calls of the Rust reference are mapped to the native tools, see its header).

Splits the method ids of FILE (one id per word) into chunks of at most --chunk methods of one module, runs `record_clis.py` / `record_vmruns.py` on each chunk in its own
temporary directory, --workers at a time, and hands the next chunk to a worker as soon as it is free.  A chunk that does not end within --timeout seconds is killed (its
process group; only the processes this queue started) and its methods are reported as `timeout` - the others go on.  The state of every chunk (pending / running / recorded /
failed / timeout) is saved to $YUMI_DEV_QUEUE/NAME/state.json after each change; chunks already `recorded` are not run again when the queue is started again.
When the queue is empty the recordings are merged into tests/manifests/{cliruns,vmruns}/NAME/ and tests/g2_programs/test_{cliruns,vmruns}_NAME_<module>.yus are generated.
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "devtools"))
STATE_ROOT = Path(__import__("os").environ.get("YUMI_DEV_QUEUE", "/tmp/yumiscript-dev/queue"))


def chunks_of(ids, size):
    by_module = OrderedDict()
    for method in ids:
        by_module.setdefault(method.split(".")[0], []).append(method)
    out = []
    for module, methods in by_module.items():
        for i in range(0, len(methods), size):
            out.append(methods[i:i + size])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", choices=("cli", "vm", "prog"), required=True)
    ap.add_argument("--ids", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--chunk", type=int, default=6)
    ap.add_argument("--timeout", type=int, default=2400)
    ap.add_argument("--merge-only", action="store_true")
    ap.add_argument("--rust-native", action="store_true")
    args = ap.parse_args()
    ids = Path(args.ids).read_text().split()
    work = STATE_ROOT / args.name
    work.mkdir(parents=True, exist_ok=True)
    state_file = work / "state.json"
    chunks = chunks_of(ids, args.chunk)
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    for number, methods in enumerate(chunks):
        key = "c%03d" % number
        if key not in state or state[key]["methods"] != methods:
            state[key] = {"status": "pending", "methods": methods}
        elif state[key]["status"] in ("running", "failed"):
            state[key]["status"] = "pending"
    lock = threading.Lock()
    script = ROOT / "devtools" / {"cli": "record_clis.py", "vm": "record_vmruns.py", "prog": "record_programs.py"}[args.family]

    def save():
        state_file.write_text(json.dumps(state, indent=1))

    def run_chunk(key):
        with lock:
            state[key]["status"] = "running"
            save()
        out = work / key
        tmp = work / ("tmp_" + key)
        shutil.rmtree(out, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        env = dict(os.environ, TMPDIR=str(tmp))
        log = open(work / (key + ".log"), "w")
        extra = ["--rust-native"] if args.rust_native and args.family == "prog" else []
        proc = subprocess.Popen([sys.executable, str(script), "-o", str(out)] + extra + state[key]["methods"], cwd=ROOT / "tests", env=env, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)
        started = time.time()
        status = None
        while status is None:
            try:
                proc.wait(timeout=5)
                status = "recorded" if proc.returncode == 0 else "failed"
            except subprocess.TimeoutExpired:
                if time.time() - started > args.timeout:
                    os.killpg(proc.pid, signal.SIGKILL)       # the group of the process this queue started
                    proc.wait()
                    status = "timeout"
        shutil.rmtree(tmp, ignore_errors=True)
        with lock:
            state[key]["status"] = status
            state[key]["seconds"] = int(time.time() - started)
            save()

    if not args.merge_only:
        pending = [k for k in sorted(state) if state[k]["status"] == "pending"]
        save()
        queue = list(pending)
        threads = []

        def worker():
            while True:
                with lock:
                    if not queue:
                        return
                    key = queue.pop(0)
                run_chunk(key)
        for _ in range(min(args.workers, len(queue))):
            t = threading.Thread(target=worker)
            t.start()
            threads.append(t)
        for t in threads:
            t.join()
    merge(args, state, work)


def merge(args, state, work):
    family_dir = {"cli": "cliruns", "vm": "vmruns", "prog": "progruns"}[args.family]
    out = ROOT / "tests" / "manifests" / family_dir / args.name
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.json"):
        old.unlink()
    notes = {}
    methods = []
    for key in sorted(state):
        chunk = work / key
        if state[key]["status"] != "recorded" or not (chunk / "_notes.json").exists():
            for m in state[key]["methods"]:
                notes[m] = ["the recording of its chunk ended as " + state[key]["status"]]
            continue
        for f in chunk.glob("test_*.json"):
            shutil.copy(f, out / f.name)
            methods.append(json.loads(f.read_text(encoding="utf-8"))["method"])
        notes.update(json.loads((chunk / "_notes.json").read_text())["not_replayable"])
    (out / "_notes.json").write_text(json.dumps({"schema": 1, "not_replayable": notes}, ensure_ascii=True, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    module = __import__({"cli": "record_clis", "vm": "record_vmruns", "prog": "record_programs"}[args.family])
    by_module = {}
    for m in sorted(methods):
        by_module.setdefault(m.split(".")[0], []).append(m)
    for mod, ms in by_module.items():
        module.generate(ROOT / "tests" / "g2_programs" / ("test_%s_%s_%s.yus" % (family_dir, args.name, mod[5:])), out, ms)
    print("merged", len(methods), "methods;", len(notes), "not replayable;", {s: sum(1 for v in state.values() if v["status"] == s) for s in ("recorded", "failed", "timeout")})


if __name__ == "__main__":
    main()
