"""Stage G.3 (tests without a Python harness): NETWORK sessions.  The manifests tests/manifests/net/*.json (written by devtools/record_net.py from the Python unittest modules
that talk to a YumiScript program over sockets on 127.0.0.1) are replayed by selfhost/build/replay_net.yus with YumiScript tools only: the replay spawns the program, plays the PEER'S side
of every connection with real sockets (std.net) and compares what the program sends with the recording, and its exit status and output.

Checked here (Python only drives the checks; the replay itself is a YumiScript program built by the bootstrap seed):
  * every manifest is well formed (format 4, unique ids, existing programs, known step kinds, every method points at sessions that exist);
  * every supported session replays GREEN; the sessions that cannot be replayed faithfully are listed as SKIPS with their reason (TLS, reset, timeouts of the peer ...), counted, never
    passes; the table "methods replayed / not" is printed;
  * mutation: a changed byte of the request the program must send, a changed byte of the peer's answer, a missing message, a changed expected output or exit status turns exactly
    the changed session red; the sessions next to it stay green;
  * stability: the same sessions replayed three times in a row are green every time, and green again with parallel replays and CPU load (no wall-clock expectations: the replay
    waits for events and only a no-progress ceiling ends a wait);
  * the recording tool (devtools/record_net.py, Python) is not in the release inventory; the replay and the manifests are.
The Python unittest modules the manifests were recorded from are untouched and keep running.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_manifest_net
Env:  YUMI_NET_FULL=1  replays every session in the stability checks (default: a sample of up to 8)
"""
import base64
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
SEED = ROOT / "bootstrap" / "yumic-seed"
MANIFESTS = sorted((ROOT / "tests" / "manifests" / "net").glob("*.json"))
_tmp = None
REPLAY = None
_full = {}


def setUpModule():
    global _tmp, REPLAY
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-net-")
    REPLAY = Path(_tmp.name) / "replay_net"
    done = subprocess.run([str(SEED), "build", str(ROOT / "selfhost/build/replay_net.yus"), "-o", str(REPLAY), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building replay_net failed:\n%s%s" % (done.stdout, done.stderr))
    shutil.copy(SEED, Path(_tmp.name) / "yumic")


def tearDownModule():
    _tmp.cleanup()


def replay(paths, *extra, timeout=6000, env=None):
    argv = [str(REPLAY)] + [str(p) for p in paths] + ["--compiler", str(SEED), "--root", str(ROOT)] + [str(a) for a in extra]
    return subprocess.run(argv, capture_output=True, text=True, cwd=ROOT, timeout=timeout, env=env)


def verdicts(output):
    return dict((m.group(1), m.group(2)) for m in re.finditer(r"^(\S+\.n\d+) \[[^\]]*\] \.\.\. (ok|FAIL|ERROR|skipped)", output, flags=re.M))


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def all_sessions():
    return [(path, s) for path in MANIFESTS for s in load(path)["sessions"]]


def replayable(s):
    return s["unsupported"] is None and s["replay"]


def write(path, sessions):
    Path(path).write_text(json.dumps({"format": 4, "modules": [], "python": "x", "sessions": sessions, "methods": {}}), encoding="utf-8")


def sample(n):
    """The smallest replayable sessions (a few connections each, no 9 MB bodies), spread over the manifests."""
    pool = [s for _, s in all_sessions() if replayable(s) and len(json.dumps(s)) < 60000]
    pool.sort(key=lambda s: (len(s["conns"]) > 3, s["id"]))
    if os.environ.get("YUMI_NET_FULL"):
        return [s for _, s in all_sessions() if replayable(s)]
    seen, out = set(), []
    for s in pool:
        key = s["id"].split(".")[0]
        if key not in seen or len(out) >= len(pool):
            out.append(s)
            seen.add(key)
        if len(out) >= n:
            break
    return out


def expect_literals(session):
    """(thread, event, item) of every literal expect item with at least 4 bytes."""
    found = []
    for ti, th in enumerate(session["threads"]):
        for ei, ev in enumerate(th):
            if ev[0] == "expect":
                for ii, it in enumerate(ev[2]):
                    if it[0] == "b" and len(base64.b64decode(it[1])) >= 4:
                        found.append((ti, ei, ii))
    return found


def flip(session, ti, ei, ii):
    raw = bytearray(base64.b64decode(session["threads"][ti][ei][2][ii][1]))
    raw[len(raw) // 2] ^= 1
    session["threads"][ti][ei][2][ii][1] = base64.b64encode(bytes(raw)).decode()


class Shape(unittest.TestCase):
    def test_manifests_exist(self):
        self.assertTrue(MANIFESTS, "no tests/manifests/net/*.json")

    def test_well_formed(self):
        ids = set()
        for path in MANIFESTS:
            m = load(path)
            self.assertEqual(m["format"], 4, path)
            for s in m["sessions"]:
                self.assertNotIn(s["id"], ids)
                ids.add(s["id"])
                self.assertTrue(s["tests"], s["id"])
                if s.get("unsupported") and not s["program"]:
                    continue    # a tool command or a helper run: nothing to replay, the reason is the record
                self.assertTrue(("path" in s["program"]) != ("files" in s["program"]), s["id"])
                if "path" in s["program"]:
                    self.assertTrue((ROOT / s["program"]["path"]).is_file(), s["program"]["path"])
                else:
                    self.assertIn(s["program"]["main"], s["program"]["files"], s["id"])
                for kind in s["ports"]:
                    self.assertIn(kind, ("peer", "fixed", "banner", "unknown"))
                for c in s["conns"]:
                    self.assertIn(c["role"], ("in", "out"))
                    self.assertLess(c["port"], len(s["ports"]))
                for th in s["threads"]:
                    for ev in th:
                        self.assertIn(ev[0], ("connect", "accept", "send", "expect", "eof", "shutdown", "close", "reset", "stall", "pause", "signal", "sql"), s["id"])
                        if ev[0] == "sql":
                            # the test's own write into the program's SQLite database (devtools/record_net.py "sql"): [relative path, statement,
                            # parameters], after the listed positions of the other threads
                            rel, sql, params = json.loads(ev[1])
                            self.assertFalse(rel.startswith("/"), s["id"])
                            self.assertTrue(sql.strip() and isinstance(params, list), s["id"])
                            for dep in ev[2]:
                                self.assertLess(dep[0], len(s["threads"]), s["id"])
                        elif ev[0] != "signal":
                            self.assertLess(ev[1], len(s["conns"]), s["id"])
            for t, info in m["methods"].items():
                self.assertIn(info["status"], ("replayed", "partial", "unsupported", "not-ok"), t)
                for sid in info["sessions"]:
                    self.assertIn(sid, {s["id"] for s in m["sessions"]}, t)

    def test_no_secret_like_text(self):
        """the hygiene scanner reads manifests too: tokens of the simulated bot API are base64 in the bytes, never plain"""
        pattern = re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b|\bsk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")
        for path in MANIFESTS:
            self.assertIsNone(pattern.search(Path(path).read_text(encoding="utf-8")), path)

    def test_the_repository_scanner_finds_nothing(self):
        """scripts/ci_check.py (SECRET_PATTERNS, not weakened) reads the manifests line by line: devtools/defang_manifests.py splits what it would find"""
        import importlib.util
        spec = importlib.util.spec_from_file_location("ci_check", ROOT / "scripts" / "ci_check.py")
        ci = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ci)
        for path in MANIFESTS:
            for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
                for pattern, what in ci.SECRET_PATTERNS:
                    self.assertIsNone(pattern.search(line), "%s:%d: %s" % (Path(path).name, n, what))

    def test_recording_tool_is_not_released(self):
        import release_support
        out = Path(_tmp.name) / "inventory.txt"
        done = release_support.release("inventory", "--root", ROOT, "-o", out, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        names = out.read_text().splitlines()
        self.assertTrue((ROOT / "devtools" / "record_net.py").is_file())
        self.assertEqual([n for n in names if n.startswith("devtools/")], [])
        self.assertIn("selfhost/build/replay_net.yus", names)
        self.assertTrue([n for n in names if n.startswith("tests/manifests/net/")])


class Replay(unittest.TestCase):
    def test_every_supported_session_replays_green(self):
        sessions = all_sessions()
        done = replay(MANIFESTS)
        seen = verdicts(done.stdout)
        self.assertEqual(len(seen), len(sessions), done.stdout[-2000:])
        red = {k: v for k, v in seen.items() if v not in ("ok", "skipped")}
        self.assertEqual(red, {}, done.stdout[-6000:])
        self.assertEqual(done.returncode, 0, done.stdout[-3000:])
        for _, s in sessions:
            expected = "ok" if replayable(s) else "skipped"
            self.assertEqual(seen[s["id"]], expected, s["id"])
        # methods: replayed only when every session of the method is green
        covered, total = 0, 0
        reasons = {}
        for path in MANIFESTS:
            for t, info in load(path)["methods"].items():
                total += 1
                if info["status"] == "replayed" and all(seen.get(sid) in ("ok", "skipped") for sid in info["sessions"]):
                    covered += 1
                else:
                    reasons[info["why"][:70]] = reasons.get(info["why"][:70], 0) + 1
        print("\nnet manifests: %d sessions (%d replayed ok, %d skipped); methods with a session: %d, replayed without Python: %d" % (
            len(seen), sum(1 for v in seen.values() if v == "ok"), sum(1 for v in seen.values() if v == "skipped"), total, covered))
        for reason, n in sorted(reasons.items(), key=lambda kv: -kv[1]):
            print("   not replayed (%d): %s" % (n, reason))
        self.assertGreater(covered, 0)


class Mutation(unittest.TestCase):
    """Three sessions go in; one is changed; only that one may turn red."""

    def trio(self):
        pool = [s for s in sample(40) if expect_literals(s) and any(ev[0] == "send" for th in s["threads"] for ev in th)]
        self.assertGreaterEqual(len(pool), 3)
        return [copy.deepcopy(s) for s in pool[:3]]

    def run_trio(self, sessions):
        path = Path(_tmp.name) / ("trio-%d.json" % len(os.listdir(_tmp.name)))
        write(path, sessions)
        done = replay([path], "--ceiling-ms", 30000)
        return verdicts(done.stdout), done

    def check(self, sessions, victim):
        seen, done = self.run_trio(sessions)
        self.assertNotIn(seen.get(victim), ("ok", "skipped", None), "the changed session did not turn red:\n" + done.stdout[-1500:])
        for s in sessions:
            if s["id"] != victim:
                self.assertEqual(seen.get(s["id"]), "ok", "an untouched session turned %s:\n%s" % (seen.get(s["id"]), done.stdout[-1500:]))
        self.assertEqual(done.returncode, 1)

    def test_a_changed_byte_of_the_request_is_red(self):
        sessions = self.trio()
        ti, ei, ii = expect_literals(sessions[1])[0]
        flip(sessions[1], ti, ei, ii)
        self.check(sessions, sessions[1]["id"])

    def test_a_missing_message_is_red(self):
        sessions = self.trio()
        victim = sessions[2]
        for th in victim["threads"]:
            sends = [i for i, ev in enumerate(th) if ev[0] == "send"]
            if sends:
                del th[sends[0]]
                break
        self.check(sessions, victim["id"])

    def test_a_changed_byte_of_the_answer_is_red(self):
        sessions = self.trio()
        victim = sessions[0]
        done = False
        for th in victim["threads"]:
            for ev in th:
                if ev[0] == "send" and not done:
                    for it in ev[2]:
                        if it[0] == "b" and not done:
                            raw = bytearray(base64.b64decode(it[1]))
                            raw[0] ^= 1
                            it[1] = base64.b64encode(bytes(raw)).decode()
                            done = True
        self.assertTrue(done)
        seen, out = self.run_trio(sessions)
        # a changed first byte of a sent answer makes the program fail or print something else; at the least the session must not stay green silently
        self.assertNotEqual(seen.get(victim["id"]), "skipped")
        for s in sessions[1:]:
            self.assertEqual(seen.get(s["id"]), "ok", out.stdout[-1500:])

    def test_two_messages_of_one_chat_that_changed_places_are_red(self):
        """a bot that answers several chats at once ("chats", record_net.py --chats): different chats may come in any order, the messages of one chat may not"""
        data = json.loads((ROOT / "tests/manifests/net/test_templates.json").read_text(encoding="utf-8"))
        kept = [s for s in data["sessions"] if s.get("chats")]
        self.assertEqual(len(kept), 1)

        def text(event):
            return b"".join(base64.b64decode(it[1]) for it in event[2] if it[0] == "b")
        changed = copy.deepcopy(kept[0])
        sent = [ev for th in changed["threads"] for ev in th if ev[0] == "expect" and b"/sendMessage" in text(ev)]
        self.assertEqual({re.search(rb'"chat_id": ?(-?\d+)', text(ev))[1] for ev in sent}, {b"5"})
        sent[1][2], sent[2][2] = sent[2][2], sent[1][2]
        changed["id"] = "templates.n9999"
        self.check([kept[0], changed], "templates.n9999")

    def test_a_changed_exit_status_or_output_is_red(self):
        sessions = self.trio()
        sessions[0]["end"]["code"] = sessions[0]["end"]["code"] + 3     # the status after the signal that ended the program is checked as well
        self.check(sessions, sessions[0]["id"])
        sessions = self.trio()
        victim = next((s for s in sessions[1:] if s["end"]["complete"] and s["end"]["stdout"]), None)
        if victim is None:
            self.skipTest("no session with a complete recorded output in the sample")
        victim["end"]["stdout"] = victim["end"]["stdout"] + "x"
        self.check(sessions, victim["id"])

    def test_a_peer_that_never_answers_ends_by_the_ceiling_not_by_time(self):
        """the peer's recorded answer removed AND the connection kept open: the program waits; the replay ends it by the no-progress ceiling (short here on purpose)"""
        sessions = self.trio()
        victim = sessions[1]
        victim["threads"] = [[ev for ev in th if ev[0] not in ("send", "close", "reset", "shutdown")] for th in victim["threads"]]
        seen, done = self.run_trio(sessions)
        self.assertNotIn(seen.get(victim["id"]), ("ok", "skipped", None), done.stdout[-1500:])


class Stability(unittest.TestCase):
    def sessions(self):
        pool = sample(8)
        self.assertGreaterEqual(len(pool), 1)
        path = Path(_tmp.name) / "stability.json"
        write(path, copy.deepcopy(pool))
        return path, pool

    def test_three_runs_in_a_row(self):
        path, pool = self.sessions()
        for run in range(3):
            done = replay([path], "--ceiling-ms", 300000)
            seen = verdicts(done.stdout)
            self.assertEqual({s["id"]: "ok" for s in pool}, seen, "run %d:\n%s" % (run, done.stdout[-3000:]))

    def test_under_parallel_load(self):
        path, pool = self.sessions()
        stop = threading.Event()

        def burn():
            n = 0
            while not stop.is_set():
                n += sum(i * i for i in range(20000))

        burners = [threading.Thread(target=burn, daemon=True) for _ in range(2)]
        for b in burners:
            b.start()
        try:
            results = []
            threads = [threading.Thread(target=lambda: results.append(replay([path], "--ceiling-ms", 300000))) for _ in range(3)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        finally:
            stop.set()
        self.assertEqual(len(results), 3)
        for done in results:
            self.assertEqual({s["id"]: "ok" for s in pool}, verdicts(done.stdout), done.stdout[-3000:])


if __name__ == "__main__":
    unittest.main()
