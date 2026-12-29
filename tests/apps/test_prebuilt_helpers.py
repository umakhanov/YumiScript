"""Applications with PREBUILT helpers in an environment without gcc and go.

The helpers (yhp-sqlite, yhp-tls) come from experiments/syslib/helpers/build.sh (the shipping layout: helpers/{yhp-sqlite,yhp-tls,SHA256SUMS,MANIFEST}); the tests then work
only with that directory COPIED next to the program, as `yumiscript dist --helpers` + the SHA256SUMS patch of docs/stages/h.md lays it out:  DIST/PROGRAM  DIST/helpers/...
  * discovery: YUMI_HELPER_DIR > directory of the executable > its helpers/ subdirectory > ./helpers; ecosystem/sqlite (and so std.sqlite) and ecosystem/helpers (http) agree;
    a program started through PATH (argv[0] without a slash) still finds helpers/ through the real path of the running file;
  * YUMI_HELPER_VERIFY=1: SHA256SUMS next to the helper is checked (changed byte, missing file, missing line -> refused; off by default);
  * notes_api (REST + SQLite) and an https client (yhp-tls) work when PATH holds neither gcc nor go; in a CHROOT that holds only the program, helpers/ and two device nodes
    (no shell, no libc, no gcc, no go, no libsqlite3, no CA certificates) they work as well; SKIPPED with the reason where chroot is not permitted (not root).
Not proven: that the host has no gcc/go at all (this sandbox has both; the chroot is what shows they are not needed); the async http.fetch call uses the same lookup function
(tls_helper_path) but is not exercised here; a real public CA chain.
Needs gcc + go ONLY to build the helpers once per run (A.helper_dir; skipped with the reason otherwise).  Run:
  python3 -m unittest discover -s tests/apps -p test_prebuilt_helpers.py -v"""
import json
import os
import shutil
import sqlite3
import ssl
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import appsupport as A

NOTES = "examples/apps/notes_api/notes_api.yus"
PROBE = "tests/apps/yus/helper_probe.yus"
CLIENT = "tests/apps/yus/http_client_tool.yus"
CHROOT = shutil.which("chroot") or "chroot"      # absolute: the programs run with an EMPTY PATH


def clean_env(extra=None, path=""):
    env = {"PATH": path}
    env.update(extra or {})
    return env


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.helpers = A.helper_dir()
        cls.tmp = Path(tempfile.mkdtemp(prefix="prebuilt_"))
        cls.empty_path = cls.tmp / "empty-path"
        cls.empty_path.mkdir()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def dist(self, name, elf_source, program="prog", helpers_in="helpers"):
        """DIST/PROGRAM and DIST/helpers/{...} (the layout of `yumiscript dist`)."""
        d = self.tmp / name
        d.mkdir()
        shutil.copy(A.build(elf_source), d / program)
        if helpers_in:
            shutil.copytree(self.helpers, d / helpers_in)
        return d


class TestDiscovery(Base):
    def probe(self, d, name="yhp-sqlite", env=None, cwd=None, argv0=None, path=""):
        r = subprocess.run([argv0 or str(d / "prog"), name], capture_output=True, text=True, env=clean_env(env, path), cwd=str(cwd or d), timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = dict(l.split(" ", 1) for l in r.stdout.splitlines())
        return lines["SQLITE"], lines["HELPERS"]

    def check_both(self, d, expected, **kw):
        a, b = self.probe(d, **kw)
        self.assertEqual(a, b, "ecosystem/sqlite and ecosystem/helpers disagree")
        self.assertEqual(a, str(expected) if expected is not None else a)
        return a

    def test_dist_layout_helpers_subdirectory_is_found_without_any_setting(self):
        d = self.dist("dist1", PROBE)
        for name in ("yhp-sqlite", "yhp-tls"):
            self.check_both(d, d / "helpers" / name, name=name, cwd=self.tmp)       # cwd elsewhere: only the executable's place can explain it

    def test_next_to_the_executable(self):
        d = self.dist("dist2", PROBE, helpers_in=None)
        shutil.copy(self.helpers / "yhp-sqlite", d / "yhp-sqlite")
        self.check_both(d, d / "yhp-sqlite", cwd=self.tmp)

    def test_environment_directory_wins_over_everything(self):
        d = self.dist("dist3", PROBE)
        other = self.tmp / "envdir"
        other.mkdir()
        (other / "yhp-sqlite").write_text("x")
        shutil.copy(self.helpers / "yhp-sqlite", d / "yhp-sqlite")
        self.check_both(d, other / "yhp-sqlite", env={"YUMI_HELPER_DIR": str(other)})

    def test_order_exe_dir_then_helpers_subdir_then_cwd(self):
        d = self.dist("dist4", PROBE)
        cwd = self.tmp / "cwd4"
        (cwd / "helpers").mkdir(parents=True)
        (cwd / "helpers" / "yhp-sqlite").write_text("x")
        self.check_both(d, d / "helpers" / "yhp-sqlite", cwd=cwd)                      # subdir of the executable beats ./helpers
        (d / "yhp-sqlite").write_text("x")
        self.check_both(d, d / "yhp-sqlite", cwd=cwd)                                   # the executable's own directory beats its subdirectory
        shutil.rmtree(d / "helpers")
        (d / "yhp-sqlite").unlink()
        self.check_both(d, "./helpers/yhp-sqlite", cwd=cwd)                              # only ./helpers is left

    def test_environment_directory_without_the_file_falls_through(self):
        d = self.dist("dist5", PROBE)
        empty = self.tmp / "emptyenv"
        empty.mkdir()
        self.check_both(d, d / "helpers" / "yhp-sqlite", env={"YUMI_HELPER_DIR": str(empty)})

    def test_started_through_PATH_the_real_path_is_used(self):
        d = self.dist("dist6", PROBE)
        a, b = self.probe(d, argv0="prog", path=str(d), cwd=self.tmp)
        self.assertEqual(a, b)
        self.assertTrue(a.endswith("/dist6/helpers/yhp-sqlite"), a)

    def test_nothing_found_names_every_place_and_the_variable(self):
        d = self.dist("dist7", PROBE, helpers_in=None)
        a, b = self.probe(d, cwd=d)
        self.assertEqual(b, "NONE")                                                       # http: no helper is not an error by itself (the caller words it)
        self.assertTrue(a.startswith("ERR sqlite: helper yhp-sqlite not found; looked in: "), a)
        for place in ("%s/yhp-sqlite" % d, "%s/helpers/yhp-sqlite" % d, "./helpers/yhp-sqlite"):
            self.assertIn(place, a)
        self.assertIn("YUMI_HELPER_DIR", a)


class TestVerify(Base):
    def probe(self, d, env, name="yhp-sqlite"):
        r = subprocess.run([str(d / "prog"), name], capture_output=True, text=True, env=clean_env(env), cwd=str(d), timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return dict(l.split(" ", 1) for l in r.stdout.splitlines())

    def test_matching_directory_passes_for_both_helpers(self):
        d = self.dist("v1", PROBE)
        for name in ("yhp-sqlite", "yhp-tls"):
            out = self.probe(d, {"YUMI_HELPER_VERIFY": "1"}, name)
            self.assertEqual(out["SQLITE"], out["HELPERS"])
            self.assertTrue(out["SQLITE"].endswith("helpers/" + name), out)

    def test_changed_byte_is_refused_by_both_clients(self):
        d = self.dist("v2", PROBE)
        data = bytearray((d / "helpers" / "yhp-sqlite").read_bytes())
        data[2000] ^= 0x20
        (d / "helpers" / "yhp-sqlite").write_bytes(bytes(data))
        off = self.probe(d, {})
        self.assertTrue(off["SQLITE"].endswith("helpers/yhp-sqlite"))                 # verification is opt-in
        out = self.probe(d, {"YUMI_HELPER_VERIFY": "1"})
        for key in ("SQLITE", "HELPERS"):
            self.assertTrue(out[key].startswith("ERR helpers: "), out)
            self.assertIn("does not match", out[key])
            self.assertIn("yhp-sqlite", out[key])
        self.assertTrue(self.probe(d, {"YUMI_HELPER_VERIFY": "1"}, "yhp-tls")["SQLITE"].endswith("yhp-tls"))   # the untouched helper still passes

    def test_missing_sums_file_and_missing_line_are_refused(self):
        d = self.dist("v3", PROBE)
        sums = d / "helpers" / "SHA256SUMS"
        text = sums.read_text()
        sums.write_text("\n".join(l for l in text.splitlines() if not l.endswith(" yhp-sqlite")) + "\n")
        out = self.probe(d, {"YUMI_HELPER_VERIFY": "1"})
        self.assertIn("has no line for yhp-sqlite", out["SQLITE"])
        self.assertIn("has no line for yhp-sqlite", out["HELPERS"])
        sums.unlink()
        out = self.probe(d, {"YUMI_HELPER_VERIFY": "1"})
        self.assertIn("does not exist", out["SQLITE"])
        self.assertIn("does not exist", out["HELPERS"])

    def test_binary_mode_marker_and_uppercase_hash_are_accepted(self):
        d = self.dist("v4", PROBE)
        sums = d / "helpers" / "SHA256SUMS"
        out = []
        for line in sums.read_text().splitlines():
            h, _, n = line.partition("  ")
            out.append(h.upper() + " *" + n)
        sums.write_text("\n".join(out) + "\n")
        got = self.probe(d, {"YUMI_HELPER_VERIFY": "1"})
        self.assertTrue(got["SQLITE"].endswith("helpers/yhp-sqlite"), got)
        self.assertEqual(got["SQLITE"], got["HELPERS"])

    def test_zero_or_empty_switch_means_off(self):
        d = self.dist("v5", PROBE)
        (d / "helpers" / "SHA256SUMS").unlink()
        for value in ("", "0"):
            self.assertTrue(self.probe(d, {"YUMI_HELPER_VERIFY": value})["SQLITE"].endswith("helpers/yhp-sqlite"))


def notes_calls(base):
    def call(method, path, body=None):
        req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read()
            return r.status, (json.loads(data) if data else None)
    return call


class NotesChecks:
    def exercise(self, base, db_file):
        call = notes_calls(base)
        self.assertEqual(call("GET", "/health"), (200, {"ok": True}))
        st, note = call("POST", "/api/notes", {"title": "from a dist", "body": "päss\nwörd 中"})
        self.assertEqual(st, 201)
        self.assertEqual(call("GET", "/api/notes/%d" % note["id"])[1]["body"], "päss\nwörd 中")
        st, note2 = call("PATCH", "/api/notes/%d" % note["id"], {"title": "patched"})
        self.assertEqual((st, note2["title"]), (200, "patched"))
        self.assertEqual(call("GET", "/api/notes")[1]["total"], 1)
        con = sqlite3.connect(str(db_file))          # independent oracle: Python's sqlite3 reads the file the SQLite inside yhp-sqlite wrote
        try:
            self.assertEqual(con.execute("select title, body from notes").fetchall(), [("patched", "päss\nwörd 中")])
        finally:
            con.close()


class TestNotesWithoutCompilers(Base, NotesChecks):
    def test_empty_PATH_no_helper_variable_dist_layout(self):
        reason = subprocess.run(["/bin/sh", "-c", "command -v gcc; command -v go; command -v cc"], capture_output=True, text=True, env={"PATH": str(self.empty_path)})
        self.assertEqual(reason.stdout, "")                                              # under this PATH neither gcc nor go nor cc can be started
        d = self.dist("notes1", NOTES, program="notes_api")
        (d / "public").mkdir()
        (d / "public" / "index.html").write_text("<h1>hi</h1>")
        with A.Server(d / "notes_api", ["--port", 0, "--db", d / "notes.db", "--public", d / "public"], env={"PATH": str(self.empty_path)}, cwd=str(self.tmp)) as srv:
            self.exercise(srv.base, d / "notes.db")
            with urllib.request.urlopen(srv.base + "/", timeout=5) as r:
                self.assertEqual(r.read(), b"<h1>hi</h1>")

    def test_verify_on_good_directory_works_and_changed_helper_stops_the_program(self):
        d = self.dist("notes2", NOTES, program="notes_api")
        (d / "public").mkdir()
        env = {"PATH": str(self.empty_path), "YUMI_HELPER_VERIFY": "1"}
        with A.Server(d / "notes_api", ["--port", 0, "--db", d / "ok.db", "--public", d / "public"], env=env, cwd=str(self.tmp)) as srv:
            self.assertEqual(notes_calls(srv.base)("GET", "/health"), (200, {"ok": True}))
        data = bytearray((d / "helpers" / "yhp-sqlite").read_bytes())
        data[3000] ^= 1
        changed = d / "helpers" / "changed"             # put in place of the helper, not written over it: the helper of the server above closes its database for some milliseconds more (ETXTBSY)
        changed.write_bytes(bytes(data))
        changed.chmod(0o755)
        changed.replace(d / "helpers" / "yhp-sqlite")
        r = subprocess.run([str(d / "notes_api"), "--port", "0", "--db", str(d / "bad.db"), "--public", str(d / "public")], capture_output=True, text=True, env=env, cwd=str(self.tmp), timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("does not match", r.stdout + r.stderr)
        self.assertFalse((d / "bad.db").exists())                                        # the tampered helper never ran


def chroot_allowed(tmp, probe_elf):
    if os.geteuid() != 0 or not shutil.which("chroot"):
        return "chroot needs root and the chroot command"
    root = tmp / "chroot-probe"
    (root / "srv").mkdir(parents=True)
    shutil.copy(probe_elf, root / "srv" / "prog")
    r = subprocess.run(["chroot", str(root), "/srv/prog", "yhp-sqlite"], capture_output=True, text=True, timeout=30)
    if r.returncode != 0 or "SQLITE" not in r.stdout:
        return "chroot is not permitted here: " + (r.stderr or r.stdout)[-200:]
    return None


class ChrootBase(Base):
    """The isolated root has NO system programs (no sqlite3, no openssl, no libc): these classes prove the property of the prebuilt STATIC legacy helpers
    (C / Go, built by experiments/syslib/helpers/build.sh), so they build that legacy directory; without gcc and go they are SKIPPED with the reason.
    The YumiScript helpers of G.7 need `sqlite3` / `openssl` where they run (NOT MEASURED in an isolated root: it would have to carry those programs and their libraries)."""
    @classmethod
    def setUpClass(cls):
        os.environ["YUMI_TEST_HELPERS"] = "c"
        A._HELPERS.clear()
        try:
            super().setUpClass()
        finally:
            del os.environ["YUMI_TEST_HELPERS"]
            A._HELPERS.clear()
        cls.reason = chroot_allowed(cls.tmp, A.build(PROBE))

    def rootfs(self, name, programs):
        """A root file system with ONLY the given programs (name -> source), srv/helpers, /dev/null, /dev/urandom, /data, /public: no shell, no libc, no compilers."""
        root = self.tmp / name
        for sub in ("srv", "dev", "data", "public", "etc-none"):
            (root / sub).mkdir(parents=True)
        for prog, src in programs.items():
            shutil.copy(A.build(src), root / "srv" / prog)
        shutil.copytree(self.helpers, root / "srv" / "helpers")
        for node in ("null", "urandom"):
            subprocess.run(["cp", "-a", "/dev/" + node, str(root / "dev" / node)], check=True)
        return root

    def tree_names(self, root):
        return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


class TestChroot(ChrootBase, NotesChecks):
    def setUp(self):
        if self.reason:
            self.skipTest(self.reason)

    def test_the_root_has_neither_shell_nor_libc_nor_compilers(self):
        root = self.rootfs("rootfs0", {"prog": PROBE})
        names = " ".join(self.tree_names(root))
        for forbidden in ("gcc", "go", "libc", "bin/sh", "libsqlite", "ca-certificates", "etc/ssl"):
            self.assertNotIn(forbidden, names)
        self.assertEqual(sorted(p.name for p in (root / "srv").iterdir()), ["helpers", "prog"])
        r = subprocess.run(["chroot", str(root), "/srv/prog", "yhp-tls"], capture_output=True, text=True, timeout=30)
        self.assertIn("HELPERS /srv/helpers/yhp-tls", r.stdout)

    def test_notes_api_with_sqlite_helper_in_the_root(self):
        root = self.rootfs("rootfs1", {"notes_api": NOTES})
        (root / "public" / "index.html").write_text("<h1>chroot</h1>")
        proc = subprocess.Popen([CHROOT, str(root), "/srv/notes_api", "--port", "0", "--db", "/data/n.db", "--public", "/public"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": ""})
        try:
            line = proc.stdout.readline()
            self.assertTrue(line.startswith("PORT "), line + proc.stderr.read() if proc.poll() is not None else line)
            base = "http://127.0.0.1:%d" % int(line.split()[1])
            self.exercise(base, root / "data" / "n.db")
            with urllib.request.urlopen(base + "/", timeout=5) as r:
                self.assertEqual(r.read(), b"<h1>chroot</h1>")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            proc.stdout.close()
            proc.stderr.close()


class TlsServer:
    """A loopback HTTPS server (Python ssl) with a throw-away certificate for IP 127.0.0.1."""

    def __init__(self, tmp):
        key, cert = tmp / "key.pem", tmp / "cert.pem"
        r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "2", "-subj", "/CN=127.0.0.1",
                            "-addext", "subjectAltName=IP:127.0.0.1"], capture_output=True, text=True)
        if r.returncode != 0:
            raise unittest.SkipTest("openssl could not make a certificate: " + r.stderr[-300:])
        self.cert = cert

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"hello over tls"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(cert), str(key))
        self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)


class TestHttpsWithPrebuiltHelper(ChrootBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not shutil.which("openssl"):
            raise unittest.SkipTest("openssl not found (needed for a test certificate)")
        cls.tls = TlsServer(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        cls.tls.close()
        super().tearDownClass()

    def run_client(self, argv, cwd, env=None, prefix=()):
        return subprocess.run([*prefix, *argv], capture_output=True, text=True, timeout=60, cwd=str(cwd), env=clean_env(env, str(self.empty_path)))

    def test_https_through_the_helper_found_next_to_the_program(self):
        d = self.dist("https1", CLIENT, program="client")
        shutil.copy(self.tls.cert, d / "ca.pem")
        url = "https://127.0.0.1:%d/" % self.tls.port
        r = self.run_client([str(d / "client"), "GET", url, "-", "5000", "100000", str(d / "ca.pem")], self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual((res["status"], res["body"]), (200, "hello over tls"))

    def test_certificate_that_is_not_trusted_is_refused_without_a_fallback(self):
        d = self.dist("https2", CLIENT, program="client")
        url = "https://127.0.0.1:%d/" % self.tls.port
        other = self.tmp / "other-ca.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(self.tmp / "ok.key"), "-out", str(other), "-days", "2", "-subj", "/CN=other"], check=True, capture_output=True)
        r = self.run_client([str(d / "client"), "GET", url, "-", "5000", "100000", str(other)], self.tmp)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("ERROR"), r.stdout)
        self.assertNotIn("hello over tls", r.stdout)

    def test_no_helper_anywhere_gives_the_option_name_in_the_error(self):
        d = self.dist("https3", CLIENT, program="client", helpers_in=None)
        r = self.run_client([str(d / "client"), "GET", "https://127.0.0.1:%d/" % self.tls.port], d)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("tls_helper", r.stdout)
        self.assertIn("yhp-tls helper next to the program", r.stdout)

    def test_explicit_option_still_beats_discovery_and_changed_helper_is_refused_with_verify(self):
        d = self.dist("https4", CLIENT, program="client")
        shutil.copy(self.tls.cert, d / "ca.pem")
        data = bytearray((d / "helpers" / "yhp-tls").read_bytes())
        data[5000] ^= 1
        (d / "helpers" / "yhp-tls").write_bytes(bytes(data))
        r = self.run_client([str(d / "client"), "GET", "https://127.0.0.1:%d/" % self.tls.port, "-", "5000", "100000", str(d / "ca.pem")], self.tmp, env={"YUMI_HELPER_VERIFY": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("does not match", r.stdout)

    def test_https_in_the_chroot_without_shell_libc_or_ca_certificates(self):
        if self.reason:
            self.skipTest(self.reason)
        root = self.rootfs("rootfs2", {"client": CLIENT})
        shutil.copy(self.tls.cert, root / "srv" / "ca.pem")
        url = "https://127.0.0.1:%d/" % self.tls.port
        r = subprocess.run([CHROOT, str(root), "/srv/client", "GET", url, "-", "5000", "100000", "/srv/ca.pem"], capture_output=True, text=True, timeout=60, env={"PATH": ""})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual((res["status"], res["body"]), (200, "hello over tls"))
        # without the CA file the empty root has no system roots: refused, not silently accepted
        r = subprocess.run([CHROOT, str(root), "/srv/client", "GET", url, "-", "5000"], capture_output=True, text=True, timeout=60, env={"PATH": ""})
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("ERROR"), r.stdout)


if __name__ == "__main__":
    unittest.main()
