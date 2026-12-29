"""H1: HTTPS for std.web -- web.https(app, cert, key) over the TLS terminator yhp-tlsd (selfhost/helpers/yhp_tlsd.yus, the system's openssl s_server).

Everything on 127.0.0.1 with certificates made here by `openssl req`; clients are Python's ssl and the system's openssl s_client.  Covers: the certificate is
verified by a client, the real client address reaches the application (PROXY protocol on the loopback hop), TLS versions, large bodies in both directions,
keep-alive, many parallel clients, the per-address and handshake limits, garbage and silent clients, the checks of the certificate and key at the start (expired,
mismatching, loose permissions, encrypted key), renewal of the certificate without a restart, no processes left behind, a named error when the helper is missing.
Needs openssl >= 3.0 (SkipTest otherwise).  Run: YUMIC=/path/to/yumic python3 -m unittest discover -s tests/apps -p test_https.py -v"""
import http.client
import json
import os
import re
import shutil
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest

import appsupport as A

APP = "tests/apps/yus/https_app.yus"
DIRS = []


def openssl(*args, check=True):
    r = subprocess.run(["openssl", *args], capture_output=True, text=True, timeout=60)
    if check and r.returncode != 0:
        raise AssertionError("openssl %s failed: %s" % (" ".join(args), r.stderr[-400:]))
    return r


def make_cert(directory, name="server", cn="localhost", days=30, not_after=None, curve="prime256v1"):
    """A self-signed certificate (SAN localhost, 127.0.0.1) and its key (mode 600): (cert path, key path)."""
    cert = os.path.join(directory, name + ".pem")
    key = os.path.join(directory, name + ".key")
    args = ["req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:" + curve, "-nodes", "-keyout", key, "-out", cert, "-subj", "/CN=" + cn,
            "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"]
    if not_after:
        args += ["-not_before", "20200101000000Z", "-not_after", not_after]
    else:
        args += ["-days", str(days)]
    openssl(*args)
    os.chmod(key, 0o600)
    return cert, key


def client_context(cafile):
    ctx = ssl.create_default_context(cafile=cafile)
    return ctx


class HttpsApp:
    """The std.web test application over HTTPS; .port is the public (TLS) port."""

    def __init__(self, elf, helpers, cert, key, options=(), env=None):
        full = {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(helpers)}
        full.update(env or {})
        self.proc = subprocess.Popen(A.delayed([str(elf), "0", cert, key, *options]), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=full)
        line = self.proc.stdout.readline()
        m = re.match(r"https://127\.0\.0\.1:(\d+)", line)
        if not m:
            self.proc.kill()
            raise AssertionError("no https address: %r %r" % (line, self.proc.stderr.read()))
        self.port = int(m.group(1))

    def children(self):
        r = subprocess.run(["pgrep", "-P", str(self.proc.pid)], capture_output=True, text=True)
        return [int(x) for x in r.stdout.split()]

    def descendants(self):
        out = []
        todo = [self.proc.pid]
        while todo:
            r = subprocess.run(["pgrep", "-P", str(todo.pop())], capture_output=True, text=True)
            for x in r.stdout.split():
                out.append(int(x))
                todo.append(int(x))
        return out

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        for f in (self.proc.stdout, self.proc.stderr):
            try:
                f.close()
            except Exception:
                pass


def get(port, path, ctx, source=None, timeout=20):
    c = http.client.HTTPSConnection("localhost", port, context=ctx, timeout=timeout, source_address=(source, 0) if source else None)
    try:
        c.request("GET", path)
        r = c.getresponse()
        return r.status, r.read()
    finally:
        c.close()


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return False


def wait_until(predicate, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if predicate():
                return True
        except (OSError, ssl.SSLError, http.client.HTTPException):
            pass            # e.g. the terminator has not noticed yet that the earlier connections are closed
        time.sleep(0.1)
    return predicate()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        v = openssl("version", check=False)
        if v.returncode != 0 or not v.stdout.startswith("OpenSSL 3"):
            raise unittest.SkipTest("OpenSSL 3.x is not installed: " + v.stdout.strip())
        cls.elf = A.build(APP)
        cls.helpers = A.helper_dir()
        cls.dir = tempfile.mkdtemp(prefix="https_test_")
        DIRS.append(cls.dir)
        cls.cert, cls.key = make_cert(cls.dir)
        cls.ctx = client_context(cls.cert)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def app(self, *options, env=None, cert=None, key=None):
        return HttpsApp(self.elf, self.helpers, cert or self.cert, key or self.key, options, env)


class Basics(Base):
    def test_the_certificate_is_verified_and_the_application_answers(self):
        with self.app() as app:
            self.assertEqual(get(app.port, "/ping", self.ctx), (200, b"pong"))
            # a client that does not trust the certificate refuses it
            with self.assertRaises(ssl.SSLError):
                get(app.port, "/ping", ssl.create_default_context())
            # the name must match: 127.0.0.1 is in the SAN, "localhost" too; another name is refused by the client
            ctx = client_context(self.cert)
            with socket.create_connection(("127.0.0.1", app.port), timeout=10) as raw:
                with self.assertRaises(ssl.CertificateError):
                    ctx.wrap_socket(raw, server_hostname="example.org")

    def test_protocol_and_alpn(self):
        with self.app() as app:
            with socket.create_connection(("127.0.0.1", app.port), timeout=10) as raw:
                ctx = client_context(self.cert)
                ctx.set_alpn_protocols(["h2", "http/1.1"])
                with ctx.wrap_socket(raw, server_hostname="localhost") as tls:
                    self.assertIn(tls.version(), ("TLSv1.2", "TLSv1.3"))
                    self.assertEqual(tls.selected_alpn_protocol(), "http/1.1")      # no HTTP/2 is offered
            # TLS 1.2 only works, TLS 1.1 and older are refused
            ctx = client_context(self.cert)
            ctx.maximum_version = ssl.TLSVersion.TLSv1_2
            with socket.create_connection(("127.0.0.1", app.port), timeout=10) as raw:
                with ctx.wrap_socket(raw, server_hostname="localhost") as tls:
                    self.assertEqual(tls.version(), "TLSv1.2")
            old = subprocess.run(["openssl", "s_client", "-connect", "127.0.0.1:%d" % app.port, "-tls1_1", "-cipher", "DEFAULT:@SECLEVEL=0", "-brief"], input="", capture_output=True, text=True, timeout=30)
            shown = old.stdout + old.stderr
            self.assertNotIn("Protocol version: TLSv1.1", shown)
            self.assertNotIn("CONNECTION ESTABLISHED", shown)

    def test_the_real_client_address_reaches_the_application(self):
        with self.app() as app:
            self.assertEqual(get(app.port, "/ip", self.ctx), (200, b"127.0.0.1"))
            self.assertEqual(get(app.port, "/ip", self.ctx, source="127.0.0.2"), (200, b"127.0.0.2"))
            self.assertEqual(get(app.port, "/ip", self.ctx, source="127.0.0.9"), (200, b"127.0.0.9"))

    def test_keep_alive_and_large_bodies_both_ways(self):
        with self.app() as app:
            c = http.client.HTTPSConnection("localhost", app.port, context=self.ctx, timeout=30)
            for _ in range(30):
                c.request("GET", "/ping")
                r = c.getresponse()
                self.assertEqual((r.status, r.read()), (200, b"pong"))
            body = ("0123456789abcdef" * 12288)            # 192 KiB (std.web answers 413 above its body limit of 256 KiB; large answers go through /big)
            c.request("POST", "/echo", body=json.dumps({"d": body}).encode(), headers={"Content-Type": "application/json"})
            r = c.getresponse()
            self.assertEqual(r.status, 200)
            self.assertEqual(r.read().decode(), body)
            c.request("GET", "/big?n=%d" % (3 << 20))
            r = c.getresponse()
            self.assertEqual((r.status, len(r.read())), (200, 3 << 20))
            c.close()

    def test_sixty_parallel_clients(self):
        with self.app("max_per_ip=100", "max_connections=200") as app:
            errors = []

            def worker():
                try:
                    c = http.client.HTTPSConnection("localhost", app.port, context=self.ctx, timeout=60)
                    for _ in range(4):
                        c.request("GET", "/ping")
                        r = c.getresponse()
                        if (r.status, r.read()) != (200, b"pong"):
                            errors.append("bad answer")
                    c.close()
                except Exception as e:
                    errors.append(repr(e))
            threads = [threading.Thread(target=worker) for _ in range(60)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertTrue(wait_until(lambda: len(app.descendants()) <= 1, 15), "processes left: %r" % app.descendants())   # only the terminator itself


class Limits(Base):
    def test_per_address_limit_and_recovery(self):
        with self.app("max_per_ip=4") as app:
            held = []
            try:
                for _ in range(4):
                    raw = socket.create_connection(("127.0.0.1", app.port), timeout=10)
                    tls = self.ctx.wrap_socket(raw, server_hostname="localhost")
                    held.append(tls)
                # the fifth connection from the same address is closed at once
                raw = socket.create_connection(("127.0.0.1", app.port), timeout=10)
                with self.assertRaises((ssl.SSLError, ConnectionError, OSError)):
                    self.ctx.wrap_socket(raw, server_hostname="localhost")
                raw.close()
                # the connections that were open keep working, and another address is served
                for tls in held:
                    tls.sendall(b"GET /ping HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % app.port)
                    self.assertIn(b"200 OK", tls.recv(65536))
                self.assertEqual(get(app.port, "/ip", self.ctx, source="127.0.0.5"), (200, b"127.0.0.5"))
            finally:
                for tls in held:
                    tls.close()
            self.assertTrue(wait_until(lambda: get(app.port, "/ping", self.ctx) == (200, b"pong"), 10))

    def test_garbage_and_silent_clients_do_not_hurt(self):
        with self.app("handshake_timeout=2", "idle_timeout=5") as app:
            # plain text (not TLS) to the TLS port: the connection ends, the server lives
            s = socket.create_connection(("127.0.0.1", app.port), timeout=10)
            s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
            s.settimeout(10)
            try:
                data = s.recv(4096)
            except (ConnectionError, socket.timeout):
                data = b""
            self.assertNotIn(b"200 OK", data)
            s.close()
            # a client that connects and says nothing is dropped after the handshake timeout (2 s here)
            quiet = socket.create_connection(("127.0.0.1", app.port), timeout=10)
            quiet.settimeout(12)
            t = time.time()
            try:
                got = quiet.recv(10)
            except (ConnectionError, socket.timeout) as e:
                got = b"<%s>" % type(e).__name__.encode()
            took = time.time() - t
            quiet.close()
            self.assertEqual(got in (b"", b"<ConnectionResetError>"), True, got)
            self.assertLess(took, 10, "the silent client was held for %.1f s" % took)
            self.assertEqual(get(app.port, "/ping", self.ctx), (200, b"pong"))
            self.assertTrue(wait_until(lambda: len(app.descendants()) <= 1, 15), "processes left: %r" % app.descendants())


class Credentials(Base):
    """The checks of the certificate and the key at the start: a named error, no listening port."""

    def run_helper(self, cert, key, *extra):
        helper = os.path.join(str(self.helpers), "yhp-tlsd")
        r = subprocess.run([helper, "--listen", "127.0.0.1:0", "--upstream", "127.0.0.1:9", "--cert", cert, "--key", key, *extra], capture_output=True, text=True, timeout=60,
                           env={"PATH": "/usr/bin:/bin"})
        return r

    def assert_refused(self, cert, key, text, *extra):
        r = self.run_helper(cert, key, *extra)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("ERR "), r.stdout)
        self.assertIn(text, r.stdout)

    def test_missing_files(self):
        self.assert_refused(os.path.join(self.dir, "nope.pem"), self.key, "certificate file not found")
        self.assert_refused(self.cert, os.path.join(self.dir, "nope.key"), "private key file not found")

    def test_expired_certificate(self):
        d = tempfile.mkdtemp(prefix="https_exp_")
        try:
            try:
                cert, key = make_cert(d, "old", not_after="20200102000000Z")
            except AssertionError:
                self.skipTest("this openssl cannot make a certificate with a fixed validity (req -not_before/-not_after)")
            self.assert_refused(cert, key, "the certificate has expired")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_key_of_another_certificate(self):
        d = tempfile.mkdtemp(prefix="https_mix_")
        try:
            _, other_key = make_cert(d, "other")
            self.assert_refused(self.cert, other_key, "does not belong to the certificate")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_loose_key_permissions(self):
        d = tempfile.mkdtemp(prefix="https_loose_")
        try:
            cert, key = make_cert(d, "loose")
            os.chmod(key, 0o644)
            self.assert_refused(cert, key, "accessible to group or others (mode 644)")
            # --allow-loose-key only warns: the helper starts (and is stopped here)
            helper = os.path.join(str(self.helpers), "yhp-tlsd")
            p = subprocess.Popen([helper, "--listen", "127.0.0.1:0", "--upstream", "127.0.0.1:9", "--cert", cert, "--key", key, "--allow-loose-key"], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, env={"PATH": "/usr/bin:/bin"})
            try:
                self.assertTrue(p.stdout.readline().startswith("READY "))
            finally:
                p.terminate()
                p.wait(timeout=10)
                err = p.stderr.read()
                p.stdout.close()
                p.stderr.close()
            self.assertIn("accessible to group or others", err)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_encrypted_key_and_garbage_files(self):
        d = tempfile.mkdtemp(prefix="https_enc_")
        try:
            cert, key = make_cert(d, "enc")
            enc = os.path.join(d, "enc2.key")
            openssl("pkey", "-in", key, "-aes256", "-passout", "pass:secret", "-out", enc)
            os.chmod(enc, 0o600)
            self.assert_refused(cert, enc, "the private key is encrypted")
            junk = os.path.join(d, "junk.pem")
            with open(junk, "w") as f:
                f.write("this is not a certificate\n")
            os.chmod(junk, 0o600)
            self.assert_refused(junk, key, "not a readable PEM certificate")
            self.assert_refused(cert, junk, "not a readable PEM private key")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    # two keys made for this test and used nowhere, their passphrase is "secret".  They were looked for: with an EMPTY passphrase openssl opens the envelope by chance (one key in some
    # hundreds) and complains about what lies inside, in words that say nothing of a passphrase.  The helper took its answer from these words once.
    OPENED_BY_CHANCE = {
        "ENCRYPTED ": "MIH0MF8GCSqGSIb3DQEFDTBSMDEGCSqGSIb3DQEFDDAkBBAqmfEHfPESqNWzcOTCxSoQAgIIADAMBggqhkiG9w0CCQUAMB0GCWCGSAFlAwQBKgQQZgLLiqC40E4f+FuXc0O39wSBkHHlp+L8v7itMIBzcnvwQzplWsg0u0EoAxbTNEWD+0RgIzlp0ZZWcLBikfALKX57OMDgG+HE05rYuOGK3JN7dop6lKnJtsKjc9uPOp9E+56CYIYO39+aZMUfQg0q5x8zgHGsmW+pONx4hbm57RE1fiPHlSACe4qWfVDKmgcTjz/efcthc5cE9l+8J7z7ApnHow==",
        "EC ": "jEKQVqbK6TpWGBq15ChYwwMtQS6xyvl3lOeKz5k7qp7Km0L0Df9tmv/CTYEY/DhfeJljQiWEl3wHzF7cNl8mEMM7KoSUA74K30YqufIzD0GQ6/OIAte3MUjoewSvzdD2wOIH59wZoyW1ZClmemaTLk4eF4882sOJA8P8pci22Kk="}

    def test_encrypted_key_that_an_empty_passphrase_opens_by_chance(self):
        d = tempfile.mkdtemp(prefix="https_chance_")
        try:
            for kind, body in self.OPENED_BY_CHANCE.items():
                head = "" if kind == "ENCRYPTED " else "Proc-Type: 4,ENCRYPTED\nDEK-Info: AES-256-CBC,138DEA9DB7D7DA548A849776EBD453E7\n\n"
                lines = "\n".join(body[i:i + 64] for i in range(0, len(body), 64))
                key = os.path.join(d, "key.pem")
                with open(key, "w") as f:
                    f.write("-----BEGIN %s-----\n%s%s\n-----END %s-----\n" % (kind + "PRIVATE" + " KEY", head, lines, kind + "PRIVATE" + " KEY"))
                os.chmod(key, 0o600)
                with self.subTest(kind=kind):
                    self.assert_refused(self.cert, key, "the private key is encrypted")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_application_refuses_to_start_with_a_bad_certificate(self):
        d = tempfile.mkdtemp(prefix="https_app_")
        try:
            _, other_key = make_cert(d, "other")
            p = subprocess.Popen([str(self.elf), "0", self.cert, other_key], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 env={"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(self.helpers)})
            out, err = p.communicate(timeout=60)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("does not belong to the certificate", out + err)
            self.assertNotIn("https://", out)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_a_missing_helper_is_a_named_error(self):
        empty = tempfile.mkdtemp(prefix="https_nohelper_")
        try:
            p = subprocess.Popen([str(self.elf), "0", self.cert, self.key], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=empty,
                                 env={"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": empty})
            out, err = p.communicate(timeout=60)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("helper yhp-tlsd not found", out + err)
        finally:
            shutil.rmtree(empty, ignore_errors=True)


class Lifecycle(Base):
    def test_a_renewed_certificate_is_used_without_a_restart(self):
        d = tempfile.mkdtemp(prefix="https_renew_")
        try:
            cert1, key1 = make_cert(d, "live", cn="localhost")
            with self.app(cert=cert1, key=key1) as app:
                def fingerprint():
                    raw = socket.create_connection(("127.0.0.1", app.port), timeout=10)
                    ctx = ssl.create_default_context()
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                    with ctx.wrap_socket(raw, server_hostname="localhost") as tls:
                        return tls.getpeercert(True)
                first = fingerprint()
                new_cert, new_key = make_cert(d, "next", cn="localhost")
                os.replace(new_cert, cert1)       # what certbot does: the files are replaced
                os.replace(new_key, key1)
                os.chmod(key1, 0o600)
                second = fingerprint()
                self.assertNotEqual(first, second)
                ctx = client_context(cert1)
                self.assertEqual(get(app.port, "/ping", ctx), (200, b"pong"))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_a_certificate_chain_in_the_certificate_file_is_sent(self):
        d = tempfile.mkdtemp(prefix="https_chain_")
        try:
            ca_key, ca = os.path.join(d, "ca.key"), os.path.join(d, "ca.pem")
            openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", ca_key, "-out", ca, "-subj", "/CN=Test CA", "-days", "30",
                    "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
            key, csr, leaf = os.path.join(d, "leaf.key"), os.path.join(d, "leaf.csr"), os.path.join(d, "leaf.pem")
            openssl("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", key, "-out", csr, "-subj", "/CN=localhost")
            ext = os.path.join(d, "ext.cnf")
            with open(ext, "w") as f:
                f.write("subjectAltName=DNS:localhost,IP:127.0.0.1\nbasicConstraints=CA:FALSE\n")
            openssl("x509", "-req", "-in", csr, "-CA", ca, "-CAkey", ca_key, "-CAcreateserial", "-out", leaf, "-days", "30", "-extfile", ext)
            full = os.path.join(d, "fullchain.pem")
            with open(full, "w") as out:
                for part in (leaf, ca):
                    with open(part) as f:
                        out.write(f.read())
            os.chmod(key, 0o600)
            with self.app(cert=full, key=key) as app:
                raw = socket.create_connection(("127.0.0.1", app.port), timeout=10)
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                with ctx.wrap_socket(raw, server_hostname="localhost") as tls:
                    pass
                shown = subprocess.run(["openssl", "s_client", "-connect", "127.0.0.1:%d" % app.port, "-showcerts"], input="", capture_output=True, text=True, timeout=30)
                self.assertEqual((shown.stdout + shown.stderr).count("BEGIN CERTIFICATE"), 2, shown.stdout + shown.stderr)     # the leaf and the CA are both sent
                # a client that trusts only the CA verifies the leaf through the sent chain
                self.assertEqual(get(app.port, "/ping", client_context(ca)), (200, b"pong"))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_no_processes_are_left_behind(self):
        app = self.app()
        try:
            self.assertEqual(get(app.port, "/ping", self.ctx), (200, b"pong"))
            helper = app.children()
            self.assertEqual(len(helper), 1, "the application starts exactly one terminator")
            held = []
            for _ in range(3):
                raw = socket.create_connection(("127.0.0.1", app.port), timeout=10)
                held.append(self.ctx.wrap_socket(raw, server_hostname="localhost"))
            self.assertTrue(wait_until(lambda: len(app.descendants()) >= 4, 10), app.descendants())    # terminator + 3 openssl
            everything = app.descendants()
            for tls in held:
                tls.close()
            self.assertTrue(wait_until(lambda: len(app.descendants()) <= 1, 15), "openssl processes left: %r" % app.descendants())
            held = []
            for _ in range(2):
                raw = socket.create_connection(("127.0.0.1", app.port), timeout=10)
                held.append(self.ctx.wrap_socket(raw, server_hostname="localhost"))
            everything = app.descendants()
            # the application is killed hard: the terminator and its openssl children must not outlive it
            os.kill(app.proc.pid, signal.SIGKILL)
            app.proc.wait(timeout=10)
            self.assertTrue(wait_until(lambda: not any(pid_alive(p) for p in everything), 15), "alive: %r" % [p for p in everything if pid_alive(p)])
            for tls in held:
                try:
                    tls.close()
                except Exception:
                    pass
        finally:
            app.close()

    def test_a_clean_stop_ends_everything(self):
        app = self.app()
        try:
            self.assertEqual(get(app.port, "/ping", self.ctx), (200, b"pong"))
            everything = app.descendants()
            self.assertTrue(everything)
            app.proc.send_signal(signal.SIGTERM)
            self.assertEqual(app.proc.wait(timeout=20), 0)
            self.assertTrue(wait_until(lambda: not any(pid_alive(p) for p in everything), 10), "alive: %r" % [p for p in everything if pid_alive(p)])
            with self.assertRaises(OSError):
                socket.create_connection(("127.0.0.1", app.port), timeout=3).close()
        finally:
            app.close()


if __name__ == "__main__":
    unittest.main()
