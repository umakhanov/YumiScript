"""Round 4: the requests of docs/stages/i.md that are carried as exact text stay exact.

  * request 16: platform/requests/request16_g_tests.patch gives stage G's five test files a named skip ("needs a native process of the host architecture") keyed on
    YUMI_EMULATED_TARGET, which platform/a64_run_suite.py sets.  The patch must apply to the tree as it is (or be applied already: then it reverses cleanly), the patched
    files must compile, and the patch must be the text printed in docs/stages/i.md;
  * request 17: the job `a64-stage-g-suites` exists in .github/workflows/platform-matrix.yml and runs the four suites the document names.
Needs git and a git checkout (a release ZIP has no repository: not applicable there)."""
import os
from pathlib import Path
import py_compile
import shutil
import subprocess
import tempfile
import unittest

from _support import ROOT, applicable, require

PATCH = ROOT / "platform" / "requests" / "request16_g_tests.patch"
FILES = ("test_native_system", "test_native_memory", "test_native_web_tier2", "test_native_v3", "test_native_numeric")


def git(*args, **kw):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, **kw)


class Request16(unittest.TestCase):
    def setUp(self):
        applicable(self, shutil.which("git") is not None and (ROOT / ".git").exists(), "needs git and a git checkout")

    def test_the_patch_applies_to_the_tree_or_is_already_applied(self):
        forward = git("apply", "--check", str(PATCH))
        backward = git("apply", "--check", "-R", str(PATCH))
        self.assertTrue(forward.returncode == 0 or backward.returncode == 0, forward.stderr + backward.stderr)

    def test_the_patched_files_compile_and_name_the_emulated_target(self):
        with tempfile.TemporaryDirectory(prefix="yumiscript-req16-") as tmp:
            work = Path(tmp)
            (work / "tests").mkdir()
            for name in FILES:
                shutil.copy(ROOT / "tests" / (name + ".py"), work / "tests" / (name + ".py"))
            reverse = git("apply", "--check", str(PATCH)).returncode != 0   # already applied in this tree: the copies are patched
            if not reverse:
                done = subprocess.run(["patch", "-p1", "-s", "-i", str(PATCH)], cwd=work, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            for name in FILES:
                path = work / "tests" / (name + ".py")
                py_compile.compile(str(path), cfile=str(work / (name + ".pyc")), doraise=True)
                text = path.read_text()
                self.assertIn('os.environ.get("YUMI_EMULATED_TARGET")', text, name)
                self.assertIn("@needs_native_process", text, name)

    def test_the_document_prints_the_same_patch(self):
        document = (ROOT / "docs" / "stages" / "i.md").read_text()
        for line in PATCH.read_text().splitlines():
            if line.startswith(("+", "-")):
                self.assertIn(line, document, "the patch line is not in docs/stages/i.md")

    def test_the_suite_runner_names_the_emulated_target(self):
        self.assertIn('os.environ["YUMI_EMULATED_TARGET"] = "aarch64-linux"', (ROOT / "platform" / "a64_run_suite.py").read_text())


class Request17(unittest.TestCase):
    def test_the_job_text_is_in_the_workflow(self):
        text = (ROOT / ".github" / "workflows" / "platform-matrix.yml").read_text()
        self.assertIn("a64-stage-g-suites:", text)
        self.assertIn("python3 ../platform/a64_run_suite.py test_native_closures test_native_process test_native_runtime test_native_http", text)
        self.assertIn("cargo build --release --offline", text)
        try:
            import yaml
        except ImportError:
            return
        jobs = yaml.safe_load(text)["jobs"]
        self.assertIn("a64-stage-g-suites", jobs)
        self.assertEqual(jobs["a64-stage-g-suites"]["runs-on"], "ubuntu-24.04")


if __name__ == "__main__":
    unittest.main()
