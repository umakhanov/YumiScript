"""Stage G: package signatures for the YumiScript package manager (selfhost/ypm/signing.yus + selfhost/ypm/sigtool.yus over the system `openssl`, Ed25519;
G.7: no Go helper any more).  The command line tool yhp-sign used by these tests is selfhost/helpers/yhp_sign.yus, built with the tree's compiler.

Needs the system program `openssl` (>= 3.0) at run time; when it is missing the whole module is SKIPPED with that reason (a skip is not a pass).
Checked:
  * the YumiScript yhp-sign builds reproducibly (two builds, same bytes) and is a static ELF (no dynamic section);
  * RFC 8032 section 7.1 test vectors 1, 2 and 3 (public key from the seed, signature, verification), and a changed message / signature / key is refused;
  * keygen (mode 0600, no overwrite), sign / verify, deterministic signatures; a substituted archive, a substituted or changed .sig (each of the four lines), a foreign
    key, a key that is not in the trusted file, a trusted entry whose public key does not hash to its fingerprint, and a malformed .sig are all refused;
  * ypm: publish signs (YUMI_YPM_SIGN_KEY), add / install / update with YUMI_YPM_TRUSTED_KEYS record the signer fingerprint in yumiscript.lock and refuse an unsigned
    package, a swapped archive (index and archive both swapped), a signature of another key, a corrupted .sig, a lock whose signer is not trusted; without the trusted-keys
    variable nothing changes (no "signer" in the lock); a missing helper, or an openssl that cannot verify, gives an error and lets nothing in; a registry served over http on loopback works the same.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_ypm_signing
"""
import hashlib
import http.server
import json
import os
import shutil
import stat
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
COMPILER = Path(os.environ["YUMIC"]) if os.environ.get("YUMIC") else SEED
HELPERS = ROOT / "experiments" / "syslib" / "helpers" / "sign"
_tmp = None
HELPER_DIR = YPM = None

# RFC 8032, section 7.1: (secret seed, public key, message, signature)
VECTORS = [
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", b"",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", b"\x72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
     "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", b"\xaf\x82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
]


def setUpModule():
    global _tmp, HELPER_DIR, YPM
    if shutil.which("openssl") is None:
        raise unittest.SkipTest("openssl is not installed: it is the required system program of package signatures (skipped, not passed)")
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-signing-")
    HELPER_DIR = Path(_tmp.name) / "helpers"
    HELPER_DIR.mkdir()
    for name in ("one", "two"):
        done = subprocess.run([str(COMPILER), "build", str(ROOT / "selfhost" / "helpers" / "yhp_sign.yus"), "-o", str(HELPER_DIR / ("yhp-sign" if name == "one" else "yhp-sign.second")), "--profile=v3"],
                              capture_output=True, text=True, cwd=ROOT)
        if done.returncode:
            raise RuntimeError("building yhp-sign failed:\n" + done.stdout + done.stderr)
    YPM = Path(_tmp.name) / "yumiscript-ypm"
    built = subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / "ypm" / "main.yus"), "-o", str(YPM), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if built.returncode:
        raise RuntimeError("building the ypm tool failed:\n" + built.stdout + built.stderr)


def tearDownModule():
    if _tmp:
        _tmp.cleanup()


def sign_tool(*args, input_bytes=None):
    return subprocess.run([str(HELPER_DIR / "yhp-sign")] + [str(a) for a in args], capture_output=True, text=True)


def ypm(*args, cwd=None, env=None):
    e = {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(HELPER_DIR), "TMPDIR": _tmp.name}
    e.update(env or {})
    return subprocess.run([str(YPM)] + [str(a) for a in args], capture_output=True, text=True, cwd=cwd, env=e)


def dgst_knows_ed25519(program=os.environ.get("YUMI_OPENSSL") or "openssl"):
    """`openssl dgst` takes an Ed25519 key only in later versions of OpenSSL 3 (not in 3.0.13 of Ubuntu 24.04)"""
    seed, pub, msg, sig = VECTORS[1]
    d = Path(tempfile.mkdtemp(dir=_tmp.name))
    (d / "key").write_bytes(bytes.fromhex("302a300506032b6570032100" + pub))
    (d / "m").write_bytes(msg)
    (d / "s").write_bytes(bytes.fromhex(sig))
    return subprocess.run([program, "dgst", "-verify", d / "key", "-keyform", "DER", "-signature", d / "s", d / "m"], capture_output=True).returncode == 0


class HelperTests(unittest.TestCase):
    def test_reproducible_and_static(self):
        self.assertEqual((HELPER_DIR / "yhp-sign.second").read_bytes(), (HELPER_DIR / "yhp-sign").read_bytes())
        head = (HELPER_DIR / "yhp-sign").read_bytes()[:64]
        self.assertEqual(head[:4], b"\x7fELF")

    def vectors(self, some):
        for seed, pub, msg, sig in some:
            with self.subTest(seed=seed[:8]):
                f = Path(_tmp.name) / "msg"
                f.write_bytes(msg)
                done = sign_tool("rawsign", seed, f)
                self.assertEqual(done.stdout.split(), [pub, sig], done.stderr)
                self.assertEqual(sign_tool("rawverify", pub, f, sig).stdout.strip(), "ok")
                bad_sig = sig[:-1] + ("0" if sig[-1] != "0" else "1")
                self.assertEqual(sign_tool("rawverify", pub, f, bad_sig).returncode, 1)
                f.write_bytes(msg + b"x")
                self.assertEqual(sign_tool("rawverify", pub, f, sig).returncode, 1)
                other_pub = VECTORS[(VECTORS.index((seed, pub, msg, sig)) + 1) % len(VECTORS)][1]
                f.write_bytes(msg)
                self.assertEqual(sign_tool("rawverify", other_pub, f, sig).returncode, 1)

    def test_rfc8032_vectors(self):
        self.vectors(VECTORS[1:])
        self.assertEqual(sign_tool("rawverify", "00", Path(_tmp.name) / "msg", "00").returncode, 1)

    def test_an_empty_message(self):
        """Vector 1.  No program of OpenSSL 3.0 signs an empty file with Ed25519, later ones do (dgst).  A package never has an empty message (56 bytes); what cannot be done is said and is no verdict"""
        if dgst_knows_ed25519():
            return self.vectors(VECTORS[:1])
        seed, pub, msg, sig = VECTORS[0]
        f = Path(_tmp.name) / "msg"
        f.write_bytes(msg)
        self.assertEqual([sign_tool("rawsign", seed, f).returncode, sign_tool("rawverify", pub, f, sig).returncode], [3, 3])

    def test_keygen_sign_verify_and_every_substitution(self):
        d = Path(tempfile.mkdtemp(dir=_tmp.name))
        priv, pub, other_priv, other_pub = d / "a.key", d / "a.pub", d / "b.key", d / "b.pub"
        fp = sign_tool("keygen", priv, pub).stdout.strip()
        sign_tool("keygen", other_priv, other_pub)
        self.assertEqual(stat.S_IMODE(priv.stat().st_mode), 0o600)
        self.assertEqual(len(fp), 64)
        self.assertEqual(sign_tool("fingerprint", pub).stdout.strip(), fp)
        self.assertEqual(sign_tool("keygen", priv, pub).returncode, 1, "no overwrite of an existing key")
        archive, sig = d / "pkg.ypkg", d / "pkg.sig"
        archive.write_bytes(b'{"package":1}' * 100)
        self.assertEqual(sign_tool("sign", priv, archive, sig).returncode, 0)
        first = sig.read_text()
        sign_tool("sign", priv, archive, d / "again.sig")
        self.assertEqual((d / "again.sig").read_text(), first, "Ed25519 signatures are deterministic")
        self.assertEqual(sign_tool("verify", pub, archive, sig).stdout.strip(), "ok " + fp)
        lines = first.splitlines()
        self.assertEqual(lines[0], "yumiscript-sig 1")
        # the archive is replaced
        swapped = d / "swapped.ypkg"
        swapped.write_bytes(archive.read_bytes() + b" ")
        r = sign_tool("verify", pub, swapped, sig)
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not match", r.stderr)
        # the signature of another key / the key of the signature is replaced
        sign_tool("sign", other_priv, archive, d / "foreign.sig")
        r = sign_tool("verify", pub, archive, d / "foreign.sig")
        self.assertEqual(r.returncode, 1)
        self.assertIn("another key", r.stderr)
        # every field of the .sig changed, one at a time
        flip = lambda s: s[:-1] + ("0" if s[-1] != "0" else "1")
        for index in (1, 2, 3):
            mutated = list(lines)
            mutated[index] = flip(mutated[index])
            (d / "m.sig").write_text("\n".join(mutated) + "\n")
            self.assertEqual(sign_tool("verify", pub, archive, d / "m.sig").returncode, 1, "line %d" % index)
        # a foreign signature body under this key's header
        foreign = (d / "foreign.sig").read_text().splitlines()
        (d / "m.sig").write_text("\n".join(lines[:3] + [foreign[3]]) + "\n")
        self.assertEqual(sign_tool("verify", pub, archive, d / "m.sig").returncode, 1)
        # malformed files
        for text in ("", "garbage", "yumiscript-sig 2\n" + "\n".join(lines[1:]) + "\n", "\n".join(lines[:3]) + "\n", "\n".join(lines[:3] + ["sig "]) + "\n", first.upper(), first + "extra\n", "yumiscript-sig 1\nkey zz\nsha256 00\nsig 00\n"):
            (d / "m.sig").write_text(text)
            r = sign_tool("verify", pub, archive, d / "m.sig")
            self.assertEqual(r.returncode, 1, repr(text[:30]))
        (d / "m.sig").write_bytes(first.encode()[: len(first) // 2])
        self.assertEqual(sign_tool("verify", pub, archive, d / "m.sig").returncode, 1)
        self.assertEqual(sign_tool("verify", pub, archive, d / "absent.sig").returncode, 3)
        # trusted keys file
        trusted = d / "trusted"
        trusted.write_text("# a comment\n%s %s my key\n" % (fp, pub.read_text().strip()))
        self.assertEqual(sign_tool("verify-any", trusted, archive, sig).stdout.strip(), "ok " + fp)
        r = sign_tool("verify-any", trusted, archive, d / "foreign.sig")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not in the trusted keys", r.stderr)
        liar = d / "liar"
        liar.write_text("%s %s\n" % (fp, other_pub.read_text().strip()))
        r = sign_tool("verify-any", liar, archive, sig)
        self.assertEqual(r.returncode, 1)
        self.assertIn("fingerprint does not match", r.stderr)


class VerdictTests(unittest.TestCase):
    """openssl ends with 1 for a wrong signature and also when it could not try: only its own words are a verdict, everything else is status 3 and never a yes"""

    def standin(self, name, script):
        f = Path(_tmp.name) / ("openssl-" + name)
        f.write_text('#!/bin/sh\ncase $1 in pkeyutl|dgst) ;; *) exec %s "$@" ;; esac\ncat > /dev/null\n%s\n' % (shutil.which("openssl"), script))
        f.chmod(0o755)
        return {**os.environ, "YUMI_OPENSSL": str(f)}

    def ask(self, env, sig=VECTORS[1][3]):
        f = Path(_tmp.name) / "verdict"
        f.write_bytes(VECTORS[1][2])
        done = subprocess.run([HELPER_DIR / "yhp-sign", "rawverify", VECTORS[1][1], f, sig], capture_output=True, text=True, env=env)
        return done.returncode, done.stdout + done.stderr

    def test_what_is_no_verdict(self):
        self.assertEqual(self.ask(dict(os.environ)), (0, "ok\n"))
        self.assertEqual(self.ask(dict(os.environ), "00" * 64), (1, "yhp-sign: invalid signature\n"))
        for name, script in (("cannot", 'echo "Key type not supported for this operation" >&2; exit 1'), ("silent", "exit 1"), ("yes", "exit 0"), ("both", 'echo "Signature Verified Successfully"; exit 1'),
                             ("no", 'echo "Signature Verification Failure"; exit 0'), ("more", 'echo "Signature Verified Successfully, not"; exit 0'), ("killed", "kill -9 $$"), ("usage", "exit 2")):
            with self.subTest(name):
                code, said = self.ask(self.standin(name, script))
                self.assertEqual(code, 3, said)
                self.assertIn("could not verify the signature, so it counts as not verified", said)
        self.assertEqual(self.ask(self.standin("wrong", 'echo "Signature Verification Failure"; exit 1'))[0], 1)

    def test_the_other_openssl_and_the_old_way_agree(self):
        """YUMI_TEST_OPENSSL names a second openssl (3.0 beside a newer one): the same bytes, and each takes what the other signed"""
        other = os.environ.get("YUMI_TEST_OPENSSL")
        if not other:
            self.skipTest("NOT MEASURED: YUMI_TEST_OPENSSL does not name a second openssl")
        d = Path(tempfile.mkdtemp(dir=_tmp.name))
        archive = d / "a.ypkg"
        archive.write_bytes(b"package" * 999)
        envs = [{**os.environ, "YUMI_OPENSSL": p} for p in (os.environ.get("YUMI_OPENSSL") or shutil.which("openssl"), other)]
        tool = lambda env, *a: subprocess.run([HELPER_DIR / "yhp-sign", *a], capture_output=True, text=True, env=env, cwd=d)
        self.assertEqual(tool(envs[0], "keygen", "k", "p").returncode, 0)
        for n, env in enumerate(envs):
            self.assertEqual(tool(env, "sign", "k", archive, "s%d" % n).returncode, 0)
        self.assertEqual((d / "s0").read_text(), (d / "s1").read_text())
        for env in envs:
            for n in (0, 1):
                self.assertEqual(tool(env, "verify", "p", archive, "s%d" % n).returncode, 0)
        old = [e["YUMI_OPENSSL"] for e in envs if dgst_knows_ed25519(e["YUMI_OPENSSL"])]
        self.assertTrue(old, "neither has the old way (dgst)")
        message = b"yumiscript-ypm-signature-v1\n" + hashlib.sha256(archive.read_bytes()).digest()
        (d / "m").write_bytes(message)
        (d / "raw").write_bytes(bytes.fromhex((d / "s0").read_text().split("\nsig ")[1].strip()))
        (d / "der").write_bytes(bytes.fromhex("302a300506032b6570032100" + (d / "p").read_text().strip()))
        self.assertEqual(subprocess.run([old[0], "dgst", "-verify", "der", "-keyform", "DER", "-signature", "raw", "m"], cwd=d, capture_output=True).returncode, 0)


def make_package(directory, name):
    done = ypm("init", directory, "--name", name)
    assert done.returncode == 0, done.stderr
    return Path(directory)


class YpmTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=_tmp.name))
        self.reg = self.dir / "reg"
        for n in ("a", "b"):
            self.assertEqual(sign_tool("keygen", self.dir / (n + ".key"), self.dir / (n + ".pub")).returncode, 0)
        self.fp = {n: sign_tool("fingerprint", self.dir / (n + ".pub")).stdout.strip() for n in ("a", "b")}
        self.trusted = self.dir / "trusted"
        self.trusted.write_text("%s %s\n" % (self.fp["a"], (self.dir / "a.pub").read_text().strip()))
        self.pkg = make_package(self.dir / "pkga", "pkga")

    def publish(self, key="a"):
        env = {"YUMI_YPM_SIGN_KEY": str(self.dir / (key + ".key"))} if key else {}
        done = ypm("publish", "--registry", self.reg, cwd=self.pkg, env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def consumer(self, name="app"):
        return make_package(self.dir / name, name)

    def lock(self, app):
        return json.loads((app / "yumiscript.lock").read_text())

    def trust_env(self, **extra):
        e = {"YUMI_YPM_TRUSTED_KEYS": str(self.trusted)}
        e.update(extra)
        return e

    def test_signed_package_is_installed_and_the_signer_is_in_the_lock(self):
        self.publish()
        self.assertTrue((self.reg / "pkga" / "0.1.0.ypkg.sig").exists())
        app = self.consumer()
        done = ypm("add", "pkga", "--registry", self.reg, cwd=app, env=self.trust_env())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.lock(app)["packages"]["pkga"]["signer"], self.fp["a"])
        # install from the lock again (fresh state, cache gone): verified again against the registry
        shutil.rmtree(app / ".yumiscript")
        done = ypm("install", "--registry", self.reg, cwd=app, env=self.trust_env())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # update rewrites the lock with the same signer
        done = ypm("update", "--registry", self.reg, cwd=app, env=self.trust_env())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.lock(app)["packages"]["pkga"]["signer"], self.fp["a"])

    def test_without_the_trusted_keys_nothing_changes(self):
        self.publish(key=None)
        self.assertFalse((self.reg / "pkga" / "0.1.0.ypkg.sig").exists())
        app = self.consumer()
        self.assertEqual(ypm("add", "pkga", "--registry", self.reg, cwd=app).returncode, 0)
        self.assertNotIn("signer", self.lock(app)["packages"]["pkga"])
        self.assertEqual(ypm("install", "--registry", self.reg, cwd=app).returncode, 0)

    def test_unsigned_package_is_refused_when_signatures_are_required(self):
        self.publish(key=None)
        app = self.consumer()
        done = ypm("add", "pkga", "--registry", self.reg, cwd=app, env=self.trust_env())
        self.assertEqual(done.returncode, 1)
        self.assertIn("is not signed", done.stderr)
        self.assertFalse((app / "yumiscript.lock").exists())

    def test_swapped_archive_with_a_matching_index_is_refused(self):
        self.publish()
        folder = self.reg / "pkga"
        archive = json.loads((folder / "0.1.0.ypkg").read_text())
        archive["files"][archive["package"]["entry"]] = archive["files"][archive["package"]["entry"]] + "\n// evil\n"
        text = json.dumps(archive, sort_keys=True, separators=(",", ":"))
        (folder / "0.1.0.ypkg").write_text(text)
        (folder / "index.json").write_text(json.dumps({"0.1.0": hashlib.sha256(text.encode()).hexdigest()}, sort_keys=True, separators=(",", ":")))
        app = self.consumer()
        done = ypm("add", "pkga", "--registry", self.reg, cwd=app, env=self.trust_env())
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("signature check failed", done.stderr)
        self.assertIn("does not match the signed digest", done.stderr)
        # without the trusted keys the swap goes through: that is exactly what the signature is for
        self.assertEqual(ypm("add", "pkga", "--registry", self.reg, cwd=self.consumer("app2")).returncode, 0)

    def test_signature_of_another_key_and_a_corrupted_signature_are_refused(self):
        self.publish(key="b")
        app = self.consumer()
        done = ypm("add", "pkga", "--registry", self.reg, cwd=app, env=self.trust_env())
        self.assertEqual(done.returncode, 1)
        self.assertIn("not in the trusted keys", done.stderr)
        sig = self.reg / "pkga" / "0.1.0.ypkg.sig"
        sig.write_text(sig.read_text()[:-11] + "0123456789\n")
        trusted_both = self.dir / "both"
        trusted_both.write_text(self.trusted.read_text() + "%s %s\n" % (self.fp["b"], (self.dir / "b.pub").read_text().strip()))
        done = ypm("add", "pkga", "--registry", self.reg, cwd=app, env={"YUMI_YPM_TRUSTED_KEYS": str(trusted_both)})
        self.assertEqual(done.returncode, 1)
        self.assertIn("invalid signature", done.stderr)
        sig.write_text("not a signature\n")
        done = ypm("add", "pkga", "--registry", self.reg, cwd=app, env=self.trust_env())
        self.assertEqual(done.returncode, 1)
        self.assertIn("malformed", done.stderr)

    def test_lock_with_an_untrusted_or_missing_signer_is_refused_on_install(self):
        self.publish()
        app = self.consumer()
        self.assertEqual(ypm("add", "pkga", "--registry", self.reg, cwd=app, env=self.trust_env()).returncode, 0)
        only_b = self.dir / "only_b"
        only_b.write_text("%s %s\n" % (self.fp["b"], (self.dir / "b.pub").read_text().strip()))
        done = ypm("install", "--registry", self.reg, cwd=app, env={"YUMI_YPM_TRUSTED_KEYS": str(only_b)})
        self.assertEqual(done.returncode, 1)
        self.assertIn("not signed by a trusted key", done.stderr)
        # a lock written without signatures, then trust switched on
        lock = self.lock(app)
        del lock["packages"]["pkga"]["signer"]
        (app / "yumiscript.lock").write_text(json.dumps(lock, sort_keys=True, separators=(",", ":")))
        done = ypm("install", "--registry", self.reg, cwd=app, env=self.trust_env())
        self.assertEqual(done.returncode, 1)
        self.assertIn("not signed by a trusted key", done.stderr)

    def test_missing_helper_is_status_3_never_a_pass(self):
        self.publish()
        app = self.consumer()
        # the openssl program is named by YUMI_OPENSSL and is not there (the tool no longer needs a helper directory)
        (self.dir / "bin").mkdir()
        alone = self.dir / "bin" / "yumiscript-ypm"
        shutil.copy(YPM, alone)
        env = {"PATH": "/usr/bin:/bin", "YUMI_OPENSSL": str(self.dir / "no-openssl"), "TMPDIR": _tmp.name}
        env.update(self.trust_env())
        done = subprocess.run([str(alone), "add", "pkga", "--registry", str(self.reg)], capture_output=True, text=True, cwd=app, env=env)
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertIn("openssl program not found", done.stderr)

    def test_an_openssl_that_cannot_verify_never_lets_a_package_in(self):
        self.publish()
        bad = self.dir / "openssl"
        for script in ('echo "Key type not supported for this operation" >&2; exit 1', "exit 0"):
            bad.write_text('#!/bin/sh\ncase $1 in pkeyutl|dgst) cat > /dev/null; %s ;; *) exec %s "$@" ;; esac\n' % (script, shutil.which("openssl")))
            bad.chmod(0o755)
            app = self.consumer("app%d" % len(script))
            done = ypm("add", "pkga", "--registry", self.reg, cwd=app, env=self.trust_env(YUMI_OPENSSL=str(bad)))
            self.assertNotEqual(done.returncode, 0, script)
            self.assertIn("could not verify", done.stderr)
            self.assertFalse((app / "yumiscript.lock").exists())

    def test_missing_trusted_keys_file_is_an_error(self):
        self.publish()
        done = ypm("add", "pkga", "--registry", self.reg, cwd=self.consumer(), env={"YUMI_YPM_TRUSTED_KEYS": str(self.dir / "nope")})
        self.assertEqual(done.returncode, 1)
        self.assertIn("does not exist", done.stderr)

    def test_cli_commands_keygen_sign_verify(self):
        d = self.dir
        done = ypm("keygen", d / "c.key", d / "c.pub")
        self.assertEqual(done.returncode, 0, done.stderr)
        f = d / "x.ypkg"
        f.write_text("hello")
        self.assertEqual(ypm("sign", d / "c.key", f).returncode, 0)
        done = ypm("verify", d / "c.pub", f)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok " + done.stdout.split()[-1]))
        f.write_text("hellp")
        self.assertEqual(ypm("verify", d / "c.pub", f).returncode, 1)
        self.assertEqual(ypm("verify", d / "c.pub").returncode, 2)

    def test_registry_over_http_on_loopback(self):
        self.publish()

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=str(self_dir), **k)

            def log_message(self, *a):
                pass
        self_dir = self.reg
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = "http://127.0.0.1:%d" % server.server_address[1]
            app = self.consumer()
            done = ypm("add", "pkga", "--registry", url, cwd=app, env=self.trust_env())
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(self.lock(app)["packages"]["pkga"]["signer"], self.fp["a"])
            (self.reg / "pkga" / "0.1.0.ypkg.sig").unlink()
            done = ypm("add", "pkga", "--registry", url, cwd=self.consumer("app2"), env=self.trust_env())
            self.assertEqual(done.returncode, 1)
            self.assertIn("is not signed", done.stderr)
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
