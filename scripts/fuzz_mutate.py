#!/usr/bin/env python3
"""Mutational fuzzer for the compiler entry points (lexer, parser, analyzer, compile, build).

  python3 scripts/fuzz_mutate.py run --seeds 0:1000 [--compiler PATH] [--build-every 3] [--timeout 20] [--out DIR]
  python3 scripts/fuzz_mutate.py stress                  # structured stress inputs (deep nesting, huge literals, ...)
  python3 scripts/fuzz_mutate.py minimize SEED           # shrink the mutant of one failing seed
  python3 scripts/fuzz_mutate.py show SEED               # print the mutant

A mutant is made from a file of examples/** by seeded random byte or token edits.  For each mutant the compiler is run
as `check`, `compile -o X.ybc` and (every N-th mutant) `build -o X --profile=v3`.  A run is clean when the exit status is
0 (accepted), 1 (diagnostic) or 3 (unsupported, build only); everything else is a finding:
  silent-fail    non-zero exit with no message on stdout or stderr
  exit3-note     exit 3 from check/compile (the contract reserves 3 for `unsupported`), informational
  crash          killed by a signal or an exit status other than 0/1/3
  hang           still running after --timeout seconds
  output-on-fail non-zero exit but an output file was written
  garbage-elf    exit 0 but the output is not an ELF (build) / not YUMISCBC (compile)
  accept-mismatch `check` accepts a source that the reference (`yumiscript.py check`) rejects, or the other way round
Cross-check against the reference is on by default (python3 yumiscript.py check, ~80 ms).
"""
import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKEN = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|//[^\n]*|[A-Za-z_][A-Za-z_0-9]*|\d+\.\d+|\d+|==|!=|<=|>=|\*\*|[^\sA-Za-z_0-9]|\s+')
VOCAB = ["fn", "let", "var", "if", "else", "while", "for", "in", "try", "catch", "finally", "throw", "return", "break", "continue",
         "import", "as", "and", "or", "not", "true", "false", "null", "{", "}", "(", ")", "[", "]", ",", ":", ".", "=", "==", "+", "-",
         "*", "/", "%", "**", "<", ">", "!", "\n", "0", "1", "-1", "4611686018427387904", "99999999999999999999", "1.5", '""', '"\\"',
         "'", '"', "\\", "$", "f'", "//", "\x00", "\xff", "é", "日", "‮", "\t", "\r\n", "std.", "main", "len", "print", "self"]


def compiler_path(arg):
    if arg and arg != "seed":
        return Path(arg)
    return ROOT / "bootstrap" / "yumic-seed"


CORPUS = "examples"     # examples | classes | both   (--corpus)


def class_sources():
    """the programs of tests/test_native_classes.py and tests/test_native_closures.py (module-level string constants that
    hold YumiScript source), written to a directory of their own; classes, structs, interfaces, enums, match, closures"""
    import importlib
    import tempfile
    sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
    out = Path(tempfile.gettempdir()) / "kl_corpus_classes"
    out.mkdir(exist_ok=True)
    files = []
    for modname in ("test_native_classes", "test_native_closures"):
        mod = importlib.import_module(modname)
        for name in sorted(vars(mod)):
            value = getattr(mod, name)
            if name.isupper() and isinstance(value, str) and len(value) > 40 and name != "HEADER":
                text = value if "import std.collections" in value or name in ("LIB", "MAIN") else mod.HEADER + value
                path = out / ("%s_%s.yus" % (modname.replace("test_native_", ""), name.lower()))
                path.write_text(text, encoding="utf-8")
                files.append(path)
    return files


def corpus():
    files = []
    if CORPUS in ("examples", "both"):
        files += sorted(p for p in (ROOT / "examples").rglob("*.yus") if 20 <= p.stat().st_size <= 24000)
    if CORPUS in ("classes", "both"):
        files += class_sources()
    return files


def shown(base):
    try:
        return str(base.relative_to(ROOT))
    except ValueError:
        return str(base)


def mutate(seed, files):
    r = random.Random(seed)
    base = files[r.randrange(len(files))]
    data = base.read_bytes()
    n = r.choice([1, 1, 1, 2, 3, 5, 10])
    for _ in range(n):
        data = one_mutation(r, data)
    return base, data


def one_mutation(r, data):
    k = r.randrange(14)
    if not data:
        return bytes([r.randrange(256)])
    pos = r.randrange(len(data))
    if k == 0:
        return data[:pos] + bytes([data[pos] ^ (1 << r.randrange(8))]) + data[pos + 1:]
    if k == 1:
        return data[:pos] + bytes([r.randrange(256)]) + data[pos:]
    if k == 2:
        return data[:pos] + data[pos + 1:]
    if k == 3:
        end = min(len(data), pos + r.randint(1, 200))
        return data[:pos] + data[end:]
    if k == 4:
        end = min(len(data), pos + r.randint(1, 200))
        return data[:end] + data[pos:end] + data[end:]
    if k == 5:
        return data[:pos]                                   # truncation
    if k in (6, 7, 8, 9):                                    # token level
        text = data.decode("utf-8", "replace")
        toks = TOKEN.findall(text)
        if not toks:
            return data
        i = r.randrange(len(toks))
        if k == 6:
            toks[i] = r.choice(VOCAB)
        elif k == 7:
            del toks[i]
        elif k == 8:
            toks.insert(i, r.choice(VOCAB))
        else:
            j = r.randrange(len(toks))
            toks[i], toks[j] = toks[j], toks[i]
        return "".join(toks).encode("utf-8", "surrogatepass" if False else "replace")
    if k == 10:
        return data[:pos] + r.choice([b"(" * r.randint(50, 3000), b"[" * r.randint(50, 3000), b"{" * r.randint(50, 3000), b"-" * 2000, b"not " * 1000]) + data[pos:]
    if k == 11:
        return data[:pos] + str(r.choice([10, 1000, 100000]) * r.randint(1, 9)).encode() * 1 + b"9" * r.choice([20, 400, 20000]) + data[pos:]
    if k == 12:
        return data[:pos] + b"\xff\xfe\xc3\x28\xed\xa0\x80\xf4\x90\x80\x80\x00" + data[pos:]
    return data[:pos] + b'"' + b"a" * r.choice([100, 70000]) + data[pos:]


def run(cmd, timeout, cwd=None):
    t = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=cwd, env={"PATH": "/nonexistent"})
    except subprocess.TimeoutExpired:
        return "timeout", b"", b"", time.time() - t
    return p.returncode, p.stdout, p.stderr, time.time() - t


def examine(data, compiler, build, timeout, cross=True):
    """Returns a list of findings (kind, command, detail) for one source."""
    work = Path(tempfile.mkdtemp(prefix="fm_", dir="/tmp"))
    findings = []
    try:
        src = work / "m.yus"
        src.write_bytes(data)
        verdict = {}
        plan = [("check", ["check", str(src)], None), ("compile", ["compile", str(src), "-o", str(work / "m.ybc")], work / "m.ybc")]
        if build:
            plan.append(("build", ["build", str(src), "-o", str(work / "m.elf"), "--profile=v3"], work / "m.elf"))
        for name, args, outfile in plan:
            rc, out, err, secs = run([str(compiler)] + args, timeout, cwd=str(work))
            verdict[name] = rc
            if rc == "timeout":
                findings.append(("hang", name, ">%ss" % timeout))
                continue
            if isinstance(rc, int) and (rc < 0 or rc not in (0, 1, 3)):
                findings.append(("crash", name, ("signal %d" % -rc) if rc < 0 else "exit %d: %s" % (rc, err.decode("utf-8", "replace")[:100])))
                continue
            msg = (out + err).strip()
            if rc == 3 and name != "build" and not msg:
                findings.append(("silent-fail", name, "exit 3 with no message"))
            if rc == 3 and name != "build" and msg:
                findings.append(("exit3-note", name, msg.decode("utf-8", "replace").splitlines()[0][:90]))
            if rc != 0 and outfile is not None and outfile.exists():
                findings.append(("output-on-fail", name, "exit %d but %s exists" % (rc, outfile.name)))
            if rc == 0 and outfile is not None:
                head = outfile.read_bytes()[:9] if outfile.exists() else b""
                if not (head.startswith(b"\x7fELF") if name == "build" else head.startswith(b"YUMISCBC")):
                    findings.append(("garbage-elf", name, "exit 0, output starts %r" % head[:9]))
            if rc != 0 and not msg:
                findings.append(("silent-fail", name, "exit %d with empty stderr" % rc))
            if outfile is not None and outfile.exists():
                outfile.unlink()
        if cross and verdict.get("check") in (0, 1):
            rc, _out, _err, _ = run([sys.executable, str(ROOT / "yumiscript.py"), "check", str(src)], 60, cwd=str(work))
            if rc in (0, 1) and (rc == 0) != (verdict["check"] == 0):
                refmsg = re.sub(r"^\S*m\.yus:\d+:\d+: ", "", (_out + _err).decode("utf-8", "replace").strip().splitlines()[0] if (_out + _err).strip() else "")
                findings.append(("accept-mismatch", "check", "yumic check exit %d, reference exit %d %s" % (verdict["check"], rc, refmsg[:80])))
        return findings
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cmd_run(args):
    files = corpus()
    compiler = compiler_path(args.compiler)
    a, _, b = args.seeds.partition(":")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    bad, t0 = [], time.time()
    counts = {}
    for seed in range(int(a), int(b)):
        base, data = mutate(seed, files)
        f = examine(data, compiler, seed % args.build_every == 0, args.timeout)
        for kind, cmd, detail in f:
            key = (kind, cmd)
            counts[key] = counts.get(key, 0) + 1
            bad.append({"seed": seed, "base": shown(base), "kind": kind, "command": cmd, "detail": detail})
            if kind != "exit3-note":
                print("seed %d (%s): %s in %s: %s" % (seed, base.name, kind, cmd, detail), flush=True)
        if (seed - int(a) + 1) % 200 == 0:
            print("... %d mutants, %.0fs" % (seed - int(a) + 1, time.time() - t0), flush=True)
    summary = {"seeds": args.seeds, "compiler": str(compiler), "compiler_sha256_16": __import__("hashlib").sha256(compiler.read_bytes()).hexdigest()[:16], "seconds": round(time.time() - t0),
               "counts": {"%s/%s" % k: v for k, v in counts.items()}, "findings": bad}
    (out / ("mutate_%s.json" % args.seeds.replace(":", "_"))).write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(json.dumps(summary["counts"]))
    return 1 if any(b["kind"] != "exit3-note" for b in bad) else 0


def cmd_show(args):
    base, data = mutate(args.seed, corpus())
    sys.stderr.write("base: %s\n" % base)
    sys.stdout.buffer.write(data)


def ddmin_bytes(data, still, budget=400):
    calls = [0]

    def ok(d):
        if calls[0] >= budget:
            return False
        calls[0] += 1
        return still(d)

    n = 2
    while len(data) >= 2 and calls[0] < budget:
        size = max(1, len(data) // n)
        reduced = False
        for i in range(0, len(data), size):
            cand = data[:i] + data[i + size:]
            if cand != data and ok(cand):
                data, n, reduced = cand, max(n - 1, 2), True
                break
        if not reduced:
            if size == 1:
                break
            n = min(len(data), n * 2)
    return data


def cmd_minimize(args):
    base, data = mutate(args.seed, corpus())
    compiler = compiler_path(args.compiler)
    f = examine(data, compiler, True, args.timeout)
    if not f:
        print("no finding for this seed")
        return 0
    kind, cmd, _ = f[0]
    print("shrinking for", kind, cmd, file=sys.stderr)
    still = lambda d: any(k == kind and c == cmd for k, c, _ in examine(d, compiler, cmd == "build", args.timeout, cross=(kind == "accept-mismatch")))
    small = ddmin_bytes(data, still)
    sys.stderr.write("shrunk %d -> %d bytes\n" % (len(data), len(small)))
    sys.stdout.buffer.write(small)


def stress_cases():
    yield "deep-parens-2000", b"print(" + b"(" * 2000 + b"1" + b")" * 2000 + b")\n"
    yield "deep-parens-100000", b"print(" + b"(" * 100000 + b"1" + b")" * 100000 + b")\n"
    yield "deep-lists-20000", b"print(" + b"[" * 20000 + b"]" * 20000 + b")\n"
    yield "deep-unary-50000", b"print(" + b"-" * 50000 + b"1)\n"
    yield "deep-not-20000", b"print(" + b"not " * 20000 + b"true)\n"
    yield "deep-blocks-3000", b"if true {\n" * 3000 + b"print(1)\n" + b"}\n" * 3000
    yield "deep-else-if-3000", b"let x = 5\nif x == 0 { print(0) }\n" + b"".join(b"else if x == %d { print(%d) }\n" % (i, i) for i in range(1, 3000))
    yield "long-sum-100000", b"print(1" + b" + 1" * 100000 + b")\n"
    yield "huge-int-literal-100000-digits", b"print(1" + b"0" * 100000 + b" % 7)\n"
    yield "huge-int-literal-2m-digits", b"print(1" + b"0" * 2000000 + b" % 7)\n"
    yield "huge-string-literal-5MB", b'print(len("' + b"a" * 5000000 + b'"))\n'
    yield "many-statements-200000", b"let x = 1\n" + b"print(x)\n" * 200000
    yield "many-functions-20000", b"".join(b"fn f%d(a) { return a + %d }\n" % (i, i) for i in range(20000)) + b"print(f19999(1))\n"
    yield "many-locals-5000", b"fn f() {\n" + b"".join(b"  let v%d = %d\n" % (i, i) for i in range(5000)) + b"  return v4999\n}\nprint(f())\n"
    yield "many-params-5000", b"fn f(" + b", ".join(b"a%d" % i for i in range(5000)) + b") { return a4999 }\nprint(1)\n"
    yield "many-args-5000", b"fn f(a) { return a }\nprint(f(" + b", ".join(b"1" for _ in range(5000)) + b"))\n"
    yield "long-identifier-1MB", b"let " + b"a" * 1000000 + b" = 1\nprint(1)\n"
    yield "nul-bytes", b"print(1)\x00\x00print(2)\n"
    yield "invalid-utf8", b'print("\xff\xfe")\n'
    yield "bom", b"\xef\xbb\xbfprint(1)\n"
    yield "only-cr", b"print(1)\rprint(2)\r"
    yield "empty", b""
    yield "no-newline", b"print(1)"
    yield "unterminated-string", b'print("abc'
    yield "unterminated-fstring-nest", b"print(f'" + b"$" * 1000 + b"')\n"
    yield "huge-array-literal-300000", b"let xs = [" + b"1, " * 300000 + b"1]\nprint(len(xs))\n"
    yield "huge-map-literal-100000", b"let m = {" + b"".join(b'"k%d": %d, ' % (i, i) for i in range(100000)) + b'"z": 0}\nprint(len(m))\n'
    yield "import-cycle-self", b'import "stress_self.yus" as me\nprint(1)\n'
    yield "import-missing", b'import "nope/does/not/exist.yus" as me\nprint(1)\n'
    yield "import-dir", b'import "." as me\nprint(1)\n'


def cmd_stress(args):
    compiler = compiler_path(args.compiler)
    rows = []
    for name, data in stress_cases():
        work = Path(tempfile.mkdtemp(prefix="fs_", dir="/tmp"))
        try:
            src = work / "stress_self.yus"
            src.write_bytes(data)
            res = {}
            for cmdname, a in (("check", ["check", str(src)]), ("build", ["build", str(src), "-o", str(work / "o.elf"), "--profile=v3"])):
                rc, out, err, secs = run([str(compiler)] + a, args.timeout, cwd=str(work))
                res[cmdname] = "%s/%.1fs%s" % (("sig%d" % -rc) if isinstance(rc, int) and rc < 0 else rc, secs,
                                                " " + err.decode("utf-8", "replace").splitlines()[0][:70] if err else "")
                if cmdname == "build" and rc not in (0, 1, 3):
                    res["build"] += "  <-- FINDING"
                if cmdname == "check" and rc not in (0, 1):
                    res["check"] += "  <-- FINDING"
            rows.append((name, res))
            print("%-34s check=%s | build=%s" % (name, res["check"], res["build"]), flush=True)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("run", cmd_run), ("show", cmd_show), ("minimize", cmd_minimize), ("stress", cmd_stress)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        p.add_argument("--compiler", default="seed")
        p.add_argument("--timeout", type=float, default=30)
        p.add_argument("--corpus", choices=("examples", "classes", "both"), default="examples")
        if name == "run":
            p.add_argument("--seeds", default="0:200")
            p.add_argument("--build-every", type=int, default=3)
            p.add_argument("--out", default="/tmp/kl_fuzz")
        elif name in ("show", "minimize"):
            p.add_argument("seed", type=int)
    args = ap.parse_args()
    global CORPUS
    CORPUS = args.corpus
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())
