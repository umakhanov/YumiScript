#!/usr/bin/env python3
"""record_registry_https.py: the oracle table of tests/test_cli_yumiscript.py RegistryHttpTests.test_https_registry_matches_the_python_cli and ..._errors.
The Python CLI (yumiscript.py) runs the commands of those tests against an HTTPS registry (Python's ssl server, a throw-away certificate for localhost / 127.0.0.1) and every answer
(exit status, standard output and error with the port replaced by PORT, the sha-256 of every file the command wrote) is stored in tests/manifests/snippets/registry_https.json;
tests/g2_programs/test_net3_registry_ports.yus replays the same commands on the native `yumiscript` (no Python at test time).  Needs openssl (for the certificate) and Python 3."""
import functools, hashlib, http.server, json, os, shutil, ssl, subprocess, sys, tempfile, threading
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp(prefix="regrec-"))
registry = tmp / "registry"
for name, version, deps in (("util", "1.0.0", ""), ("greet", "0.1.0", ""), ("greet", "0.2.0", ""), ("greet", "0.3.0", 'util = "1.0.0"\n')):
    project = tmp / "src" / (name + "-" + version)
    (project / "src").mkdir(parents=True)
    (project / "src" / "main.yus").write_text('print("%s %s")\n' % (name, version))
    (project / "yumiscript.toml").write_text('[package]\nentry = "src/main.yus"\nname = "%s"\nversion = "%s"\n\n[dependencies]\n%s' % (name, version, deps))
    subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "publish", "--registry", str(registry)], cwd=project, capture_output=True, text=True, check=True)
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(tmp / "key.pem"), "-out", str(tmp / "cert.pem"), "-days", "2", "-subj", "/CN=localhost",
                "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:::1"], capture_output=True, check=True)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a, **k):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(registry)))
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(str(tmp / "cert.pem"), str(tmp / "key.pem"))
server.socket = context.wrap_socket(server.socket, server_side=True)
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
env_ok = {"PATH": "/usr/bin:/bin", "SSL_CERT_FILE": str(tmp / "cert.pem")}


def run(args, setup=None, env=None):
    base = Path(tempfile.mkdtemp(prefix="pair-", dir=tmp))
    subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "init", ".", "--name", "app"], cwd=base, capture_output=True, check=True)
    if setup:
        r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), *setup], cwd=base, capture_output=True, text=True, env=env_ok)
        assert r.returncode == 0, r
    r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), *args], cwd=base, capture_output=True, text=True, env=env, timeout=120)
    tree = {str(f.relative_to(base)): hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(base.rglob("*")) if f.is_file()}
    norm = lambda s: s.replace(str(port), "PORT").replace(str(base), "BASE")
    return {"args": [a.replace(str(port), "PORT") for a in args], "setup": setup and [a.replace(str(port), "PORT") for a in setup], "code": r.returncode, "out": norm(r.stdout), "err": norm(r.stderr), "tree": tree}


def sub(args):
    return [a.replace("URL", "https://localhost:%d" % port) for a in args]


cases = {"match": [], "errors": []}
for host in ("localhost", "127.0.0.1"):
    url = "https://%s:%d" % (host, port)
    for args in (["add", "greet"], ["add", "greet", "0.1.0"], ["add", "greet", "0.3.0"], ["add", "util"], ["clean"]):
        row = run(args + ["--registry", url], env=env_ok)
        row["host"] = host
        cases["match"].append(row)
cases["match"].append(dict(run(["add", "greet", "--registry", "https://localhost:%d/" % port], env=env_ok), host="localhost"))
for command in ("install", "update"):
    cases["match"].append(dict(run([command], env=dict(env_ok, YUMI_REGISTRY="https://localhost:%d" % port)), host="env"))
    cases["match"].append(dict(run([command, "--registry", "https://localhost:%d" % port], setup=["add", "greet", "--registry", "https://localhost:%d" % port], env=env_ok), host="setup"))
cases["match"].append(dict(run(["add", "greet", "0.3.0", "--registry", "https://localhost:%d" % port], env=env_ok), host="locked"))
for args in (["add", "nopkg", "--registry", "https://localhost:%d" % port], ["add", "greet", "9.9.9", "--registry", "https://localhost:%d" % port]):
    cases["errors"].append(run(args, env=env_ok))
cases["errors"].append(run(["add", "greet", "--registry", "https://localhost:%d" % port], env={"PATH": "/usr/bin:/bin"}))
cases["errors"].append(run(["add", "greet", "--registry", "https://localhost:1"], env=env_ok))
(ROOT / "tests/manifests/snippets/registry_https.json").write_text(json.dumps(cases, indent=1, ensure_ascii=True) + "\n")
print({k: len(v) for k, v in cases.items()})
server.shutdown()
shutil.rmtree(tmp, ignore_errors=True)
