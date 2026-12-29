#!/usr/bin/env python3
"""record_native_http.py: the oracle table of tests/test_native_http.py (ArgumentTests, HttpsTests) for tests/g2_programs/test_net4_http_ports.yus (no Python at test time).
Writes tests/manifests/snippets/native_http.json.  The programs are those of the Python methods (the HTTPS ones with one TLS server per request, port tokens {P0}, {P1}, ...: the
YumiScript test serves every request with its own `openssl s_server`).  The reference run is `python3 yumiscript.py run PROGRAM` against the Python test's own loopback TLS Server
(tests/test_native_http.py); recorded per program: stdout (positions `FILE.yus:L:C: ` removed, ports as {Pi}), the exit status, the first line of standard error, and per request
the bytes the server received (ports as {Pi}) and the bytes it answered.  Needs openssl and Python 3.   Run: python3 devtools/record_native_http.py"""
import base64, json, os, re, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_native_http as T

OUT = ROOT / "tests" / "manifests" / "snippets" / "native_http.json"
POSITION = re.compile(r"[^\s:]+\.yus:\d+:\d+: ")




MARK80 = "[GET, http://127.0.0.1:/, null, null, 1] -> "


def mask_port80(text):
    """port 80 of the host answers whatever listens there: that one answer is masked (tests/g2_programs/test_net4_http_ports.yus masks the same way)"""
    out, skip = [], False
    for line in text.split("\n"):
        if skip and line.startswith("["):
            skip = False
        if skip:
            continue
        if line.startswith(MARK80):
            out.append(MARK80 + "<the answer of port 80 of the host>")
            skip = True
            continue
        out.append(line)
    return "\n".join(out)


def args_program():
    src = (ROOT / "tests" / "test_native_http.py").read_text()
    start = src.index("class ArgumentTests")
    a = src.index("r'''", start) + 4
    b = src.index("'''", a)
    return src[a:b]


HTTPS_MAIN = '''import std.http as http
fn show(label, r) { print(label, r["status"], r["headers"]); print(r["body"]) }
show("get", http.request("GET", "https://localhost:{P0}/echo"))
show("ip", http.request("GET", "https://127.0.0.1:{P1}/echo?x=1"))
show("post", http.request("POST", "https://localhost:{P2}/echo", "body \\u00e9", {"X-A": "b"}))
show("json", http.json("POST", "https://localhost:{P3}/json", {"k": [1, 2]}, {"q": "v"}))
show("redir", http.request("GET", "https://localhost:{P4}/redir"))
show("chunk", http.request("GET", "https://localhost:{P5}/chunk"))
show("nolen", http.request("GET", "https://localhost:{P6}/nolen"))
show("dups", http.request("GET", "https://localhost:{P7}/dups"))
try { http.request("GET", "https://localhost:{P8}/badutf") } catch e { print("bad", e) }
try { http.request("GET", "https://localhost:{P9}/short") } catch e { print("short", e) }
try { print(http.request("GET", "https://localhost:1/")) } catch e { print("refused", e) }
'''
UNTRUSTED = 'import std.http as http\ntry { print(http.request("GET", "https://localhost:{P0}/echo")) } catch e { print(e) }\n'
WRONG_HOST = 'import std.http as http\ntry { print(http.request("GET", "https://127.0.0.2:{P0}/echo")) } catch e { print(e) }\n'


class Recorder:
    """a TLS Server (the test module's) that remembers what it received and answered"""

    def __init__(self, cert):
        self.srv = T.Server(tls=cert)
        self.port = self.srv.port
        self.log = []
        orig_handle = self.srv.handle

        def handle(conn):
            outer = self
            class Rec:
                def __init__(self, c):
                    self.c = c
                    self.sent = b""

                def settimeout(self, t):
                    self.c.settimeout(t)

                def recv(self, n):
                    data = self.c.recv(n)
                    outer.got = getattr(outer, "got", b"") + data
                    return data

                def sendall(self, data):
                    self.sent += data
                    self.c.sendall(data)

                def close(self):
                    outer.log.append((getattr(outer, "got", b""), self.sent))
                    self.c.close()
            rec = None
            try:
                conn.settimeout(8)
                if self.srv.context:
                    conn = self.srv.context.wrap_socket(conn, server_side=True)
                rec = Rec(conn)
                head, body = T.read_request(rec)
                parts = head.split(b" ")
                path = parts[1].decode("latin-1").split("?")[0] if len(parts) > 1 else ""
                route = T.ROUTES.get(path)
                if callable(route):
                    route(rec, (head, body))
                elif route is not None:
                    rec.sendall(route)
            except Exception:
                pass
            finally:
                try:
                    (rec or conn).close()
                except Exception:
                    pass
        self.srv.handle = handle


def tokenise(data, ports):
    for i, p in enumerate(ports):
        data = data.replace(str(p).encode(), b"{P%d}" % i)
    return data


def run(name, template, nports, cert, env_cert, n_requests=None):
    recs = [Recorder(cert) for _ in range(nports)]
    ports = [r.port for r in recs]
    text = template
    for i, p in enumerate(ports):
        text = text.replace("{P%d}" % i, str(p))
    d = Path(tempfile.mkdtemp(prefix="nh-rec-"))
    src = d / (name + ".yus")
    src.write_text(text)
    env = dict(os.environ)
    if env_cert:
        env["SSL_CERT_FILE"] = str(cert[0])
    else:
        env.pop("SSL_CERT_FILE", None)
    done = subprocess.run(["python3", str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, cwd=ROOT, timeout=600, env=env)
    stdout = POSITION.sub("", done.stdout).replace("integer division or modulo by zero", "integer modulo by zero")
    for i, p in enumerate(ports):
        stdout = stdout.replace(str(p), "{P%d}" % i)
    requests, responses = [], []
    for r in recs:
        if r.log:
            got, sent = r.log[0]
            head, _, body = tokenise(got, ports).partition(b"\r\n\r\n")
            lines = [l.decode("ascii") for l in head.split(b"\r\n") if not l.lower().startswith(b"user-agent:")]
            requests.append({"head": lines, "body": body.decode("utf-8")})
            responses.append(base64.b64encode(tokenise(sent, ports)).decode())
        else:
            requests.append(None)
            responses.append(None)
    first = done.stderr.splitlines()[0] if done.stderr else ""
    return {"template": template, "ports": nports, "stdout": stdout, "status": done.returncode, "stderr_first": POSITION.sub("", first),
            "requests": requests, "responses": responses, "trusted_certificate": env_cert}


if __name__ == "__main__":
    cert, problem = T.certificate()
    assert cert, problem
    table = {"arguments": {"template": args_program(), "ports": 0, "trusted_certificate": False}}
    table["arguments"].update({k: v for k, v in run("http_args", args_program(), 0, cert, False).items() if k in ("stdout", "status", "stderr_first")})
    table["arguments"]["stdout"] = mask_port80(table["arguments"]["stdout"])
    table["https_main"] = run("https_main", HTTPS_MAIN, 10, cert, True)
    table["https_untrusted"] = run("https_untrusted", UNTRUSTED, 1, cert, False)
    table["https_wrong_host"] = run("https_wrong_host", WRONG_HOST, 1, cert, True)
    OUT.write_text(json.dumps(table, indent=1, ensure_ascii=True) + "\n")
    for k, v in table.items():
        print(k, v["status"], len(v["stdout"]), v["stderr_first"][:80])
