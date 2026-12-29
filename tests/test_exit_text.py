"""system.exit("text"): the text on standard error, code 1, in every executor; in a green thread and in a handler of std.web it ends the program like system.exit(1).

Run:  cd tests && YUMI_RUST_SOURCE=... PYTHONPATH=$PWD/.. python3 -m unittest test_exit_text
"""
import http.client
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
PLAIN = 'print("before")\ntry { system.exit("no such file: ä") } catch e { print("caught") }\nprint("after")\n'


class ExitText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="yumiscript-exit-")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.dir = Path(cls.tmp.name)

    def build(self, name, text, command="build"):
        source, out = self.dir / (name + ".yus"), self.dir / (name + (".ybc" if command == "compile" else ".elf"))
        source.write_text(text, encoding="utf-8")
        done = subprocess.run([str(SEED), command, str(source), "-o", str(out), *(["--profile=v3"] if command == "build" else [])], capture_output=True, text=True, timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return str(out)

    def ends(self, *command):
        done = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=100, env={"PATH": os.environ["PATH"]})
        return done.returncode, done.stdout, done.stderr

    def test_every_executor(self):
        want = (1, "before\n", "no such file: ä\n")
        native, code = self.build("plain", PLAIN), self.build("plain", PLAIN, "compile")
        machine = self.dir / "machine"
        subprocess.run([str(SEED), "build", str(ROOT / "selfhost/vm/yumiscript_vm.yus"), "-o", str(machine), "--profile=v3"], check=True, capture_output=True, timeout=900)
        executors = {"native": [native], "reference": [sys.executable, ROOT / "yumiscript.py", "run", self.dir / "plain.yus"], "its machine": [sys.executable, ROOT / "yumiscript.py", "run", code], "YumiScript machine": [machine, code]}
        rust = os.environ.get("YUMI_RUST_SOURCE")
        if rust:
            executors["Rust"] = [rust, "run", self.dir / "plain.yus"]
        for name, command in executors.items():
            with self.subTest(executor=name):
                self.assertEqual(self.ends(*command), want)

    def test_what_is_neither_a_code_nor_a_text(self):
        text = 'for c in [256, -1, null, [1], 1.0] { try { system.exit(c) } catch e { print(e.split(": ")[-1]) } }\n'
        self.assertEqual(self.ends(self.build("wrong", text)), (0, "exit code must be an integer in 0..255\n" * 5, ""))

    def test_in_a_green_thread(self):
        for name, code in (("word", '"stop"'), ("one", "1")):
            text = 'tasks.spawn(fn() {\n    time.sleep(0.05)\n    system.exit(%s)\n})\nprint("waiting")\ntime.sleep(20)\nprint("never")\n' % code
            self.assertEqual(self.ends(self.build(name, text)), (1, "waiting\n", "stop\n" if name == "word" else ""))

    def test_in_a_handler(self):
        for name, code, said in (("web_text", '"the disk is full"', "the disk is full\n"), ("web_one", "1", "")):
            binary = self.build(name, 'let app = web.app()\nweb.get(app, "/", fn() => system.exit(%s))\nweb.access_log(app, false)\nweb.serve(app, 0)\n' % code)
            server = subprocess.Popen([binary], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": os.environ["PATH"]})
            try:
                port = int(server.stdout.readline().strip().rstrip("/").rsplit(":", 1)[1])
                with self.assertRaises((http.client.HTTPException, OSError)):
                    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
                    c.request("GET", "/")
                    c.getresponse()
                out, err = server.communicate(timeout=20)
                self.assertEqual((server.returncode, out, err), (1, "", said))
            finally:
                server.kill()
                server.wait()


if __name__ == "__main__":
    unittest.main()
