"""Every project template from `yumiscript init --template` is created by the real CLI, then checked and used.

Required by the directive: code, configuration, tests, instructions and an env example without secrets.
Fake tokens and local servers only.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest
from urllib import request

from test_browser import free_port
from test_telegram import simulator, sent, msg
from native_cli import cli as native_cli, native
from test_workflow import CLI, cli

REQUIRED = ("telegram", "website", "api", "fullstack", "miniapp", "ai", "automation", "platform")
# their pages are std.ui: only the native `yumiscript` creates, checks and runs them
NATIVE = ("website", "fullstack", "miniapp", "platform")
SECRET_SHAPES = (r"\d{8,}:[A-Za-z0-9_-]{30,}", r"sk-[A-Za-z0-9]{20,}", r"-----BEGIN [A-Z ]*PRIVATE KEY", r"AKIA[0-9A-Z]{16}",
                 r"ghp_[A-Za-z0-9]{30,}")


class TemplateTests(unittest.TestCase):
    def make(self, name):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        (native_cli if name in NATIVE else cli)("init", name, "--template", name, cwd=temp.name)
        return Path(temp.name) / name

    # two methods, one for each tool, so that the runs of the reference in the first can be recorded
    def test_every_required_template_is_complete_and_clean(self):
        self.complete_and_clean([name for name in REQUIRED if name not in NATIVE], cli)

    def test_every_template_with_a_page_of_std_ui_is_complete_and_clean(self):
        self.assertLessEqual(set(NATIVE), set(REQUIRED))
        self.complete_and_clean(NATIVE, native_cli)

    def complete_and_clean(self, names, run):
        for name in names:
            with self.subTest(template=name):
                project = self.make(name)
                self.assertTrue((project / "yumiscript.toml").is_file(), "config")
                self.assertTrue(list((project / "src").glob("*.yus")), "code")
                self.assertTrue(list((project / "tests").glob("*.yus")), "tests")
                readme = (project / "README.md").read_text(encoding="utf-8")
                self.assertRegex(readme, r"yumiscript (run|test)", "instructions")
                self.assertTrue((project / "env.example").is_file(), "env example")
                for path in project.rglob("*"):
                    if path.is_file() and ".yumiscript" not in path.parts[len(project.parts):][:1]:
                        text = path.read_text(encoding="utf-8", errors="ignore")
                        for shape in SECRET_SHAPES:
                            self.assertIsNone(re.search(shape, text), f"{path.name} looks like it holds a secret")
                for line in (project / "env.example").read_text(encoding="utf-8").splitlines():
                    if line.strip() and not line.startswith("#"):
                        key, _, value = line.partition("=")
                        if re.search(r"TOKEN|SECRET|KEY|PASSWORD", key):
                            self.assertEqual(value.strip(), "", f"{key} must be empty in env.example")
                sources = [str(p) for p in sorted((project / "src").glob("*.yus"))]
                self.assertEqual(run("check", *sources, cwd=project).returncode, 0)
                self.assertEqual(run("lint", *sources, cwd=project).returncode, 0)
                self.assertRegex(run("test", cwd=project).stdout, r"(\d+)/\1 passed")

    @staticmethod
    def wait(url):
        """Any HTTP answer, including 401 and 404, proves the server is up."""
        from urllib import error
        end = time.monotonic() + 90
        while time.monotonic() < end:
            try:
                request.urlopen(url, timeout=1).close()
                return
            except error.HTTPError:
                return
            except Exception:
                time.sleep(0.1)
        raise AssertionError("server did not start: " + url)

    @contextmanager
    def running(self, project, **env):
        port = free_port()
        full = {**os.environ, "YUMI_PORT": str(port), "YUMI_DB": str(project.parent / "t.sqlite"), "YUMI_API_TOKEN": "t" * 24,
                **env}
        command = native() if project.name in NATIVE else CLI
        with subprocess.Popen([*command, "run"], cwd=project, env=full, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8") as child:
            try:
                self.wait(f"http://127.0.0.1:{port}/")
                yield f"http://127.0.0.1:{port}"
            finally:
                child.terminate()
                try:
                    child.wait(8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                child.stdout.close()
                child.stderr.close()

    def test_web_templates_serve_pages_and_security_headers(self):
        for name, path in (("website", "/"), ("api", "/health"), ("fullstack", "/")):
            with self.subTest(template=name):
                project = self.make(name)
                extra = {"YUMI_ADMIN_TOKEN": "a" * 24} if name == "fullstack" else {}
                with self.running(project, **extra) as base:
                    try:
                        reply = request.urlopen(base + path, timeout=10)
                        status, headers = reply.status, reply.headers
                        reply.close()
                    except Exception as exc:  # 401 on a protected admin page is a valid answer
                        status, headers = getattr(exc, "code", 0), getattr(exc, "headers", {})
                    self.assertIn(status, (200, 401))
                    self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")

    def test_fullstack_login_rotates_the_session_logs_out_for_real_and_blocks_guessing(self):
        import http.client
        project = self.make("fullstack")
        admin = "a" * 24

        def post(base, path, form, sid=None):
            conn = http.client.HTTPConnection(base.split("//")[1], timeout=10)
            headers = {"Content-Type": "application/x-www-form-urlencoded", "Origin": base}
            if sid:
                headers["Cookie"] = f"yumiscript_sid={sid}"
            try:
                conn.request("POST", path, "&".join(f"{k}={v}" for k, v in form.items()), headers)
                reply = conn.getresponse()
                reply.read()
                cookies = [v for k, v in reply.getheaders() if k.lower() == "set-cookie"]
                return reply.status, cookies, reply.getheader("Retry-After")
            finally:
                conn.close()

        def home(base, sid):
            conn = http.client.HTTPConnection(base.split("//")[1], timeout=10)
            try:
                conn.request("GET", "/", headers={"Cookie": f"yumiscript_sid={sid}"})
                reply = conn.getresponse()
                reply.read()
                return reply.status
            finally:
                conn.close()

        with self.running(project, YUMI_ADMIN_TOKEN=admin) as base:
            self.assertEqual(post(base, "/login", {"token": "wrong"})[0], 403)
            status, cookies, _ = post(base, "/login", {"token": admin}, sid="planted-by-attacker")
            self.assertEqual(status, 303)
            sid = cookies[0].split("=", 1)[1].split(";", 1)[0]
            self.assertNotEqual(sid, "planted-by-attacker")
            self.assertEqual(home(base, sid), 200)
            self.assertEqual(home(base, "planted-by-attacker"), 401)
            self.assertEqual(post(base, "/logout", {}, sid)[0], 303)
            self.assertEqual(home(base, sid), 401)  # the copied cookie is dead on the server
            for _ in range(5):  # five wrong keys in a row from one address ...
                post(base, "/login", {"token": "guess"})
            status, _, wait = post(base, "/login", {"token": admin})  # ... lock it out, even with the right key
            self.assertEqual(status, 429)
            self.assertGreater(int(wait), 0)

    def test_telegram_template_conversation_on_the_simulator(self):
        project = self.make("telegram")
        callback = {"update_id": 2, "callback_query": {"id": "c1", "from": {"id": 5}, "data": "name",
                                                         "message": {"message_id": 1, "chat": {"id": 5, "type": "private"}}}}
        updates = [msg(1, 5, "/start"), callback, msg(3, 5, "Аня"), msg(4, 5, "/profile"), msg(5, 5, "/stats")]
        with simulator(updates) as (url, fake):
            env = {**os.environ, "TELEGRAM_BOT_TOKEN": "123456:TEST_TOKEN_NOT_REAL", "TELEGRAM_API_URL": url,
                   "YUMI_DB": str(project.parent / "bot.sqlite"), "TELEGRAM_ADMIN_ID": "0"}
            process = subprocess.Popen([*CLI, "run"], cwd=project, env=env, stderr=subprocess.PIPE, text=True)
            try:
                end = time.monotonic() + 20
                while time.monotonic() < end and len(sent(fake)) < 5:
                    time.sleep(0.05)
            finally:
                process.terminate()
                try:
                    process.wait(15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.stderr.close()
            texts = [call["text"] for call in sent(fake)]
        self.assertEqual(len(texts), 5, texts)
        self.assertIn("Привет", texts[0])
        self.assertIn("зовут", texts[1])
        self.assertIn("сохранён", texts[2])
        self.assertEqual(texts[3], "Аня")
        self.assertIn("администратора", texts[4])  # a non-admin cannot read stats


if __name__ == "__main__":
    unittest.main()
