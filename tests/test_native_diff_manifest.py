"""Stage G.3 (native-differential): recorded BUILD and RUN sessions of native programs (tests/manifests/native/*.json, taken by devtools/record_native_diff.py while the Python
tests passed; replayed by selfhost/build/replay_native.yus with YumiScript tools only).

A Python native test writes a program, compiles it with the native driver, runs the ELF and compares with the Python oracle (CPython libraries, `python3 yumiscript.py run`, os.stat)
or with an expectation of its own.  The session holds what the Python test saw of the product: the program (a repository path, or its text), the flags, the compiler's verdict
and message, every run (arguments, standard input, environment, working directory, what the test wrote into the scratch directories) with the status, the outputs and the
files afterwards.  The replay builds the programs with the YumiScript compiler (bootstrap/yumic-seed, profile of the native driver) and RUNS them for real; it also checks every
emitted binary as an ELF file (the invariants of tests/test_native_backend.check_elf, written in YumiScript).

Checked here (Python only drives the checks; the replay itself is a YumiScript program built by the bootstrap seed):
  * the manifests are well formed, under 8 MiB each, name nothing of this machine, hold no secret-shaped text;
  * every `replayed` method of the manifests is a method of tests/ and has a session; every session replays green (the whole set, one process);
  * mutations are red, and only the mutated session: a changed expected output, standard error, exit status, a changed program text, a changed compiler diagnostic, a changed
    exit status of a build, a file that is not written, an extra file, a changed permission bit;
  * docs/TEST_REMAINING.md is current.
The Python unittest modules the sessions were recorded from are untouched and keep running.

Run: cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_diff_manifest
"""
import ast
import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
SEED = ROOT / "bootstrap" / "yumic-seed"
MANIFESTS = sorted((ROOT / "tests" / "manifests" / "native").glob("*.json"))
_tmp = None
REPLAY = None


def build(source, output):
    done = subprocess.run([str(SEED), "build", str(ROOT / source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def setUpModule():
    global _tmp, REPLAY
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-manifest-native-")
    REPLAY = Path(_tmp.name) / "replay_native"
    build("selfhost/build/replay_native.yus", REPLAY)


def tearDownModule():
    _tmp.cleanup()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8").replace("\\u2063", ""))


def load_all():
    return [load(p) for p in MANIFESTS]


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
    """a manifest with only these sessions (their blobs and programs stay: the replay reads what it needs)"""
    data = copy.deepcopy(manifest)
    data["sessions"] = sessions
    data["excluded"] = []
    return data


def write(data, name):
    path = Path(_tmp.name) / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_methods():
    found = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name.startswith("test_"):
                        found.add("%s.%s.%s" % (path.stem, node.name, item.name))
    return found


def quick(manifest, count=3):
    """sessions with few steps that build one program and run it, with output, so that a mutation test takes seconds"""
    picks = []
    for s in manifest["sessions"]:
        kinds = [("build" in st) for st in s["steps"]]
        if 2 <= len(s["steps"]) <= 4 and kinds[0] and any(st["stdout"] for st in s["steps"] if "build" not in st) and all(st["code"] == 0 for st in s["steps"] if "build" in st) and s["roots"] == 1:
            picks.append(s)
        if len(picks) >= count:
            break
    return picks


class ManifestShape(unittest.TestCase):
    def test_well_formed(self):
        self.assertTrue(MANIFESTS)
        ids = set()
        for path in MANIFESTS:
            self.assertLess(path.stat().st_size, 8 * 1024 * 1024, "std.files.read_text reads at most 8 MiB: " + path.name)
            m = load(path)
            self.assertEqual((m["format"], m["kind"]), (3, "native"), path.name)
            self.assertTrue(m["sessions"] or m["excluded"], path.name)
            for s in m["sessions"]:
                self.assertNotIn((path.name, s["id"]), ids)
                ids.add((path.name, s["id"]))
                self.assertTrue(s["steps"], s["id"])
                self.assertEqual(len(s["root_names"]), s["roots"], s["id"])
                for step in s["steps"]:
                    for key in ("argv", "cwd", "env", "inherit", "stdin", "merge", "setup", "code", "stdout", "stderr", "after"):
                        self.assertIn(key, step, s["id"])
                    if "build" in step:
                        self.assertIn(step["build"], m["programs"], s["id"])
                        self.assertIn("out", step)
                    else:
                        self.assertIn(step["tool"], s["tools"], s["id"])
                    for op in step["setup"]:
                        self.assertIn(op["op"], ("write", "mkdir", "remove", "symlink"))
                        if op["op"] == "write" and "blob" in op:
                            self.assertIn(op["blob"], m["blobs"])
            for key, p in m["programs"].items():
                self.assertTrue(key.startswith("@"))
                self.assertTrue(("path" in p) != ("files" in p), key)
                if "path" in p:
                    self.assertTrue((ROOT / p["path"]).is_file(), p["path"])
                else:
                    self.assertIn(p["main"], p["files"], key)
            for t, info in m["methods"].items():
                self.assertIn(info["status"], ("replayed", "partial"), t)
                self.assertEqual(info["status"] == "replayed", not info["notes"], t)
                if info["status"] == "replayed":
                    self.assertIn(info["session"], [s["id"] for s in m["sessions"]], t)

    def test_the_program_keys_are_unique_among_the_manifests(self):
        seen = {}
        for path in MANIFESTS:
            for key in load(path)["programs"]:
                self.assertNotIn(key, seen, "%s is in %s and %s" % (key, seen.get(key), path.name))
                seen[key] = path.name

    def test_nothing_names_this_machine(self):
        for path in MANIFESTS:
            text = path.read_text(encoding="utf-8")
            for needle in (str(ROOT), "/opt/" + "yumiscript-dev", "/root/"):  # split: the release scan (test_release_clean.yus) refuses the literal
                self.assertNotIn(needle, text, "%s in %s" % (needle, path.name))

    def test_manifests_hold_no_secret_shaped_text(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ci_check", ROOT / "scripts" / "ci_check.py")
        ci = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ci)
        for path in MANIFESTS:
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for pattern, what in ci.SECRET_PATTERNS:
                    for m in pattern.finditer(line):
                        # exactly the scanner's rule (scripts/ci_check.py check_hygiene): loopback, private and documentation addresses (ci.IP_OK) and version
                        # numbers are not findings; anything else it would report fails here
                        if what == "IPv4 address" and (m.group(0).startswith(ci.IP_OK) or re.search(r"v?\d+\.\d+\.\d+\.\d+[-\w]*", line) and "version" in line.lower()):
                            continue
                        self.fail("%s:%d: %s" % (path.name, n, what))

    def test_recorded_methods_are_methods_of_the_tests(self):
        known = test_methods()
        for m in load_all():
            for t in m["methods"]:
                self.assertIn(t, known)

    def test_excluded_sessions_are_counted_with_a_reason(self):
        for m in load_all():
            for e in m["excluded"]:
                self.assertTrue(e["tests"] and e["reason"], e)

    def test_remaining_table_is_current(self):
        done = subprocess.run([sys.executable, str(ROOT / "devtools" / "classify_remaining.py"), "--check"], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_classification_table_is_current(self):
        done = subprocess.run([sys.executable, str(ROOT / "devtools" / "classify_tests.py"), "--check"], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_recording_tool_is_not_released(self):
        import release_support
        out = Path(_tmp.name) / "inventory.txt"
        done = release_support.release("inventory", "--root", ROOT, "-o", out, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        names = out.read_text().splitlines()
        self.assertTrue((ROOT / "devtools" / "record_native_diff.py").is_file())
        self.assertEqual([n for n in names if n.startswith("devtools/")], [])
        self.assertIn("selfhost/build/replay_native.yus", names)


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifests = load_all()
        def suits(m):
            """three quick sessions; the first has a text file in its last step and an executable file in its first step (the mutations below change them)"""
            picks = quick(m)
            if len(picks) < 3:
                return False
            last = picks[0]["steps"][-1]["after"]["0"]
            first = picks[0]["steps"][0]["after"]["0"]
            return any(v.startswith("t:") for v in last.values()) and any(v.startswith("x:") for v in first.values())
        cls.manifest = next((m for m in cls.manifests if suits(m)), None)
        if cls.manifest is None:
            raise unittest.SkipTest("no manifest has quick sessions")
        cls.picks = quick(cls.manifest)

    def mutated(self, name, change):
        data = small(self.manifest, copy.deepcopy(self.picks))
        change(data)
        done = replay(write(data, name + ".json"))
        return done, verdicts(done.stdout), data["sessions"]

    def only_first_red(self, done, seen, sessions):
        first = sessions[0]["id"]
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(seen[first], "FAIL", done.stdout)
        for s in sessions[1:]:
            self.assertEqual(seen[s["id"]], "ok", done.stdout)

    def test_every_recorded_session_replays_with_the_recorded_result(self):
        done = replay(*MANIFESTS, "--timeout-ms", 120000)
        seen = verdicts(done.stdout, whole=True)
        self.assertEqual(len(seen), len(sessions_of(self.manifests)), done.stdout[-2000:])
        bad = {k: v for k, v in seen.items() if v != "ok"}
        self.assertEqual(bad, {}, done.stdout[-4000:])
        self.assertEqual(done.returncode, 0, done.stdout[-2000:])
        methods = sum(1 for m in self.manifests for i in m["methods"].values() if i["status"] == "replayed")
        print("\n[native replay] %d recorded sessions (%d steps, %d builds) replayed: %d ok, 0 red; %d methods replayed, %d partial, %d sessions excluded as not reproducible" % (
            len(seen), sum(len(s["steps"]) for s in sessions_of(self.manifests)), sum(1 for s in sessions_of(self.manifests) for st in s["steps"] if "build" in st), len(seen), methods,
            sum(1 for m in self.manifests for i in m["methods"].values() if i["status"] == "partial"), sum(len(m["excluded"]) for m in self.manifests)))

    def test_unchanged_slice_is_green(self):
        done = replay(write(small(self.manifest, self.picks), "same.json"))
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(set(verdicts(done.stdout).values()), {"ok"})

    def test_changed_expected_stdout_is_red(self):
        def change(data):
            step = next(st for st in data["sessions"][0]["steps"] if "build" not in st and st["stdout"])
            step["stdout"] += "x"
        self.only_first_red(*self.mutated("m_out", change))

    def test_changed_expected_standard_error_is_red(self):
        def change(data):
            step = next(st for st in data["sessions"][0]["steps"] if "build" not in st)
            step["stderr"] += "x"
        self.only_first_red(*self.mutated("m_err", change))

    def test_changed_expected_exit_status_is_red(self):
        def change(data):
            step = next(st for st in data["sessions"][0]["steps"] if "build" not in st)
            step["code"] += 3
        self.only_first_red(*self.mutated("m_code", change))

    def test_a_build_that_should_have_failed_is_red(self):
        def change(data):
            data["sessions"][0]["steps"][0]["code"] = 1
            data["sessions"][0]["steps"][0]["stderr"] = "native: unsupported: nothing at 1:1\n"
        self.only_first_red(*self.mutated("m_buildcode", change))

    def test_a_changed_program_text_changes_the_result(self):
        """the program is part of the check: with another text the binary prints something else"""
        def change(data):
            key = data["sessions"][0]["steps"][0]["build"]
            program = data["programs"][key]
            if "files" in program:
                program["files"][program["main"]] += "\nprint(\"added by the mutation\")\n"
            else:
                program.pop("path")
                program["main"] = "m.yus"
                program["files"] = {"m.yus": "print(\"added by the mutation\")\n"}
        self.only_first_red(*self.mutated("m_program", change))

    def test_a_file_the_program_no_longer_writes_is_red(self):
        def change(data):
            data["sessions"][0]["steps"][-1]["after"]["0"]["never_written_by_the_program.txt"] = "t:644:0000000000000000000"
        self.only_first_red(*self.mutated("m_missing", change))

    def test_an_extra_file_is_red(self):
        def change(data):
            step = data["sessions"][0]["steps"][-1]
            name = next(k for k, v in step["after"]["0"].items() if v.startswith("t:"))
            del step["after"]["0"][name]
        self.only_first_red(*self.mutated("m_extra", change))

    def test_a_changed_permission_bit_is_red(self):
        def change(data):
            step = data["sessions"][0]["steps"][0]
            for k, v in step["after"]["0"].items():
                if v.startswith("x:"):
                    parts = v.split(":")
                    parts[1] = "644"
                    step["after"]["0"][k] = ":".join(parts)
                    break
        self.only_first_red(*self.mutated("m_mode", change))

    def test_a_changed_compiler_diagnostic_is_red(self):
        """a refusal of the compiler is a recorded result too: its construct and position are compared"""
        for m in self.manifests:
            for s in m["sessions"]:
                if len(s["steps"]) <= 2 and any("build" in st and st["code"] != 0 and "native: unsupported" in st["stderr"] for st in s["steps"]):
                    data = small(m, [copy.deepcopy(s)])
                    data["sessions"][0]["steps"][0]["stderr"] = data["sessions"][0]["steps"][0]["stderr"].replace("native: unsupported: ", "native: unsupported: not ")
                    done = replay(write(data, "m_diag.json"))
                    self.assertEqual(done.returncode, 1, done.stdout)
                    clean = replay(write(small(m, [copy.deepcopy(s)]), "m_diag_clean.json"))
                    self.assertEqual(clean.returncode, 0, clean.stdout)
                    return
        self.skipTest("no recorded refusal in a small session")

    def test_usage_errors(self):
        first = str(MANIFESTS[0])
        for argv in ([], [first], [first, "--compiler"], [first, "--bogus", "x"]):
            done = subprocess.run([str(REPLAY)] + argv, capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(done.returncode, 2, argv)
            self.assertIn("usage", done.stderr)
        bad = write({"format": 1, "cases": []}, "old.json")
        done = replay(bad)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)


class NativeCorpus(unittest.TestCase):
    """tests/g2_programs/test_native_corpus_dynamic.yus (YumiScript): the counting and listing methods of the Python native tests (tests/manifests/equiv.json)"""
    @classmethod
    def setUpClass(cls):
        cls.binary = Path(_tmp.name) / "test_native_corpus_dynamic"
        build("tests/g2_programs/test_native_corpus_dynamic.yus", cls.binary)

    def run_in(self, root):
        return subprocess.run([str(self.binary)], capture_output=True, text=True, cwd=root, env={"PATH": "/usr/bin:/bin", "YUMI_ROOT": str(root)}, timeout=300)

    def test_green_on_the_repository(self):
        done = self.run_in(ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Ran 4 tests", done.stdout + done.stderr)

    def test_an_unlisted_unsupported_program_is_red(self):
        import shutil
        root = Path(_tmp.name) / "corpus_root"
        (root / "examples").mkdir(parents=True)
        (root / "tests").symlink_to(ROOT / "tests")
        shutil.copytree(ROOT / "examples" / "native", root / "examples" / "native")
        (root / "examples" / "native" / "v2" / "unsupported_added_without_a_test.yus").write_text("print(1)\n")
        done = self.run_in(root)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertRegex(done.stdout + done.stderr, r"test_every_unsupported_v2_example_is_listed \.\.\. FAIL")

    def test_too_few_programs_are_red(self):
        import shutil
        root = Path(_tmp.name) / "corpus_few"
        (root / "examples").mkdir(parents=True)
        (root / "tests").symlink_to(ROOT / "tests")
        shutil.copytree(ROOT / "examples" / "native", root / "examples" / "native")
        for p in sorted((root / "examples" / "native" / "v3").glob("*.yus"))[:]:
            if not p.name.startswith(("trap_", "unsupported_", "native_only_", "bench_")):
                p.unlink()
        done = self.run_in(root)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertRegex(done.stdout + done.stderr, r"test_there_are_at_least_7_v3_programs \.\.\. FAIL")


if __name__ == "__main__":
    unittest.main()
