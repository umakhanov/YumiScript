"""Route schemas that do the validation (`params`, `body`) and `web.run`, on the development and the production server."""
import http.client
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import signal
import socket
import subprocess
import tempfile
from threading import Thread
import unittest
from urllib.parse import urlsplit

from test_workflow import CLI

try:
    import uvicorn  # noqa: F401
    HAVE_UVICORN = True
except ImportError:  # pragma: no cover
    HAVE_UVICORN = False

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "schemaapp"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class App:
    def __init__(self, base, mode, port=None):
        self.dir = Path(base) / "app"
        if not self.dir.exists():
            shutil.copytree(FIXTURE, self.dir)
        self.port = port or free_port()
        env = {**os.environ, "YUMI_WEB_MODE": mode, "YUMI_PORT": str(self.port), "YUMI_DB": str(Path(base) / "db.sqlite"),
               "PYTHONIOENCODING": "utf-8"}
        self.child = subprocess.Popen([*CLI, "run", "app.yus"], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      text=True, encoding="utf-8", env=env)
        lines = Queue()
        Thread(target=lambda: [lines.put(line.strip()) for line in self.child.stdout], daemon=True).start()
        try:
            lines.get(timeout=15)
        except Exception:
            self.child.kill()
            self.child.wait()
            message = self.child.stderr.read()
            self.child.stderr.close()
            self.child.stdout.close()
            raise AssertionError("server did not start: " + message)

    def call(self, method, path, body=None, content_type="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            raw = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
            conn.request(method, path, raw, {"Content-Type": content_type})
            reply = conn.getresponse()
            data = reply.read()
            try:
                return reply.status, json.loads(data or b"null")
            except ValueError:
                return reply.status, data
        finally:
            conn.close()

    def stop(self):
        if self.child.poll() is None:
            self.child.send_signal(signal.SIGTERM)
            try:
                self.child.wait(12)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        self.child.stderr.close()
        self.child.stdout.close()


class SchemaCases:
    mode = "dev"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.app = App(self.tmp, self.mode)
        self.addCleanup(self.app.stop)

    def test_body_schema_validates_and_the_handler_gets_clean_values(self):
        self.assertEqual(self.app.call("POST", "/items", {"title": "a", "ignored": 1}), (201, {"title": "a"}))
        self.assertEqual(self.app.call("POST", "/items", {"title": "x" * 180})[0], 201)
        for bad in ({"title": ""}, {"title": "x" * 181}, {}, [1], {"title": None}):
            self.assertEqual(self.app.call("POST", "/items", bad)[0], 422, bad)

    def test_json_number_is_not_text_but_form_values_are_converted(self):
        self.assertEqual(self.app.call("POST", "/items", {"title": 5})[0], 422)
        status, data = self.app.call("POST", "/form", b"count=7&name=bob", "application/x-www-form-urlencoded")
        self.assertEqual((status, data), (200, {"count": 7, "name": "bob"}))
        self.assertEqual(self.app.call("POST", "/form", {"count": "7", "name": "bob"})[1], {"count": 7, "name": "bob"})

    def test_bad_json_is_400(self):
        self.assertEqual(self.app.call("POST", "/items", b"not json")[0], 400)

    def test_path_params_schema(self):
        self.app.call("POST", "/items", {"title": "first"})
        self.assertEqual(self.app.call("GET", "/items/1"), (200, {"id": 1, "title": "first"}))
        self.assertEqual(self.app.call("GET", "/items/2")[1], {"error": "not found"})  # a real id that does not exist
        for bad in ("0", "-1", "abc", "99999999999999999999", "1.5", "%D9%A3", "1%20", "%00"):
            self.assertEqual(self.app.call("GET", "/items/" + bad)[0], 404, bad)  # a malformed id names no resource

    def test_unicode_digits_are_not_numbers(self):
        self.assertEqual(self.app.call("POST", "/form", b"count=%D9%A3&name=x", "application/x-www-form-urlencoded")[0], 422)

    def test_run_uses_the_port_from_the_environment(self):
        self.assertEqual(self.app.call("GET", "/items")[0], 200)  # App() connected to YUMI_PORT, not the 8123 in the file


class DevSchema(SchemaCases, unittest.TestCase):
    mode = "dev"


@unittest.skipUnless(HAVE_UVICORN, "uvicorn is not installed")
class ProductionSchema(SchemaCases, unittest.TestCase):
    mode = "production"

    def test_restart_on_the_same_port_right_after_use(self):
        # connections the old server closed stay in TIME_WAIT; the new one must still be able to bind the port
        for _ in range(5):
            self.app.call("GET", "/items")
        port = self.app.port
        self.app.stop()
        again = App(self.tmp, "production", port)
        self.addCleanup(again.stop)
        self.assertEqual(again.call("GET", "/items")[0], 200)


class Misc(unittest.TestCase):
    def test_run_rejects_a_bad_port_variable(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shutil.copytree(FIXTURE, Path(tmp.name) / "app")
        for bad in ("abc", "70000", "-1", "٣"):
            result = subprocess.run([*CLI, "run", "app.yus"], cwd=Path(tmp.name) / "app", capture_output=True, text=True,
                                    env={**os.environ, "YUMI_PORT": bad, "YUMI_DB": str(Path(tmp.name) / "db.sqlite"), "PYTHONIOENCODING": "utf-8"}, timeout=20)
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("YUMI_PORT", result.stderr)


if __name__ == "__main__":
    unittest.main()
