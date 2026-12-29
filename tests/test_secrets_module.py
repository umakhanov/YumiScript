"""ecosystem/secrets/secret.yus: the Secret wrapper, env / file reading, redact, guard, assert_clean.

One program runs under the Python reference (`yumiscript run`) and as a native ELF built by the seed compiler; stdout must be equal and must never contain the secret values
(the test checks the raw output for them).  The compiler is bootstrap/yumic-seed unless YUMIC names another one.
Run:  cd tests && PYTHONPATH=.. python3 -m unittest test_secrets_module"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
VALUES = ["sk-live-ABC123xyz", "env-token-QWERTY", "file-secret-987654", "p@ss w/rd!"]

PROGRAM = '''import "%(module)s" as secrets
import std.files as files

let k = secrets.secret("sk-live-ABC123xyz")
print(k)
print([k])
print({"key": k})
print(secrets.is_secret(k))
print(secrets.is_secret("sk-live-ABC123xyz"))
print(secrets.redact("Bearer sk-live-ABC123xyz and c2stbGl2ZS1BQkMxMjN4eXo= and sk-live-ABC123xyz", [k]))
print(secrets.contains("nothing", [k]))
try { secrets.assert_clean("x sk-live-ABC123xyz", [k]) } catch e { print(str(e)) }
fn boom() {
    throw "failed: " + secrets.reveal(k)
}
try { secrets.guard(boom, [k]) } catch e { print(str(e)) }
try { secrets.secret("abc") } catch e { print(str(e)) }
try { secrets.secret(5) } catch e { print(str(e)) }
try { secrets.reveal("plain") } catch e { print(str(e)) }
try { secrets.redact("x", ["plain"]) } catch e { print(str(e)) }
print(secrets.env("NOPE_NOT_SET"))
print(secrets.env("NOPE_NOT_SET", "fallback"))
try { secrets.env("NOPE_NOT_SET", null, true) } catch e { print(str(e)) }
let e1 = secrets.env("YUMI_TEST_TOKEN", null, true)
print(e1)
print(secrets.redact("header env-token-QWERTY", [e1]))
let f1 = secrets.from_file("%(file)s")
print(f1)
print(secrets.redact("file-secret-987654|", [f1]) + " " + str(len(secrets.reveal(f1))))
let p = secrets.secret("p@ss w/rd!")
print(secrets.redact("url?x=p%%40ss%%20w%%2Frd%%21 and p@ss w/rd!", [p]))
print(secrets.guard(fn() => 5, [k]))
'''


class SecretsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="secrets_"))
        (cls.tmp / "token.txt").write_text("file-secret-987654\r\n")
        src = cls.tmp / "prog.yus"
        src.write_text(PROGRAM % {"module": os.path.relpath(ROOT / "ecosystem" / "secrets" / "secret.yus", cls.tmp), "file": "token.txt"}, encoding="utf-8")
        env = {"YUMI_TEST_TOKEN": "env-token-QWERTY", "PATH": os.environ.get("PATH", "")}
        cls.ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, cwd=cls.tmp, env=dict(env, PYTHONPATH=str(ROOT)), timeout=300)
        built = subprocess.run([COMPILER, "build", str(src), "-o", str(cls.tmp / "prog"), "--profile=v3"], capture_output=True, text=True, timeout=1200)
        assert built.returncode == 0, built.stderr[-800:] + built.stdout[-800:]
        cls.nat = subprocess.run([str(cls.tmp / "prog")], capture_output=True, text=True, cwd=cls.tmp, env=env, timeout=120)

    def test_same_output(self):
        self.assertEqual(self.ref.returncode, 0, self.ref.stderr)
        self.assertEqual(self.nat.returncode, 0, self.nat.stderr)
        self.assertEqual(self.nat.stdout, self.ref.stdout)

    def test_the_library_module_is_the_same_file(self):
        self.assertTrue(os.path.samefile(ROOT / "selfhost/std/secrets.yus", ROOT / "ecosystem/secrets/secret.yus"))
        src = self.tmp / "std.yus"
        text = src.with_name("prog.yus").read_text(encoding="utf-8")
        src.write_text("import std.secrets\n" + text.split("\n", 1)[1], encoding="utf-8")
        built = subprocess.run([COMPILER, "build", str(src), "-o", str(self.tmp / "std"), "--profile=v3"], capture_output=True, text=True, timeout=1200)
        self.assertEqual(built.returncode, 0, built.stderr[-800:])
        done = subprocess.run([str(self.tmp / "std")], capture_output=True, text=True, cwd=self.tmp, env={"YUMI_TEST_TOKEN": "env-token-QWERTY"}, timeout=120)
        # an error of a library module names the place of the call, one of a file next to the program does not
        self.assertEqual(re.sub(r"(?m)^std\.yus:\d+:\d+: ", "", done.stdout), self.nat.stdout)

    def test_expected_lines(self):
        lines = self.nat.stdout.splitlines()
        self.assertEqual(lines[:3], ["<Secret>", "[<Secret>]", "{key: <Secret>}"])
        self.assertIn("Bearer *** and *** and ***", lines)
        self.assertIn("std.secrets.assert_clean: the text contains a secret value", lines)
        self.assertIn("failed: ***", lines)
        self.assertIn("header ***", lines)
        self.assertIn("***| 18", lines)
        self.assertIn("url?x=*** and ***", lines)

    def test_no_value_in_any_output(self):
        for out in (self.nat.stdout, self.nat.stderr, self.ref.stdout, self.ref.stderr):
            for value in VALUES:
                self.assertNotIn(value, out)


EDGE_PROGRAM = '''import "%(module)s" as secrets

let a = secrets.secret("token-abcdef")
let b = secrets.secret("token-abcdef-LONGER")
print("[" + secrets.redact("", [a]) + "]")
print(secrets.redact("no secret here", []))
print(secrets.redact("token-abcdef", [a]))
print(secrets.redact("token-abcdef token-abcdef", [a]))
print(secrets.redact("x token-abcdef-LONGER y", [a, b]))
print(secrets.redact("x token-abcdef-LONGER y", [b, a]))
print(secrets.contains("prefix token-abcdef", [a]))
print(secrets.contains("token-abcde", [a]))
let r = secrets.secret("a.b*c+d?e[f]")
print(secrets.redact("v=a.b*c+d?e[f] and aXb*c+d?e[f]", [r]))
try { secrets.redact("x", "not a list") } catch e { print(str(e)) }
print(secrets.guard(fn() => 7, []))
'''


class EdgeTests(unittest.TestCase):
    """Order of the list must not matter: a secret that is a prefix of a longer one used to leave the rest of the longer one in the text (found 2026-12-07)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="secrets_edge_"))
        src = cls.tmp / "edge.yus"
        src.write_text(EDGE_PROGRAM % {"module": os.path.relpath(ROOT / "ecosystem" / "secrets" / "secret.yus", cls.tmp)}, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "")}
        cls.ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, cwd=cls.tmp, env=dict(env, PYTHONPATH=str(ROOT)), timeout=120)
        built = subprocess.run([COMPILER, "build", str(src), "-o", str(cls.tmp / "edge"), "--profile=v3"], capture_output=True, text=True, timeout=1200)
        assert built.returncode == 0, built.stderr[-800:] + built.stdout[-800:]
        cls.nat = subprocess.run([str(cls.tmp / "edge")], capture_output=True, text=True, cwd=cls.tmp, env=env, timeout=120)

    def test_same_output(self):
        self.assertEqual(self.ref.returncode, 0, self.ref.stderr)
        self.assertEqual(self.nat.returncode, 0, self.nat.stderr)
        self.assertEqual(self.nat.stdout, self.ref.stdout)

    def test_expected_lines(self):
        self.assertEqual(self.nat.stdout.splitlines(), [
            "[]", "no secret here", "***", "*** ***", "x *** y", "x *** y", "true", "false",
            "v=*** and aXb*c+d?e[f]", "std.secrets.redact: expected a list of Secret", "7"])


if __name__ == "__main__":
    unittest.main()
