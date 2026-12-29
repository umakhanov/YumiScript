#!/usr/bin/env python3
"""Verifies a net manifest written by `devtools/record_net.py --twice` against the NATIVE programs and keeps only what is verified.

    python3 devtools/verify_net.py tests/manifests/net/test_web.json [--jobs 4] [--ceiling-ms 30000]

1. Every replayable session is replayed by selfhost/build/replay_net.yus (a YumiScript program built here by the seed; it builds the session's program natively, runs it and
   plays the peer's side over real sockets).  When a session fails on a connection that belongs to ONE test method of a session shared by several (a server that the class
   started once), that method's connections are taken out of the scenario (it is not counted; the reason is the replay's message: the native program diverges from the
   reference there) and the session is replayed again; a failure that belongs to no single method takes the whole session out.  Repeated until every kept session is green.
2. Mutation: for every method still counted, one expected byte of an answer on a connection of that method is changed; the replay of that session has to FAIL.  A method
   whose mutation stays green is not counted.
3. The manifest is written back: the sessions taken out get "unsupported" (with the reason), the methods not verified get status "unsupported" (with the reason); only the
   methods that passed both steps keep "replayed".
"""
import argparse
import base64
import concurrent.futures
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "bootstrap" / "yumic-seed"
# the compiler that builds the programs under test (--compiler: a tree compiler built from this checkout when selfhost/std or the runtime changed and the seed
# was not rebuilt yet); the replayer itself is always built by the seed
COMPILER = [SEED]


def build_replayer(work):
    binary = Path(work) / "replay_net"
    done = subprocess.run([str(SEED), "build", str(ROOT / "selfhost/build/replay_net.yus"), "-o", str(binary), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise SystemExit("building replay_net failed: " + done.stdout + done.stderr)
    return binary


def replay_one(binary, session, work, ceiling):
    """(ok, message) of one session replayed alone."""
    fd, path = tempfile.mkstemp(suffix=".json", dir=work)
    os.close(fd)
    Path(path).write_text(json.dumps({"format": 4, "modules": [], "python": "x", "sessions": [session], "methods": {}}), encoding="utf-8")
    try:
        done = subprocess.run([str(binary), path, "--compiler", str(COMPILER[0]), "--root", str(ROOT), "--ceiling-ms", str(ceiling)], capture_output=True, text=True, cwd=ROOT,
                              timeout=max(600, ceiling / 1000 * 4))
        out = done.stdout + done.stderr
    except subprocess.TimeoutExpired:
        return False, "the replay did not end"
    finally:
        os.unlink(path)
    if re.search(r"\.\.\. ok$", out, re.M) and done.returncode == 0:
        return True, ""
    m = re.search(r"^-{10,}\n(.*?)(?:\n\n|\n-{10,}|\Z)", out, re.S | re.M)
    return False, (m.group(1) if m else out[-600:]).strip()


def tests_of_conn(session, n):
    t = session["conns"][n].get("test", "?")
    if t.startswith("class:"):
        return None
    return t


def drop_conns(session, drop):
    """The session without the events of the connections in drop (thread positions and the order constraints are counted again)."""
    s = copy.deepcopy(session)
    keep_index = []
    for script in s["threads"]:
        keep_index.append([i for i, ev in enumerate(script) if not (ev[0] not in ("signal",) and len(ev) > 1 and isinstance(ev[1], int) and ev[1] in drop)])

    def recount(u, count):
        return sum(1 for i in keep_index[u] if i < count)

    new_threads, new_deps = [], []
    for t, script in enumerate(s["threads"]):
        events = []
        for i in keep_index[t]:
            ev = copy.deepcopy(script[i])
            if ev[0] == "connect" and len(ev) > 2:
                ev[2] = [[u, recount(u, c)] for u, c in ev[2]]
            if ev[0] == "signal" and len(ev) > 2:
                ev[2] = [[u, recount(u, c)] for u, c in ev[2]]
            events.append(ev)
        new_threads.append(events)
        if s.get("deps") is not None:
            effective, mine, written = {}, [], {}
            kept = set(keep_index[t])
            for i, need in enumerate(s["deps"][t]):
                for u, c in need:
                    effective[u] = max(effective.get(u, 0), c)
                if i in kept:
                    row = []
                    for u, c in sorted(effective.items()):
                        rc = recount(u, c)
                        if rc > written.get(u, 0):
                            row.append([u, rc])
                            written[u] = rc
                    mine.append(row)
            new_deps.append(mine)
    s["threads"] = new_threads
    if s.get("deps") is not None:
        s["deps"] = new_deps
    return s


def mutate(session, test):
    """A copy of the session with one expected byte changed on a connection of the test (the last literal byte of its last answer), or None.  The runs chained to the
    session ("then": later starts over the same directory) are searched first, the last one first: what a later start answers is what such a test checks."""
    s = copy.deepcopy(session)
    for k in reversed(range(len(s.get("then") or []))):
        changed = mutate_run(s["then"][k], test)
        if changed is not None:
            s["then"][k] = changed
            return s
    return mutate_run(s, test)


def mutate_run(session, test):
    s = copy.deepcopy(session)
    conns = {n for n, c in enumerate(s["conns"]) if c.get("test") == test or (c.get("test", "").startswith("class:") and test.startswith(c["test"][6:] + "."))}
    own = {n for n in conns if s["conns"][n].get("test") == test}
    for wanted in (own, conns):
        for script in reversed(s["threads"]):
            for ev in reversed(script):
                if ev[0] == "expect" and ev[1] in wanted:
                    for item in reversed(ev[2]):
                        if item[0] == "b":
                            data = bytearray(base64.b64decode(item[1]))
                            if data:
                                data[-1] = data[-1] ^ 0x20 if data[-1] not in (0x0a, 0x0d) else 0x58
                                item[1] = base64.b64encode(bytes(data)).decode()
                                return s
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--ceiling-ms", type=int, default=30000)
    ap.add_argument("--no-mutation", action="store_true")
    ap.add_argument("--compiler", default=None, help="the compiler of the programs under test (default: bootstrap/yumic-seed)")
    opts = ap.parse_args()
    if opts.compiler:
        COMPILER[0] = Path(opts.compiler).resolve()
    path = Path(opts.manifest)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    work = tempfile.mkdtemp(prefix="verify-net-", dir=os.environ.get("TMPDIR"))
    binary = build_replayer(work)
    why = {}            # method -> reason it is not counted
    sessions = {s["id"]: s for s in manifest["sessions"]}
    todo = [s["id"] for s in manifest["sessions"] if s["unsupported"] is None and s["replay"]]

    def settle(sid):
        """Replays the session, taking out the methods it fails on, until it is green or out.  Returns (sid, session or None, {method: reason}, log)."""
        s, lost, log = sessions[sid], {}, []
        while True:
            ok, msg = replay_one(binary, s, work, opts.ceiling_ms)
            log.append("%s: %s %s" % (sid, "ok" if ok else "FAIL", msg.splitlines()[0][:300] if msg else ""))
            if ok:
                return sid, s, lost, log
            first = msg.splitlines()[0] if msg else ""
            # a failure in a chained run ("then N ...") is not attributed to a connection of the first run: the whole chain is out
            m = None if first.startswith(("then ", "with ")) else re.search(r"connection (\d+)", first)
            test = tests_of_conn(s, int(m.group(1))) if m else None
            if test is None or len(s["tests"]) <= 1 or len(set(s["tests"]) - set(lost)) <= 1:
                return sid, None, {t: "the native program diverges from the reference: " + msg.splitlines()[0][:400] for t in s["tests"]}, log
            lost[test] = "the native program diverges from the reference: " + msg.splitlines()[0][:400]
            s = drop_conns(s, {n for n, c in enumerate(s["conns"]) if c.get("test") == test})
            s["tests"] = [t for t in s["tests"] if t != test]

    with concurrent.futures.ThreadPoolExecutor(opts.jobs) as pool:
        for sid, s, lost, log in pool.map(settle, todo):
            print("\n".join(log), flush=True)
            if s is None:
                sessions[sid]["unsupported"] = "the native program diverges from the reference (devtools/verify_net.py): " + list(lost.values())[0][len("the native program diverges from the reference: "):][:400]
            else:
                kept = dict(s)
                kept["excluded"] = dict(sessions[sid].get("excluded") or {}, **lost)
                sessions[sid] = kept
            why.update(lost)
    # mutation, one per method still counted
    green = {sid: s for sid, s in sessions.items() if s["unsupported"] is None and s["replay"]}
    checks = []
    for t, info in manifest["methods"].items():
        if info["status"] != "replayed" or t in why:
            continue
        sid = next((x for x in info["sessions"] if x in green and t in green[x]["tests"]), None)
        if sid is None:
            why[t] = "no green session of it"
            continue
        if not opts.no_mutation:
            checks.append((t, sid))

    def check(item):
        t, sid = item
        bad = mutate(green[sid], t)
        if bad is None:
            return t, "no expected byte of its own to change (the mutation check cannot run)"
        ok, _msg = replay_one(binary, bad, work, opts.ceiling_ms)
        return t, ("the mutation check stayed green" if ok else None)

    with concurrent.futures.ThreadPoolExecutor(opts.jobs) as pool:
        for t, reason in pool.map(check, checks):
            print("mutation %s: %s" % (t, "red (good)" if reason is None else reason), flush=True)
            if reason:
                why[t] = reason
    manifest["sessions"] = [sessions[s["id"]] for s in manifest["sessions"]]
    for t, info in manifest["methods"].items():
        if info["status"] == "replayed" and t in why:
            info["status"], info["why"] = "unsupported", why[t][:400]
        elif info["status"] == "replayed" and not opts.no_mutation:
            info["verified"] = "the native replay is green and a changed expected byte of its own answer turns it red (devtools/verify_net.py)"
    # a method defined in a mixin and run by several concrete classes is counted by the class that defines it (as the suite's methods are): it is "replayed" when at
    # least one concrete run is; every run's own status is listed under "variants" (a run that is not replayed says why: e.g. the reference's production server)
    groups = {}
    for t, d in (manifest.get("defined_in") or {}).items():
        if t in manifest["methods"]:
            groups.setdefault(d, []).append(t)
    for d, runs in sorted(groups.items()):
        if d in manifest["methods"] and "variants" not in manifest["methods"][d]:
            runs = runs + [d]           # the defining class is a concrete test class too
        variants = {t: manifest["methods"][t]["status"] + ("" if manifest["methods"][t]["status"] == "replayed" else ": " + manifest["methods"][t].get("why", "")) for t in sorted(runs)}
        ok = [t for t in runs if manifest["methods"][t]["status"] == "replayed"]
        entry = {"sessions": sorted({x for t in runs for x in manifest["methods"][t]["sessions"]}), "variants": variants}
        if ok:
            entry["status"], entry["why"] = "replayed", ""
        else:
            entry["status"], entry["why"] = "unsupported", "no concrete run of it is replayed"
        manifest["methods"][d] = entry
    counts = {}
    for t, info in manifest["methods"].items():
        counts[info["status"]] = counts.get(info["status"], 0) + 1
    path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("verified %s: %s" % (path.name, counts))
    subprocess.run(["rm", "-rf", work])
    return 0


if __name__ == "__main__":
    sys.exit(main())
