#!/usr/bin/env python3
"""Differential fuzzer of the native runtime pieces added in G2's rounds 5 and 6 against Python (hashlib / hmac / base64 / binascii / os).

    python3 scripts/fuzz_runtime.py digest|text|rename|stdio|poll|all [--seeds 0:50]

Each seed builds one case; three parties run it where possible: the Python reference (`yumiscript.py run PROBE`), the native executable (the probe built by
the compiler of this tree; YUMIC=path overrides bootstrap/yumic-seed) and an independent oracle written in Python.
  digest  crypto.sha1/md5/sha256 (text), *_bytes, hmac_sha256, encoding.base64/unbase64/base64url/unbase64url on boundary lengths, non-ASCII text,
          mutated base64 text (padding, alphabet, whitespace); oracle: hashlib, hmac, base64, binascii.a2b_base64(strict_mode=True)
  text    encoding.text (invalid UTF-8: the exact decoder messages) and encoding.utf8; oracle: bytes.decode
  rename  files.rename on three identical random trees (files, directories, symlinks, read-only directories) with random targets (existing, missing,
          trailing slash, own subdirectory, long name, NUL, empty); oracle: os.replace; the final trees must be equal as well
  stdio   io.read_line / read_exact on a pipe written in random fragments with pauses: LSP frames, invalid UTF-8, lines longer than the 64 KiB buffer,
          end of input inside a body; oracle: bytes.split / decode(errors="replace")
  poll    the poll-based echo server of tests/g2_programs/poll_probe.yus against random hostile peers (partial lines, resets, no reads, huge
          lines, half-closed connections, byte-by-byte writers): it must serve the honest peers, never block, never crash and leak no descriptors
The probes of rename/stdio/digest run as an unprivileged user when this program runs as root (so that permission errors are real).
Divergences are printed one per line (`DIVERGENCE kind seed N: detail`); exit status 1 if there is any.
"""
import argparse
import base64
import binascii
import hashlib
import hmac
import json
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMI_PY = ROOT / "yumiscript.py"
PROBES = ROOT / "tests" / "g2_programs"
MINE = ROOT / "tests" / "fuzz"
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
USER = {"user": 65534, "group": 65534} if hasattr(os, "geteuid") and os.geteuid() == 0 else {}
_built = {}


def compiler():
    """the compiler of this tree: YUMIC, or the bootstrap seed building selfhost/yumic.yus (the seed itself may lack the newest runtime names)"""
    if os.environ.get("YUMIC"):
        return Path(os.environ["YUMIC"])
    seed = ROOT / "bootstrap" / "yumic-seed"
    h = hashlib.sha256(seed.read_bytes())
    for p in sorted((ROOT / "selfhost").rglob("*.yus")):
        h.update(p.read_bytes())
    exe = Path(tempfile.gettempdir()) / ("kl_rtfuzz_yumic_" + h.hexdigest()[:16])
    if not exe.exists():
        tmp = exe.with_suffix(".tmp%d" % os.getpid())
        r = subprocess.run([str(seed), "build", str(ROOT / "selfhost" / "yumic.yus"), "-o", str(tmp), "--profile=v3"], capture_output=True, text=True, timeout=600)
        if r.returncode:
            raise SystemExit("cannot build the compiler: %s%s" % (r.stdout, r.stderr))
        os.chmod(tmp, 0o755)
        os.rename(tmp, exe)
    return exe


def build(source):
    """the native executable of a probe, cached by the hash of the compiler and the source"""
    source = Path(source)
    if source in _built:
        return _built[source]
    h = hashlib.sha256(compiler().read_bytes() + source.read_bytes()).hexdigest()[:16]
    exe = Path(tempfile.gettempdir()) / ("kl_rtfuzz_%s_%s" % (source.stem, h))
    if not exe.exists():
        tmp = exe.with_suffix(".tmp%d" % os.getpid())
        r = subprocess.run([str(compiler()), "build", str(source), "-o", str(tmp), "--profile=v3"], capture_output=True, text=True, timeout=300)
        if r.returncode:
            raise SystemExit("cannot build %s: %s%s" % (source, r.stdout, r.stderr))
        os.chmod(tmp, 0o755)
        os.rename(tmp, exe)
    _built[source] = exe
    return exe


def reference(source, data=b"", args=(), cwd=None, timeout=300, user=True):
    cmd = [sys.executable, str(YUMI_PY), "run", str(source)] + (["--"] + list(args) if args else [])
    return subprocess.run(cmd, input=data, capture_output=True, timeout=timeout, cwd=cwd or tempfile.gettempdir(), env=ENV, **(USER if user else {}))


def native(source, data=b"", args=(), cwd=None, timeout=300, user=True):
    return subprocess.run([str(build(source))] + list(args), input=data, capture_output=True, timeout=timeout, cwd=cwd or tempfile.gettempdir(), env=ENV, **(USER if user else {}))


def report(found, kind, seed, detail):
    line = "DIVERGENCE %s seed %s: %s" % (kind, seed, detail)
    print(line, flush=True)
    found.append(line)


def short(x, n=160):
    s = repr(x)
    return s if len(s) <= n else s[:n] + "...(%d)" % len(s)


# ----------------------------------------------------------------------------------------------------------------------------------------- digest
def py_type_name(v):
    return type(v).__name__


BOUNDARY = [0, 1, 2, 3, 54, 55, 56, 57, 63, 64, 65, 66, 119, 120, 121, 127, 128, 129, 191, 192, 255, 256, 257, 1000, 4095, 4096, 4097, 20000]
TEXT_ALPHABET = "abcXYZ019 \t\n\r\0é¿ß日本語😀\u0301\u200b\ufeff-_+/=~"
BAD_ELEMENTS = [256, -1, 1.5, True, "a", None, [1], {"a": 1}, 10 ** 12]


def rand_text(rng, n=None):
    n = rng.choice(BOUNDARY[:20]) + rng.randint(-1, 1) if n is None else n
    return "".join(rng.choice(TEXT_ALPHABET) for _ in range(max(n, 0)))


def rand_bytes(rng, n=None):
    n = rng.choice(BOUNDARY) if n is None else n
    return [rng.randrange(256) for _ in range(n)]


def mutate_b64(rng, s):
    for _ in range(rng.randint(1, 3)):
        kind = rng.randrange(7)
        i = rng.randint(0, len(s))
        if kind == 0:
            s = s[:i] + rng.choice("=-_+/ \n\té\0!") + s[i:]
        elif kind == 1 and s:
            i = min(i, len(s) - 1)
            s = s[:i] + s[i + 1:]
        elif kind == 2 and s:
            i = min(i, len(s) - 1)
            s = s[:i] + rng.choice("=-_+/ \n\té\0!AQ") + s[i + 1:]
        elif kind == 3:
            s = s[:i]
        elif kind == 4:
            s = s + "=" * rng.randint(1, 4)
        elif kind == 5:
            s = "=" * rng.randint(1, 2) + s
        else:
            s = s[:i] + "=" + s[i:]
    return s


def digest_expected(case):
    """(kind, value): ("ok", python value) or ("err", exact text) or ("any-error", None) when only the fact of the error is known"""
    f = case[0]
    args = case[1:]
    bytes_text = "expected list of bytes (integers in 0..255)"

    def is_bytes(v):
        return isinstance(v, list) and all(type(x) is int and 0 <= x <= 255 for x in v)
    if f in ("sha1", "md5", "sha256"):
        v = args[0]
        if isinstance(v, str):
            return "ok", hashlib.new(f, v.encode("utf-8")).hexdigest()
        return "err", "std.crypto.%s: '%s' object has no attribute 'encode'" % (f, py_type_name(v))
    if f in ("sha1_bytes", "md5_bytes", "sha256_bytes"):
        v = args[0]
        if is_bytes(v):
            return "ok", hashlib.new(f[:-6], bytes(v)).hexdigest()
        return "err", "std.crypto.%s: %s" % (f, bytes_text)
    if f == "hmac":
        k, m = args
        conv = [x.encode("utf-8") if isinstance(x, str) else bytes(x) if is_bytes(x) else None for x in (k, m)]
        if None in conv:
            return "any-error", None
        return "ok", hmac.digest(conv[0], conv[1], "sha256").hex()
    if f in ("base64", "base64url"):
        v = args[0]
        if not is_bytes(v):
            return "err", "std.encoding.%s: %s" % (f, bytes_text)
        s = base64.b64encode(bytes(v)).decode() if f == "base64" else base64.urlsafe_b64encode(bytes(v)).decode().rstrip("=")
        return "ok", s
    if f == "unbase64":
        v = args[0]
        if not isinstance(v, str):
            return "any-error", None
        try:
            return "ok", list(binascii.a2b_base64(v, strict_mode=True))
        except (binascii.Error, ValueError) as e:
            return "err", "std.encoding.unbase64: %s" % e
    if f == "unbase64url":
        v = args[0]
        if not isinstance(v, str):
            return "any-error", None
        if "+" in v or "/" in v:
            return "any-error", None  # the decoder's own text for these depends on where the first bad character sits
        pure = v.rstrip("=")
        if v.isascii() and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in pure) and len(pure) % 4 != 1 and len(v) - len(pure) <= (-len(pure)) % 4 and (v == pure or len(v) % 4 == 0):
            return "ok", list(base64.urlsafe_b64decode(pure + "=" * (-len(pure) % 4)))
        return "any-error", None
    raise AssertionError(f)


def digest_case(rng):
    f = rng.choice(["sha1", "md5", "sha256", "sha1_bytes", "md5_bytes", "sha256_bytes", "hmac", "hmac", "base64", "base64url", "unbase64", "unbase64", "unbase64url", "unbase64url"])
    if f in ("sha1", "md5", "sha256"):
        v = rand_text(rng) if rng.random() < 0.9 else rng.choice([None, 5, True, 1.5, [1, 2], {"a": 1}])
        return [f, v]
    if f.endswith("_bytes") or f in ("base64", "base64url"):
        v = rand_bytes(rng)
        if rng.random() < 0.12 and v:
            v[rng.randrange(len(v))] = rng.choice(BAD_ELEMENTS)
        elif rng.random() < 0.05:
            v = rng.choice(["text", None, 5, {"a": 1}])
        return [f, v]
    if f == "hmac":
        def operand():
            n = rng.choice([0, 1, 31, 32, 63, 64, 65, 100, 127, 128, 129, 200, 1000])
            r = rng.random()
            if r < 0.4:
                return rand_text(rng, n)
            if r < 0.95:
                return rand_bytes(rng, n)
            return rng.choice([None, 5, [300], {"a": 1}])
        return [f, operand(), operand()]
    raw = bytes(rand_bytes(rng, rng.choice(list(range(0, 12)) + [30, 31, 32, 33, 100, 1000])))
    s = base64.b64encode(raw).decode() if f == "unbase64" else base64.urlsafe_b64encode(raw).decode()
    if f == "unbase64url" and rng.random() < 0.5:
        s = s.rstrip("=")
    r = rng.random()
    if r < 0.35:
        return [f, s]
    if r < 0.85:
        return [f, mutate_b64(rng, s)]
    if r < 0.95:
        return [f, rand_text(rng, rng.randint(0, 12))]
    return [f, rng.choice([None, 5, [1], True])]


def fuzz_digest(seeds, found):
    probe = PROBES / "digest_probe.yus"
    total = 0
    for seed in seeds:
        rng = random.Random(seed)
        cases = [digest_case(rng) for _ in range(300)]
        data = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases).encode("utf-8")
        ref = reference(probe, data)
        nat = native(probe, data)
        for who, r in (("reference", ref), ("native", nat)):
            if r.returncode or r.stderr:
                report(found, "digest", seed, "%s exit %s stderr %s" % (who, r.returncode, short(r.stderr.decode("utf-8", "replace"))))
        a, b = ref.stdout.decode("utf-8").split("\n")[:-1], nat.stdout.decode("utf-8").split("\n")[:-1]
        if not len(a) == len(b) == len(cases):
            report(found, "digest", seed, "line counts %d %d %d" % (len(a), len(b), len(cases)))
            continue
        for case, x, y in zip(cases, a, b):
            total += 1
            if x != y:
                report(found, "digest", seed, "reference/native differ on %s: %s | %s" % (short(case), short(x), short(y)))
                continue
            kind, want = digest_expected(case)
            if kind == "ok":
                got = None if x.startswith("error: ") else json.loads(x)
                if got != want:
                    report(found, "digest", seed, "oracle differs on %s: got %s want %s" % (short(case), short(x), short(want)))
            elif kind == "err":
                if x != "error: " + want:
                    report(found, "digest", seed, "error text differs on %s: got %s want %s" % (short(case), short(x), short(want)))
            elif not x.startswith("error: "):
                report(found, "digest", seed, "an error was expected for %s, got %s" % (short(case), short(x)))
    return total


# ----------------------------------------------------------------------------------------------------------------------------------------- rename
NAMES = ["a", "b", "c", "dir1", "dir2", "dir3", "empty", "link", "dlink", "dirlink", "é", "日本", "sp ace", "dot.", ".hid"]


def make_tree(base, rng_seed):
    """a random tree; the same seed makes the same tree"""
    rng = random.Random(rng_seed)
    base.mkdir(parents=True, exist_ok=True)
    for name in ("a", "b", "c", "é", "日本", "sp ace", ".hid"):
        if rng.random() < 0.7:
            (base / name).write_text(name * rng.randint(1, 5))
    for name in ("dir1", "dir2", "dir3", "empty", "dot."):
        if rng.random() < 0.7:
            (base / name).mkdir()
            if name != "empty" and rng.random() < 0.8:
                (base / name / "inner").write_text("in-" + name)
                if rng.random() < 0.5:
                    (base / name / "sub").mkdir()
                    (base / name / "sub" / "deep").write_text("deep")
    if rng.random() < 0.6:
        os.symlink("a", base / "link")
    if rng.random() < 0.5:
        os.symlink("missing-target", base / "dlink")
    if rng.random() < 0.5:
        os.symlink("dir1", base / "dirlink")
    if rng.random() < 0.5 and (base / "dir2").is_dir():
        os.chmod(base / "dir2", 0o555)  # read-only directory
    if rng.random() < 0.2 and (base / "dir3").is_dir():
        os.chmod(base / "dir3", 0o000)  # no access at all
    if rng.random() < 0.15:
        os.chmod(base / "a", 0o000) if (base / "a").exists() else None
    if USER:
        for current, dirs, files in os.walk(base):
            for n in dirs + files:
                os.lchown(os.path.join(current, n), USER["user"], USER["group"])
        os.lchown(base, USER["user"], USER["group"])
    return base


def snapshot(base):
    out = {}
    stack = [""]
    while stack:
        rel = stack.pop()
        full = base / rel if rel else base
        try:
            names = sorted(os.listdir(full))
        except OSError:
            out[rel + "/?"] = "unreadable"
            continue
        for n in names:
            r = (rel + "/" + n) if rel else n
            p = base / r
            st = os.lstat(p)
            mode = st.st_mode & 0o7777
            if os.path.islink(p):
                out[r] = ("link", os.readlink(p))
            elif os.path.isdir(p):
                out[r] = ("dir", mode)
                stack.append(r)
            else:
                try:
                    out[r] = ("file", mode, p.read_bytes())
                except OSError:
                    out[r] = ("file", mode, "unreadable")
    return out


def rename_ops(rng, tree_names):
    existing = sorted(tree_names)

    def path():
        r = rng.random()
        if r < 0.6 and existing:
            p = rng.choice(existing)
        elif r < 0.75:
            p = rng.choice(NAMES)
        elif r < 0.8:
            p = rng.choice(["dir1", "dir2", "dir2", "dir3", "dir3", "empty"]) + "/" + rng.choice(["inner", "new", "sub", "a"])
        else:
            p = rng.choice(["", ".", "..", "./a", "dir1/..", "dir1/sub/..", "x" * 300, "x" * 255, "a\0b", "dir1/inner/x", "a/x", "/", "dir1//inner", "link/x", "nodir/x"])
        v = rng.random()
        if v < 0.1:
            p += "/"
        elif v < 0.15:
            p = "./" + p
        elif v < 0.2 and p:
            p = p + "/."
        return p
    ops = []
    for _ in range(rng.randint(4, 14)):
        src = path()
        dst = path()
        if rng.random() < 0.15 and existing:
            dst = src.rstrip("/") + "/" + rng.choice(["sub", "inner", "own", ".."])  # into itself
        ops.append([src, dst])
    return ops


def oracle_script():
    return ("import json,os,sys\nfrom pathlib import Path\n"
            "for line in sys.stdin.read().split('\\n')[:-1]:\n"
            "    s,t=json.loads(line)\n"
            "    try:\n        os.replace(Path(s),Path(t)); print('ok')\n"
            "    except Exception as e: print('std.files.rename: %s' % e)\n")


def fuzz_rename(seeds, found):
    probe = MINE / "runtime_rename_probe.yus"
    total = 0
    for seed in seeds:
        rng = random.Random(seed)
        work = Path(tempfile.mkdtemp(prefix="kl_rename_"))
        os.chmod(work, 0o755)
        try:
            dirs = {n: make_tree(work / n, seed) for n in ("ref", "nat", "ora")}
            names = [p for p in snapshot(dirs["ref"]) if "/" not in p]
            ops = rename_ops(rng, names)
            data = "".join(json.dumps(o) + "\n" for o in ops).encode()
            ref = reference(probe, data, cwd=dirs["ref"])
            nat = native(probe, data, cwd=dirs["nat"])
            ora = subprocess.run([sys.executable, "-c", oracle_script()], input=data, capture_output=True, cwd=dirs["ora"], env=ENV, **USER)
            outs = {}
            for who, r in (("reference", ref), ("native", nat), ("oracle", ora)):
                if r.returncode or r.stderr:
                    report(found, "rename", seed, "%s exit %s stderr %s" % (who, r.returncode, short(r.stderr.decode("utf-8", "replace"))))
                outs[who] = r.stdout.decode("utf-8", "replace").split("\n")[:-1]
            if not len(outs["reference"]) == len(outs["native"]) == len(outs["oracle"]) == len(ops):
                report(found, "rename", seed, "result counts %s" % {k: len(v) for k, v in outs.items()})
                continue
            for op, a, b, c in zip(ops, outs["reference"], outs["native"], outs["oracle"]):
                total += 1
                if not a == b == c:
                    report(found, "rename", seed, "%s: reference %s | native %s | os.replace %s" % (short(op), short(a), short(b), short(c)))
            snaps = {n: snapshot(d) for n, d in dirs.items()}
            if not snaps["ref"] == snaps["nat"] == snaps["ora"]:
                keys = set(snaps["ref"]) | set(snaps["nat"]) | set(snaps["ora"])
                bad = sorted(k for k in keys if not snaps["ref"].get(k) == snaps["nat"].get(k) == snaps["ora"].get(k))
                report(found, "rename", seed, "trees differ at %s after %s" % (bad[:5], short(ops, 300)))
        finally:
            subprocess.run(["chmod", "-R", "u+rwx", str(work)], capture_output=True)
            shutil.rmtree(work, ignore_errors=True)
    return total


# ----------------------------------------------------------------------------------------------------------------------------------------- stdio
INVALID_UTF8 = [b"\xff", b"\xfe\xff", b"\x80", b"\xc3", b"\xc0\x80", b"\xe2\x82", b"\xed\xa0\x80", b"\xf0\x9f\x98", b"\xf4\x90\x80\x80", b"\xf8\x88\x80\x80\x80",
                b"\xc3\x28", b"\xe2\x28\xa1", b"\xf0\x28\x8c\xbc", b"\xe0\x80\xaf", b"a\xf0\x9f\x98", b"\xf0\x9f\x98\x80"]


def rand_payload(rng, n):
    out = bytearray()
    while len(out) < n:
        r = rng.random()
        if r < 0.5:
            out += rng.choice(["a", "é", "日", "😀", " ", "x", "\r", "\0", "\t"]).encode()
        elif r < 0.8:
            out += rng.choice(INVALID_UTF8)
        else:
            out += bytes(rng.randrange(256) for _ in range(rng.randint(1, 4)))
    return bytes(out)


def without_newline(b):
    return b.replace(b"\n", b" ")


def pipe_write(cmd, data, rng, user=True, timeout=60):
    """run cmd with the data written to its standard input in random pieces with short pauses; (code, out, err)"""
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV, cwd=tempfile.gettempdir(), **(USER if user else {}))
    out = {}

    def drain(name, f):
        out[name] = f.read()
    threads = [threading.Thread(target=drain, args=(n, f)) for n, f in (("out", p.stdout), ("err", p.stderr))]
    for t in threads:
        t.start()
    pos = 0
    pauses = 0
    try:
        while pos < len(data):
            n = rng.choice([1, 2, 3, 5, 17, 100, 1000, 4096, 65535, 65536, 65537, 200000])
            p.stdin.write(data[pos:pos + n])
            p.stdin.flush()
            pos += n
            if pauses < 12 and rng.random() < 0.15:
                time.sleep(rng.random() * 0.004)
                pauses += 1
    except BrokenPipeError:
        pass
    try:
        p.stdin.close()
    except BrokenPipeError:
        pass
    try:
        p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        out["hang"] = True
    for t in threads:
        t.join()
    p.stdout.close()
    p.stderr.close()
    return p.returncode, out.get("out", b"").decode("utf-8", "replace"), out.get("err", b"").decode("utf-8", "replace") + ("HANG" if out.get("hang") else "")


def decode(b):
    return b.decode("utf-8", errors="replace")


def jline(s):
    return json.loads(s)


def stdio_oracle_lines(data):
    parts = data.split(b"\n")
    if parts[-1] == b"":
        parts.pop()
    return [decode(p) for p in parts]


def fuzz_stdio(seeds, found):
    probe = PROBES / "stdio_probe.yus"
    total = 0
    for seed in seeds:
        rng = random.Random(seed)
        mode = rng.choice(["lines", "lines", "exact", "frames", "frames"])
        if mode == "lines":
            pieces = []
            for _ in range(rng.randint(0, 12)):
                n = rng.choice([0, 1, 5, 40, 65534, 65535, 65536, 65537, 140000]) if rng.random() < 0.3 else rng.randint(0, 60)
                pieces.append(without_newline(rand_payload(rng, n))[:n if n else 0])
            data = b"\n".join(pieces) + rng.choice([b"", b"\n", b"\r\n", b"\n\n"])
            args = ["lines"]
        elif mode == "exact":
            body = rand_payload(rng, rng.choice([0, 1, 7, 100, 65535, 65536, 65537, 70000]))
            rest = without_newline(rand_payload(rng, rng.randint(0, 30)))
            n = len(body) + rng.choice([0, 0, 0, 1, 5, -1, -3]) if body else rng.choice([0, 1, 4])
            n = max(n, 0)
            data = body + rest + rng.choice([b"", b"\n", b"\nmore\n"])
            args = ["exact", str(n)]
        else:
            frames = []
            for _ in range(rng.randint(1, 6)):
                body = rand_payload(rng, rng.choice([0, 1, 10, 200, 65535, 65536, 65537, 150000]))
                frames.append(body)
            data = b"".join(b"Content-Length: %d\r\n\r\n" % len(f) + f for f in frames)
            cut = rng.random()
            if cut < 0.3 and data:
                data = data[:rng.randrange(len(data))]
            args = ["frames"]
        results = {}
        cmds = {"reference": [sys.executable, str(YUMI_PY), "run", str(probe), "--"] + args, "native": [str(build(probe))] + args}
        for who, cmd in cmds.items():
            code, out, err = pipe_write(cmd, data, random.Random(seed * 7 + len(who)))
            results[who] = (code, out, re.sub(r"[^\s:]+\.yus:\d+:\d+: ", "", err).split("\n")[0])  # an uncaught error carries a position only in the reference
        total += 1
        if results["reference"] != results["native"]:
            ra, na = results["reference"], results["native"]
            report(found, "stdio", seed, "%s reference/native differ (data %s bytes): ref %s | native %s" % (args, len(data), short(ra[0:1] + (ra[1][:100], ra[2][:100])), short(na[0:1] + (na[1][:100], na[2][:100]))))
            continue
        code, out, err = results["native"]
        if mode == "frames" and data != b"".join(b"Content-Length: %d\r\n\r\n" % len(f) + f for f in frames):
            continue  # a cut header makes the probe itself stop with an int() error: only the agreement above is meaningful
        if code != 0 or err:
            report(found, "stdio", seed, "%s exit %s stderr %s" % (args, code, short(err)))
            continue
        lines = out.split("\n")[:-1]
        eof = "std.io.read_line: EOF when reading a line"
        if mode == "lines":
            want = [json.dumps(l, ensure_ascii=False) for l in stdio_oracle_lines(data)]
            got = [json.dumps(jline(l), ensure_ascii=False) for l in lines[:-1]]
            if got != want or lines[-1:] != ["end: " + eof]:
                at = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
                report(found, "stdio", seed, "lines oracle differs at line %d (%d vs %d lines); got %s want %s" % (at, len(got), len(want), short(got[at:at + 1]), short(want[at:at + 1])))
        elif mode == "exact":
            n = int(args[1])
            if len(data) < n:
                want = ["error: std.io.read_exact: unexpected end of stream after %d of %d bytes" % (len(data), n)]
                if lines != want:
                    report(found, "stdio", seed, "exact %d short input: got %s want %s" % (n, short(lines), short(want)))
            else:
                text = decode(data[:n])
                tail = stdio_oracle_lines(data[n:])
                ok_lines = [json.dumps([len(text), text], ensure_ascii=False)]
                ok_lines.append(json.dumps(tail[0], ensure_ascii=False) if tail else None)
                got = [json.dumps(jline(lines[0]), ensure_ascii=False)] + ([json.dumps(jline(lines[1]), ensure_ascii=False)] if len(lines) > 1 and not lines[1].startswith("error") else lines[1:])
                if tail:
                    if got != ok_lines:
                        report(found, "stdio", seed, "exact %d differs: got %s want %s" % (n, short(got), short(ok_lines)))
                elif got[:1] != ok_lines[:1] or lines[1:] != ["error: " + eof]:
                    report(found, "stdio", seed, "exact %d (no line after): got %s" % (n, short(lines)))
        else:
            if data == b"".join(b"Content-Length: %d\r\n\r\n" % len(f) + f for f in frames):
                got = []
                for l in lines[:-1]:
                    v = jline(l)
                    got.append((v[0], v[2]))
                want = [(len(f), decode(f)) for f in frames]
                if got != want or lines[-1] != "end: " + eof:
                    report(found, "stdio", seed, "frames differ: %d frames expected, got %d; last line %s" % (len(want), len(got), short(lines[-1:])))
    return total


# ----------------------------------------------------------------------------------------------------------------------------------------- text
def text_cases(rng):
    cases = []
    for _ in range(300):
        r = rng.random()
        if r < 0.3:
            t = rand_text(rng, rng.randint(0, 40)).replace("\0", "") if rng.random() < 0.5 else rand_text(rng, rng.randint(0, 40))
            cases.append(["utf8", t])
            cases.append(["text", list(t.encode("utf-8"))])
        else:
            b = rand_payload(rng, rng.randint(0, 30))
            if rng.random() < 0.2:
                b = b[:rng.randint(0, len(b))]
            cases.append(["text", list(b)])
    cases += [["text", rng.choice([None, 5, "abc", [256], [-1], [1.5], [True], {"a": 1}])] for _ in range(4)]
    return cases


def text_expected(case):
    f, v = case
    if f == "utf8":
        return "ok", list(v.encode("utf-8"))
    if isinstance(v, list) and all(type(x) is int and 0 <= x <= 255 for x in v):
        try:
            return "ok", bytes(v).decode("utf-8")
        except UnicodeDecodeError as e:
            return "err", "std.encoding.text: %s" % e
    return "any-error", None


def fuzz_text(seeds, found):
    probe = MINE / "runtime_text_probe.yus"
    total = 0
    for seed in seeds:
        rng = random.Random(seed)
        cases = text_cases(rng)
        data = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases).encode("utf-8")
        ref, nat = reference(probe, data), native(probe, data)
        for who, r in (("reference", ref), ("native", nat)):
            if r.returncode or r.stderr:
                report(found, "text", seed, "%s exit %s stderr %s" % (who, r.returncode, short(r.stderr.decode("utf-8", "replace"))))
        a, b = ref.stdout.decode("utf-8").split("\n")[:-1], nat.stdout.decode("utf-8").split("\n")[:-1]
        if not len(a) == len(b) == len(cases):
            report(found, "text", seed, "line counts %d %d %d" % (len(a), len(b), len(cases)))
            continue
        for case, x, y in zip(cases, a, b):
            total += 1
            kind, want = text_expected(case)
            if x != y:
                report(found, "text", seed, "reference/native differ on %s: %s | %s" % (short(case), short(x), short(y)))
            elif kind == "ok" and (x.startswith("error: ") or json.loads(x) != want):
                report(found, "text", seed, "oracle differs on %s: got %s want %s" % (short(case), short(x), short(want)))
            elif kind == "err" and x != "error: " + want:
                report(found, "text", seed, "error text differs on %s: got %s want %s" % (short(case), short(x), short(want)))
            elif kind == "any-error" and not x.startswith("error: "):
                report(found, "text", seed, "an error was expected for %s, got %s" % (short(case), short(x)))
    return total


# ----------------------------------------------------------------------------------------------------------------------------------------- poll
def recv_until(sock, stop, limit=3_000_000, timeout=30):
    sock.settimeout(timeout)
    data = b""
    while not data.endswith(stop) and len(data) < limit:
        chunk = sock.recv(65536)
        if not chunk:
            break
        data += chunk
    return data


def peer(kind, port, rng, results, index):
    """one hostile or honest client; results[index] = (kind, ok, detail)"""
    ok, detail = True, ""
    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=30)
        if kind == "echo":
            n = rng.randint(1, 6)
            sent = []
            for i in range(n):
                text = "".join(rng.choice("abcé日 xyz\t0123") for _ in range(rng.randint(0, 3000)))
                sent.append(text)
                payload = (text + "\n").encode()
                s.sendall(payload)
            got = recv_until_lines(s, n)
            want = [("echo:" + t).encode() for t in sent]
            ok = got == want
            detail = "echo %s != %s" % (short(got[:2]), short(want[:2]))
        elif kind == "bigline":
            text = "q" * rng.choice([65535, 65536, 65537, 200000, 700000])
            s.sendall((text + "\n").encode())
            got = recv_until(s, b"\n")
            ok = got == b"echo:" + text.encode() + b"\n"
            detail = "bigline %d bytes back for %d" % (len(got), len(text))
        elif kind == "slow":
            for ch in b"slow-" + str(rng.randint(0, 99)).encode() + b"\n":
                s.sendall(bytes([ch]))
                if rng.random() < 0.3:
                    time.sleep(0.001)
            got = recv_until(s, b"\n")
            ok = got.startswith(b"echo:slow-") and got.endswith(b"\n")
            detail = "slow %s" % short(got)
        elif kind == "halfclose":
            s.sendall(b"one\ntwo\npartial")
            s.shutdown(socket.SHUT_WR)
            got = b""
            s.settimeout(10)
            try:
                while True:
                    c = s.recv(4096)
                    if not c:
                        break
                    got += c
            except socket.timeout:
                got += b"<timeout>"
            # the probe server drops a connection (and its unsent output) as soon as read_some reports the end of the stream: what arrives must be a
            # prefix of the echoes and the connection must end
            ok = b"echo:one\necho:two\n".startswith(got) and b"<timeout>" not in got
            detail = "halfclose %s" % short(got)
        elif kind == "vanish":
            s.sendall(b"abc" * rng.randint(1, 50))
            if rng.random() < 0.5:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        elif kind == "noread":
            s.sendall(("big %d\n" % rng.choice([100000, 500000, 3000000])).encode())
            time.sleep(rng.random() * 0.3)
        elif kind == "readsome":
            s.sendall(("big %d\n" % rng.choice([100000, 500000])).encode())
            s.recv(rng.choice([1, 100, 5000]))
            if rng.random() < 0.5:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        elif kind == "garbage":
            blob = bytes(rng.randrange(1, 256) for _ in range(rng.choice([10, 5000, 300000])))
            blob = blob.replace(b"\n", b" ")
            s.sendall(blob)
        elif kind == "empty":
            pass
        elif kind == "nulbytes":
            s.sendall(b"\0\0\0\n")
            got = recv_until(s, b"\n")
            ok = got == b"echo:\0\0\0\n"
            detail = "nul %s" % short(got)
        s.close()
    except (ConnectionError, socket.timeout, OSError) as e:
        if kind in ("echo", "bigline", "slow", "halfclose", "nulbytes"):
            ok, detail = False, "%s: %r" % (kind, e)
    results[index] = (kind, ok, detail)


def recv_until_lines(sock, n):
    sock.settimeout(30)
    data = b""
    while data.count(b"\n") < n:
        chunk = sock.recv(65536)
        if not chunk:
            break
        data += chunk
    return data.split(b"\n")[:-1][:n]


def fuzz_poll(seeds, found):
    probe = PROBES / "poll_probe.yus"
    exe = build(probe)
    kinds = ["echo", "echo", "bigline", "slow", "halfclose", "vanish", "noread", "readsome", "garbage", "empty", "nulbytes"]
    total = 0
    for seed in seeds:
        rng = random.Random(seed)
        server = subprocess.Popen([str(exe), "server", "0"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV, **USER)
        try:
            line = server.stdout.readline().decode()
            m = re.fullmatch(r"port (\d+)\n", line)
            if not m:
                report(found, "poll", seed, "server said %s" % short(line))
                server.kill()
                continue
            port = int(m.group(1))
            peers = [rng.choice(kinds) for _ in range(rng.randint(6, 24))]
            results = {}
            started = time.time()
            threads = [threading.Thread(target=peer, args=(k, port, random.Random(seed * 1000 + i), results, i)) for i, k in enumerate(peers)]
            for t in threads:
                t.start()
                if rng.random() < 0.3:
                    time.sleep(0.002)
            for t in threads:
                t.join(timeout=90)
            elapsed = time.time() - started
            total += len(peers)
            for i, (k, ok, detail) in sorted(results.items()):
                if not ok:
                    report(found, "poll", seed, "peer %d %s failed: %s" % (i, k, detail))
            if len(results) != len(peers):
                report(found, "poll", seed, "%d of %d peers never finished" % (len(peers) - len(results), len(peers)))
            time.sleep(0.4)
            fds = len(os.listdir("/proc/%d/fd" % server.pid))
            survivor = socket.create_connection(("127.0.0.1", port), timeout=30)
            survivor.sendall(b"still alive\n")
            got = recv_until(survivor, b"\n")
            if got != b"echo:still alive\n":
                report(found, "poll", seed, "survivor got %s" % short(got))
            survivor.sendall(b"quit\n")
            survivor.close()
            try:
                out, err = server.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                server.kill()
                server.communicate()
                report(found, "poll", seed, "server did not stop after quit")
                continue
            if server.returncode != 0 or err:
                report(found, "poll", seed, "server exit %s stderr %s" % (server.returncode, short(err.decode("utf-8", "replace"))))
            if fds > 6:
                report(found, "poll", seed, "descriptors left open in the server before quit: %d" % fds)
            if elapsed > 60:
                report(found, "poll", seed, "slow: %.1f s for %d peers" % (elapsed, len(peers)))
        finally:
            if server.poll() is None:
                server.kill()
                server.communicate()
            server.stdout.close()
            server.stderr.close()
    return total


KINDS = {"digest": fuzz_digest, "text": fuzz_text, "rename": fuzz_rename, "stdio": fuzz_stdio, "poll": fuzz_poll}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("kind", choices=list(KINDS) + ["all"])
    ap.add_argument("--seeds", default="0:20")
    a = ap.parse_args()
    lo, hi = (int(x) for x in a.seeds.split(":"))
    found = []
    for kind in (KINDS if a.kind == "all" else [a.kind]):
        t0 = time.time()
        n = KINDS[kind](range(lo, hi), found)
        print("%s: %d seeds, %d checks, %.1f s" % (kind, hi - lo, n, time.time() - t0), flush=True)
    print("divergences: %d" % len(found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
