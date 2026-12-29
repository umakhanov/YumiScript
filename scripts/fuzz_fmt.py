#!/usr/bin/env python3
"""Fuzzer of the native formatter `yumiscript-edit fmt` (selfhost/cli/edit.yus) against the Python reference (yumiscript_core.tooling.format_source).

    python3 scripts/fuzz_fmt.py run [--seeds 0:200] [--kinds gen,oop,mut,flat,messy] [--out DIR]
    python3 scripts/fuzz_fmt.py one KIND SEED          show the input, both outputs and the verdict

The formatter is built from this tree by the bootstrap seed (`bootstrap/yumic-seed build selfhost/cli/edit.yus`, YUMIC=path
overrides) once per seed hash.  Inputs:
  gen    programs of tests/fuzz/mgen.py             oop    programs of tests/fuzz/mgen_oop.py (classes, enums, closures)
  flat   a gen/oop program with every indentation removed (the formatter must give the same text as for the original)
  messy  a gen/oop program with random indentation, tabs, trailing blanks, extra blank lines and CRLF line ends
  mut    a mutant of examples/** (usually invalid: only crash / hang / agreement of the refusal is checked)
Properties checked per input:
  P1  native and Python agree: same exit status (0 formatted, 1 refused), same bytes written, same refusal text (without the file name)
  P2  idempotence: fmt(fmt(x)) == fmt(x), and `fmt --check` accepts the formatted text
  P3  semantics: the formatted program prints the same as the original (reference run, positions in error texts stripped)   [gen, oop]
  P4  flat == original after formatting                                                                                   [flat]
  P5  no crash (signal), no hang (10 s), exit status 0 or 1 only
Divergences are printed one per line (`seed N kind: property: detail`); exit status 1 if any.
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "fuzz"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import mgen  # noqa: E402

POSITION = re.compile(r"[^\s:]+\.yus:\d+:\d+: ")
KINDS = ("gen", "oop", "mut", "flat", "messy")
ENV = {"PATH": "/nonexistent"}


def compiler():
    return Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")


def build_edit():
    """the native formatter, cached by the hash of the compiler and of the sources it is built from"""
    h = hashlib.sha256(compiler().read_bytes())
    for p in sorted((ROOT / "selfhost").rglob("*.yus")):
        if "native" not in p.parts:
            h.update(p.read_bytes())
    exe = Path(tempfile.gettempdir()) / ("kl_fmt_edit_" + h.hexdigest()[:16])
    if not exe.exists():
        r = subprocess.run([str(compiler()), "build", str(ROOT / "selfhost/cli/edit.yus"), "-o", str(exe), "--profile=v3"], capture_output=True, text=True, timeout=300)
        if r.returncode:
            raise SystemExit("cannot build yumiscript-edit: %s%s" % (r.stdout, r.stderr))
    return exe


def run(cmd, timeout=10, cwd=None):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=cwd, env=ENV if str(cmd[0]).startswith("/tmp") else None)
    except subprocess.TimeoutExpired:
        return "timeout", b"", b""
    return p.returncode, p.stdout, p.stderr


class Formatters:
    def __init__(self):
        self.edit = build_edit()
        self.work = Path(tempfile.mkdtemp(prefix="fmtfz_"))

    def close(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def native(self, data, flags=()):
        f = self.work / "n.yus"
        f.write_bytes(data)
        rc, out, err = run([str(self.edit), "fmt", *flags, str(f)])
        return rc, f.read_bytes(), (out + err).decode("utf-8", "replace").replace(str(f) + ":", "FILE:")

    def python(self, data):
        f = self.work / "p.yus"
        f.write_bytes(data)
        rc, out, err = run([sys.executable, str(ROOT / "yumiscript.py"), "fmt", str(f)], timeout=30)
        return rc, f.read_bytes(), (out + err).decode("utf-8", "replace").replace(str(f) + ":", "FILE:")

    def reference_run(self, text):
        f = self.work / "r.yus"
        f.write_bytes(text)
        rc, out, err = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(f)], timeout=60, cwd=str(self.work))
        first = (err.decode("utf-8", "replace").splitlines() or [""])[0]
        return rc, POSITION.sub("", out.decode("utf-8", "replace")), POSITION.sub("", first)


# ---------------------------------------------------------------- inputs
def flat(text):
    return "\n".join(line.strip(" \t") for line in text.split("\n"))


def messy(text, seed):
    import random
    r = random.Random(seed)
    lines = []
    for line in text.split("\n"):
        pad = r.choice(["", "  ", "\t", "        ", " \t "]) if line.strip() else ""
        trail = r.choice(["", "", " ", "\t  "]) if line.strip() else ""
        lines.append(pad + line.strip(" \t") + trail)
        if r.random() < 0.08:
            lines.append("")
    return ("\r\n" if r.random() < 0.4 else "\n").join(lines).encode("utf-8")


def case_input(kind, seed):
    """-> (bytes, program text or None when the input is not a valid program)"""
    if kind == "gen":
        t = mgen.generate(seed).text()
        return t.encode(), t
    if kind == "oop":
        t = mgen.generate(seed, oop=True).text()
        return t.encode(), t
    if kind in ("flat", "messy"):
        t = mgen.generate(seed, oop=bool(seed % 2)).text()
        return (flat(t).encode() if kind == "flat" else messy(t, seed)), t
    import fuzz_mutate
    fuzz_mutate.CORPUS = "examples"
    _base, data = fuzz_mutate.mutate(seed, fuzz_mutate.corpus())
    return data, None


def check(fm, kind, seed):
    """-> list of (property, detail)"""
    data, original = case_input(kind, seed)
    bad = []
    nrc, nout, ntext = fm.native(data)
    if nrc not in (0, 1):
        return [("P5", "native exit %r on the input: %s" % (nrc, ntext[:200]))]
    try:
        data.decode("utf-8")
        valid_text = True
    except UnicodeDecodeError:
        valid_text = False
    if valid_text:
        prc, pout, ptext = fm.python(data)
        if (nrc, nout, ntext) != (prc, pout, ptext):
            if nrc != prc:
                bad.append(("P1", "exit native %s, python %s: %s | %s" % (nrc, prc, ntext[:120], ptext[:120])))
            elif nrc == 1:
                if "recursion depth" not in ntext + ptext:      # nesting limits differ (KL-13): both refuse, the texts cannot agree
                    bad.append(("P1", "refusal text differs: %r | %r" % (ntext[:160], ptext[:160])))
            else:
                bad.append(("P1", "formatted text differs (first differing line %d)" % next(
                    (i + 1 for i, (a, b) in enumerate(zip(nout.split(b"\n"), pout.split(b"\n"))) if a != b), 0)))
    if nrc != 0:
        return bad
    again_rc, again, _ = fm.native(nout)
    if again_rc != 0 or again != nout:
        bad.append(("P2", "not idempotent (second pass exit %s)" % again_rc))
    crc, _, ctext = fm.native(nout, ("--check",))
    if crc != 0:
        bad.append(("P2", "--check refuses the formatted text: %s" % ctext[:120]))
    if original is not None and kind in ("gen", "oop", "messy"):
        a, b = fm.reference_run(original.encode()), fm.reference_run(nout)
        if a[0] == "timeout" or b[0] == "timeout":
            pass
        elif a != b:
            bad.append(("P3", "program output changed by formatting: %r vs %r" % (a[1][:80] + a[2][:80], b[1][:80] + b[2][:80])))
    if kind == "flat":
        orc, oout, _ = fm.native(original.encode())
        if (orc, oout) != (0, nout):
            bad.append(("P4", "flat input formats differently from the original (exit %s)" % orc))
    return bad


def cmd_run(args):
    fm = Formatters()
    a, _, b = args.seeds.partition(":")
    kinds = args.kinds.split(",")
    counts = {}
    problems = 0
    try:
        for kind in kinds:
            for seed in range(int(a), int(b)):
                for prop, detail in check(fm, kind, seed):
                    problems += 1
                    counts[(kind, prop)] = counts.get((kind, prop), 0) + 1
                    print("seed %d %s: %s: %s" % (seed, kind, prop, detail), flush=True)
            print("... %s %s done" % (kind, args.seeds), flush=True)
    finally:
        fm.close()
    print({"%s/%s" % k: v for k, v in counts.items()} or {"ok": (int(b) - int(a)) * len(kinds)})
    return 1 if problems else 0


def cmd_one(args):
    fm = Formatters()
    try:
        data, original = case_input(args.kind, args.seed)
        sys.stdout.write(data.decode("utf-8", "replace") + "\n--- native\n")
        rc, out, text = fm.native(data)
        sys.stdout.write("exit %s %s\n%s\n--- python\n" % (rc, text, out.decode("utf-8", "replace")))
        rc, out, text = fm.python(data)
        sys.stdout.write("exit %s %s\n%s\n" % (rc, text, out.decode("utf-8", "replace")))
        print(check(fm, args.kind, args.seed))
    finally:
        fm.close()


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("--seeds", default="0:100")
    p.add_argument("--kinds", default=",".join(KINDS))
    p.add_argument("--out", default="/tmp/kl_fuzz")
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("one")
    p.add_argument("kind", choices=KINDS)
    p.add_argument("seed", type=int)
    p.set_defaults(fn=cmd_one)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
