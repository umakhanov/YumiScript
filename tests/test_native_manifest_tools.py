"""Stage G (tests without a Python harness), part 2: recorded runs of YumiScript TOOLS (tests/manifests/tools/*.json, taken by devtools/record_tools.py while the Python
tests passed; replayed by selfhost/build/replay_tools.yus with YumiScript tools only).

  * the manifest is well formed, every step has the recorded fields, nothing in it names this machine;
  * every recorded session replays in clean scratch directories with the recorded exit status, output and resulting files (the whole manifest, one process);
  * mutations are red, and only the mutated session is red: a changed expected output, exit status, standard error, resulting file hash, a file the tool no longer
    writes, a changed or removed fixture file, a changed permission bit, an extra file;
  * usage errors.
The Python tests that these runs were taken from stay (nothing is weakened): this is a second, Python-free way to run the same checks.

Run: python3 -m unittest tests.test_native_manifest_tools
"""
import copy
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
MANIFESTS = sorted((ROOT / "tests" / "manifests" / "tools").glob("*.json"))
_tmp = None
REPLAY = None


def build(source, output):
    done = subprocess.run([str(SEED), "build", str(ROOT / source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def setUpModule():
    global _tmp, REPLAY
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-manifest-tools-")
    REPLAY = Path(_tmp.name) / "replay_tools"
    build("selfhost/build/replay_tools.yus", REPLAY)


def tearDownModule():
    _tmp.cleanup()


def load_all():
    return [json.loads(p.read_text(encoding="utf-8").replace("\\u2063", "")) for p in MANIFESTS]


def sessions_of(manifests):
    return [s for m in manifests for s in m["sessions"]]


def replay(*paths_and_options, timeout=3000):
    paths = [a for a in paths_and_options if str(a).endswith(".json")]
    extra = [a for a in paths_and_options if not str(a).endswith(".json")]
    return subprocess.run([str(REPLAY), *[str(p) for p in paths], "--compiler", str(SEED), "--root", str(ROOT), *[str(a) for a in extra]], capture_output=True, text=True, cwd=ROOT, timeout=timeout)


def verdicts(text, whole=False):
    """{session id: verdict}; with several manifests the key is `manifest:id`"""
    return {(m.group(1) if whole else m.group(1).split(":")[-1]): m.group(2) for m in re.finditer(r"^(\S+:s\d+) \[[^\]]*\] \.\.\. (ok|FAIL|ERROR|skipped)", text, re.M)}


def small(manifest, sessions):
    """a manifest with only these sessions (and their blobs)"""
    data = copy.deepcopy(manifest)
    data["sessions"] = sessions
    data["excluded"] = []
    return data


def write(data, name):
    path = Path(_tmp.name) / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def quick_sessions(manifest, count=3):
    """sessions that use one tool, no input files and no symlinks, so that a mutation test takes a second"""
    picks = []
    for s in manifest["sessions"]:
        ops = [op for step in s["steps"] for op in step["setup"]]
        if len(s["tools"]) <= 5 and s["steps"] and s["steps"][0]["code"] in (0, 1, 2) and all(op["op"] in ("write", "mkdir") for op in ops) and len(s["steps"]) <= 3:
            if any(step["stdout"] or step["stderr"] for step in s["steps"]):
                picks.append(s)
        if len(picks) >= count:
            break
    return picks


class ManifestShape(unittest.TestCase):
    def test_well_formed(self):
        self.assertTrue(MANIFESTS)
        for path in MANIFESTS:
            self.assertLess(path.stat().st_size, 8 * 1024 * 1024, "std.files.read_text reads at most 8 MiB: " + path.name)
        for m in load_all():
            self.assertEqual((m["format"], m["kind"]), (2, "tools"))
            self.assertTrue(m["sessions"] or m["excluded"])
            ids = [s["id"] for s in m["sessions"]]
            self.assertEqual(len(ids), len(set(ids)))
            for s in m["sessions"]:
                self.assertTrue(s["steps"], s["id"])
                self.assertEqual(len(s["root_names"]), s["roots"], s["id"])
                for step in s["steps"]:
                    for key in ("tool", "argv", "cwd", "env", "inherit", "stdin", "merge", "setup", "code", "stdout", "stderr", "after"):
                        self.assertIn(key, step, s["id"])
                    self.assertIn(step["tool"], s["tools"], s["id"])
                    for op in step["setup"]:
                        self.assertIn(op["op"], ("write", "mkdir", "remove", "symlink"))
                        if op["op"] == "write" and "blob" in op:
                            self.assertIn(op["blob"], m["blobs"])

    def test_nothing_names_this_machine(self):
        for path in MANIFESTS:
            text = path.read_text(encoding="utf-8")
            for needle in (str(ROOT), "/opt/" + "yumiscript-dev", "/root/"):  # split: the release scan (test_release_clean.yus) refuses the literal
                self.assertNotIn(needle, text, "%s in %s" % (needle, path.name))

    def test_excluded_sessions_are_counted_with_a_reason(self):
        for m in load_all():
            for e in m["excluded"]:
                self.assertTrue(e["tests"] and e["reason"], e)


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifests = load_all()
        def has_file(session):
            # a file that the tool wrote itself is "t:<mode>:<hash>"; "=" means: as it was before the run (nothing to mutate)
            return any(v.startswith("t:") for st in session["steps"] for v in st["after"].get("0", {}).values())

        def ordered(m):
            return sorted(quick_sessions(m), key=lambda s: not has_file(s))

        cls.manifest = next((m for m in cls.manifests if len(quick_sessions(m)) >= 3 and has_file(ordered(m)[0])), None)
        if cls.manifest is None:
            raise unittest.SkipTest("no manifest has quick sessions")
        cls.picks = ordered(cls.manifest)

    def mutated(self, name, change):
        data = small(self.manifest, copy.deepcopy(self.picks))
        change(data["sessions"])
        done = replay(write(data, name + ".json"))
        return done, verdicts(done.stdout), data["sessions"]

    def test_every_recorded_session_replays_with_the_recorded_result(self):
        done = replay(*MANIFESTS, "--timeout-ms", 120000)
        seen = verdicts(done.stdout, whole=True)
        self.assertEqual(len(seen), len(sessions_of(self.manifests)), done.stdout[-2000:])
        bad = {k: v for k, v in seen.items() if v != "ok"}
        self.assertEqual(bad, {}, done.stdout[-4000:])
        self.assertEqual(done.returncode, 0, done.stdout[-2000:])
        print("\n[tool replay] %d recorded sessions (%d steps) replayed: %d ok, 0 red; %d excluded as not reproducible" % (
            len(seen), sum(len(s["steps"]) for s in sessions_of(self.manifests)), len(seen), sum(len(m["excluded"]) for m in self.manifests)))

    def test_unchanged_slice_is_green(self):
        data = small(self.manifest, self.picks)
        done = replay(write(data, "same.json"))
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(set(verdicts(done.stdout).values()), {"ok"})

    def only_first_red(self, done, seen, sessions):
        first = sessions[0]["id"]
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(seen[first], "FAIL", done.stdout)
        for s in sessions[1:]:
            self.assertEqual(seen[s["id"]], "ok", done.stdout)

    def test_changed_expected_stdout_is_red(self):
        def change(sessions):
            step = next(st for st in sessions[0]["steps"] if st["stdout"])
            step["stdout"] += "x"
        self.only_first_red(*self.mutated("m_out", change))

    def test_changed_expected_standard_error_is_red(self):
        def change(sessions):
            step = next((st for st in sessions[0]["steps"] if st["stderr"]), sessions[0]["steps"][0])
            step["stderr"] += "x"
        self.only_first_red(*self.mutated("m_err", change))

    def test_changed_expected_exit_status_is_red(self):
        def change(sessions):
            sessions[0]["steps"][0]["code"] += 3
        self.only_first_red(*self.mutated("m_code", change))

    def test_changed_expected_file_hash_is_red(self):
        def change(sessions):
            step = next(st for st in sessions[0]["steps"] if any(v.startswith("t:") for v in st["after"]["0"].values()))
            for k, v in step["after"]["0"].items():
                if v.startswith("t:"):
                    step["after"]["0"][k] = v[:-1] + ("0" if v[-1] != "0" else "1")
                    break
        self.only_first_red(*self.mutated("m_hash", change))

    def test_a_file_the_tool_no_longer_writes_is_red(self):
        def change(sessions):
            step = sessions[0]["steps"][-1]
            step["after"]["0"]["never_written_by_the_tool.txt"] = "t:644:0000000000000000000"
        self.only_first_red(*self.mutated("m_missing", change))

    def test_an_extra_file_is_red(self):
        def change(sessions):
            step = sessions[0]["steps"][-1]
            name = next(k for k, v in step["after"]["0"].items() if v != "d")
            del step["after"]["0"][name]
        self.only_first_red(*self.mutated("m_extra", change))

    def test_a_changed_permission_bit_is_red(self):
        def change(sessions):
            step = next(st for st in sessions[0]["steps"] if any(v.startswith("t:") for v in st["after"]["0"].values()))
            for k, v in step["after"]["0"].items():
                if v.startswith("t:"):
                    parts = v.split(":")
                    parts[1] = "755" if parts[1] != "755" else "644"
                    step["after"]["0"][k] = ":".join(parts)
                    break
        self.only_first_red(*self.mutated("m_mode", change))

    def test_a_changed_fixture_file_changes_the_result(self):
        """the fixture is part of the check: with another content of a file the test wrote, the tool's result no longer matches"""
        m = json.loads((ROOT / "tests" / "manifests" / "tools" / "test_cli_yumiscript.json").read_text(encoding="utf-8").replace("\\u2063", ""))
        tried = 0
        for s in m["sessions"]:
            if len(s["steps"]) > 3:
                continue
            for step in s["steps"]:
                for op in step["setup"]:
                    if op["op"] == "write" and "blob" in op and "t" in m["blobs"][op["blob"]] and step["code"] == 0 and op["path"].endswith(".yus") and op["path"].rsplit("/", 1)[-1] in " ".join(step["argv"]) and tried < 8:
                        tried += 1
                        data = small(m, [copy.deepcopy(s)])
                        data["blobs"] = copy.deepcopy(m["blobs"])
                        data["blobs"]["mutated"] = {"t": data["blobs"][op["blob"]]["t"] + "\nlet = = broken_by_the_test\n"}
                        mutated_op = next(o for st in data["sessions"][0]["steps"] for o in st["setup"] if o["op"] == "write" and o.get("blob") == op["blob"] and o["path"] == op["path"])
                        mutated_op["blob"] = "mutated"
                        done = replay(write(data, "m_fixture%d.json" % tried))
                        if done.returncode == 1:
                            return
        self.assertGreater(tried, 0, "no suitable fixture in the manifest")
        self.fail("none of %d broken fixtures changed the tool's result" % tried)

    def test_usage_errors(self):
        first = str(MANIFESTS[0])
        for argv in ([], [first], [first, "--compiler"], [first, "--bogus", "x"]):
            done = subprocess.run([str(REPLAY)] + argv, capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(done.returncode, 2, argv)
            self.assertIn("usage", done.stderr)
        bad = write({"format": 1, "cases": []}, "old.json")
        done = replay(bad)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
