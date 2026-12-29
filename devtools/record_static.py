#!/usr/bin/env python3
"""Records, once, tests/manifests/web_static_replies.json: the replies of the REFERENCE (`yumiscript.py run`) to the 38 raw requests of
tests/test_native_web_tier3.py::test_static_files_match_the_reference against web.static (three mounts of one public tree whose files all have the modification time 1700000000 s,
so that the ETags are fixed).  A reply is [status, [[lower-case header, value]...] without date/server/connection/x-request-id/keep-alive, body in base64]; the requests are
[method, path, [[header, value]...], body] and are replayed by tests/g2_programs/test_net7_web_static.yus."""
import base64, json, os, socket, subprocess, sys, tempfile, signal
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
IGNORED = {"date", "server", "connection", "x-request-id", "keep-alive"}
STATIC = '''import std.web as web
let app = web.app()
web.static(app, "/assets", "PUBLIC")
web.static(app, "/dl", "PUBLIC", 60, true)
web.static(app, "/site", "PUBLIC", 0, false, "index.html")
web.route(app, "GET", "/assets/dynamic", fn(req) => web.text("dynamic route wins"))
web.serve(app, 0)
'''
def files(public, tmp):
    (public / "sub").mkdir(parents=True)
    (public / "app.css").write_text("body { color: red }\n"); (public / "index.html").write_text("<h1>index</h1>")
    (public / "sub" / "a.txt").write_text("sub file\n"); (public / "sub" / "index.html").write_text("sub index")
    (public / ".hidden").write_text("secret"); (public / "data.json").write_text('{"a": 1}'); (public / "icon.svg").write_text("<svg/>")
    (public / "pic.png").write_bytes(bytes(range(256)) * 3); (public / "weird.unknownext").write_text("???"); (public / "UPPER.CSS").write_text("a{}")
    (public / "app.js").write_text("let x = 1"); (public / "archive.txt.gz").write_bytes(b"\x1f\x8b\x08\x00"); (public / "a b.txt").write_text("with space")
    (tmp / "secret.txt").write_text("outside")
    for p in list(public.rglob("*")) + [tmp / "secret.txt"]:
        os.utime(p, ns=(1700000000 * 10**9, 1700000000 * 10**9))
def steps(public):
    st = public / "app.css"; etag = 'W/"%x-%x"' % (st.stat().st_mtime_ns, st.stat().st_size)
    G = lambda p, h=None, b=None: ["GET", p, h or [], b]
    return [G("/assets/app.css"), ["HEAD", "/assets/app.css", [], None], G("/assets/app.css", [["If-None-Match", etag]]), G("/assets/app.css", [["If-None-Match", 'W/"other"']]),
            G("/assets/sub/a.txt"), G("/assets/missing.txt"), G("/assets/../secret.txt"), G("/assets/%2e%2e/secret.txt"), G("/assets/sub/../app.css"), G("/assets/.hidden"),
            G("/assets/sub/."), G("/assets/"), G("/assets"), G("/assets/sub"), G("/assets/sub/"), G("/assets//app.css"), G("/assets/data.json"), G("/assets/icon.svg"),
            G("/assets/pic.png"), ["HEAD", "/assets/pic.png", [], None], G("/assets/weird.unknownext"), G("/assets/UPPER.CSS"), G("/assets/app.js"), G("/assets/archive.txt.gz"),
            G("/assets/a%20b.txt"), G("/assets/a%5Cb"), G("/assets/dynamic"), ["POST", "/assets/app.css", [], None], ["OPTIONS", "/assets/app.css", [], None],
            G("/dl/app.css"), G("/dl/app.css", [["If-None-Match", etag]]), G("/site/"), G("/site"), G("/site/sub/"), G("/site/app.css"), G("/assets/app.css?x=1"),
            G("/assets/app.css", [["Accept", "text/html"]]), G("/assets/app.css", [["Content-Type", "text/plain"]], "body"), G("/nope")]
def ask(port, method, path, headers, body):
    head = ["%s %s HTTP/1.1" % (method, path), "Host: 127.0.0.1:%d" % port, "Connection: close"] + ["%s: %s" % (k, v) for k, v in headers]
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
    pairs = sorted([k.strip().lower(), v.strip()] for k, _, v in (l.partition(":") for l in lines[1:]) if k.strip().lower() not in IGNORED)
    return [int(lines[0].split(" ")[1]), pairs, base64.b64encode(payload).decode()]
def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d); public = tmp / "public"; files(public, tmp)
        src = tmp / "app.yus"; src.write_text(STATIC.replace("PUBLIC", str(public)))
        reqs = steps(public)
        p = subprocess.Popen([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=str(ROOT))
        port = int(p.stdout.readline().strip().rsplit(":", 1)[1]); out = []
        try:
            for r in reqs: out.append(ask(port, *r))
        finally:
            p.send_signal(signal.SIGTERM); p.wait(10)
    (ROOT / "tests/manifests/web_static_replies.json").write_text(json.dumps({"schema": 1, "requests": reqs, "replies": out}, indent=1) + "\n")
    print([o[0] for o in out])
main()
