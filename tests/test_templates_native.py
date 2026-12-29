"""H9: every project template of `yumiscript init --template` works with the native tools built from this tree.

For each template: `yumiscript init`, its own tests pass (`yumiscript test`, the native command line, an empty environment), every program that its README
tells the reader to start builds natively, and its README opens with a quick start of exactly five numbered lines.  The templates that can run without
a Telegram token are also started and asked for the pages that the quick start names (notes, game, website, api, automation).  The applications with
an interface (ui, desktop, mobile, game2d, game3d) are used in a browser by tests/apps/test_ui_templates.py.

NOT MEASURED here (needs a real Telegram, payment provider or chat service): running telegram, fullstack, miniapp, platform and ai against their services.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_templates_native
"""
import os
import re
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from urllib import error, request

from tree_tools import ROOT, build_tools

TEMPLATES = ("ai", "api", "automation", "fullstack", "game", "landing", "miniapp", "notes", "platform", "telegram", "website", "ui", "desktop", "mobile", "game2d", "game3d")
HEADINGS = ("## Quick start (5 lines)", "## Запуск в 5 строк")
_tmp = None
TOOLS = None


def setUpModule():
    global _tmp, TOOLS
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-templates-")
    TOOLS = build_tools(_tmp.name)


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def environment(home, **extra):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(home), "LANG": "C.UTF-8"}
    env.update(extra)
    return env


def yumiscript(args, cwd, env, timeout=300):
    r = subprocess.run([str(TOOLS / "yumiscript"), *args], cwd=cwd, capture_output=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Templates(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="home-", dir=_tmp.name))
        self.env = environment(self.home)

    def project(self, name):
        code, out, err = yumiscript(["init", "p_" + name, "--template", name], self.home, self.env)
        self.assertEqual(code, 0, out + err)
        return self.home / ("p_" + name)

    def test_the_list_of_this_test_is_the_list_of_the_templates(self):
        found = sorted(p.name for p in (ROOT / "yumiscript_core" / "templates").iterdir() if p.is_dir())
        self.assertEqual(found, sorted(TEMPLATES), "a template was added or removed: update TEMPLATES (every template must be covered here)")

    def test_every_readme_opens_with_a_quick_start_of_five_lines(self):
        for name in TEMPLATES:
            with self.subTest(template=name):
                text = (ROOT / "yumiscript_core" / "templates" / name / "README.md").read_text(encoding="utf-8")
                lines = text.split("\n")
                at = [i for i, line in enumerate(lines) if line in HEADINGS]
                self.assertEqual(len(at), 1, "one quick start heading is expected")
                self.assertLessEqual(at[0], 2, "the quick start comes right under the title")
                block = []
                for line in lines[at[0] + 2:]:
                    if not line.strip():
                        break
                    block.append(line)
                self.assertEqual(len(block), 5, block)
                for n, line in enumerate(block, 1):
                    self.assertTrue(line.startswith("%d. " % n), line)
                    self.assertLessEqual(len(line), 160, "a quick start line must stay short: " + line)
                joined = "\n".join(block)
                for word in ("yumiscript init", "yumiscript test", "yumiscript run"):
                    self.assertIn(word, joined)
                self.assertIn("1/1 passed", joined)
                # the first line really creates this template
                self.assertIn("--template " + name, block[0])

    def test_each_template_is_created_tested_and_builds(self):
        for name in TEMPLATES:
            with self.subTest(template=name):
                project = self.project(name)
                code, out, err = yumiscript(["test"], project, self.env)
                self.assertEqual(code, 0, out + err)
                self.assertRegex(out, r"(?m)^1/1 passed$")
                programs = {"src/main.yus"} | set(re.findall(r"yumiscript run (src/[\w]+\.yus)", (project / "README.md").read_text(encoding="utf-8")))
                for program in sorted(programs):
                    self.assertTrue((project / program).is_file(), program)
                    code, out, err = yumiscript(["build", program, "-o", str(project / "out.elf")], project, self.env)
                    self.assertEqual(code, 0, "%s: %s%s" % (program, out, err))
                    self.assertTrue((project / "out.elf").is_file())

    def serve(self, project, urls, **extra):
        port = free_port()
        env = environment(self.home, YUMI_PORT=str(port), **extra)
        log = open(project / "server.log", "wb")
        p = subprocess.Popen([str(TOOLS / "yumiscript"), "run"], cwd=project, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            deadline = time.time() + 120
            while time.time() < deadline:
                self.assertIsNone(p.poll(), "the server stopped: " + (project / "server.log").read_text(errors="replace"))
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=1).close()
                    break
                except OSError:
                    time.sleep(0.3)
            else:
                self.fail("the server did not answer: " + (project / "server.log").read_text(errors="replace"))
            answers = {}
            for path in urls:
                try:
                    with request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=10) as r:
                        answers[path] = (r.status, r.read().decode("utf-8", "replace"))
                except error.HTTPError as e:
                    answers[path] = (e.code, e.read().decode("utf-8", "replace"))
            return answers
        finally:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
            log.close()

    def test_notes_runs_as_the_readme_says(self):
        project = self.project("notes")
        answers = self.serve(project, ["/", "/health"], YUMI_NOTES_DB=str(self.home / "notes.sqlite"))
        self.assertEqual(answers["/"][0], 200)
        self.assertEqual(answers["/health"][0], 200)

    def test_game_runs_as_the_readme_says(self):
        project = self.project("game")
        self.assertEqual(self.serve(project, ["/"])["/"][0], 200)

    def test_website_runs_as_the_readme_says(self):
        project = self.project("website")
        answers = self.serve(project, ["/"], YUMI_DB=str(self.home / "site.sqlite"))
        self.assertEqual(answers["/"][0], 200)
        self.assertIn("<", answers["/"][1])

    def test_api_runs_as_the_readme_says(self):
        project = self.project("api")
        answers = self.serve(project, ["/health", "/hello/YumiScript", "/items"], YUMI_DB=str(self.home / "api.sqlite"), YUMI_API_TOKEN="t" * 24)
        self.assertEqual(answers["/health"][0], 200)
        self.assertEqual(answers["/hello/YumiScript"], (200, '{"hello": "YumiScript"}'))
        self.assertEqual(answers["/items"][0], 401, "the list needs the token")

    def test_automation_prints_the_result_the_readme_names(self):
        project = self.project("automation")
        code, out, err = yumiscript(["run"], project, self.env)
        self.assertEqual((code, out.strip()), (0, "7"), out + err)


if __name__ == "__main__":
    unittest.main()
