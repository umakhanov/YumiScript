#!/usr/bin/env python3
"""Records, once, tests/manifests/schemaapp_replies.json: the replies of the REFERENCE (`yumiscript.py run`) to the 16 requests of
tests/test_native_database.py::test_schema_app_matches_the_reference against tests/fixtures/schemaapp/app.yus (web.serve(app, 0), a fresh database file).
Each reply is [status, {header: value} (lower-case names, the ignored headers of test_native_web removed), body]; the 3.12 status phrases are mapped to the 3.13 ones
(host_diverges) and the port is written PORT."""
import http.client, json, os, re, subprocess, sys, tempfile, signal
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
IGNORED = {"date", "server", "connection", "x-request-id", "keep-alive"}
PHRASES = {"Unprocessable Entity": "Unprocessable Content", "Request Entity Too Large": "Content Too Large", "Payload Too Large": "Content Too Large"}
JSON = {"Content-Type": "application/json"}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
REQUESTS = [("GET", "/items", {}, None), ("POST", "/items", JSON, '{"title": "first"}'), ("POST", "/items", JSON, '{"title": "é second"}'), ("GET", "/items", {}, None),
            ("GET", "/items/1", {}, None), ("GET", "/items/2", {}, None), ("GET", "/items/99", {}, None), ("GET", "/items/0", {}, None), ("GET", "/items/x", {}, None),
            ("POST", "/items", JSON, '{"title": ""}'), ("POST", "/items", JSON, '{"title": 5}'), ("POST", "/items", JSON, '{"other": "x"}'), ("POST", "/items", JSON, "{bad"),
            ("POST", "/form", FORM, "count=3&name=bob"), ("POST", "/form", FORM, "count=x&name=bob"), ("GET", "/items", {"Accept": "application/json"}, None)]
def main():
    text = (ROOT / "tests/fixtures/schemaapp/app.yus").read_text().replace("web.run(app, 8123)", "web.serve(app, 0)")
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "app.yus"; src.write_text(text)
        env = dict(os.environ); env["YUMI_DB"] = str(Path(d) / "ref.sqlite")
        p = subprocess.Popen([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=str(ROOT))
        line = p.stdout.readline().strip(); port = int(line.rsplit(":", 1)[1]); out = []
        try:
            for method, path, headers, body in REQUESTS:
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                c.request(method, path, body=body.encode() if body else None, headers=headers)
                r = c.getresponse(); data = r.read().decode("utf-8", "replace")
                hs = {}
                for k, v in r.getheaders():
                    if k.lower() not in IGNORED:
                        assert k.lower() not in hs, k
                        hs[k.lower()] = v
                for old, new in PHRASES.items(): data = data.replace(old, new)
                data = re.sub(r'("request_id": ")[0-9a-f]{12}"', r'\1RID"', data)
                out.append([r.status, hs, data.replace(str(port), "PORT")])
        finally:
            p.send_signal(signal.SIGTERM); p.wait(10)
    doc = {"schema": 1, "requests": [[m, pth, h, b] for m, pth, h, b in REQUESTS], "replies": out}
    (ROOT / "tests/manifests/schemaapp_replies.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print([o[0] for o in out])
main()
