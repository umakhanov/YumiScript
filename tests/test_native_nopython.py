"""Stage G: the Python-free suite as one YumiScript report.  tests/g2_programs/test_replay_all.yus replays the recorded reference runs and tool sessions with YumiScript tools only, and
tests/g2_programs/test_procs_dynamic.yus tests processes (status, streams, environment, timeout kill, large standard input) in YumiScript itself; `testrun --yus tests/g2_programs`
reports all of them in one SUMMARY.

  * the program is green on a trimmed copy of the repository (a small reference manifest and one small tool manifest);
  * mutations: a changed expected output in the reference manifest, a changed expected output in a tool manifest, a missing seed (SKIP, exit 77: not a pass);
  * the dynamic process tests pass, and `procs.run` with the OLD behaviour (the whole input written before any output is read) would hang on the test that writes a lot first
    (the regression is the test itself: tests/g2_programs/test_procs_dynamic.yus::test_a_large_input_to_a_program_that_writes_a_lot_before_it_reads).

Run: python3 -m unittest tests.test_native_nopython
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
BIN = {}


def build(source, output):
    # built as testrun builds a test program (--absolute-paths): the tests' expected error texts carry the reference's real path (probe_lib pl.at)
    done = subprocess.run([str(SEED), "build", str(ROOT / source), "-o", str(output), "--profile=v3", "--absolute-paths"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def setUpModule():
    global _tmp
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-nopython-")
    for name in ("test_replay_all", "test_procs_dynamic", "test_net_dynamic", "test_process_dynamic", "test_time_dynamic", "test_bigdata_dynamic", "test_zip_dynamic", "test_syslib_dynamic", "test_helpers_dynamic", "test_database_dynamic", "test_ypm_dynamic"):
        BIN[name] = Path(_tmp.name) / name
        build("tests/g2_programs/%s.yus" % name, BIN[name])


def tearDownModule():
    _tmp.cleanup()


def trimmed_root(name, mutate=None):
    """a repository-shaped directory: everything is a link to the real tree except tests/manifests, which holds a small reference manifest and one small tool manifest"""
    root = Path(_tmp.name) / name
    root.mkdir()
    for entry in ROOT.iterdir():
        if entry.name in (".git", "tests"):
            continue
        (root / entry.name).symlink_to(entry)
    tests = root / "tests"
    tests.mkdir()
    (tests / "g2_programs").symlink_to(ROOT / "tests" / "g2_programs")
    (tests / "manifests" / "tools").mkdir(parents=True)
    ref = json.loads((ROOT / "tests" / "manifests" / "reference_runs.json").read_text(encoding="utf-8").replace("\\u2063", ""))
    ref["cases"] = [c for c in ref["cases"] if "path" in c and c["code"] == 0 and c["stdout"]][:4]
    tool = json.loads((ROOT / "tests" / "manifests" / "tools" / "test_vm_yumiscript_imports.json").read_text(encoding="utf-8").replace("\\u2063", ""))
    tool["sessions"] = tool["sessions"][:3]
    if mutate:
        mutate(ref, tool)
    (tests / "manifests" / "reference_runs.json").write_text(json.dumps(ref), encoding="utf-8")
    (tests / "manifests" / "tools" / "test_vm_yumiscript_imports.json").write_text(json.dumps(tool), encoding="utf-8")
    return root


def run_all(root, **env):
    environment = {"PATH": "/usr/bin:/bin", "YUMI_ROOT": str(root), "TMPDIR": _tmp.name}
    environment.update({k: str(v) for k, v in env.items()})
    return subprocess.run([str(BIN["test_replay_all"])], capture_output=True, text=True, cwd=root, env=environment, timeout=1800)


class ReplayAll(unittest.TestCase):
    def test_green_on_the_unchanged_trimmed_tree(self):
        done = run_all(trimmed_root("green"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Ran 2 tests", done.stdout + done.stderr)

    def test_a_changed_reference_output_is_red(self):
        def mutate(ref, tool):
            ref["cases"][0]["stdout"] += "changed"
        done = run_all(trimmed_root("mut_ref", mutate))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        text = done.stdout + done.stderr
        self.assertRegex(text, r"test_reference_runs_replay_with_the_references_verdict \.\.\. (FAIL|ERROR)")
        self.assertRegex(text, r"test_tool_sessions_replay_with_the_recorded_result \.\.\. ok")

    def test_a_changed_tool_output_is_red(self):
        def mutate(ref, tool):
            tool["sessions"][0]["steps"][0]["stdout"] += "changed"
        done = run_all(trimmed_root("mut_tool", mutate))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        text = done.stdout + done.stderr
        self.assertRegex(text, r"test_tool_sessions_replay_with_the_recorded_result \.\.\. (FAIL|ERROR)")
        self.assertRegex(text, r"test_reference_runs_replay_with_the_references_verdict \.\.\. ok")

    def test_a_missing_seed_is_a_skip_and_not_a_pass(self):
        done = run_all(trimmed_root("noseed"), YUMI_SEED="/nonexistent/seed")
        self.assertEqual(done.returncode, 77, done.stdout + done.stderr)
        self.assertIn("skipped", done.stdout + done.stderr)


class DynamicProcesses(unittest.TestCase):
    def test_the_process_tests_pass(self):
        done = subprocess.run([str(BIN["test_procs_dynamic"])], capture_output=True, text=True, cwd=ROOT, timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Ran 10 tests", done.stdout + done.stderr)


class DynamicNetwork(unittest.TestCase):
    def test_the_network_tests_pass(self):
        done = subprocess.run([str(BIN["test_net_dynamic"])], capture_output=True, text=True, cwd=ROOT, timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Ran 8 tests", done.stdout + done.stderr)


class DynamicProcessTime(unittest.TestCase):
    """G.3: std.process / std.time / large files and buffers, written in YumiScript; the children are the YumiScript helper proc_probe.yus built by the test (no sh, cat, wc, sleep)"""

    def run_program(self, name, ran, timeout=1500):
        done = subprocess.run([str(BIN[name])], capture_output=True, text=True, cwd=ROOT, timeout=timeout, env={"PATH": "/usr/bin:/bin", "TMPDIR": _tmp.name})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Ran %d tests" % ran, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def test_the_process_tests_pass(self):
        self.run_program("test_process_dynamic", 19)

    def test_the_time_tests_pass(self):
        self.run_program("test_time_dynamic", 12)

    def test_the_big_data_tests_pass(self):
        self.run_program("test_bigdata_dynamic", 6)

    def test_the_zip_gzip_and_checksum_tests_pass(self):
        """G.3: ZIP / gzip / SHA-256 / CRC-32 tools against INDEPENDENT oracles that are not Python libraries (the runtime's zlib and SHA-256, published vectors, an archive that zipfile wrote
        once and that is embedded as bytes), and the `release` tool on archives generated by the test and on the tree (tests/g2_programs/test_zip_dynamic.yus; equiv.json lists the methods)"""
        self.run_program("test_zip_dynamic", 17, timeout=2400)


def beside(real, path):
    """a source is copied, everything else is a link: the imports of a file that is a link are looked for beside the real one, where the changed file is not"""
    if real.suffix == ".yus" and real.is_file():
        shutil.copy(real, path)
    else:
        path.symlink_to(real)


def mutant_root(name, rel, old, new):
    """a repository-shaped directory in which the file REL has `old` replaced by `new`; every other file is the same (the directories on the way are real)"""
    root = Path(_tmp.name) / name
    root.mkdir()
    parts = rel.split("/")
    here, real = root, ROOT
    for i, part in enumerate(parts[:-1]):
        for entry in real.iterdir():
            if entry.name in (".git",):
                continue
            if entry.name == part:
                continue
            beside(entry, here / entry.name)
        here = here / part
        here.mkdir()
        real = real / part
    for entry in real.iterdir():
        if entry.name != parts[-1]:
            beside(entry, here / entry.name)
    text = (real / parts[-1]).read_text(encoding="utf-8")
    assert old in text, "the mutation does not apply: %r" % old
    (here / parts[-1]).write_text(text.replace(old, new, 1), encoding="utf-8")
    return root


class DynamicSyslibAndHelpers(unittest.TestCase):
    """G.3: the probes of experiments/syslib (std.process, std.process.run, std.net) and the helpers yhp-sqlite / yhp-tls, tested by YumiScript programs (no Python peers); mutations of the
    programs under test turn exactly the matching YumiScript test red"""

    def run_program(self, name, env_extra=None):
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": _tmp.name}
        env.update(env_extra or {})
        return subprocess.run([str(BIN[name])], capture_output=True, text=True, cwd=ROOT, timeout=1500, env=env)

    def test_the_syslib_tests_pass(self):
        done = self.run_program("test_syslib_dynamic")
        text = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, text)
        self.assertIn("Ran 18 tests", text)
        self.assertNotIn("skipped", text.split("Ran 18 tests")[1], "a skip is not a pass: " + text)

    def test_the_helper_tests_pass(self):
        done = self.run_program("test_helpers_dynamic")
        text = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, text)
        self.assertIn("Ran 11 tests", text)
        self.assertNotIn("skipped", text.split("Ran 11 tests")[1], "a skip is not a pass: " + text)

    def mutated(self, program, name, rel, old, new, red):
        root = mutant_root(name, rel, old, new)
        done = self.run_program(program, {"YUMI_ROOT": str(root)})
        text = done.stdout + done.stderr
        self.assertEqual(done.returncode, 1, text)
        for test in red:
            self.assertRegex(text, r"%s \.\.\. (FAIL|ERROR)" % test)
        self.assertEqual(len(re.findall(r"\.\.\. (FAIL|ERROR)", text)), len(red), "only the matching tests are red: " + text)

    def test_a_changed_failure_text_of_the_probe_is_red(self):
        self.mutated("test_syslib_dynamic", "mut_fail", "experiments/syslib/probes/proc_probe.yus", '["/bin/true"], {"nope": 1})', '["/bin/true"], {"nope2": 1})',
                     ["test_every_failure_of_std_process_is_an_error_text_with_the_reason"])

    def test_a_probe_that_reports_one_more_descriptor_is_red(self):
        self.mutated("test_syslib_dynamic", "mut_fds", "experiments/syslib/probes/net_probe.yus", 'print("child fds", len(names))', 'print("child fds", len(names) + 1)',
                     ["test_a_child_does_not_inherit_the_sockets_of_its_parent"])

    def test_a_server_that_answers_another_text_is_red(self):
        self.mutated("test_syslib_dynamic", "mut_http", "experiments/syslib/probes/net_probe.yus", '"Not Found", "no such path")', '"Not Found", "no path")',
                     ["test_the_native_http_server_answers_a_client_written_here"])

    def test_a_helper_with_another_protocol_text_is_red(self):
        self.mutated("test_helpers_dynamic", "mut_sqlite", "selfhost/helpers/yhp_sqlite.yus", 'fail("?", 1, "malformed request")', 'fail("?", 1, "malformed")',
                     ["test_the_helper_survives_protocol_errors"])

    def test_a_tls_helper_that_does_not_verify_the_certificate_is_red(self):
        self.mutated("test_helpers_dynamic", "mut_tls", "selfhost/helpers/yhp_tls.yus", '"-ign_eof", "-verify_return_error", "-min_protocol"', '"-ign_eof", "-min_protocol"',
                     ["test_an_unknown_certificate_is_rejected_and_verification_cannot_be_skipped", "test_a_wrong_host_name_is_rejected"])


def _pg_tools():
    import glob
    explicit = os.environ.get("YUMI_PG_BINDIR")
    if explicit and (Path(explicit) / "initdb").exists():
        return True
    return bool(glob.glob("/usr/lib/postgresql/*/bin/initdb"))


class DynamicDatabaseAndYpm(unittest.TestCase):
    """G.3: std.database (a SQLite file, a REAL PostgreSQL server that the YumiScript test starts) and the package manager with signatures and a registry over http, tested by YumiScript
    programs; mutations of the programs under test (the SQLite helper, the signing code, the package sync) turn the matching YumiScript tests red"""

    def run_program(self, name, env_extra=None):
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": _tmp.name}
        for key in ("YUMI_PG_BINDIR", "YUMI_PG_USER", "LD_LIBRARY_PATH"):
            if key in os.environ:
                env[key] = os.environ[key]
        env.update(env_extra or {})
        return subprocess.run([str(BIN[name])], capture_output=True, text=True, cwd=ROOT, timeout=1500, env=env)

    def test_the_database_tests_pass(self):
        done = self.run_program("test_database_dynamic")
        text = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, text)
        self.assertIn("Ran 20 tests", text)
        if _pg_tools():
            self.assertNotIn("skipped", text.split("Ran 20 tests")[1], "a skip is not a pass: " + text)
        else:
            self.assertIn("skipped", text, "without PostgreSQL the server tests are NOT MEASURED (a skip), never a pass")

    def test_the_package_manager_tests_pass(self):
        done = self.run_program("test_ypm_dynamic")
        text = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, text)
        self.assertIn("Ran 13 tests", text)
        self.assertNotIn("skipped", text.split("Ran 13 tests")[1], "a skip is not a pass: " + text)

    def mutated(self, program, name, rel, old, new, red, env_extra=None):
        root = mutant_root(name, rel, old, new)
        env = {"YUMI_ROOT": str(root)}
        env.update(env_extra or {})
        done = self.run_program(program, env)
        text = done.stdout + done.stderr
        self.assertEqual(done.returncode, 1, text)
        found = sorted(re.findall(r"(test_\w+) \.\.\. (?:FAIL|ERROR)", text))
        self.assertEqual(found, sorted(red), text)

    def test_a_sqlite_helper_that_writes_a_wrong_hex_digit_is_red(self):
        self.mutated("test_database_dynamic", "mut_hex", "selfhost/helpers/yhp_sqlite.yus", 'let HEX = "0123456789abcdef"', 'let HEX = "0133456789abcdef"',
                     ["test_sqlite_values_of_every_type_and_text_with_a_nul_byte"],
                     {"YUMI_PG_BINDIR": "/nonexistent"})

    def test_a_probe_that_updates_another_row_is_red(self):
        self.mutated("test_database_dynamic", "mut_update", "tests/g2_programs/db_sqlite_probe.yus", 'database.update(db, "t", {"n": 10}, {"name": "a"})', 'database.update(db, "t", {"n": 10}, {"name": "b"})',
                     ["test_sqlite_rows_empty_results_and_the_clauses_of_find", "test_sqlite_the_file_that_was_written_is_what_the_sqlite3_program_reads"],
                     {"YUMI_PG_BINDIR": "/nonexistent"})

    def test_a_package_manager_that_accepts_an_unsigned_package_is_red(self):
        self.mutated("test_ypm_dynamic", "mut_unsigned", "selfhost/ypm/sync.yus", 'require(text != null, "package " + what + " is not signed', 'require(true, "package " + what + " is not signed',
                     ["test_an_unsigned_package_is_refused_when_signatures_are_required", "test_a_registry_over_http_on_loopback_works_the_same"])

    def test_a_signature_check_that_ignores_the_digest_is_red(self):
        self.mutated("test_ypm_dynamic", "mut_digest", "selfhost/ypm/sigtool.yus", 'if d["hex"] != s["digest"] {', 'if false {',
                     ["test_a_swapped_archive_with_a_matching_index_is_refused"])


if __name__ == "__main__":
    unittest.main()
