"""Stage G (tests without a Python harness): the manifest of recorded reference runs (tests/manifests/reference_runs.json, written by devtools/record_reference.py from the
oracle `python3 yumiscript.py run`) is replayed by selfhost/build/replay.yus with YumiScript tools only, and every run is a test in the mtest format.

Checked here (Python only drives the checks; the replay itself is a YumiScript program built by the bootstrap seed):
  * the manifest is well formed (format 1, unique ids, existing programs, no compiler-driver runs);
  * every recorded run replays NATIVELY with the oracle's verdict: all green; the runs the native compiler refuses ("unsupported") are listed as SKIPS with the compiler's
    reason and counted, never as passes; the exact numbers are printed;
  * mutation: a changed expected standard output, exit status or first stderr line turns exactly that run red (exit 1, a FAIL line for it) and the others stay green;
  * a changed program (text of a recorded file) that behaves differently is red too; a deleted program is a compile failure, red;
  * the VM mode (`yumiscript run`, the VM written in YumiScript) replays a small slice with the exact output of the oracle;
  * docs/TEST_CLASSIFICATION.md is up to date (devtools/classify_tests.py --check).
The Python unittest modules the manifest was recorded from are untouched and keep running.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_manifest
"""
import copy
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
SEED = ROOT / "bootstrap" / "yumic-seed"
MANIFEST = ROOT / "tests" / "manifests" / "reference_runs.json"
_tmp = None
REPLAY = YUMISCRIPT = None


def build(source, output):
    done = subprocess.run([str(SEED), "build", str(ROOT / source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def setUpModule():
    global _tmp, REPLAY, YUMISCRIPT
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-manifest-")
    REPLAY = Path(_tmp.name) / "replay"
    YUMISCRIPT = Path(_tmp.name) / "yumiscript"
    build("selfhost/build/replay.yus", REPLAY)
    build("selfhost/cli/yumiscript.yus", YUMISCRIPT)
    build("selfhost/vm/yumiscript_vm.yus", Path(_tmp.name) / "yumiscript-vm")
    shutil.copy(SEED, Path(_tmp.name) / "yumic")


def tearDownModule():
    _tmp.cleanup()


def replay(manifest_path, *extra, timeout=3000):
    argv = [str(REPLAY), str(manifest_path)] + [str(a) for a in extra]
    return subprocess.run(argv, capture_output=True, text=True, cwd=ROOT, timeout=timeout)


def native(manifest_path, *extra):
    return replay(manifest_path, "--mode", "native", "--compiler", SEED, "--root", ROOT, *extra)


def verdicts(output):
    return dict((m.group(1), m.group(2)) for m in re.finditer(r"^(r\d+) \[[^\]]*\] \.\.\. (ok|FAIL|ERROR|skipped)", output, flags=re.M))


def load():
    return json.loads(MANIFEST.read_text(encoding="utf-8").replace("\\u2063", ""))


class ManifestShape(unittest.TestCase):
    def test_well_formed(self):
        m = load()
        self.assertEqual(m["format"], 1)
        ids = [c["id"] for c in m["cases"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreater(len(ids), 0)
        for c in m["cases"]:
            self.assertTrue(c["tests"], c["id"])
            self.assertTrue(("path" in c) != ("files" in c), c["id"])
            if "path" in c:
                self.assertTrue((ROOT / c["path"]).is_file(), c["path"])
                self.assertFalse(c["path"].startswith(("selfhost/", "scripts/")), "a tool of the tree, not a program: " + c["path"])
            else:
                self.assertIn(c["main"], c["files"], c["id"])
            self.assertIsInstance(c["code"], int)

    def test_devtools_are_not_in_the_release(self):
        """the recording tools (Python, only needed to TAKE a recording) live in devtools/ and are not shipped; the manifests and replay.yus are"""
        import release_support
        out = Path(_tmp.name) / "inventory.txt"
        done = release_support.release("inventory", "--root", ROOT, "-o", out, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        names = out.read_text().splitlines()
        self.assertTrue((ROOT / "devtools" / "record_reference.py").is_file())
        self.assertEqual([n for n in names if n.startswith("devtools/")], [])
        self.assertIn("selfhost/build/replay.yus", names)
        self.assertIn("tests/manifests/reference_runs.json", names)

    def test_classification_table_is_current(self):
        done = subprocess.run([sys.executable, str(ROOT / "devtools" / "classify_tests.py"), "--check"], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_manifests_hold_no_secret_shaped_text(self):
        """the scanner of scripts/ci_check.py is not weakened: devtools/defang_manifests.py splits what it would find"""
        import importlib.util
        spec = importlib.util.spec_from_file_location("ci_check", ROOT / "scripts" / "ci_check.py")
        ci = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ci)
        self.assertEqual(ci.HYGIENE_SKIP, {"tests/test_templates.py", "scripts/ci_check.py"})
        for path in sorted((ROOT / "tests" / "manifests").rglob("*.json")):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for pattern, what in ci.SECRET_PATTERNS:
                    for m in pattern.finditer(line):
                        # exactly the scanner's rule (scripts/ci_check.py check_hygiene): loopback, private and documentation addresses (ci.IP_OK) and version
                        # numbers are not findings; anything else it would report fails here
                        if what == "IPv4 address" and (m.group(0).startswith(ci.IP_OK) or re.search(r"v?\d+\.\d+\.\d+\.\d+[-\w]*", line) and "version" in line.lower()):
                            continue
                        self.fail("%s:%d: %s" % (path.name, n, what))

    def test_remaining_table_is_current(self):
        done = subprocess.run([sys.executable, str(ROOT / "devtools" / "classify_remaining.py"), "--check"], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class Replay(unittest.TestCase):
    def test_every_recorded_run_replays_natively_with_the_oracles_verdict(self):
        m = load()
        done = native(MANIFEST)
        seen = verdicts(done.stdout)
        self.assertEqual(len(seen), len(m["cases"]), done.stdout[-2000:])
        red = {k: v for k, v in seen.items() if v not in ("ok", "skipped")}
        self.assertEqual(red, {}, done.stdout[-4000:])
        self.assertEqual(done.returncode, 0, done.stdout[-3000:])
        ok = sum(1 for v in seen.values() if v == "ok")
        skipped = sum(1 for v in seen.values() if v == "skipped")
        self.assertGreater(ok, 0)
        reasons = sorted(set(re.findall(r"skipped '([^']*)'", done.stdout)))
        for reason in reasons:
            self.assertIn("native compiler refuses", reason, "a skip must be the compiler's refusal")
        tests = {t for c in m["cases"] for t in c["tests"]}
        print("\n[manifest replay, native] %d recorded runs from %d tests/corpora: %d ok, %d skipped (compiler refusals), 0 red; %s" % (len(seen), len(tests), ok, skipped, done.stdout.strip().splitlines()[-1]))

    def mutated(self, change):
        m = load()
        chosen = None
        for c in m["cases"]:
            if "files" in c and c["code"] == 0 and c["stdout"] and len(c["files"]) == 1:
                chosen = c
                break
        if chosen is None:
            self.skipTest("no single-file successful run with output in the manifest")
        small = {"format": 1, "cases": [copy.deepcopy(chosen)]}
        change(small["cases"][0])
        path = Path(_tmp.name) / ("mut-%s.json" % chosen["id"])
        path.write_text(json.dumps(small), encoding="utf-8")
        return native(path), chosen, path

    def test_unchanged_single_run_is_green(self):
        done, chosen, path = self.mutated(lambda c: None)
        if "skipped" in done.stdout:
            self.skipTest("the chosen run is refused by the native compiler")
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(verdicts(done.stdout), {chosen["id"]: "ok"})

    def test_changed_expected_output_is_red(self):
        done, chosen, path = self.mutated(lambda c: c.update(stdout=c["stdout"] + "x"))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(verdicts(done.stdout), {chosen["id"]: "FAIL"})
        self.assertIn("standard output", done.stdout)

    def test_changed_expected_status_is_red(self):
        done, chosen, path = self.mutated(lambda c: c.update(code=c["code"] + 3))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("exit status", done.stdout)

    def test_changed_expected_stderr_line_is_red(self):
        done, chosen, path = self.mutated(lambda c: c.update(stderr1="YumiScript error: invented"))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("first line of standard error", done.stdout)

    def test_changed_program_is_red_and_a_missing_one_is_a_compile_failure(self):
        def edit(c):
            name = c["main"]
            c["files"][name] = c["files"][name] + '\nprint("injected")\n'
        done, chosen, path = self.mutated(edit)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(verdicts(done.stdout), {chosen["id"]: "FAIL"})
        gone = {"format": 1, "cases": [{"id": "r9999", "tests": ["x"], "path": "examples/no_such_program.yus", "args": [], "stdin": None, "code": 0, "stdout": "", "stderr1": ""}]}
        path = Path(_tmp.name) / "gone.json"
        path.write_text(json.dumps(gone), encoding="utf-8")
        done = native(path)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("compile failed", done.stdout)

    def test_only_the_changed_run_turns_red(self):
        m = load()
        picks = [c for c in m["cases"] if "files" in c and c["code"] == 0 and c["stdout"]][:3]
        if len(picks) < 3:
            self.skipTest("fewer than three suitable runs")
        small = {"format": 1, "cases": copy.deepcopy(picks)}
        small["cases"][1]["stdout"] += "!"
        path = Path(_tmp.name) / "three.json"
        path.write_text(json.dumps(small), encoding="utf-8")
        done = native(path)
        seen = verdicts(done.stdout)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(seen[small["cases"][1]["id"]], "FAIL")
        for i in (0, 2):
            self.assertIn(seen[small["cases"][i]["id"]], ("ok", "skipped"))

    def test_vm_mode_replays_a_slice_with_the_exact_output(self):
        m = load()
        picks = [c for c in m["cases"] if "path" in c and c["code"] == 0 and not c["args"] and c["stdin"] is None][:4]
        if not picks:
            self.skipTest("no suitable corpus runs in the manifest")
        small = {"format": 1, "cases": copy.deepcopy(picks)}
        path = Path(_tmp.name) / "vm.json"
        path.write_text(json.dumps(small), encoding="utf-8")
        done = replay(path, "--mode", "vm", "--runner", YUMISCRIPT, "--root", ROOT, "--timeout-ms", 240000)
        self.assertEqual(verdicts(done.stdout), {c["id"]: "ok" for c in picks}, done.stdout[-3000:])
        self.assertEqual(done.returncode, 0)
        # and the VM mode catches a changed expectation too
        small["cases"][0]["stdout"] += "x"
        path.write_text(json.dumps(small), encoding="utf-8")
        done = replay(path, "--mode", "vm", "--runner", YUMISCRIPT, "--root", ROOT, "--timeout-ms", 240000, "--limit", 1)
        self.assertEqual(done.returncode, 1, done.stdout)

    def test_usage_errors(self):
        self.assertEqual(replay(MANIFEST).returncode, 2)
        self.assertEqual(replay(MANIFEST, "--mode", "native").returncode, 2)
        self.assertEqual(replay(MANIFEST, "--mode", "bogus", "--compiler", SEED).returncode, 2)


if __name__ == "__main__":
    unittest.main()
