"""A bot without a database that has had tens of thousands of updates: every one is answered once, also when Telegram brings it again across the bound of what the bot remembers (20,000),
the memory stands still and an update costs what it cost at the beginning.  Telegram is a stand-in made here.
Run:  cd tests/apps && python3 -m unittest -v test_many_updates"""
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

import appsupport as A

BOT = """import std.telegram as telegram
let bot = telegram.bot()
telegram.limits(bot, 0, 3, 0)
var seen = 0
telegram.on(bot, "my_chat_member", fn(ctx) { seen = seen + 1 })
telegram.command(bot, "count", fn(ctx) => telegram.reply(ctx, str(seen)))
telegram.run(bot, timeout = 1)
"""
BOUND = 20_000


class Telegram(http.server.BaseHTTPRequestHandler):
    """gives what stands in `waiting` in hundreds, whatever is confirmed: also an update that was given before"""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        S, result = self.server, True
        if self.path.endswith("getUpdates"):
            with S.lock: result, S.waiting = S.waiting[:100], S.waiting[100:]
            if not result:
                S.empty += 1
                time.sleep(0.02)
        elif self.path.endswith("sendMessage"):
            S.said.append(body["text"])
            result = {"message_id": 1}
        data = json.dumps({"ok": True, "result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ManyUpdates(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="yumiscript-many-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "bot.yus").write_text(BOT)
        done = subprocess.run(A.compiler_command(self.dir / "bot.yus", self.dir / "bot"), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Telegram)
        self.server.waiting, self.server.said, self.server.empty, self.server.lock = [], [], 0, threading.Lock()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.process = subprocess.Popen([self.dir / "bot"], stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "TELEGRAM_BOT_TOKEN": "123456:TEST", "TELEGRAM_API_URL": f"http://127.0.0.1:{self.server.server_port}"})
        self.addCleanup(lambda: (self.process.kill(), self.process.wait()))

    def cpu(self):
        words = Path(f"/proc/{self.process.pid}/stat").read_text().rsplit(")", 1)[1].split()
        return (int(words[11]) + int(words[12])) / os.sysconf("SC_CLK_TCK")

    def memory(self): return int(Path(f"/proc/{self.process.pid}/status").read_text().split("VmRSS:")[1].split()[0]) // 1024

    def give(self, updates):
        """the seconds of processor that they cost"""
        before = self.cpu()
        with self.server.lock: self.server.waiting = updates
        end = time.monotonic() + 120
        while self.server.waiting and time.monotonic() < end: time.sleep(0.01)
        seen = self.server.empty
        while self.server.empty < seen + 2 and time.monotonic() < end: time.sleep(0.01)
        self.assertLess(time.monotonic(), end, "the bot is stuck")
        return self.cpu() - before

    def member(self, numbers): return [{"update_id": n, "my_chat_member": {"from": {"id": n % 50 + 1, "is_bot": False, "first_name": "T"}, "chat": {"id": n % 50 + 1, "type": "private"}, "date": 1}} for n in numbers]

    def count(self, number):
        self.give([{"update_id": number, "message": {"message_id": 1, "from": {"id": 9, "is_bot": False, "first_name": "T"}, "chat": {"id": 9, "type": "private"}, "date": 1, "text": "/count"}}])
        return int(self.server.said[-1])

    def test_an_update_costs_the_same_and_is_answered_once(self):
        self.give(self.member(range(1, 5001)))
        first = self.give(self.member(range(5001, 10_001)))
        self.give(self.member(range(10_001, BOUND + 1001)))
        memory = self.memory()
        late = self.give(self.member(range(BOUND + 1001, BOUND + 6001)))
        print(f"\n5000 updates: {first / 5:.2f} ms each at the beginning, {late / 5:.2f} ms behind {BOUND}; {memory} MB", end=" ")
        self.assertLess(late, first * 2 + 0.3)
        # the last ones come again, among them the whole of what is remembered but what the bound took
        last = BOUND + 6000
        self.assertEqual(self.count(last + 1), last)
        self.give(self.member(range(last - BOUND + 200, last + 1)))
        self.assertEqual(self.count(last + 2), last, "nothing was handled twice")
        self.give(self.member(list(range(last + 3, last + 103)) * 5))
        self.assertEqual(self.count(last + 103), last + 100)
        self.give(self.member(range(last + 104, last + BOUND)))
        self.assertLess(self.memory(), memory * 1.5 + 8)


if __name__ == "__main__":
    unittest.main()
