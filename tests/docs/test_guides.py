"""The guides about APIs and language models (docs/GUIDE_API_*.md, docs/GUIDE_AI_*.md) say what really happens: every program of a page is built with the native compiler and run, in the order
of the page, against the servers of the same page (and the local imitator of examples/ai_imitators); what it prints is what the page shows.  The modules are native only, so the blocks are
`fragment`s for test_doc_blocks.py and are run here.  The Russian and the English page must have the same programs.

Run:  python3 -m unittest discover -s tests/docs -t tests/docs -p test_guides.py -v"""
import concurrent.futures
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import doc_blocks  # noqa: E402

FENCE = re.compile(r"^```([^\n]*)\n(.*?)^```[ \t]*$", re.S | re.M)
SERVERS = {"shop.yus": "SHOP", "greeter_server.yus": "GREETER", "service.yus": "SERVICE"}
ENV = {"PATH": "/usr/bin:/bin"}


def compiler():
    return os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")


def page(name):
    """[(info, text)] of a page"""
    return [(m.group(1).strip(), m.group(2)) for m in FENCE.finditer((ROOT / "docs" / name).read_text(encoding="utf-8"))]


class Guides(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="guides_")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.env = dict(ENV)

    def build(self, source, name):
        done = subprocess.run([compiler(), "build", str(source), "-o", str(self.dir / name), "--profile=v3"], capture_output=True, text=True, cwd=ROOT, timeout=900)
        self.assertEqual(done.returncode, 0, "%s: %s" % (source, done.stdout[-1500:] + done.stderr[-1500:]))
        return self.dir / name

    def serve(self, program, **env):
        """-> the address the program prints"""
        log = self.dir / (program.name + ".log")
        with open(log, "wb") as out:
            proc = subprocess.Popen([str(program)], stdout=out, stderr=out, env=dict(self.env, **env), cwd=self.dir)
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        end = time.time() + 30
        while time.time() < end:
            found = re.search(r"http://127\.0\.0\.1:\d+", log.read_text(errors="replace"))
            if found:
                return found.group(0)
            self.assertIsNone(proc.poll(), log.read_text(errors="replace")[-800:])
            time.sleep(0.02)
        self.fail("%s printed no address" % program.name)

    def walk(self, name, programs):
        blocks = page(name)
        ran = 0
        for i, (info, text) in enumerate(blocks):
            file = re.search(r"file=(\S+)", info)
            if file:
                (self.dir / file.group(1)).write_text(text, encoding="utf-8")
            if info == "sh":
                for line in text.splitlines():
                    if line.startswith("yumiscript api generate "):
                        if not (self.dir / "yumiscript-edit").exists():
                            self.build(ROOT / "selfhost/cli/edit.yus", "yumiscript-edit")
                        words = line.replace("http://127.0.0.1:8000", self.env.get("SHOP", "")).split()[1:]
                        done = subprocess.run([str(self.dir / "yumiscript-edit"), *words], capture_output=True, text=True, cwd=self.dir, env=ENV, timeout=60)
                        self.assertEqual((done.returncode, done.stderr), (0, ""), line)
                continue
            if not file or not file.group(1).endswith(".yus"):
                continue
            with self.subTest(page=name, program=file.group(1)):
                program = self.build(self.dir / file.group(1), file.group(1)[:-4])
                if file.group(1) in SERVERS:
                    self.env[SERVERS[file.group(1)]] = self.serve(program, PORT="0")
                else:
                    self.assertEqual(blocks[i + 1][0], "text output", "the page does not show what the program prints")
                    done = subprocess.run([str(program)], capture_output=True, text=True, cwd=self.dir, env=self.env, timeout=60)
                    self.assertEqual((done.returncode, done.stdout, done.stderr), (0, blocks[i + 1][1], ""))
                ran += 1
        self.assertEqual(ran, programs)

    def test_api(self):
        for name in ("GUIDE_API_RU.md", "GUIDE_API_EN.md"):
            self.env = dict(ENV)
            self.walk(name, 8)

    def test_ai(self):
        imitator = self.build(ROOT / "examples/ai_imitators/openai.yus", "imitator")
        for name in ("GUIDE_AI_RU.md", "GUIDE_AI_EN.md"):
            self.env = dict(ENV)
            self.env["AI"] = self.serve(imitator, IMITATOR_PORT="0") + "/v1"
            self.walk(name, 7)
            signed = {"Content-Type": "application/json", "Authorization": "Bearer only-for-trying"}
            request = urllib.request.Request(self.env["SERVICE"] + "/ask", b'{"question": "Hello"}', dict(signed))
            with urllib.request.urlopen(request, timeout=20) as answer:
                self.assertEqual(answer.read().decode(), "".join("data: %s\n\n" % line for line in ('{"text": "You "}', '{"text": "said: "}', '{"text": "Hello"}', "[DONE]")))
            # many users at once, each with a stream of its own
            def ask(n):
                one = urllib.request.Request(self.env["SERVICE"] + "/ask", b'{"question": "u%d"}' % n, signed)
                with urllib.request.urlopen(one, timeout=60) as given:
                    return given.read().decode()
            with concurrent.futures.ThreadPoolExecutor(30) as pool:
                for n, text in enumerate(pool.map(ask, range(30))):
                    self.assertTrue(text.endswith('data: {"text": "u%d"}\n\ndata: [DONE]\n\n' % n), text)
            request.remove_header("Authorization")
            with self.assertRaises(urllib.error.HTTPError) as refused:
                urllib.request.urlopen(request, timeout=20)
            self.assertEqual(refused.exception.code, 401)

    def test_both_languages_have_the_same_programs(self):
        for name in ("API", "AI"):
            self.assertEqual(page("GUIDE_%s_RU.md" % name), page("GUIDE_%s_EN.md" % name))

    def test_the_blocks_are_known_to_the_other_checks(self):
        for name in ("GUIDE_API_RU.md", "GUIDE_AI_RU.md"):
            for block in doc_blocks.blocks(Path("docs") / name):
                self.assertFalse(block.is_yumiscript and block.mode != "fragment", block.id)


if __name__ == "__main__":
    unittest.main()
