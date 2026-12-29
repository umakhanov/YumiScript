"""The openssl that the archives for macOS and Windows bring (kits/openssl, selfhost/openssl.yus): which program is taken, what it is told about the roots of trust, what goes with a finished
program, and that a release with a missing or another file stops.

On Linux and under Wine and the model of macOS a small program stands in for openssl and says what it was asked.  With YUMI_OPENSSL_FILES=FOLDER (the real files of kits/openssl/SHA256SUMS)
the real openssl.exe speaks TLS under Wine.  NOT here: a real Windows and a real Mac, their stores of roots, the internet (that is the kit https_auto on the machines of GitHub).
Run:  cd tests/platform && PYTHONPATH=$PWD:$PWD/..:$PWD/../.. python3 -m unittest -v test_own_openssl"""
import hashlib
import os
import shutil
import socket
import ssl
import subprocess
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

from test_pe import tool_wine

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
OPENSSL = shutil.which("openssl")
REAL = os.environ.get("YUMI_OPENSSL_FILES", "")
# says on the way of the greeting what it was asked, like `openssl s_client` after a good handshake.  Of company.test it knows the authority only when it is not told of cacert.pem
STANDIN = r'''
import std.cli as cli
import std.io as io
import std.system as system
if cli.args()[0] == "version" { print("OpenSSL 3.5.5 stand-in") } else if "company.test:443" in cli.args() and "-CAfile" in cli.args() {
    io.write_err("verify error:num=20:unable to get local issuer certificate\n")
    system.exit(1)
} else {
    io.write_err("Protocol version: TLSv1.3\nCiphersuite: " + cli.args().join("|").replace(" ", "_") + "|conf=" + system.getenv("OPENSSL_CONF", "-") + "\nVerification: OK\n")
}
'''


def build(source, out, *flags):
    done = subprocess.run([SEED, "build", source, "-o", out, "--profile=v3", *flags], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stdout + done.stderr
    return Path(out)


class Server:
    """a TLS server of this machine with a certificate of its own authority"""
    def __init__(self, cert, key, waits=None):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port, self.count = self.socket.getsockname()[1], 0

        def serve():
            while True:
                try:
                    c, _ = self.socket.accept()
                except OSError:
                    return
                try:
                    with context.wrap_socket(c, server_side=True) as s:
                        if waits is not None:                           # HTTP, and the n-th answer comes after waits[n] seconds
                            s.recv(65536)
                            time.sleep(waits[min(self.count, len(waits) - 1)])
                            self.count += 1
                            s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\nlate")
                            continue
                        time.sleep(0.5)                         # the greeting of the helper comes first
                        s.sendall(b"hello from the server")
                except OSError:
                    pass
        threading.Thread(target=serve, daemon=True).start()


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="own_openssl_", ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.dir = Path(folder.name)
        (cls.dir / "standin.yus").write_text(STANDIN)

    def certificates(self):
        """an authority, a good certificate for good.test, one for another name, an expired one"""
        d = self.dir
        if (d / "ca.pem").exists():
            return

        def run(*args):
            subprocess.run([OPENSSL, *args], cwd=d, check=True, capture_output=True)
        run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "30", "-subj", "/CN=Test authority")
        for name, host, dates in (("good", "good.test", ("-days", "20")), ("other", "other.test", ("-days", "20")), ("local", "localhost", ("-days", "20")), ("old", "good.test", ("-not_before", "20200101000000Z", "-not_after", "20210101000000Z"))):
            run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", name + ".key", "-out", name + ".csr", "-subj", "/CN=" + host)
            (d / (name + ".ext")).write_text("subjectAltName=DNS:" + host)
            run("x509", "-req", "-in", name + ".csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out", name + ".pem", "-extfile", name + ".ext", *dates)

    def judge(self, ask):
        """ask(port, *options) -> the first line of the helper: a good server is taken, a wrong name, an expired certificate and an unknown authority are not"""
        self.certificates()
        servers = {name: Server(self.dir / (name + ".pem"), self.dir / (name + ".key")) for name in ("good", "other", "old")}
        for one in servers.values():
            self.addCleanup(one.socket.close)
        self.assertRegex(ask(servers["good"].port, True), r"^OK TLS 1\.3 ")
        for name, words in (("other", "not valid for good.test"), ("old", "expired")):
            said = ask(servers[name].port, True)
            self.assertTrue(said.startswith("ERR ") and words in said, said)
        said = ask(servers["good"].port, False)
        self.assertTrue(said.startswith("ERR ") and "unknown authority" in said, said)


@unittest.skipUnless(OPENSSL, "needs openssl")
class OnLinux(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.helper = build(ROOT / "selfhost/helpers/yhp_tls.yus", cls.dir / "yhp-tls")
        cls.log = cls.dir / "log"

    def script(self, place, mark):
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(f'#!/bin/sh\necho {mark} >>"{self.log}"\nexec {OPENSSL} "$@"\n')
        place.chmod(0o755)
        return place

    def ask(self, helper, port, known, cwd=None, **env):
        self.log.unlink(missing_ok=True)
        more = ["--ca", self.dir / "ca.pem"] if known else []
        done = subprocess.run([helper, *more, "--sni", "good.test", "127.0.0.1", str(port)], input=b"", capture_output=True, cwd=cwd or self.dir, env={"PATH": "/usr/bin:/bin", **env}, timeout=30)
        return done.stdout.decode().split("\n")[0]

    def used(self):
        return set(self.log.read_text().split()) if self.log.exists() else set()

    def test_the_order_of_the_places(self):
        home = self.dir / "home"
        home.mkdir()
        helper = Path(shutil.copy(self.helper, home / "yhp-tls"))
        self.script(self.dir / "cwd/openssl", "cwd")
        self.script(self.dir / "cwd/helpers/openssl", "cwd-helpers")
        self.certificates()
        server = Server(self.dir / "good.pem", self.dir / "good.key")
        self.addCleanup(server.socket.close)
        ask = lambda **env: self.assertRegex(self.ask(helper, server.port, True, cwd=self.dir / "cwd", **env), "^OK ")
        ask()
        self.assertEqual(self.used(), set())                                   # that of the system, never the current folder
        beside = self.script(home / "openssl", "beside")
        ask()
        self.assertEqual(self.used(), {"beside"})
        ask(YUMI_OPENSSL=str(self.script(self.dir / "named", "named")))
        self.assertEqual(self.used(), {"named"})
        beside.unlink()

    def test_what_is_refused(self):
        home = self.dir / "judge"
        self.script(home / "openssl", "beside")
        helper = Path(shutil.copy(self.helper, home / "yhp-tls"))
        self.judge(lambda port, known: self.ask(helper, port, known))
        self.assertEqual(self.used(), {"beside"})

    def test_packages_are_signed_with_the_same_one(self):
        home = self.dir / "tools"
        self.script(home / "helpers/openssl", "beside")
        ypm = build(ROOT / "selfhost/ypm/main.yus", home / "yumiscript-ypm")
        self.log.unlink(missing_ok=True)
        done = subprocess.run([ypm, "keygen", "key", "key.pub"], cwd=self.dir, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "HOME": str(self.dir)})
        self.assertEqual((done.returncode, self.used()), (0, {"beside"}), done.stdout + done.stderr)

    def test_a_program_for_another_system_names_what_it_needs(self):
        tools = self.dir / "cross"
        (tools / "helpers").mkdir(parents=True)
        shutil.copy(SEED, tools / "yumic")
        yumiscript = build(ROOT / "selfhost/cli/yumiscript.yus", tools / "yumiscript")
        (self.dir / "shop.yus").write_text('import std.api as api\nprint(api.get("https://example.com")["status"])\n')
        for target, wanted in (("x86_64-windows", ["yhp-tls.exe", "openssl.exe, helpers/cacert.pem"]), ("aarch64-macos", ["yhp-tls", "openssl, helpers/cacert.pem"])):
            done = subprocess.run([yumiscript, "build", "shop.yus", "-o", "shop", "--target=" + target], cwd=self.dir, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "YUMI_HINTS": "1", "LANG": "C"})
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual([line.split("helpers/", 1)[1].split(" beside")[0] for line in done.stderr.splitlines() if "helpers/" in line], wanted, done.stderr)


class Release(Case):
    """release archive with files that have another content than the list says, or are not there"""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.release = build(ROOT / "selfhost/build/release.yus", cls.dir / "release")
        cls.build_tool = build(ROOT / "selfhost/build/build.yus", cls.dir / "build")
        cls.root = cls.dir / "root"
        (cls.root / "kits").mkdir(parents=True)
        for one in ROOT.iterdir():
            if one.name != "kits" and not one.name.startswith(".git"):
                (cls.root / one.name).symlink_to(one)
        shutil.copytree(ROOT / "kits/archive", cls.root / "kits/archive")
        (cls.root / "kits/openssl").mkdir()
        cls.files = cls.dir / "files"
        cls.files.mkdir()
        for name in ("openssl-3.5.5-aarch64-macos", "openssl-3.5.5-x86_64-windows.exe", "openssl-3.5.5-LICENSE.txt", "cacert-2026-12-02.pem"):
            (cls.files / name).write_text("this is " + name)
        cls.dist = cls.dir / "dist"
        for end in ("", ".exe"):
            for name in ("yumiscript", "yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim", "helpers/yhp-sqlite", "helpers/yhp-sqlite-lib", "helpers/yhp-tls", "helpers/yhp-tlsd", "templates/x/a"):
                (cls.dist / name).parent.mkdir(parents=True, exist_ok=True)
                (cls.dist / (name + end)).write_text(name)
        (cls.dist / "helpers/SHA256SUMS").write_text("0" * 64 + "  yhp-tls\n")

    def make(self, kind, *more, without=None, **other):
        sums = {f.name: other.get(f.name.split("-")[-1].split(".")[0], hashlib.sha256(f.read_bytes()).hexdigest()) for f in sorted(self.files.iterdir()) if without is None or without not in f.name}
        (self.root / "kits/openssl/SHA256SUMS").write_text("# the list\n" + "".join(f"{v}  {k}\n" for k, v in sums.items()))
        out = self.dir / ("out.zip" if kind.startswith("win") else "out.tar.gz")
        out.unlink(missing_ok=True)
        done = subprocess.run([self.release, "archive", "1.0.0", "--dist", self.dist, "--system=" + kind, "--root", self.root, "--build", self.build_tool, "-o", out, *more], capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr, out

    def test_what_goes_where(self):
        code, said, out = self.make("macos-arm64", "--openssl", self.files)
        self.assertEqual(code, 0, said)
        with tarfile.open(out) as tar:
            have = {m.name.split("/", 1)[1]: (m.mode & 0o777, tar.extractfile(m).read().decode()) for m in tar.getmembers() if "/helpers/" in m.name and "yhp" not in m.name}
        self.assertEqual(have["helpers/openssl"], (0o755, "this is openssl-3.5.5-aarch64-macos"))
        self.assertEqual(have["helpers/openssl-LICENSE.txt"], (0o644, "this is openssl-3.5.5-LICENSE.txt"))
        self.assertEqual(sorted(have), ["helpers/SHA256SUMS", "helpers/cacert.pem", "helpers/openssl", "helpers/openssl-LICENSE.txt"])
        self.assertEqual(have["helpers/SHA256SUMS"][1].splitlines()[1], hashlib.sha256(b"this is openssl-3.5.5-aarch64-macos").hexdigest() + "  openssl")
        code, said, out = self.make("windows-x86_64", "--openssl", self.files)
        self.assertEqual(code, 0, said)
        with zipfile.ZipFile(out) as z:
            self.assertEqual({n.split("/")[-1]: z.read(n).decode() for n in z.namelist() if "/helpers/" in n and "yhp" not in n and "SUMS" not in n},
                             {"openssl.exe": "this is openssl-3.5.5-x86_64-windows.exe", "openssl-LICENSE.txt": "this is openssl-3.5.5-LICENSE.txt", "cacert.pem": "this is cacert-2026-12-02.pem"})
        code, said, out = self.make("linux-x86_64")                            # Linux has its own
        self.assertEqual(code, 0, said)
        with tarfile.open(out) as tar:
            self.assertEqual([n for n in tar.getnames() if "openssl" in n], [])

    def test_a_wrong_file_stops_it(self):
        for kind, more, other, words in (("macos-arm64", [], {}, "--openssl DIR"), ("windows-x86_64", ["--openssl", self.dir], {}, "is missing"), ("windows-x86_64", ["--openssl", self.files], {"windows": "0" * 64}, "is another file"),
                                         ("windows-x86_64", ["--openssl", self.files], {"without": "cacert"}, "must name one file that ends with .pem")):
            code, said, out = self.make(kind, *more, **other)
            self.assertEqual((code, out.exists()), (1, False), said)
            self.assertIn(words, said)


class Windows(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if tool_wine() is None:
            raise unittest.SkipTest("NOT MEASURED: wine is not prepared (sh platform/fetch_wine.sh)")
        runner, tools = tool_wine()
        cls.runner = ["sh", str(runner)]
        cls.env = dict(os.environ, YUMI_PLATFORM_TOOLS=str(tools), YUMI_WINE_PREFIX=str(cls.dir / "prefix"))
        build(ROOT / "selfhost/helpers/yhp_tls.yus", cls.dir / "yhp-tls.exe", "--target=x86_64-windows")
        build(cls.dir / "standin.yus", cls.dir / "standin.exe", "--target=x86_64-windows")

    def ask(self, home, *args, **env):
        # the environment of Wine is made by cmd, wine_run.sh gives it none
        lines = "".join(f"set {k}={v}\r\n" for k, v in env.items())
        (home / "ask.cmd").write_text("@echo off\r\n" + lines + '"%~dp0yhp-tls.exe" ' + " ".join(args) + "\r\n")
        done = subprocess.run([*self.runner, "cmd", "/c", "Z:" + str(home / "ask.cmd").replace("/", "\\")], stdin=subprocess.DEVNULL, capture_output=True, cwd=self.dir, env=self.env, timeout=120)
        return done.stdout.decode().replace("\r", "").split("\n")[0]

    def home(self, name, program):
        home = self.dir / name
        home.mkdir()
        shutil.copy(self.dir / "yhp-tls.exe", home)
        shutil.copy(program, home / "openssl.exe")
        for one in home.glob("*.exe"):
            one.chmod(0o755)
        return home

    def test_what_openssl_is_told(self):
        home = self.home("with a space", self.dir / "standin.exe")
        (home / "cacert.pem").write_text("")
        folder = "z:" + str(home).replace(" ", "_")
        said = self.ask(home, "good.test", "443")
        self.assertRegex(said, r"^OK TLS 1\.3 s_client\|")
        self.assertIn("|-CAfile|" + folder.lower() + "/cacert.pem|conf=", said.lower().replace("-cafile", "-CAfile"))
        self.assertNotIn("winstore", said)                                      # it costs time and is asked only when the file does not know the authority
        said = self.ask(home, "company.test", "443")
        self.assertRegex(said, r"^OK .*\|-CAstore\|org\.openssl\.winstore://\|conf=")
        self.assertNotIn("-CAfile", said)
        said = self.ask(home, "good.test", "443", SSL_CERT_FILE="C:\\my.pem")
        self.assertNotRegex(said, "-CAfile|-CAstore")
        said = self.ask(home, "--ca", "standin.yus", "good.test", "443")
        self.assertIn("|-CAfile|standin.yus|-no-CApath|-no-CAstore", said)
        self.assertNotIn("winstore", said)

    def test_the_real_program(self):
        real = [f for f in Path(REAL).glob("openssl-*-x86_64-windows.exe")] if REAL else []
        if not real:
            self.skipTest("NOT MEASURED: YUMI_OPENSSL_FILES does not name the folder with openssl.exe")
        home = self.home("real", real[0])
        for roots in Path(REAL).glob("cacert-*.pem"):
            shutil.copy(roots, home / "cacert.pem")
        self.judge(lambda port, known: self.ask(home, *(["--ca", "ca.pem"] if known else []), "--sni", "good.test", "127.0.0.1", str(port)))
        # an answer that comes late, and one that comes at once (kits/openssl/windows-stdin.patch): asked by a program, for the pipes of Linux are not those of Windows
        shutil.copy(self.dir / "ca.pem", home / "cacert.pem")
        slow = Server(self.dir / "local.pem", self.dir / "local.key", (0, 3))
        self.addCleanup(slow.socket.close)
        (self.dir / "late.yus").write_text('''import std.api as api
import std.cli as cli
let c = api.client("https://localhost:" + cli.args()[0], timeout = 10)
for n in [1, 2] {
    let begun = time.monotonic()
    print(api.get(c, "/")["body"], round(time.monotonic() - begun, 1))
}
''')
        build(self.dir / "late.yus", home / "late.exe", "--target=x86_64-windows")
        done = subprocess.run([*self.runner, str(home / "late.exe"), str(slow.port)], stdin=subprocess.DEVNULL, capture_output=True, text=True, cwd=home, env=self.env, timeout=120)
        lines = [line.split() for line in done.stdout.splitlines()]
        self.assertEqual([line[0] for line in lines], ["late", "late"], done.stdout + done.stderr)
        self.assertLess(float(lines[0][1]), 0.9)
        self.assertTrue(3 <= float(lines[1][1]) < 4, lines)
        # the roots that lie beside it are used
        shutil.copy(self.dir / "ca.pem", home / "cacert.pem")
        server = Server(self.dir / "good.pem", self.dir / "good.key")
        self.addCleanup(server.socket.close)
        self.assertRegex(self.ask(home, "--sni", "good.test", "127.0.0.1", str(server.port)), "^OK ")


class Mac(Case):
    def test_what_openssl_is_told(self):
        model = ROOT / "platform/with_macho_model.sh"
        if not os.environ.get("MACHORUN") or subprocess.run(["bash", str(model), "true"], capture_output=True).returncode != 0:
            self.skipTest("NOT MEASURED: the model of macOS is not here (MACHORUN, YUMI_PLATFORM_TOOLS)")
        build(ROOT / "selfhost/helpers/yhp_tls.yus", self.dir / "yhp-tls", "--target=aarch64-macos")
        build(self.dir / "standin.yus", self.dir / "openssl", "--target=aarch64-macos")
        env = dict(os.environ, YUMI_MODEL_NO_PROC="1")
        env.pop("OPENSSL_CONF", None)
        for more, conf in (({}, "/dev/null"), ({"OPENSSL_CONF": "/my.cnf"}, "/my.cnf")):
            done = subprocess.run(["bash", str(model), str(self.dir / "yhp-tls"), "good.test", "443"], stdin=subprocess.DEVNULL, capture_output=True, text=True, env={**env, **more}, timeout=120)
            self.assertRegex(done.stdout, r"^OK TLS 1\.3 s_client\|.*\|conf=" + conf + r"\n", done.stderr)
            self.assertNotIn("CA", done.stdout)
        # the roots beside it, then those of the system, which this program finds by itself; a file of one's own instead of them
        roots = self.dir / "cacert.pem"
        roots.write_text("")
        for host, more, there in (("good.test", {}, True), ("company.test", {}, False), ("good.test", {"SSL_CERT_FILE": "/my.pem"}, False)):
            done = subprocess.run(["bash", str(model), str(self.dir / "yhp-tls"), host, "443"], stdin=subprocess.DEVNULL, capture_output=True, text=True, env={**env, **more}, timeout=120)
            self.assertRegex(done.stdout, "^OK ")
            self.assertEqual("|-CAfile|" + str(roots) in done.stdout, there, done.stdout)
        roots.unlink()


if __name__ == "__main__":
    unittest.main()
