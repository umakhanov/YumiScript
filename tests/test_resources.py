"""Resource-leak regression checks: no unclosed files or sockets in the product, in-process or in child processes.

A `sitecustomize` hook records every ResourceWarning of every Python process started by these tests into a log file
(warnings are only raised when an object is garbage collected, so a plain exit code would never show a leak)."""
import gc
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
import warnings

from yumiscript_core import db as D
from yumiscript_core.auth_store import AuthStore
from yumiscript_core.telegram_sim import msg, sent, simulator
from test_sessions import HAVE_UVICORN, Server, sid_of
from test_workflow import CLI, cli

HOOK = '''import os, sys, tracemalloc, warnings
tracemalloc.start(10)
warnings.simplefilter("always", ResourceWarning)
LOG = os.environ["RW_LOG"]
_shown = warnings.showwarning


def show(message, category, filename, lineno, file=None, line=None):
    if not issubclass(category, ResourceWarning):
        return _shown(message, category, filename, lineno, file, line)
    where = ""
    try:
        trace = tracemalloc.get_object_traceback(message.source) if getattr(message, "source", None) is not None else None
        where = " | allocated at: " + " <- ".join(x.strip().replace("\\n", " ") for x in trace.format()[-4:]) if trace else ""
    except Exception:
        pass
    with open(LOG, "a", encoding="utf-8") as out:
        out.write(f"[{os.getpid()}] {sys.argv[:3]} {filename}:{lineno}: {message}{where}\\n")


warnings.showwarning = show
'''


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        (self.tmp / "hook").mkdir()
        (self.tmp / "hook" / "sitecustomize.py").write_text(HOOK, encoding="utf-8")
        self.log = self.tmp / "resource-warnings.log"
        self.env = {"PYTHONPATH": str(self.tmp / "hook") + os.pathsep + os.environ.get("PYTHONPATH", ""), "RW_LOG": str(self.log)}
        self.patch = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)  # child processes started by helpers inherit the hook
        self.addCleanup(self.restore)

    def restore(self):
        for key, value in self.patch.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def leaks(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []


class DetectorTests(Base):
    def test_the_hook_really_sees_a_leak_in_a_child_process(self):
        script = self.tmp / "leak.py"
        script.write_text("import gc\nf = open(__file__)\ndel f\ngc.collect()\n", encoding="utf-8")
        subprocess.run([sys.executable, str(script)], check=True, env=os.environ.copy(), timeout=30)
        self.assertTrue(any("unclosed file" in line for line in self.leaks()), self.leaks())


class ChildProcessTests(Base):
    def test_web_servers_dev_and_production_leak_nothing(self):
        for mode in ("dev", "production") if HAVE_UVICORN else ("dev",):  # production needs the optional uvicorn package
            base = self.tmp / mode
            base.mkdir()
            server = Server(mode, base)
            try:
                sid = sid_of(server.call("POST", "/login", {"user": 7, "rotate": True})[2])
                server.call("GET", "/me", sid=sid)
                server.call("POST", "/kick", {"user": 7})
                server.call("POST", "/logout", {}, sid=sid)
                server.call("GET", "/does-not-exist")
            finally:
                server.stop()
        self.assertEqual(self.leaks(), [])

    def test_telegram_sim_run_and_the_bot_leak_nothing(self):
        cli("init", "bot", "--template", "telegram", cwd=self.tmp)
        project = self.tmp / "bot"
        (project / "s.json").write_text('[{"text": "/start", "chat": 5}, {"callback": "name", "chat": 5}, {"text": "Аня", "chat": 5}]')
        result = subprocess.run([*CLI, "telegram-sim", "s.json", "--run", "--redeliver"], cwd=project, capture_output=True, text=True,
                                encoding="utf-8", timeout=90, env=os.environ.copy())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.leaks(), [])

    def test_a_bot_stopped_with_sigterm_leaks_nothing(self):
        cli("init", "bot", "--template", "telegram", cwd=self.tmp)
        project = self.tmp / "bot"
        with simulator([msg(1, 5, "/start")]) as (url, fake):
            env = {**os.environ, "TELEGRAM_BOT_TOKEN": "123456:TEST_TOKEN_NOT_REAL", "TELEGRAM_API_URL": url,
                   "YUMI_DB": str(self.tmp / "b.sqlite")}
            with subprocess.Popen([*CLI, "run"], cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
                import time
                end = time.monotonic() + 20
                while time.monotonic() < end and not sent(fake):
                    time.sleep(0.05)
                child.send_signal(signal.SIGTERM)
                child.wait(20)
        self.assertEqual(self.leaks(), [])


class InProcessTests(unittest.TestCase):
    """Run the library objects directly and force garbage collection: any unclosed handle shows up as a warning."""

    def collect(self):
        gc.collect()

    @staticmethod
    def leaks(caught):
        """Messages of ResourceWarnings, with the allocation trace when tracemalloc is on (python -X tracemalloc=12)."""
        import tracemalloc
        out = []
        for w in caught:
            if issubclass(w.category, ResourceWarning):
                trace = tracemalloc.get_object_traceback(w.source) if getattr(w, "source", None) is not None else None
                out.append(str(w.message) + ("\n" + "\n".join(trace.format()[-8:]) if trace else ""))
        return out

    def test_sqlite_database_calls_close_their_connections(self):
        with warnings.catch_warnings(record=True) as caught, tempfile.TemporaryDirectory() as temp:
            warnings.simplefilter("always", ResourceWarning)
            db = D.open_database(os.path.join(temp, "x.sqlite"))
            D.execute(db, "CREATE TABLE t (a INTEGER)")
            D.execute(db, "INSERT INTO t VALUES (?)", [1])
            D.query(db, "SELECT * FROM t")
            D.close(db)
            self.collect()
        self.assertEqual(self.leaks(caught), [])

    def test_auth_store_files_are_closed(self):
        with warnings.catch_warnings(record=True) as caught, tempfile.TemporaryDirectory() as temp:
            warnings.simplefilter("always", ResourceWarning)
            store = AuthStore(os.path.join(temp, "a.sqlite"))
            store.claim_once("k", 9e12)
            store.revoke_token("j", 9e12)
            store.revoke_user(1, 5)
            self.assertTrue(store.is_revoked("j", 1, 9))
            self.collect()
        self.assertEqual(self.leaks(caught), [])

    def test_the_telegram_client_and_the_simulator_close_every_socket_and_file(self):
        from yumiscript_core.apps_telegram import Bot, register
        from yumiscript_core import concurrency
        with warnings.catch_warnings(record=True) as caught, tempfile.TemporaryDirectory() as temp:
            warnings.simplefilter("always", ResourceWarning)
            concurrency.reset_shutdown()
            seen = []
            with simulator([msg(1, 5, "/start")], failures={"sendMessage": [429, "drop", 502]}) as (url, fake):
                bot = Bot("123456:TEST_TOKEN_NOT_REAL", url, os.path.join(temp, "b.sqlite"))
                register(bot, "command", "start", lambda c: (seen.append(1), bot.call("sendMessage", {"chat_id": 5, "text": "hi"})), None)
                bot.poll(timeout=1)
            self.collect()
        self.assertEqual(self.leaks(caught), [])


if __name__ == "__main__":
    unittest.main()
