"""Stage J: native std.game (selfhost/std/game.yus) against the Python reference (yumiscript_core/apps_game.py), and the example apps that use std.game / std.ai.

  * tests/apps/yus/game_scenarios.yus (about 60 calls: argument checks, every error text, escaping, float formatting, identity of a world, a page of 7 scenes): the reference and
    the native build print the same thing (reference run-time errors carry FILE:LINE:COL, removed);
  * examples/apps/game.yus, serve_game.yus, ai_chat.yus build natively (unchanged files);
  * examples/apps/game.yus is executed; serve_game is served by the reference and by the native build and `GET /` must give the same status, content type and body (the
    program as shipped listens on port 8000: it is run as shipped when that port is free, and as a copy that differs only in the port number otherwise);
  * examples/apps/ai_chat.yus is run by the reference and by the native build with the same stdin against a fake provider on loopback (tests/apps/test_ai_native.py) and
    must print the same and send the same requests (including the Authorization header);
  * the Rust VM refuses std.game and std.ai with exit code 3 (not a differential: it has no implementation; SKIPPED with the reason when no Rust VM is built).

Run: python3 -m unittest discover -s tests/apps -p test_game_native.py -v
"""
import http.client
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import appsupport as A
from test_ai_native import Provider, strip_positions, EMPTY

ROOT = A.ROOT


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def port_free(port):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def fetch(port, path="/"):
    deadline = time.time() + 20
    while True:
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                c.request("GET", path)
                r = c.getresponse()
                return r.status, r.getheader("Content-Type"), r.read().decode("utf-8")
            finally:
                c.close()
        except OSError:
            if time.time() > deadline:
                raise
            time.sleep(0.1)


class Serving:
    def __init__(self, argv, env, cwd):
        self.proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env, cwd=cwd, start_new_session=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stderr.close()


class GameTests(unittest.TestCase):
    def test_scenarios_match_the_reference(self):
        source = "tests/apps/yus/game_scenarios.yus"
        elf = A.build(source, absolute=True)
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / source)], capture_output=True, text=True, cwd=ROOT, timeout=600)
        nat = subprocess.run([str(elf)], capture_output=True, text=True, env=EMPTY, cwd="/", timeout=600)
        self.assertEqual(ref.returncode, 0, ref.stderr[-500:])
        self.assertEqual(nat.returncode, 0, nat.stderr[-500:])
        self.assertEqual(nat.stdout, ref.stdout)          # full texts, positions included (real paths on both sides)
        self.assertGreater(len(nat.stdout), 30000)
        # the same under GC stress
        stressed = subprocess.run([str(elf)], capture_output=True, text=True, env=dict(EMPTY, YUMI_GC_STRESS="3"), cwd="/", timeout=900)
        self.assertEqual(stressed.stdout, nat.stdout)

    def test_examples_build_natively(self):
        for path in ("examples/apps/game.yus", "examples/apps/serve_game.yus", "examples/apps/ai_chat.yus"):
            with self.subTest(path=path):
                elf = A.build(path)
                self.assertTrue(Path(elf).is_file())

    def test_game_example_runs(self):
        elf = A.build("examples/apps/game.yus")
        nat = subprocess.run([str(elf)], capture_output=True, text=True, env=EMPTY, cwd="/", timeout=60)
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / "examples/apps/game.yus")], capture_output=True, text=True, cwd=ROOT, timeout=120)
        self.assertEqual((nat.returncode, nat.stdout, nat.stderr), (ref.returncode, ref.stdout, ref.stderr))
        self.assertEqual(nat.returncode, 0)

    def test_serve_game_gives_the_same_page(self):
        work = Path(tempfile.mkdtemp(prefix="j_game_"))
        self.addCleanup(shutil.rmtree, work, True)
        shipped = port_free(8000)
        port = 8000 if shipped else free_port()
        shutil.copy(ROOT / "examples/apps/game.yus", work / "game.yus")
        text = (ROOT / "examples/apps/serve_game.yus").read_text()
        self.assertIn("8000", text)
        (work / "serve_game.yus").write_text(text if shipped else text.replace("8000", str(port)))
        out = work / "serve_game"
        done = subprocess.run(A.compiler_command(work / "serve_game.yus", out), capture_output=True, text=True, cwd=ROOT, timeout=900)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        env = dict(os.environ)
        with Serving([sys.executable, str(ROOT / "yumiscript.py"), "run", str(work / "serve_game.yus")], env, work) as ref_server:
            ref = fetch(port)
        # wait until the port is free again before the native server takes it
        for _ in range(50):
            if port_free(port):
                break
            time.sleep(0.1)
        with Serving([str(out)], EMPTY, work) as nat_server:
            nat = fetch(port)
            self.assertIsNone(nat_server.proc.poll())
            missing = fetch(port, "/nothing-here")
        self.assertEqual(ref[0], 200)
        self.assertEqual(nat, ref)
        self.assertIn("<canvas width=\"480\" height=\"240\">", nat[2])
        self.assertEqual(missing[0], 404)

    def test_ai_chat_example(self):
        elf = A.build("examples/apps/ai_chat.yus")
        provider = Provider()
        self.addCleanup(provider.close)
        env = {"AI_BASE_URL": "http://127.0.0.1:%d/v1" % provider.port, "AI_TOKEN": "fake-token-1", "AI_MODEL": "ok"}
        stdin = "hello\nsecond é turn\n/quit\n"
        provider.seen.clear()
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / "examples/apps/ai_chat.yus")], capture_output=True, text=True, input=stdin,
                             env=dict(os.environ, **env), cwd=ROOT, timeout=120)
        ref_seen = list(provider.seen)
        provider.seen.clear()
        nat = subprocess.run([str(elf)], capture_output=True, text=True, input=stdin, env=dict(EMPTY, **env), cwd="/", timeout=120)
        nat_seen = list(provider.seen)
        self.assertEqual(ref.returncode, 0, ref.stderr[-500:])
        self.assertEqual((nat.returncode, nat.stdout), (ref.returncode, ref.stdout))
        self.assertIn("hello", nat.stdout)
        self.assertEqual(len(nat_seen), 2)
        for r, n in zip(ref_seen, nat_seen):
            for field in ("method", "target", "host", "type", "auth", "body"):
                self.assertEqual(r[field], n[field], field)
        self.assertEqual(nat_seen[0]["auth"], "Bearer fake-token-1")
        self.assertIn("second \\u00e9 turn", nat_seen[1]["body"])

    def test_ai_chat_without_provider_fails_like_the_reference(self):
        elf = A.build("examples/apps/ai_chat.yus", absolute=True)
        env = {"AI_BASE_URL": "http://127.0.0.1:%d/v1" % free_port(), "AI_MODEL": "ok"}
        stdin = "hello\n"
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / "examples/apps/ai_chat.yus")], capture_output=True, text=True, input=stdin,
                             env=dict(os.environ, **env), cwd=ROOT, timeout=120)
        nat = subprocess.run([str(elf)], capture_output=True, text=True, input=stdin, env=dict(EMPTY, **env), cwd="/", timeout=120)
        self.assertNotEqual(ref.returncode, 0)
        self.assertEqual(nat.returncode, ref.returncode)
        self.assertEqual(nat.stdout, ref.stdout)
        self.assertIn("AI provider connection failed", nat.stderr)
        self.assertEqual(nat.stderr.splitlines()[0], ref.stderr.splitlines()[0])

    def test_generated_page_runs_in_headless_chrome(self):
        """The page std.game writes is a browser app: executed in Chrome its script must parse the embedded JSON and start the first scene (`<output>` shows `NAME \u00b7 0`)."""
        chrome = None
        for name in (os.environ.get("YUMI_TEST_CHROME", ""), "google-chrome", "chromium", "chromium-browser", "chrome"):
            chrome = shutil.which(name) if name else None
            if chrome:
                break
        if not chrome:
            raise unittest.SkipTest("no Chrome/Chromium found (set YUMI_TEST_CHROME)")
        work = Path(tempfile.mkdtemp(prefix="j_gamepage_"))
        self.addCleanup(shutil.rmtree, work, True)
        program = work / "page.yus"
        program.write_text('import std.game as game\nlet w = game.world("A <b> & \\"q\\"", 200, 100)\n'
                           'game.sprite(w, "sc\\u00e9ne </script> \\"1\\"", "player", 10, 10, 10, 10, "#75efc1")\n'
                           'game.sprite(w, "sc\\u00e9ne </script> \\"1\\"", "coin", 150, 50, 10, 10, "#ffd269")\n'
                           'game.sprite(w, "two", "player", 1, 1, 5, 5, "#75efc1")\ngame.sprite(w, "two", "coin", 50, 50, 5, 5, "#ffd269")\nprint(game.page(w))\n')
        out = work / "page"
        done = subprocess.run(A.compiler_command(program, out), capture_output=True, text=True, cwd=ROOT, timeout=900)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        native_page = subprocess.run([str(out)], capture_output=True, text=True, env=EMPTY, cwd="/", timeout=60).stdout
        ref_page = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(program)], capture_output=True, text=True, cwd=ROOT, timeout=120).stdout
        self.assertEqual(native_page, ref_page)
        (work / "page.html").write_text(native_page, encoding="utf-8")
        import html as htmllib
        import re
        # the first scene is drawn in a requestAnimationFrame callback: on a loaded host headless Chrome can dump the DOM before its first frame (the <output>
        # is then still empty, seen once in a full run, never alone).  An empty <output> is looked at again in a fresh profile, at most 3 times; any other text
        # (a wrong one included) is judged at once, and three empty dumps still fail below
        for attempt in range(3):
            shown = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run",
                                    "--user-data-dir=" + str(work / ("profile%d" % attempt)), "--virtual-time-budget=3000", "--dump-dom", (work / "page.html").as_uri()],
                                   capture_output=True, text=True, timeout=90)
            found = re.search(r"<output>(.*?)</output>", shown.stdout, re.S)
            if found is None or found.group(1) != "":
                break
        self.assertIsNotNone(found, shown.stdout[:400] + shown.stderr[-300:])
        self.assertEqual(htmllib.unescape(found.group(1)), 'sc\u00e9ne </script> "1" \u00b7 0')
        self.assertIn("<title>A &lt;b&gt; &amp; \"q\"</title>", shown.stdout.replace("&quot;", '"').replace("&#x27;", "'"))

    def test_rust_vm_refuses_game_and_ai(self):
        vm = os.environ.get("YUMI_NATIVE_VM") or str(ROOT / "native_runtime" / "target" / "release" / "yumiscript")
        if not (os.path.isfile(vm) and os.access(vm, os.X_OK)):
            raise unittest.SkipTest("no Rust VM: set YUMI_NATIVE_VM")
        for module in ("game", "ai"):
            src = Path(tempfile.mkdtemp(prefix="j_rust_")) / "p.yus"
            self.addCleanup(shutil.rmtree, src.parent, True)
            src.write_text("import std.%s as m\n" % module)
            done = subprocess.run([vm, "run", str(src)], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 3, done.stderr)
            self.assertIn("not ported to the Rust runtime yet", done.stderr)


if __name__ == "__main__":
    unittest.main()
