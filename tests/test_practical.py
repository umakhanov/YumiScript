"""Loopback HTTP tests for installed YumiScript application templates."""
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import concurrent.futures
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from threading import Thread
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import native_cli
from test_browser import chrome_path, sync_playwright, wait_true
from test_workflow import CLI, cli, serve
from yumiscript_core.apps_telegram import Bot, TelegramError
from yumiscript_core.stdlib_io import backup_sql

TOKEN = "123:local_test_only"
ADMIN = "local_test_admin_1234567890"


class FakeTelegram(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        method = self.path.rsplit("/", 1)[-1]
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        data = raw if self.headers.get("Content-Type","").startswith("multipart/") else json.loads(raw)
        self.server.calls.append((method, data))
        status = 200
        if method == "getUpdates":
            if self.server.failures:
                status = self.server.failures.pop(0)
                if status == 0:
                    return
            time.sleep(0.015)
            result = [u for u in self.server.updates if u["update_id"] >= data["offset"]]
        elif method == "badMethod":
            status = 400
            result = None
        else:
            result = {"message_id": 41}
        payload = {"ok": True, "result": result} if status == 200 else {
            "ok": False, "error_code": status, "description": TOKEN,
            "parameters": {"retry_after": 1}}
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass


@contextmanager
def simulator(updates, failures=()):
    with ThreadingHTTPServer(("127.0.0.1", 0), FakeTelegram) as server:
        server.updates, server.failures, server.calls = updates, list(failures), []
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": .025}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", server
        finally:
            server.shutdown()
            worker.join(3)


@contextmanager
def bot_process(project, env, command=None):
    with subprocess.Popen([*(command or CLI), "run"], cwd=project, env=env, stderr=subprocess.PIPE) as bot:
        try:
            yield bot
        finally:
            bot.terminate()
            try:
                bot.wait(6)
            except subprocess.TimeoutExpired:
                bot.kill()
                bot.wait()


def update(number, text=None, callback=None, chat=7):
    sender = {"id": chat, "first_name": "Test"}
    msg = {"chat": {"id": chat}, "from": sender, "message_id": number}
    if callback is not None:
        return {"update_id": number, "callback_query": {"id": "q", "from": sender, "message": msg, "data": callback}}
    msg["text"] = text
    return {"update_id": number, "message": msg}


def wait_for(predicate, child, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and child.poll() is None:
        if predicate():
            return
        time.sleep(.025)
    raise AssertionError(child.stderr.read().decode() if child.poll() is not None else "bot timed out")


def request(url, method="GET", body=None, token=None, extra=None):
    headers = dict(extra or {})
    if token:
        headers["Authorization"] = "Bearer " + token
    if isinstance(body, dict):
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    try:
        response = urlopen(Request(url, body, headers, method=method), timeout=4)
    except HTTPError as exc:
        response = exc
    with response:
        return response.status, response.read().decode(), response.headers


class PracticalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def scaffold(self, name):
        # the website and the panel of the fullstack template use what the reference has not (std.ui, web.page): they are created, tested and run by the native `yumiscript`
        run = native_cli.cli if name in ("website", "fullstack") else cli
        run("init", name, "--template", name, cwd=self.base)
        project = self.base / name
        run("test", cwd=project)
        self.assertTrue((project/"env.example").is_file())
        return project

    def test_long_polling_and_restart(self):
        project = self.scaffold("telegram")
        updates = [update(8, "/start"),update(9,callback="name"),update(10,"Ada"),update(11,"/profile")]
        with simulator(updates, [0, 429]) as (endpoint, fake):
            env = dict(os.environ, TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_API_URL=endpoint,
                       YUMI_DB=str(self.base/"bot.sqlite"))
            with bot_process(project, env) as child:
                wait_for(lambda: any(m == "getUpdates" and p["offset"] == 12 for m,p in fake.calls), child)
            self.assertTrue(any(m == "answerCallbackQuery" for m,_ in fake.calls))
            self.assertTrue(any(m == "sendMessage" and p["text"] == "Ada" for m,p in fake.calls))
            fake.calls.clear()
            with bot_process(project, env) as child:
                wait_for(lambda: bool(fake.calls), child)
            self.assertEqual(fake.calls[0][1]["offset"],12)
            self.assertFalse(any(m == "sendMessage" for m,_ in fake.calls))
            with self.assertRaises(TelegramError) as err:
                Bot(TOKEN,endpoint).call("badMethod")
            self.assertEqual(err.exception.code,400)
            self.assertNotIn(TOKEN,str(err.exception))

    def test_webhook_secret_with_vm(self):
        project = self.base
        source = project/"webhook.yus"
        source.write_text('''
import std.web as web
import std.telegram as tg
import std.system as sys
let bot=tg.bot(sys.getenv("TK"),sys.getenv("EP"))
let app=web.app()
tg.command(bot,"start",fn(ctx) => tg.reply(ctx,"hello"))
web.route(app,"POST","/hook",tg.webhook(bot,"test_secret"))
web.serve(app,0)
''')
        with simulator([]) as (endpoint,fake):
            from unittest.mock import patch
            with patch.dict(os.environ,TK=TOKEN,EP=endpoint):
                with serve(project,self.base/"unused.db","run","--vm",source) as (url,_):
                    self.assertEqual(request(url+"/hook","POST",update(1,"/start"))[0],403)
                    self.assertFalse(fake.calls)
                    self.assertEqual(request(url+"/hook","POST",update(1,"/start"),extra={
                        "X-Telegram-Bot-Api-Secret-Token":"test_secret"})[0],200)
                    self.assertEqual(fake.calls[0][1]["text"],"hello")

    def test_fullstack_deploy_panel_bot_and_rollback(self):
        from unittest.mock import patch
        project=self.scaffold("fullstack")
        db=self.base/"community.db"
        dest=self.base/"releases"
        native_cli.cli("deploy","--to",dest,cwd=project)
        with simulator([update(1,"/subscribe")]) as (endpoint,fake):
            env=dict(TELEGRAM_BOT_TOKEN=TOKEN,TELEGRAM_API_URL=endpoint,
                     YUMI_ADMIN_TOKEN=ADMIN,YUMI_DB=str(db))
            with patch.dict(os.environ,env):
                with bot_process(project,dict(os.environ,YUMI_ROLE="bot"),native_cli.native()) as child:
                    wait_for(lambda: any(m=="getUpdates" and p["offset"]==2 for m,p in fake.calls),child,90)  # a run builds the program first
                with native_cli.serve(self.base,db,"run","--release",dest) as (url,_):
                    self.assertEqual(request(url)[0],401)
                    self.assertIn("Войти",request(url)[1])
                    form = {"Content-Type":"application/x-www-form-urlencoded"}
                    # urllib follows the redirect without preserving cookies: the
                    # authenticated GET below is sent with an explicit cookie jar.
                    from http.cookiejar import CookieJar
                    from urllib.request import build_opener, HTTPCookieProcessor
                    browser = build_opener(HTTPCookieProcessor(CookieJar()))
                    with browser.open(Request(url+"/login",urlencode({"token":ADMIN}).encode(),form),timeout=4) as page:
                        self.assertIn("Активных подписок: 1",page.read().decode())
                    forged = Request(url+"/settings",urlencode({"title":"forged"}).encode(),
                                     {**form,"Origin":"http://elsewhere.test"})
                    with self.assertRaises(HTTPError) as fault:
                        browser.open(forged,timeout=4)
                    self.assertEqual(fault.exception.code,403)
                    fault.exception.close()
                    self.assertEqual(request(url+"/notify","POST",{"chat":99,"text":"Hi"},ADMIN)[0],403)
                    self.assertEqual(request(url+"/notify","POST",{"chat":7,"text":"Hi"},ADMIN)[0],200)
                    self.assertEqual(request(url+"/settings","POST",{"title":"New title"},ADMIN)[0],200)
                    self.assertIn("notification",request(url+"/audit",token=ADMIN)[1])
                entry=project/"src/main.yus"
                entry.write_text(entry.read_text(encoding="utf-8").replace("Активных подписок","Пользователей"),encoding="utf-8")
                native_cli.cli("deploy","--to",dest,cwd=project)
                native_cli.cli("rollback","--to",dest,cwd=project)
                with native_cli.serve(self.base,db,"run","--release",dest) as (url,_):
                    page=request(url,token=ADMIN)[1]
                    self.assertIn("New title",page)
                    self.assertIn("Активных подписок: 1",page)
                backup=self.base/"backup.db"
                backup_sql(db,backup)
                with closing(sqlite3.connect(backup)) as copy:
                    self.assertEqual(copy.execute("SELECT COUNT(*) FROM activity").fetchone()[0],2)

    def test_website_persistence_and_http_methods(self):
        project=self.scaffold("website")
        db=self.base/"website.db"
        with native_cli.serve(project,db,"run") as (url,_):
            data=urlencode({"title":"<hello>"}).encode()
            self.assertEqual(request(url+"/ideas","POST",data,extra={"Content-Type":"application/x-www-form-urlencoded"})[0],201)
            self.assertEqual(request(url,"HEAD")[:2],(200,""))
            self.assertIn("HEAD",request(url,"OPTIONS")[2]["Allow"])
            self.assertEqual(request(url+"/ideas","POST",{},extra={"Origin":"http://elsewhere.test"})[0],403)
        with native_cli.serve(project,db,"run") as (url,_):
            self.assertIn("&lt;hello&gt;",request(url)[1])

    def test_crud_and_parallel_production_clients(self):
        from unittest.mock import patch
        import importlib.util
        env = dict(YUMI_API_TOKEN=ADMIN, YUMI_DB=str(self.base/"api.db"))
        if importlib.util.find_spec("uvicorn") and "YUMI_TEST_EXE" not in os.environ:
            env["YUMI_WEB_MODE"]="production"
        project = self.scaffold("api")
        with patch.dict(os.environ,env):
            with serve(project,self.base/"unused.db","run") as (url,_):
                # The production transport announces the port just before starting its loop.
                deadline=time.monotonic()+3
                while True:
                    try:
                        self.assertEqual(request(url+"/health")[0],200)
                        break
                    except OSError:
                        if time.monotonic()>deadline: raise
                        time.sleep(.05)
                self.assertEqual(request(url+"/items")[0],401)
                self.assertEqual(request(url+"/items","POST",{"title":5},ADMIN)[0],400)
                with concurrent.futures.ThreadPoolExecutor(4) as pool:
                    statuses=list(pool.map(lambda x: request(url+"/items","POST",{"title":f"item{x}"},ADMIN)[0],range(12)))
                self.assertEqual(statuses,[201]*12)
                self.assertEqual(len(json.loads(request(url+"/items",token=ADMIN)[1])),12)
                self.assertEqual(request(url+"/items/1","PATCH",{"title":"edited"},ADMIN)[0],200)
                self.assertEqual(request(url+"/items/1","DELETE",token=ADMIN)[0],204)
                self.assertEqual(request(url+"/items/1",token=ADMIN)[0],404)

    def test_http_json_client_and_reload_revision(self):
        from unittest.mock import patch
        from yumiscript_core.stdlib_io import request_json
        project=self.scaffold("website")
        with patch.dict(os.environ,YUMI_DEV_RELOAD="1"):
            with native_cli.serve(project,self.base/"web.db","run") as (url,_):
                status, revision, _ = request(url+"/__yumiscript_reload")
                self.assertEqual(status,200)
                page=request(url)[1]
                self.assertIn(revision,page)
                self.assertIn("location.reload()",page)
            with native_cli.serve(project,self.base/"web.db","run") as (url,_):
                self.assertNotEqual(request(url+"/__yumiscript_reload")[1],revision)
        api=self.scaffold("api")
        with serve(api,self.base/"unused.db","run") as (url,_):
            self.assertEqual(request_json("GET",url+"/hello/YumiScript",query={"x":["1","2"]},
                                          timeout=2)["json"],{"hello":"YumiScript"})

    def test_media_and_local_upload(self):
        from yumiscript_core.apps_telegram import media, upload
        with simulator([]) as (endpoint, fake):
            bot = Bot(TOKEN, endpoint)
            item = self.base/"sample.txt"
            item.write_bytes(b"fixture bytes")
            upload(bot, 7, "document", item, "Caption")
            media(bot,7,"photo","file-id")
            self.assertEqual(fake.calls[0][0],"sendDocument")
            self.assertIn(b'name="document"; filename="sample.txt"',fake.calls[0][1])
            self.assertIn(b"fixture bytes",fake.calls[0][1])
            self.assertEqual(fake.calls[1][1]["photo"],"file-id")

    @unittest.skipIf(sync_playwright is None or chrome_path() is None, "Playwright or Chromium is unavailable")
    def test_site_script_updates_visible_state(self):
        """The script of the page in a real browser (before J-11 it ran in Node with a hand-made document)."""
        project = self.scaffold("website")
        with native_cli.serve(project,self.base/"ui.db","run") as (url,_), sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=chrome_path(), args=["--no-sandbox"])
            try:
                page = browser.new_context(color_scheme="light").new_page()
                problems = []
                page.on("pageerror", lambda e: problems.append(str(e)))
                page.on("console", lambda m: problems.append(m.text) if m.type in ("error", "warning") else None)
                page.goto(url)
                page.click("#theme")
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "dark")
                page.reload()
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "dark")        # saved
                page.fill("#title", "<user idea>")
                page.click("#idea button")
                wait_true(page, "document.querySelector('#status').textContent.length > 0")
                first = page.locator("#list li").first
                self.assertEqual(first.text_content(), "<user idea>")
                self.assertEqual(first.locator("*").count(), 0)                                          # text, not markup
                self.assertEqual(page.input_value("#title"), "")
                self.assertEqual(problems, [])                                                           # the content policy is respected too
            finally:
                browser.close()
            self.assertIn("&lt;user idea&gt;",request(url)[1])

