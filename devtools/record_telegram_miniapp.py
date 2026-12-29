#!/usr/bin/env python3
"""record_telegram_miniapp.py: records ONCE what the Python reference does in tests/test_native_telegram_miniapp.py (API program, upload / menu button against the Bot API simulator, sign and
token interchange) into tests/manifests/telegram_miniapp/{api.yus,upload.yus,reference.json}; tests/g2_programs/test_net5_telegram_miniapp.yus replays it against the NATIVE std.telegram.
Run in the reference environment: cd tests && PYTHONPATH=..:. python3 ../devtools/record_telegram_miniapp.py"""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import test_native_telegram_miniapp as t
from test_native_v3 import strip_positions
from yumiscript_core.telegram_sim import simulator
OUT = ROOT / "tests/manifests/telegram_miniapp"
OUT.mkdir(exist_ok=True)
tmp = Path(tempfile.mkdtemp())
YUMISCRIPT = [sys.executable, str(ROOT / "yumiscript.py"), "run"]
(OUT / "api.yus").write_text(t.program(), encoding="utf-8")
(OUT / "upload.yus").write_text(t.UPLOAD, encoding="utf-8")
rec = {}
done = subprocess.run(YUMISCRIPT + [str(OUT / "api.yus")], capture_output=True, text=True, timeout=300, env=dict(os.environ, TEST_STORE=str(tmp / "store_reference")), cwd="/")
assert done.returncode == 0, done.stderr[:500]
rec["api"] = strip_positions(done.stdout).split("\n")
folder = tmp / "files"; folder.mkdir()
(folder / "pic.png").write_bytes(bytes(range(256)) * 4)
(folder / "notes.txt").write_text("hello\nworld\n")
(folder / "weird name (1).mp4").write_bytes(b"video\x00data")
(folder / ("x" * 150 + ".bin")).write_bytes(b"long")
(folder / "long.bin").write_bytes(b"x")
(folder / "empty.bin").write_bytes(b"")
(folder / "bytes.bin").write_bytes(bytes([0, 255, 13, 10, 45, 45, 128]))
(folder / "big.bin").write_bytes(b"\0" * (4 * 1024 * 1024 + 1))
with simulator([], None, False) as (url, fake):
    d = subprocess.run(YUMISCRIPT + [str(OUT / "upload.yus")], capture_output=True, text=True, env=dict(os.environ, TELEGRAM_API_URL=url, TEST_DIR=str(folder)), timeout=300, cwd="/")
    assert d.returncode == 0, d.stderr[:500]
    rec["upload"] = {"stdout": re.sub(r"date: \d+", "date: T", strip_positions(d.stdout)).split("\n"), "calls": [[m, x] for m, x, _ in fake.calls],
                     "files": [[h["method"], sorted([f["field"], f["filename"], f["bytes"]] for f in h["files"])] for h in fake.history if h["files"]]}
# interchange: the reference signs at a fixed date, the reference verifies that text (too old: its error), fixed v2 token made by the Python recipe
sign = 'import std.telegram as tg\nprint(tg.sign_init_data("123456:TEST_TOKEN_NOT_REAL", {"id": 5, "first_name": "Zoë"}, 1700000000, {"start_param": "x y"}))\n'
(tmp / "sign.yus").write_text(sign, encoding="utf-8")
signed = subprocess.run(YUMISCRIPT + [str(tmp / "sign.yus")], capture_output=True, text=True, timeout=300, cwd="/").stdout.strip()
verify = 'import std.telegram as tg\nimport std.system as sys\ntry { let r = tg.verify_init_data(sys.getenv("INIT"), "123456:TEST_TOKEN_NOT_REAL"); print(r["user"]["first_name"], r["start_param"]) } catch e { print("ERR", e) }\n'
(tmp / "verify.yus").write_text(verify, encoding="utf-8")
err = subprocess.run(YUMISCRIPT + [str(tmp / "verify.yus")], capture_output=True, text=True, timeout=300, env=dict(os.environ, INIT=signed), cwd="/").stdout.strip()
rec["sign"] = {"signed": signed, "verify_error": strip_positions(err)}
rec["fixed_tokens"] = {k: v for k, v in t.fixed_tokens().items() if k in ("v2", "v1")}
(OUT / "reference.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
print(len(rec["api"]), rec["sign"]["verify_error"][:100], len(rec["upload"]["files"]))
