#!/usr/bin/env python3
"""Records, once, tests/manifests/web_workers_replies.json: the answers of a group of two REFERENCE workers (`yumiscript.py run`, YUMI_WORKERS=2, shared state.sqlite) to the request script STEPS of
tests/test_native_web_workers.py::test_two_workers_share_sessions_guards_and_limits (the program is PROGRAM of that module).  Each answer is [status, [[header, value]...] sorted (date / server /
connection / x-request-id / keep-alive removed, the session id of a yumiscript_sid cookie written SID), body] with the port written PORT, the request id "request_id": "RID" and the worker index "W".
The cookie of the one browser follows the Python Jar (the last Set-Cookie wins, Max-Age=0 clears it)."""
import json, os, re, socket, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
from test_native_web_workers import PROGRAM, STEPS, launch  # noqa: E402
from test_native_web import stop  # noqa: E402
IGNORED = {"date", "server", "connection", "x-request-id", "keep-alive"}
def norm_sid(v): return re.sub(r"(yumiscript_sid)=[A-Za-z0-9_-]{8,}", r"\1=SID", v)
def ask(port, method, path, headers, body):
    head = ["%s %s HTTP/1.1" % (method, path), "Host: 127.0.0.1:%d" % port, "Connection: close"] + ["%s: %s" % (k, v) for k, v in headers.items()]
    data = body.encode() if body else b""
    if body is not None: head.append("Content-Length: %d" % len(data))
    s = socket.create_connection(("127.0.0.1", port), timeout=10); s.sendall(("\r\n".join(head) + "\r\n\r\n").encode() + data)
    raw = b""
    while True:
        c = s.recv(65536)
        if not c: break
        raw += c
    s.close()
    top, _, payload = raw.partition(b"\r\n\r\n"); lines = top.decode("latin-1").split("\r\n")
    pairs = [(k.strip().lower(), v.strip()) for k, _, v in (l.partition(":") for l in lines[1:])]
    cookies = [v for k, v in pairs if k == "set-cookie"]
    shown = sorted([k, norm_sid(v)] for k, v in pairs if k not in IGNORED)
    text = payload.decode("utf-8", "replace")
    text = re.sub(r'("request_id": ")[0-9a-f]{12}"', r'\1RID"', text).replace(str(port), "PORT")
    text = re.sub(r'"worker": "[0-9-]+"', '"worker": "W"', text)
    return [int(lines[0].split(" ")[1]), shown, text], cookies
def main():
    sys.path.insert(0, str(ROOT))
    from yumiscript_core import workers
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "app.yus"; src.write_text(PROGRAM)
        shared = Path(d) / "shared"; shared.mkdir(); os.chmod(shared, 0o700)
        workers.prepare(str(shared / "state.sqlite"))
        cmd = [sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)]
        first, port = launch(cmd, dict(os.environ), str(shared), 0); second, other = launch(cmd, dict(os.environ), str(shared), 1, port)
        assert port == other
        jar = None; old = None; out = []; steps = []
        try:
            for step in STEPS:
                steps.append(list(step) if step[0] in ("forget", "stash", "restore", "sleep") else [step[0], step[1], step[2], step[3]])
                if step[0] == "forget": jar = None; continue
                if step[0] == "stash": old = jar; continue
                if step[0] == "restore": jar = old; continue
                method, path, headers, body = step
                merged = dict(headers)
                if jar: merged.setdefault("Cookie", "%s=%s" % jar)
                answer, cookies = ask(port, method, path, merged, body)
                for c in cookies:
                    name, _, value = c.split(";")[0].partition("=")
                    jar = None if "Max-Age=0" in c else (name, value)
                out.append(answer)
        finally:
            stop(first); stop(second)
    (ROOT / "tests/manifests/web_workers_replies.json").write_text(json.dumps({"schema": 1, "program": PROGRAM, "steps": steps, "replies": out}, indent=1, ensure_ascii=False) + "\n")
    print([o[0] for o in out])
main()
