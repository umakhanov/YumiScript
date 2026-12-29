"""Stage G.4: std.config (selfhost/std/config.yus, compiled with the program) in profile v3, differential against the reference (configparser).

Compared: stdout, exit status, first stderr line.  Not compared: the text of a failed std.config.load of a missing file (the reference shows Python's OSError text).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_config
"""
import random
import unittest

from test_native_closures import ClosureCase
from test_std_yumiscript import ini_text
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)


def mn(text):
    """a YumiScript string literal"""
    out = ['"']
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ord(ch) < 32 or ch == "\x7f":
            out.append("\\x%02x" % ord(ch))
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


PRELUDE = '''import std.config as config
fn t(s) {
    try { print(config.parse(s)) } catch e { print("ERR", e) }
}
'''

FIXED = ["", "[a]\nk=v", "[a]\nk = v\n  cont\n\n  more\n\nz: 1", "k=v", "\n# c\n[a]\n", "[a]\n[a]\n", "[a]\nk=1\nk=2", "[a]\nnovalue", "[a]\n=x",
         "[DEFAULT]\nd=1\n[a]\nk=2\n[b]\nd=3", "[DEFAULT]\nd=1\n[DEFAULT]\ne=2\n[a]", "[DEFAULT]\nd=1\n[DEFAULT]\nd=2", "[a]b]\nk=1", "[a] trailing\nk=1",
         "[]\nk=1", "[a\nk=1", "[a]\nK=1\nk=2", "[a]\nk=\n  x\n", "[a]\nk=v\r\nj=2\r\n", "[ a b ]\n  k  :  v  \n", "[a]\nk=v\n  c1\n \n  c2\n#c\n  c3\n",
         "[a]\n k=1\nj=2\n  l=3", "[a]\nk=1\n[b]\n  x=2", "[a]\nx=1\ny\nz\n", "﻿[a]\nk=1", "[a]\nk=é\n[ё]\nя=ю", "[a]\nk==v\nj=:v\nq:=x",
         "\x0c[a]\nk=1", "[a]\nk=1\x0b\n", "a\n[b]", "[b]\n[a]\nz=1\nA=2", "[a]\nk=1\n  ;c\n  d"]


class ConfigTests(ClosureCase):
    def test_parse_fixed(self):
        body = PRELUDE + "".join("t(%s)\n" % mn(s) for s in FIXED)
        body += "".join("t(%s)\n" % v for v in ("null", "5", "[1]", "true", "1.5", "(1,)", '{"a": 1}'))
        self.same(body, "config_fixed", stress=(None,))

    def test_parse_random(self):
        rng = random.Random(20261207)
        body = PRELUDE + "".join("t(%s)\n" % mn(ini_text(rng)) for _ in range(250))
        self.same(body, "config_random", stress=(None,))

    def test_load(self):
        good = self.tmp / "good.ini"
        good.write_text("[server]\nhost = example.org\nport: 8080\n[DEFAULT]\nmode = x\n", encoding="utf-8")
        bad = self.tmp / "bad.ini"
        bad.write_text("[a]\n[a]\n", encoding="utf-8")
        body = '''import std.config as config
fn t(path) {
    try { print(config.load(path)) } catch e { print("ERR", e) }
}
t(%s)
t(%s)
''' % (mn(str(good)), mn(str(bad)))
        self.same(body, "config_load", stress=(None,))
        # a missing file: both fail, the texts differ (Python's OSError text); the native program fails with the module's prefix
        missing = '''import std.config as config
try { config.load(%s) } catch e { print(e) }
''' % mn(str(self.tmp / "missing.ini"))
        source = self.snippet(missing, "config_missing")
        binary = self.build_v3(source, "config_missing")
        done = self.run_with_stress(binary, None)
        self.assertTrue(_strip(done.stdout).startswith("std.config.load: "), done.stdout)


if __name__ == "__main__":
    unittest.main()
