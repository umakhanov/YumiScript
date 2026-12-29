"""std.ai with several providers (1.0): one client program (tests/apps/yus/ai_providers.yus) against the five local imitators of examples/ai_imitators, all written in YumiScript.

The imitators check the documented request formats strictly (an unknown or missing field is a 400) and inject faults; they are NOT the real services, which are not measured here.
The program is the same for every provider: only its arguments (provider name, address, key) differ.  Its output is compared with tests/fixtures/ai_providers/PROVIDER.txt.
The key and its derived forms may appear in no output of any call, failed or not, and not in the message of an uncaught error.

Run: python3 -m unittest discover -s tests/apps -p test_ai_providers.py -v"""
import base64
import os
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import appsupport as A

ROOT = A.ROOT
KEY = "fake-key-0123456789"
WRONG = "wrong-key-987654321"
BASE = {"openai": "/v1", "llamacpp": "/v1", "anthropic": "/v1", "gemini": "/v1beta", "ollama": ""}
FORMS = [f for k in (KEY, WRONG) for f in (k, base64.b64encode(k.encode()).decode())]

UNCAUGHT = '''import std.ai as ai
import std.cli as cli
let a = cli.args()
let c = ai.client(a[0], a[2], a[3], a[1])
print(ai.chat(c, "Hi", {}))
'''
COMPATIBLE = '''import std.ai as ai
import std.cli as cli
import std.json as json
let c = ai.client(cli.args()[0], cli.args()[1], "m1")
fn add(a, b) { return a + b }
let s = ai.stream(c, "a b")
var n = 0
while s.next() { n = n + 1 }
print(json.encode([ai.chat(c, "Hi"), n, s.reply()["text"], ai.ask(c, "Hi")["usage"], ai.structured(c, "x", {"n": "int"}), ai.run(c, "use add {\\"a\\": 1, \\"b\\": 2}", [ai.tool("add", "Adds", {"a": "int", "b": "int"}, add)])["text"]]))
try { ai.chat(ai.client(cli.args()[0], cli.args()[1], "fault-429"), "Hi") } catch e { print(e, ai.failure(e)) }
'''


def build(source, out):
    done = subprocess.run(A.compiler_command(source, out, absolute=True), capture_output=True, text=True, cwd=ROOT, timeout=900)
    if done.returncode:
        raise AssertionError("native build of %s failed: %s" % (source, done.stdout[-1500:] + done.stderr[-1500:]))
    return out


class Imitator:
    def __init__(self, exe, log):
        self.log = open(log, "wb+")
        self.proc = subprocess.Popen([str(exe)], stdout=self.log, stderr=subprocess.STDOUT, env={"PATH": "/nonexistent", "IMITATOR_KEY": KEY, "IMITATOR_PORT": "0"})
        end = time.time() + 30
        self.port = None
        while self.port is None:
            found = re.search(rb"127\.0\.0\.1:(\d+)", Path(log).read_bytes())
            if found:
                self.port = int(found.group(1))
            elif time.time() > end or self.proc.poll() is not None:
                raise AssertionError("the imitator did not start: %r" % Path(log).read_bytes()[-500:])
            else:
                time.sleep(0.02)

    def close(self):
        self.proc.kill()
        self.proc.wait()
        self.log.close()


class ProviderTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="ai_providers_")
        cls.dir = Path(cls.tmp.name)
        cls.client = build(ROOT / "tests/apps/yus/ai_providers.yus", cls.dir / "client")
        for name, text in (("uncaught", UNCAUGHT), ("compatible", COMPATIBLE)):
            (cls.dir / (name + ".yus")).write_text(text)
            build(cls.dir / (name + ".yus"), cls.dir / name)
        cls.running = {n: Imitator(build(ROOT / "examples/ai_imitators" / (n + ".yus"), cls.dir / ("im_" + n)), cls.dir / (n + ".log")) for n in BASE}

    @classmethod
    def tearDownClass(cls):
        for im in cls.running.values():
            im.close()
        cls.tmp.cleanup()

    def run_client(self, exe, *args, env=None):
        return subprocess.run([str(self.dir / exe), *args], capture_output=True, text=True, timeout=120, env=dict({"PATH": "/nonexistent"}, **(env or {})))

    def url(self, provider):
        return "http://127.0.0.1:%d%s" % (self.running[provider].port, BASE[provider])

    def clean(self, text):
        for form in FORMS:
            self.assertNotIn(form, text)

    def one(self, provider):
        work = self.dir / ("files_" + provider)
        work.mkdir()
        done = self.run_client("client", provider, self.url(provider), KEY, str(work))
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertEqual(re.sub(r"\S*/(ai_providers\.yus:)", r"\1", done.stdout), (ROOT / "tests/fixtures/ai_providers" / (provider + ".txt")).read_text(encoding="utf-8"))
        self.clean(done.stdout + done.stderr)

    def test_openai(self):
        self.one("openai")

    def test_llamacpp(self):
        self.one("llamacpp")

    def test_anthropic(self):
        self.one("anthropic")

    def test_gemini(self):
        self.one("gemini")

    def test_ollama(self):
        self.one("ollama")

    def test_uncaught_error_has_no_key(self):
        for provider in BASE:
            for model in ("fault-401", "fault-500", "fault-json", "fault-shape"):
                with self.subTest(provider=provider, model=model):
                    done = self.run_client("uncaught", provider, self.url(provider), KEY, model)
                    self.assertEqual(done.returncode, 1)
                    self.assertIn("std.ai: ", done.stderr)
                    self.clean(done.stdout + done.stderr)

    def test_a_server_known_by_its_address(self):
        done = self.run_client("compatible", self.url("openai"), KEY)
        self.assertEqual(done.returncode, 0, done.stderr)
        first, second = done.stdout.splitlines()
        self.assertEqual(first, '["You said: Hi",4,"You said: a b",{"input":11,"output":5,"total":16},{"n":7},"Tool said: 3"]')
        self.assertEqual(re.sub(r"^\S*\.yus:\d+:\d+: ", "", second), "AI provider returned HTTP 429 {kind: rate_limit, provider: compatible, status: 429, retry_after: null, message: AI provider returned HTTP 429}")
        self.clean(done.stdout + done.stderr)

    def test_the_template_ai_talks(self):
        # yumiscript init --template ai: a conversation with a service, its history, a broken answer that does not end the program
        build(ROOT / "yumiscript_core/templates/ai/src/main.yus", self.dir / "template")
        for provider in ("openai", "llamacpp"):
            with self.subTest(provider=provider):
                env = {"PATH": "/nonexistent", "AI_BASE_URL": self.url(provider), "AI_TOKEN": KEY, "AI_MODEL": "m1", "AI_PROVIDER": ""}
                done = subprocess.run([str(self.dir / "template")], input="Hello\nHow are you\n/quit\n", capture_output=True, text=True, timeout=60, env=env)
                ask = "You (/quit to exit): "
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, ask + "You said: Hello\n" + ask + "You said: How are you\n" + ask, ""))
                done = subprocess.run([str(self.dir / "template")], input="Hello\n/quit\n", capture_output=True, text=True, timeout=60, env=dict(env, AI_MODEL="fault-cut"))
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("\nNo answer: ", done.stdout)
                self.clean(done.stdout + done.stderr)

    def test_no_key_in_the_program_source_is_needed(self):
        # null reads the usual variable
        source = self.dir / "from_env.yus"
        source.write_text('import std.ai as ai\nimport std.cli as cli\nprint(ai.chat(ai.client("openai", null, "m1", cli.args()[0]), "Hi"))\n')
        build(source, self.dir / "from_env")
        done = self.run_client("from_env", self.url("openai"), env={"OPENAI_API_KEY": KEY})
        self.assertEqual((done.returncode, done.stdout), (0, "You said: Hi\n"), done.stderr)
        # and OPENAI_BASE_URL is the address when the program names none
        source.write_text('import std.ai as ai\nprint(ai.chat(ai.client("openai", null, "m1"), "Hi"))\n')
        build(source, self.dir / "from_env")
        done = self.run_client("from_env", env={"OPENAI_API_KEY": KEY, "OPENAI_BASE_URL": self.url("openai")})
        self.assertEqual((done.returncode, done.stdout), (0, "You said: Hi\n"), done.stderr)


if __name__ == "__main__":
    unittest.main()
