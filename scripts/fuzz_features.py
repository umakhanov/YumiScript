#!/usr/bin/env python3
"""Fuzzing of the native features added after 0.5.0 (round 7 of stage K/L).

  python3 scripts/fuzz_features.py values  --seeds 0:200   # sets @{...}, range(...) as a value, tuples, collections: reference vs native ELF
  python3 scripts/fuzz_features.py regex   --seeds 0:50    # std.regex: Python `re` (oracle) vs the module run by the Rust VM and by the native ELF
  python3 scripts/fuzz_features.py vm      --seeds 0:100   # counted block scopes: reference vs Rust VM vs YumiScript VM (yumiscript-vm on bytecode)
  python3 scripts/fuzz_features.py web     --seeds 0:20    # std.web tiers 1-2 and std.http: random requests against the reference app and the native app
  python3 scripts/fuzz_features.py sqlite  --seeds 0:100   # std.sqlite: reference vs native (helper built here with gcc)
  python3 scripts/fuzz_features.py proc    --seeds 0:20    # std.process: option checks, die_with_parent, exit codes: reference vs native
  python3 scripts/fuzz_features.py telegram --seeds 0:30   # std.telegram (round 9): random updates through the loopback Bot API simulator: output and every API call
  python3 scripts/fuzz_features.py ai      --seeds 0:30    # std.ai (round 9): a loopback provider with random answers, SSE streams and message lists: output and requests
  python3 scripts/fuzz_features.py game    --seeds 0:100   # std.game (round 9): world / sprite argument checks and the page text: reference vs native

Compiler: `--compiler PATH` (default `$YUMIC`, else bootstrap/yumic-seed).  YumiScript VM: `--yumiscript-vm PATH` (default `$YUMI_VM`, else build/yumiscript-vm).
Every program prints one marker line `@N` before statement N and each statement is wrapped in try/catch, so a divergence is reported per statement
(the statement text, the reference line, the native line); verdicts are clustered by the statement shape (numbers and quoted text removed).
Nothing leaves this machine: loopback only, fake tokens, temporary directories.
"""
import argparse
import hashlib
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "fuzz"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))
EMPTY_ENV = {"PATH": "/nonexistent"}
POSITION = re.compile(r"[^\s:]+\.yus:\d+:\d+: ")
RUST_VM = ROOT / "native_runtime" / "target" / "release" / "yumiscript"
YUMIC = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
YUMI_VM = os.environ.get("YUMI_VM") or str(ROOT / "build" / "yumiscript-vm")
HEADER = "import std.collections as collections\nimport std.json as json\nimport std.string as string\n"


def run(cmd, timeout=60, env=None, cwd=None, data=None):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env, cwd=cwd, input=data)
    except subprocess.TimeoutExpired:
        return "timeout", b"", b""
    return p.returncode, p.stdout, p.stderr


def dec(b):
    return b.decode("utf-8", "replace")


def strip(t):
    return POSITION.sub("", t)


def lit(v):
    """YumiScript source text of None/bool/int/float/str/list"""
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return 'float("%r")' % v
    if isinstance(v, str):
        out = ['"']
        for ch in v:
            c = ord(ch)
            if ch == '"':
                out.append('\\"')
            elif ch == "\\":
                out.append("\\\\")
            elif 32 <= c < 127 and ch != "$":
                out.append(ch)
            elif c <= 0xFFFF:
                out.append("\\u%04x" % c)
            else:
                out.append("\\U%08x" % c)
        out.append('"')
        return "".join(out)
    if isinstance(v, list):
        return "[" + ", ".join(lit(x) for x in v) + "]"
    raise TypeError(type(v).__name__)


def blocks(text):
    """{marker: [lines]} of an output with `@N` marker lines (lines before the first marker go under -1)"""
    out, cur = {-1: []}, -1
    for line in text.split("\n"):
        m = re.fullmatch(r"@(\d+)", line)
        if m:
            cur = int(m.group(1))
            out[cur] = []
        else:
            out[cur].append(line)
    return out


def shape(text):
    return re.sub(r"'[^']*'|\"[^\"]*\"|\d+(?:\.\d+)?", "#", text)


class Findings:
    def __init__(self):
        self.clusters = {}
        self.total = 0
        self.skipped = 0

    def add(self, kind, seed, stmt, ref, nat, extra=""):
        self.total += 1
        key = (kind, shape(stmt), shape(ref), shape(nat))
        rec = self.clusters.setdefault(key, {"count": 0, "seed": seed, "stmt": stmt, "ref": ref, "nat": nat, "kind": kind, "extra": extra})
        rec["count"] += 1

    def report(self, ran, skipped=0):
        skipped = skipped + self.skipped
        print("programs: %d, divergent statements: %d, clusters: %d, skipped programs: %d" % (ran, self.total, len(self.clusters), skipped))
        for i, rec in enumerate(sorted(self.clusters.values(), key=lambda r: -r["count"])):
            print("\n[%d] x%d  %s  (first seed %s)%s" % (i, rec["count"], rec["kind"], rec["seed"], (" " + rec["extra"]) if rec["extra"] else ""))
            print("    stmt:      %s" % rec["stmt"])
            print("    reference: %s" % rec["ref"][:300])
            print("    other:     %s" % rec["nat"][:300])
        return len(self.clusters)


# ------------------------------------------------------------------------------------------------------ the pair runner
class Pair:
    """reference (`yumiscript.py run`) against the native ELF of the same program"""

    def __init__(self, compiler, native_timeout=10, extra_flags=(), ref_timeout=15):
        self.ref_timeout = ref_timeout
        self.compiler = compiler
        self.native_timeout = native_timeout
        self.flags = ["--profile=v3"] + list(extra_flags)

    def run(self, text, work, env_native=None):
        src = Path(work) / "p.yus"
        src.write_text(text, encoding="utf-8")
        ref = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], self.ref_timeout, cwd=str(work))
        exe = Path(work) / "p.elf"
        c = run([self.compiler, "build", str(src), "-o", str(exe)] + self.flags, 120)
        if c[0] != 0:
            return {"ref": ref, "compile": c, "native": None}
        nat = run([str(exe)], self.native_timeout, env=env_native or EMPTY_ENV, cwd=str(work))   # the same working directory as the reference
        return {"ref": ref, "compile": c, "native": nat}


def lenient_eq(a, b, texts):
    """block of lines equal; a line that starts with `ERR ` (a caught error) is compared by its first word only unless --texts"""
    if texts or len(a) != len(b):
        return a == b
    return all(x == y or (x.startswith("ERR ") and y.startswith("ERR ")) for x, y in zip(a, b))


TEXTS = [False]


def compare_blocks(seed, stmts, res, finds, tag="native"):
    ref, nat = res["ref"], res["native"]
    if ref[0] == "timeout":
        finds.skipped += 1
        return
    if ref[0] == 1 and b"Traceback" in ref[2]:
        finds.add("ref-python-traceback", seed, "(program)", dec(ref[2]).strip().split("\n")[-1], "(not compared)")
        return
    if nat is None:
        c = res["compile"]
        msg = dec(c[1] + c[2]).strip().split("\n")[0] if c[0] != "timeout" else "compiler timeout"
        kind = "compile-unsupported" if (c[0] == 3 or "unsupported" in msg) else "compile-fail"
        finds.add(kind, seed, "(program)", "ref rc=%s" % ref[0], "compile rc=%s %s" % (c[0], msg))
        return
    if nat[0] == "timeout" or (isinstance(nat[0], int) and nat[0] < 0):
        finds.add("native-crash" if nat[0] != "timeout" else "native-timeout", seed, "(program)", "ref rc=%s" % ref[0], "%s rc=%s out-tail=%r" % (tag, nat[0], dec(nat[1])[-120:]))
        return
    rb, nb = blocks(strip(dec(ref[1]))), blocks(dec(nat[1]))
    for k in sorted(set(rb) | set(nb)):
        if k == -1 and rb.get(k) == nb.get(k):
            continue
        if not lenient_eq(rb.get(k, ["<missing>"]), nb.get(k, ["<missing>"]), TEXTS[0]):
            stmt = stmts[k] if 0 <= k < len(stmts) else "(preamble)"
            finds.add("stdout", seed, stmt, "\n".join(rb.get(k, ["<missing>"])), "\n".join(nb.get(k, ["<missing>"])))
    if ref[0] != nat[0]:
        finds.add("status", seed, "(program)", "rc=%s %s" % (ref[0], strip(dec(ref[2]))[:150]), "rc=%s %s" % (nat[0], dec(nat[2])[:150]))
    elif strip(dec(ref[2]).split("\n")[0]) != dec(nat[2]).split("\n")[0]:
        finds.add("stderr", seed, "(program)", strip(dec(ref[2]).split("\n")[0]), dec(nat[2]).split("\n")[0])


def wrap(stmts):
    lines = []
    for i, s in enumerate(stmts):
        lines.append('print("@%d")' % i)
        lines.append(s)
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------------------------- values: sets, ranges, tuples
INTS = [0, 1, 2, 3, -1, -2, 5, 7, 10, 62, 63, 2 ** 31, 2 ** 62 - 1, 2 ** 62, -2 ** 62, -2 ** 62 - 1, 2 ** 63, 2 ** 64, -2 ** 63, 2 ** 70, -2 ** 70, 10 ** 20]
STRS = ["", "a", "b", "ab", "é", "A", "1", "z" * 3, "ж"]
FLOATS = [0.5, 1.0, -0.0, 0.0, 2.5, 1e300, -1.5, 3.0]


def atom(rnd):
    r = rnd.random()
    if r < 0.36:
        return str(rnd.choice(INTS)) if rnd.random() < 0.8 else str(rnd.randint(-6, 12))
    if r < 0.50:
        return lit(rnd.choice(STRS))
    if r < 0.58:
        return lit(rnd.choice(FLOATS))
    if r < 0.63:
        return rnd.choice(["true", "false"])
    if r < 0.66:
        return "null"
    if r < 0.72:
        return "[" + ", ".join(atom0(rnd) for _ in range(rnd.randint(0, 3))) + "]"
    if r < 0.78:
        n = rnd.randint(0, 3)
        return "(" + ", ".join(atom0(rnd) for _ in range(n)) + ("," if n == 1 else "") + ")"
    if r < 0.84:
        return "{" + ", ".join("%s: %s" % (rnd.choice(["1", '"k"', "2", "3"]), atom0(rnd)) for _ in range(rnd.randint(0, 2))) + "}"
    return rng(rnd)


def atom0(rnd):
    r = rnd.random()
    if r < 0.5:
        return str(rnd.choice([0, 1, 2, 3, -1]))
    if r < 0.8:
        return lit(rnd.choice(["a", "b", ""]))
    return rnd.choice(["true", "null", "1.5"])


def rng(rnd):
    n = rnd.choice([1, 2, 2, 3, 3])
    pick = lambda: rnd.choice([0, 1, 2, 3, 5, -1, -3, 7, 100, 0, 1, 2, 4, 6, 9, 1.5, '"a"', "null", "true", 0]) if rnd.random() < 0.95 else rnd.choice([2 ** 62, 2 ** 63, 2 ** 64, 2 ** 70, -2 ** 70])
    args = [pick() for _ in range(n)]
    if n == 3 and rnd.random() < 0.9 and args[2] in (0, 0.0):
        args[2] = rnd.choice([1, 2, -1, -2, 3])
    return "range(%s)" % ", ".join(str(a) for a in args)


def setlit(rnd, depth=0):
    n = rnd.choice([0, 1, 2, 3, 4, 6])
    elems = []
    for _ in range(n):
        r = rnd.random()
        if r < 0.7 or depth > 1:
            elems.append(rnd.choice([str(rnd.choice(INTS)), str(rnd.randint(-3, 6)), lit(rnd.choice(STRS)), str(rnd.randint(0, 4))]))
        elif r < 0.78:
            elems.append(rnd.choice(["true", "false", "null", lit(rnd.choice(FLOATS))]))
        elif r < 0.88:
            elems.append("(%s, %s)" % (rnd.randint(0, 3), rnd.randint(0, 3)))
        elif r < 0.94:
            elems.append(setlit(rnd, depth + 1))
        else:
            elems.append(atom(rnd))
    return "@{" + ", ".join(elems) + "}"


def vexpr(rnd, depth=0):
    r = rnd.random()
    if depth >= 2 or r < 0.25:
        return rnd.choice([setlit, atom, atom, rng])(rnd) if rnd.random() < 0.6 else rnd.choice(["s", "t", "r", "e", "m", "l"])
    a = lambda: vexpr(rnd, depth + 1)
    pick = rnd.choice(["union", "inter", "minus", "cmp", "eq", "contains", "len", "agg", "sorted", "unique", "items", "str", "idx", "plus", "neg", "get",
                       "rev", "json", "bool", "keyset", "ineq", "mul", "setfrom"])
    if pick == "union":
        return "collections.set_union(%s, %s)" % (a(), a())
    if pick == "inter":
        return "collections.set_intersection(%s, %s)" % (a(), a())
    if pick == "minus":
        return "(%s - %s)" % (a(), a())
    if pick == "cmp":
        return "(%s %s %s)" % (a(), rnd.choice(["<", "<=", ">", ">="]), a())
    if pick in ("eq", "ineq"):
        return "(%s %s %s)" % (a(), "==" if pick == "eq" else "!=", a())
    if pick == "contains":
        return "collections.contains(%s, %s)" % (a(), a())
    if pick == "len":
        return "len(%s)" % a()
    if pick == "agg":
        return "%s(%s)" % (rnd.choice(["sum", "min", "max"]), a())
    if pick == "sorted":
        return "collections.sorted(%s)" % a()
    if pick == "unique":
        return "collections.unique(%s)" % a()
    if pick == "items":
        return "collections.items(%s)" % a()
    if pick == "str":
        return "str(%s)" % a()
    if pick == "idx":
        return "%s[%s]" % (a(), rnd.choice([str(rnd.choice(INTS)), "0", "1", "-1", "2", lit(rnd.choice(STRS)), "true", "1.5", "null", "(1, 2)"]))
    if pick == "plus":
        return "(%s + %s)" % (a(), a())
    if pick == "neg":
        return "(-%s)" % a()
    if pick == "get":
        return "collections.get(%s, %s, %s)" % (a(), a(), rnd.choice(["null", "0", '"d"']))
    if pick == "rev":
        return "collections.reversed(%s)" % a()
    if pick == "json":
        return "json.encode(%s)" % a()
    if pick == "bool":
        return "(not %s)" % a()
    if pick == "keyset":
        return "{%s: 1}" % a()
    if pick == "mul":
        return "(%s * %s)" % (a(), a())
    if pick == "setfrom":
        return "@{%s, %s}" % (a(), a())
    return "(%s)" % a()


def gen_values(rnd):
    pre = ["let s = %s" % setlit(rnd), "let t = %s" % setlit(rnd), "let r = %s" % rng(rnd), "let e = @{}", "let m = {1: 2, 3: 4}", "let l = [3, 1, 2, 2]"]
    # the bindings may fail (range("a")): guard them
    stmts = []
    stmts.append("var s = @{}\nvar t = @{1, 2}\nvar r = range(3)\nlet e = @{}\nlet m = {1: 2, 3: 4}\nlet l = [3, 1, 2, 2]")
    stmts.append("try { s = %s } catch c { print(\"ERR \" + str(c)) }\ntry { t = %s } catch c { print(\"ERR \" + str(c)) }\ntry { r = %s } catch c { print(\"ERR \" + str(c)) }" % (setlit(rnd), setlit(rnd), rng(rnd)))
    for _ in range(rnd.randint(18, 30)):
        k = rnd.random()
        ex = vexpr(rnd)
        if k < 0.7:
            stmts.append("try { print(%s) } catch c { print(\"ERR \" + str(c)) }" % ex)
        elif k < 0.8:
            stmts.append("try { for x in %s { print(x) } } catch c { print(\"ERR \" + str(c)) }" % rnd.choice(["r", "collections.sorted(%s)" % ex, "range(%s)" % rnd.randint(-2, 5), "(1, 2, 3)", "l", "collections.sorted(s)"]))
        elif k < 0.9:
            stmts.append("try { if %s { print(\"T\") } else { print(\"F\") } } catch c { print(\"ERR \" + str(c)) }" % ex)
        else:
            stmts.append("try { var mm = {}\n mm[%s] = 1\n mm[%s] = 2\n print(mm, len(mm)) } catch c { print(\"ERR \" + str(c)) }" % (ex, ex))
    return stmts


def cmd_values(args):
    finds, ran, skipped = Findings(), 0, 0
    pair = Pair(args.compiler, extra_flags=(["--no-opt"] if args.no_opt else []))
    for seed in range(*args.seeds):
        rnd = random.Random(seed * 7919 + 13)
        stmts = gen_values(rnd)
        text = HEADER + wrap(stmts)
        with tempfile.TemporaryDirectory(prefix="ff_", dir="/tmp") as work:
            res = pair.run(text, work, env_native=dict(EMPTY_ENV, YUMI_GC_STRESS="3") if args.gc_stress else None)
            before = finds.total
            compare_blocks(seed, stmts, res, finds)
            if finds.total != before and args.keep:
                shutil.copy(Path(work) / "p.yus", Path(args.keep) / ("values_%d.yus" % seed))
        ran += 1
    return finds.report(ran, skipped)



# --------------------------------------------------------------------------------------------------------------------- regex
ALPHA = "ab c1\n_éA-.*xB9"
SYNTAX = list("()[]{}|*+?.^$\\-,:=!<>#PiLsm0129abdwsDWSbBAZ")


def mutate_pattern(rnd, p):
    p = list(p)
    for _ in range(rnd.choice([1, 1, 2])):
        k = rnd.random()
        i = rnd.randint(0, len(p))
        if k < 0.35 and p:
            del p[min(i, len(p) - 1)]
        elif k < 0.7:
            p.insert(i, rnd.choice(SYNTAX))
        elif p:
            p[min(i, len(p) - 1)] = rnd.choice(SYNTAX)
    return "".join(p)


def regex_cases(seed, count=24):
    import test_std_regex as corpus
    rnd = random.Random(seed * 104729 + 7)
    patterns = []
    for _ in range(count):
        base = corpus.random_pattern(rnd)
        r = rnd.random()
        patterns.append(mutate_pattern(rnd, base) if r < 0.3 else (rnd.choice(corpus.HAND) if r < 0.4 else base))
    inputs = ["".join(rnd.choice(ALPHA) for _ in range(rnd.choice([0, 1, 2, 3, 5, 8, 12]))) for _ in range(5)] + [rnd.choice(corpus.INPUTS)]
    cases = []
    for n, p in enumerate(patterns):
        for t in inputs:
            cases.append(("matches", (p, t)))
            cases.append(("find", (p, t)))
        for t in inputs[:3]:
            cases.append(("replace", (p, rnd.choice(corpus.REPLS), t)))
        cases.append(("replace", (p, rnd.choice(corpus.REPLS), inputs[-1], rnd.choice([0, 1, 2, 3]))))
    cases = [c for c in cases if not corpus.host_diverges(c)]
    return cases


def cmd_regex(args):
    import test_std_regex as corpus
    finds, ran = Findings(), 0
    for seed in range(*args.seeds):
        cases = regex_cases(seed)
        text = corpus.program("std.regex", cases).replace('import "std.regex" as regex', "import std.regex as regex")
        want = {k: corpus.expected(c) for k, c in enumerate(cases)}
        sides = {}
        with tempfile.TemporaryDirectory(prefix="fr_", dir="/tmp") as work:
            src = Path(work) / "p.yus"
            src.write_text(text, encoding="utf-8")
            exe = Path(work) / "p.elf"
            c = run([args.compiler, "build", str(src), "-o", str(exe), "--profile=v3"], 180)
            if c[0] != 0:
                finds.add("compile", seed, "(program)", "-", dec(c[1] + c[2])[:200])
                continue
            n = run([str(exe)], 120, env=EMPTY_ENV, cwd="/")
            if n[0] != 0:
                finds.add("native-exit", seed, "(program)", "rc 0", "rc=%s %s" % (n[0], dec(n[2])[:200]))
            sides["native"] = corpus.parse_output(dec(n[1]))
            vm_src = Path(work) / "vm_case.yus"      # the VMs load the module by path (as tests/test_std_regex.py does)
            vm_src.write_text(corpus.program(os.path.relpath(corpus.STD / "regex.yus", work), cases), encoding="utf-8")
            if args.rust_vm:
                rv = run([str(RUST_VM), "run", str(vm_src), "--max-steps", "4000000000"], 900, env={}, cwd=work)
                sides["rustvm"] = corpus.parse_output(dec(rv[1]))
            if args.yumiscript_vm_regex:
                ybc = Path(work) / "p.ybc"
                b = run([str(RUST_VM), "compile", str(vm_src), "-o", str(ybc)], 120, env={})
                if b[0] == 0:
                    mv = run([args.yumiscript_vm, "--max-steps", "4000000000", str(ybc)], 900, env={})
                    sides["yumiscriptvm"] = corpus.parse_output(dec(mv[1]))
            for name, got in sides.items():
                for k, case in enumerate(cases):
                    if got.get(k) != want[k]:
                        finds.add("regex-" + name, seed, "%s %r" % (case[0], case[1]), repr(want[k]), repr(got.get(k)))
        ran += 1
    return finds.report(ran)


# ------------------------------------------------------------------------------------------------- vm: counted block scopes
class ScopeGen:
    """random programs about block scopes: shadowing, closures that see later declarations, break/continue/return out of nested blocks, try/finally"""

    def __init__(self, rnd):
        self.r = rnd
        self.n = 0
        self.scopes = [{"fs", "acc", "out"}]
        self.loops = 0
        self.fns = 0
        self.in_fn = False

    def fresh(self, prefix="v"):
        self.n += 1
        return "%s%d" % (prefix, self.n)

    def visible(self):
        return sorted(set().union(*self.scopes) - {"fs"})

    def expr(self, depth=0):
        r = self.r.random()
        names = self.visible()
        if depth > 1 or r < 0.35:
            return str(self.r.randint(-3, 9))
        if r < 0.7 and names:
            return self.r.choice(names)
        if r < 0.9:
            return "(%s %s %s)" % (self.expr(depth + 1), self.r.choice(["+", "-", "*"]), self.expr(depth + 1))
        return "len(fs)"

    def cond(self):
        return "%s %s %s" % (self.expr(1), self.r.choice(["<", ">", "==", "!=", "<=", ">="]), self.expr(1))

    def block(self, depth, ind, can_break=False, fresh_scope=True):
        if fresh_scope:
            self.scopes.append(set())
        lines = []
        for _ in range(self.r.randint(1, 4)):
            lines += self.stmt(depth, ind, can_break)
        if fresh_scope:
            self.scopes.pop()
        return lines

    def stmt(self, depth, ind, can_break):
        r, pad = self.r.random(), "    " * ind
        top = depth >= 4
        if r < 0.16:
            name = self.fresh()
            kw = self.r.choice(["let", "var", "var"])
            if self.r.random() < 0.1 and self.scopes[-1] - {"fs", "acc", "out"}:      # redeclaration in the same block: an error in both
                name = self.r.choice(sorted(self.scopes[-1] - {"fs", "acc", "out"}))
            e = self.expr()
            self.scopes[-1].add(name)
            return [pad + "%s %s = %s" % (kw, name, e)]
        if r < 0.28:
            tgt = self.r.choice(self.visible() or ["acc"])
            return [pad + "%s = %s" % (tgt, self.expr())]
        if r < 0.38:
            return [pad + "print(%s)" % ", ".join(self.expr() for _ in range(self.r.randint(1, 3)))]
        if r < 0.40:
            return [pad + "out = out + %s" % self.expr()]
        if top:
            return [pad + "acc = acc + 1"]
        if r < 0.52:
            out = [pad + "if %s {" % self.cond()] + self.block(depth + 1, ind + 1, can_break)
            if self.r.random() < 0.5:
                out += [pad + "} else {"] + self.block(depth + 1, ind + 1, can_break)
            return out + [pad + "}"]
        if r < 0.62 and self.loops < 3:
            self.loops += 1
            i = self.fresh("i")
            bound = self.r.randint(1, 4)
            self.scopes.append({i})
            body = self.block(depth + 1, ind + 1, True)
            self.scopes.pop()
            return [pad + "var %s = 0" % i, pad + "while %s < %d {" % (i, bound), pad + "    %s = %s + 1" % (i, i)] + body + [pad + "}"]
        if r < 0.68 and self.loops < 3:
            self.loops += 1
            x = self.fresh("x")
            self.scopes.append({x})
            body = self.block(depth + 1, ind + 1, True)
            self.scopes.pop()
            src = self.r.choice(["range(%d)" % self.r.randint(0, 4), "[1, 2, 3]", "[5, 6]"])
            return [pad + "for %s in %s {" % (x, src)] + body + [pad + "}"]
        if r < 0.74 and can_break:
            return [pad + "if %s { %s }" % (self.cond(), self.r.choice(["break", "continue"]))]
        if r < 0.82:
            late = self.fresh("late")
            kind = self.r.random()
            pre = self.visible()
            ref = self.r.choice(pre + [late] * 2) if pre else late
            body = "fn() => %s + %s" % (ref, self.expr(1))
            out = []
            if kind < 0.4:
                cn = self.fresh("c")
                out = [pad + "fn %s() {" % cn, pad + "    %s = %s + 1" % (self.r.choice(pre or ["acc"]), self.expr(1)), pad + "    return %s" % ref, pad + "}"]
                body = cn
            out += [pad + "fs = fs + [%s]" % body]
            if self.r.random() < 0.7:
                self.scopes[-1].add(late)
                out.append(pad + "let %s = %s" % (late, self.expr(1)))
            return out
        if r < 0.88 and self.fns < 3:
            self.fns += 1
            name, p = self.fresh("f"), self.fresh("p")
            was, self.in_fn = self.in_fn, True
            saved_loops, self.loops = self.loops, 3
            self.scopes.append({p})
            body = self.block(depth + 1, ind + 1, False, fresh_scope=False)
            self.scopes.pop()
            self.in_fn, self.loops = was, saved_loops
            return [pad + "fn %s(%s) {" % (name, p)] + body + [pad + "    return %s" % self.r.choice([p, "acc", "0"]), pad + "}", pad + "print(%s(%s))" % (name, self.expr(1))]
        if r < 0.97:
            t = [pad + "try {"] + self.block(depth + 1, ind + 1, can_break)
            if self.r.random() < 0.4:
                t.append(pad + "    throw \"boom\"" if self.r.random() < 0.5 else pad + "    print([1][%s])" % self.expr(1))
            e = self.fresh("e")
            t += [pad + "} catch %s {" % e, pad + "    print(\"caught\", %s)" % e]
            self.scopes.append({e}); t += self.block(depth + 1, ind + 1, can_break, fresh_scope=False); self.scopes.pop()
            if self.r.random() < 0.5:
                t += [pad + "} finally {"] + self.block(depth + 1, ind + 1, False)
            return t + [pad + "}"]
        return [pad + "acc = acc + 1"]


def gen_scopes(rnd):
    parts = ["var fs = []", "var acc = 0", "var out = 0"]
    for k in range(rnd.randint(3, 6)):
        g = ScopeGen(rnd)
        parts.append("try {")
        parts += g.block(1, 1)
        parts.append("} catch e { print(\"top\", e) }")
        parts.append("for f in fs { try { print(f()) } catch e { print(\"call\", e) } }")
        parts.append("fs = []")
    parts.append("print(acc, out)")
    if rnd.random() < 0.15:
        parts.append("print(undefined_name_here)")
    return "\n".join(parts) + "\n"


def cmd_vm(args):
    finds, ran = Findings(), 0
    for seed in range(*args.seeds):
        text = gen_scopes(random.Random(seed * 31 + 5))
        with tempfile.TemporaryDirectory(prefix="fv_", dir="/tmp") as work:
            src = Path(work) / "p.yus"
            src.write_text(text, encoding="utf-8")
            steps = "2000000"
            ref = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src), "--max-steps", steps], 60, cwd=work)
            if ref[0] == "timeout" or (ref[0] == 1 and b"Traceback" in ref[2]):
                finds.skipped += 1
                continue
            rv = run([str(RUST_VM), "run", str(src), "--max-steps", steps], 60, cwd=work)
            c = run([args.compiler, "compile", str(src), "-o", str(Path(work) / "p.ybc")], 60)
            if c[0] != 0:
                finds.add("compile-ybc", seed, "(program)", "ref rc=%s" % ref[0], "rc=%s %s" % (c[0], dec(c[1] + c[2])[:200]))
                continue
            mv = run([args.yumiscript_vm, "--max-steps", steps, str(Path(work) / "p.ybc")], 120, cwd=work)
            want = (strip(dec(ref[1])), ref[0], strip(dec(ref[2]).split("\n")[0]).replace("YumiScript error: ", ""))
            for name, got in (("rust-vm", rv), ("yumiscript-vm", mv)):
                g = (strip(dec(got[1])), got[0], strip(dec(got[2]).split("\n")[0]).replace("YumiScript error: ", ""))
                if g[:2] != want[:2] or (g[2] != want[2] and not (name == "yumiscript-vm" and want[2] in g[2])):
                    a, b = want[0].split("\n"), g[0].split("\n")
                    i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
                    finds.add("scopes-" + name, seed, "line %d of output" % i, "%s | rc=%s %s" % (a[i] if i < len(a) else "<end>", want[1], want[2][:100]),
                              "%s | rc=%s %s" % (b[i] if i < len(b) else "<end>", g[1], g[2][:100]), "program kept" if args.keep else "")
                    if args.keep:
                        shutil.copy(src, Path(args.keep) / ("vm_%d.yus" % seed))
        ran += 1
    return finds.report(ran)


# --------------------------------------------------------------------------------------- web: raw requests against two servers
def start_server(command, env, cwd):
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=cwd)
    line = proc.stdout.readline().strip()
    if not line.startswith("http://127.0.0.1:"):
        proc.kill()
        raise RuntimeError("server did not start: %r" % line)
    return proc, int(line.rsplit(":", 1)[1])


def stop_server(proc):
    import signal
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    proc.stdout.close()
    proc.stderr.close()


IGNORED_HEADERS = {"date", "server", "connection", "x-request-id", "keep-alive"}
PHRASES = {"Unprocessable Entity": "Unprocessable Content", "Request Entity Too Large": "Content Too Large", "Payload Too Large": "Content Too Large"}


def raw_exchange(port, data, timeout=6.0):
    """send raw bytes, half-close, read to EOF: (status or None, sorted headers, body)"""
    data = data.replace(b"@PORT@", str(port).encode())
    try:
        sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    except OSError as e:
        return ("refused", [], str(e))
    try:
        sock.settimeout(timeout)
        try:
            sock.sendall(data)
            sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        buf = b""
        try:
            while len(buf) < 2_000_000:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
        except socket.timeout:
            return ("timeout", [], buf[:200].decode("latin-1"))
        except OSError:
            pass
    finally:
        sock.close()
    if not buf:
        return (None, [], "")
    head, _, body = buf.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    m = re.match(r"HTTP/\d\.\d (\d+)", lines[0])
    status = int(m.group(1)) if m else lines[0][:60]
    heads = sorted((k.strip().lower(), v.strip()) for k, _, v in (l.partition(":") for l in lines[1:]) if k.strip().lower() not in IGNORED_HEADERS)
    text = body.decode("utf-8", "replace")
    text = re.sub(r"\b[0-9a-f]{12}\b", "RID", text).replace(str(port), "PORT")
    text = re.sub(r"yumiscript_sid=[A-Za-z0-9_-]{8,}", "yumiscript_sid=SID", text)
    heads = [(k, re.sub(r"yumiscript_sid=[A-Za-z0-9_-]{8,}", "yumiscript_sid=SID", v)) for k, v in heads]
    return (status, heads, text)


PATHS = ["/hello/:n", "/echo", "/echo/:a/:b", "/items", "/form", "/items/:id", "/api/ping", "/api/v1/who/:id", "/", "/page", "/plain", "/empty", "/stop", "/bye", "/custom",
         "/deep", "/boom", "/bad", "/nope", "/api", "/api/", "/free", "/me", "/ip/a", "/user/a", "/sess/a", "/ip/deeper/z", "/crash"]
SEGS = ["x", "ab", "é", "%41", "%c3%a9", "a%2Fb", "a%20b", "%zz", "%", "%4", "1", "0", "-1", "99999999999999999999", "", "..", ".", "a+b", "a;b", "a:b", "x" * 300, "%00", "\u00e9\u00e9", "%ff", "%C0%AF"]
QUERIES = ["", "?a=1", "?a=1&a=2", "?a", "?=1", "?a=%zz", "?a=%41&b=", "?page=2", "?page=0", "?page=51", "?page=x", "?q=é", "?q=" + "z" * 400, "?deny=1", "?a=1&&b=2", "?" + "a=1&" * 120, "?%", "??", "?a=b=c", "?q=%00"]
METHODS = ["GET"] * 8 + ["POST"] * 4 + ["PUT", "DELETE", "HEAD", "OPTIONS", "PATCH", "get", "TRACE", "BREW", "G ET", "", "GET\t"]
VERSIONS = ["HTTP/1.1"] * 9 + ["HTTP/1.0", "HTTP/0.9", "HTTP/2.0", "HTTP/1.2", "HTTP/9.9", "HTTP/1", "HTTX/1.1", "", "http/1.1", "HTTP/1.1 "]
BODIES = ['{"title": "ab", "n": 3, "tags": ["a"], "kind": "a"}', '{"title": ""}', '{', "", "[]", "null", '{"count": 3, "name": "n"}', "count=3&name=x", "count=x&name=%zz", "a=1&a=2",
          '{"count": 1e400, "name": "n"}', '{"a": {"b": [1, 2, {"c": null}]}}', '{"title": "\u00e9\u00e9\u00e9\u00e9\u00e9\u00e9"}', "x" * 70000, '{"count": 3, "name": "n", "mail": "a@b.co"}',
          '{"count": 3, "name": "n", "mail": "nope"}', "\xff\xfe", "--b\r\nContent-Disposition: form-data; name=\"x\"\r\n\r\ny\r\n--b--\r\n"]
CTYPES = ["application/json", "application/json; charset=utf-8", "application/x-www-form-urlencoded", "text/plain", "multipart/form-data; boundary=b", "APPLICATION/JSON", "", "application/json;", "x/y", "application/xml"]
TOKENS = ["s3cret-token_1", "s3cret-token_", "s3cret-token_1 ", "S3CRET-TOKEN_1", "", "x", "s3cret-token_1\t", "s3cret-token_1s3cret-token_1"]


def clean(values):
    return [v for v in values if v.isascii() and not re.search(r"%(?![0-9a-fA-F]{2})", v) and "\x00" not in v and not re.search(r"%(?:00|ff|FF|c0|C0)", v)]   # %00, invalid UTF-8: reference 403, native 400 (KL-34)


def gen_request(rnd, bearer_app, wild=False):
    segs, queries, bodies, methods, versions = (SEGS, QUERIES, BODIES, METHODS, VERSIONS) if wild else (clean(SEGS), clean(QUERIES), clean(BODIES), METHODS[:16], ["HTTP/1.1"])
    path = rnd.choice(PATHS)
    path = re.sub(r":\w+", lambda m: rnd.choice(segs), path)
    if wild and rnd.random() < 0.08:
        path = rnd.choice(["//" + path.lstrip("/"), path + "/", "/./" + path.lstrip("/"), "/x/../" + path.lstrip("/"), path + "#frag", "http://127.0.0.1" + path, "*", "", path.upper(), path + "%2F"])
    target = path + (rnd.choice(queries) if rnd.random() < 0.5 else "")
    method, version = rnd.choice(methods), rnd.choice(versions)
    headers = []
    if not wild or rnd.random() < 0.93:
        headers.append(("Host", rnd.choice(["127.0.0.1:@PORT@", "127.0.0.1:@PORT@", "127.0.0.1:@PORT@", "localhost:@PORT@", "127.0.0.1", "a.example:1", "", "x" * 200, "[::1]:@PORT@", "127.0.0.1:@PORT@, evil"]) if wild else "127.0.0.1:@PORT@"))
    body = None
    if method in ("POST", "PUT", "PATCH", "DELETE", "") or rnd.random() < 0.08:
        body = rnd.choice(bodies).encode("utf-8", "surrogateescape") if (rnd.random() < 0.9 or not wild) else bytes(rnd.randrange(256) for _ in range(rnd.randint(0, 40)))
        if rnd.random() < 0.9:
            headers.append(("Content-Type", rnd.choice(CTYPES if wild else [c for c in CTYPES if "multipart" not in c])))
        r = rnd.random() if wild else rnd.choice([0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.95])
        n = len(body)
        if r < 0.78:
            headers.append(("Content-Length", str(n)))
        elif r < 0.84:
            headers.append(("Content-Length", str(n + rnd.randint(1, 50))))
        elif r < 0.88:
            headers.append(("Content-Length", str(max(0, n - rnd.randint(1, 10)))))
        elif r < 0.91:
            headers.append(("Content-Length", rnd.choice(["-1", "x", "", "1e3", "0x10", "+5", " 5", "99999999999999999999", "5, 5", "5,6"])))
        elif r < 0.94:
            headers.append(("Content-Length", str(n)))
            headers.append(("Content-Length", str(n + 1)))
        elif r < 0.97 and n:
            headers.append(("Transfer-Encoding", "chunked"))
            body = ("%x\r\n" % n).encode() + body + b"\r\n0\r\n\r\n"
        # else: no length at all
    if bearer_app and rnd.random() < 0.8:
        form = rnd.choice(["Bearer %s", "Bearer %s", "bearer %s", "Bearer  %s", "Basic %s", "%s", "Bearer%s", "BEARER %s"])
        headers.append(("Authorization", form % rnd.choice(TOKENS if wild else [t for t in TOKENS if t == t.strip()])))   # trailing blanks: native trims (RFC 9110 OWS), reference keeps them (KL-36)
    for name, vals in (("X-Forwarded-For", ["10.0.0.%d" % rnd.randint(1, 3), "%d.%d.%d.%d, %d.%d.%d.%d" % (1, 2, 3, 4, 5, 6, 7, 8), " , ", "x" * 100, "::1", ",".join("10.0.0.%d" % i for i in (1, 2, 3)), ""]),
                       ("X-User", ["ann", "bob", "", "a b", "é"]), ("Origin", ["http://friend.example", "http://evil.example", "null", "", "http://friend.example/"]),
                       ("Accept", ["application/json", "text/html", "*/*", "text/plain;q=0.5", ""]),
                       ("Cookie", ["yumiscript_sid=bogus", 'yumiscript_sid="q"', "a=b; yumiscript_sid=", "x", "yumiscript_sid=" + "z" * 600, "yumiscript_sid=a; yumiscript_sid=b"]),
                       ("X-Forwarded-Proto", ["https", "http", "x"]), ("If-None-Match", ["*", "x"]), ("Range", ["bytes=0-1", "x"])):
        vals = vals if wild else clean(vals)
        if rnd.random() < 0.18:
            headers.append((name, rnd.choice(vals)))
            if wild and rnd.random() < 0.15:
                headers.append((name, rnd.choice(vals)))
    rnd.shuffle(headers)
    lines = ["%s %s %s" % (method, target, version)]
    for k, v in headers:
        lines.append("%s: %s" % (k, v))
    if wild and rnd.random() < 0.05:
        lines.insert(rnd.randint(1, len(lines)), rnd.choice(["Bad Header", "NoColon", " continued: x", "\tfold", "X-A:\x00", ":empty", "X-Big: " + "v" * 70000, "X : sp", "X-Ok:" + "\xe9"]))
    head = "\r\n".join(lines) + ("\r\n\r\n" if (rnd.random() < 0.97 or not wild) else "\n\n")
    kind = "%s %s%s" % (method or "<empty>", path.split("?")[0][:30], " body" if body is not None else "")
    return head.encode("utf-8", "surrogateescape").replace(b"\xc3\xa9" * 0, b"") + (body or b""), kind


def cmd_web(args):
    import test_native_web as tw
    import test_native_web_tier2 as t2
    finds, ran = Findings(), 0
    apps = {"app1": tw.APP, "app2": t2.APP2}
    with tempfile.TemporaryDirectory(prefix="fw_", dir="/tmp") as work:
        built = {}
        for name, text in apps.items():
            src = Path(work) / (name + ".yus")
            src.write_text(text, encoding="utf-8")
            exe = Path(work) / (name + ".elf")
            c = run([args.compiler, "build", str(src), "-o", str(exe), "--profile=v3"], 180)
            if c[0] != 0:
                print("compile failed", name, dec(c[1] + c[2])[:300])
                return 1
            built[name] = (src, exe)
        total_requests = 0
        for seed in range(*args.seeds):
            rnd = random.Random(seed * 65537 + 11)
            name = "app2" if seed % 2 else "app1"
            src, exe = built[name]
            reqs = [gen_request(rnd, name == "app2", wild=(args.mode == "robust")) for _ in range(args.requests)]
            if args.mode == "robust":
                good = {"app1": b"GET / HTTP/1.1\r\nHost: 127.0.0.1:@PORT@\r\n\r\n", "app2": b"GET /free HTTP/1.1\r\nHost: 127.0.0.1:@PORT@\r\nAuthorization: Bearer s3cret-token_1\r\n\r\n"}[name]
                proc, port = start_server([str(exe)], dict(EMPTY_ENV), str(ROOT))
                try:
                    for i, (data, kind) in enumerate(reqs):
                        if proc.poll() is not None:
                            finds.add("robust-native-died", seed, "%s req#%d [%s]" % (name, i, kind), "alive", "server exited rc=%s" % proc.returncode)
                            break
                        a = raw_exchange(port, data)
                        total_requests += 1
                        first = data.split(b"\r\n")[0][:90].decode("latin-1")
                        if a[0] in ("timeout", "refused"):
                            finds.add("robust-" + str(a[0]), seed, "%s [%s] %s" % (name, kind, first), "answer or close", "%s %s" % (a[0], a[2][:100]))
                        elif isinstance(a[0], int) and a[0] >= 500 and a[0] != 505:
                            finds.add("robust-5xx", seed, "%s [%s] %s" % (name, kind, first), "4xx", "%s %s" % (a[0], a[2][:120]))
                        elif isinstance(a[0], str):
                            finds.add("robust-garbage-status", seed, "%s [%s] %s" % (name, kind, first), "HTTP status", a[0])
                        if i % 8 == 7:
                            g = raw_exchange(port, good)
                            if g[0] != 200:
                                finds.add("robust-not-serving-after", seed, "%s after req#%d [%s] %s" % (name, i, kind, first), "200", "%s %s" % (g[0], g[2][:100]))
                finally:
                    stop_server(proc)
                ran += 1
                continue
            out = {}
            for side, cmd, env in (("reference", [sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], dict(os.environ)), ("native", [str(exe)], dict(EMPTY_ENV))):
                proc, port = start_server(cmd, env, str(ROOT))
                answers = []
                try:
                    for data, kind in reqs:
                        if proc.poll() is not None:
                            answers.append(("DEAD", [], ""))
                            continue
                        answers.append(raw_exchange(port, data))
                finally:
                    alive = proc.poll() is None
                    stop_server(proc)
                out[side] = (answers, alive)
            if not out["native"][1]:
                finds.add("native-server-died", seed, name, "alive", "died during the sequence")
            if not out["reference"][1]:
                finds.add("reference-server-died", seed, name, "alive", "died during the sequence")
            for i, ((data, kind), r, n) in enumerate(zip(reqs, out["reference"][0], out["native"][0])):
                total_requests += 1
                r = (PHRASES.get(r[0], r[0]), r[1], r[2])
                if r != n:
                    why = "status %s/%s" % (r[0], n[0]) if r[0] != n[0] else ("headers" if r[1] != n[1] else "body")
                    first = data.split(b"\r\n")[0][:90].decode("latin-1")
                    detail_r = "%s %s %s" % (r[0], [h for h in r[1] if h not in n[1]][:4], r[2][:160])
                    detail_n = "%s %s %s" % (n[0], [h for h in n[1] if h not in r[1]][:4], n[2][:160])
                    finds.add("web-" + name + "-" + why, seed, "%s  [%s]  req#%d" % (first, kind, i), detail_r, detail_n,
                              "" if len(data) < 2000 else "(request %d bytes)" % len(data))
            ran += 1
    print("requests sent to each server: %d" % total_requests)
    return finds.report(ran)


# --------------------------------------------------------------------------------------------------------------- sqlite
SQL_VALUES = ["null", "0", "1", "-1", "2", "7", "4611686018427387904", "9223372036854775807", "-9223372036854775808", "9223372036854775808", "-9223372036854775809", "1180591620717411303424",
              "1.5", "-0.0", "0.1", 'float("1e300")', 'float("5e-324")', 'float("inf")', 'float("nan")', '""', '"a"', '"b"', '"\\u00e9"', '"x\\u0000y"', '"it\'s"', '"\\u0436\\u0436"',
              '"a" * 3000', "true", "false", "[1]", "{}", "(1, 2)", '"%"', '"_"', '" "', '"1"', '"1.0"', '"0x10"', '"\\n"', '"\\U0001f600"', "2 ** 53", "2 ** 53 + 1", "-(2 ** 62)", "1e-5" if False else "0.5"]
SQL_QUERIES = [
    "SELECT * FROM t ORDER BY id", "SELECT id, name FROM t WHERE name = ?", "SELECT * FROM t WHERE n > ? ORDER BY id", "SELECT * FROM t WHERE v < ? ORDER BY v, id",
    "SELECT count(*) AS c, sum(n) AS s, avg(v) AS a, min(name) AS lo, max(name) AS hi, total(v) AS tv FROM t", "SELECT typeof(n) AS tn, typeof(v) AS tv, typeof(name) AS tm, typeof(b) AS tb FROM t ORDER BY id",
    "SELECT quote(name) AS q, hex(name) AS h, length(name) AS l, upper(name) AS u FROM t ORDER BY id", "SELECT ? AS x", "SELECT ? AS x, typeof(?) AS ty", "SELECT name, count(*) AS c FROM t GROUP BY name ORDER BY name",
    "SELECT * FROM t WHERE name LIKE ? ORDER BY id", "SELECT * FROM t ORDER BY id LIMIT ?", "SELECT * FROM t ORDER BY id LIMIT 2 OFFSET ?", "SELECT n + ? AS r FROM t ORDER BY id", "SELECT n * ? AS r FROM t ORDER BY id",
    "SELECT cast(? AS INTEGER) AS i, cast(? AS REAL) AS f, cast(? AS TEXT) AS t", "SELECT 1 AS a, 2 AS a", "SELECT 9223372036854775807 + 1 AS o", "SELECT 1/0 AS z", "SELECT abs(-9223372036854775808) AS z",
    "SELECT x'00ff' AS blob", "SELECT zeroblob(3) AS z", "SELECT * FROM nope", "SELECT", "SELECT 1; SELECT 2", "SELECT 1 -- c", "SELECT '' AS e", "SELECT null AS nn",
    "SELECT json_extract('{\"a\": [1, 2]}', '$.a[1]') AS j", "SELECT 0.1 + 0.2 AS f", "SELECT 1e15 AS a, 1e16 AS b, 123456789012345678 AS c, 1.0 AS d, 100.0 AS e, 1e100 AS g",
    "SELECT round(2.5) AS r, round(-2.5) AS s", "SELECT * FROM t WHERE id IN (?, ?)", "SELECT ?, ?, ?", "SELECT replace(name, ?, 'z') AS r FROM t ORDER BY id",
    "SELECT * FROM sqlite_master", "PRAGMA user_version", "PRAGMA table_info(t)", "EXPLAIN SELECT 1", "VALUES (1), (2)"]
SQL_EXEC = [
    "INSERT INTO t (name, v, n) VALUES (?, ?, ?)", "INSERT INTO t (name) VALUES (?)", "INSERT OR REPLACE INTO t (name, n) VALUES (?, ?)", "INSERT INTO t (id, name) VALUES (?, 'fixed')", "UPDATE t SET n = n + ? WHERE id > 1",
    "UPDATE t SET name = ? WHERE id = 1", "UPDATE t SET v = ?", "DELETE FROM t WHERE n > ?", "DELETE FROM t", "DELETE FROM t WHERE id = ?", "INSERT INTO t (name) VALUES (?), (?)", "INSERT INTO t (name, n) SELECT name || ?, n FROM t",
    "CREATE TABLE IF NOT EXISTS u (a, b)", "INSERT INTO u VALUES (?, ?)", "DROP TABLE IF EXISTS u", "CREATE INDEX IF NOT EXISTS ix ON t (n)", "ALTER TABLE t ADD COLUMN extra", "CREATE TABLE t (x)", "INSERT INTO nope VALUES (1)",
    "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT s", "PRAGMA user_version = 3", "VACUUM", "ATTACH ':memory:' AS m", "SELECT ?", "INSERT INTO t (name) VALUES (?1)",
    "REPLACE INTO t (id, name) VALUES (?, 'r')", "WITH c AS (SELECT 1) INSERT INTO t (name) SELECT 'w' FROM c", "  -- hi\n INSERT INTO t (name) VALUES ('k')", "INSERT INTO t (name) VALUES ('a;b'); ", "", "   ", ";", "UPDATE t SET b = x'0102' WHERE id = 1"]


def sql_args(rnd, query):
    n = query.count("?") + (rnd.choice([0, 0, 0, 1, -1]) if rnd.random() < 0.15 else 0)
    n = max(0, n)
    r = rnd.random()
    if r < 0.04:
        return rnd.choice(['"x"', "5", "null", "[[1]]"])   # a map is the named-parameter form: refused natively by design
    if r < 0.08 and n:
        return "[" + ", ".join(rnd.choice(SQL_VALUES) for _ in range(n)) + "]"
    vals = [rnd.choice(SQL_VALUES) for _ in range(n)]
    return "[" + ", ".join(vals) + "]"


def gen_sqlite(rnd):
    stmts = ['db.execute(P, "DROP TABLE IF EXISTS t")', 'db.execute(P, "DROP TABLE IF EXISTS u")',
             'db.execute(P, "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, v REAL, n INTEGER, b BLOB)")']
    out = ["print(%s)" % stmts[2]]
    first = True
    plan = []
    for _ in range(rnd.randint(25, 45)):
        k = rnd.random()
        if k < 0.38:
            q = rnd.choice(SQL_QUERIES)
            plan.append('print(db.query(P, %s, %s))' % (lit(q), sql_args(rnd, q)) if rnd.random() < 0.9 else 'print(db.query(P, %s))' % lit(q))
        elif k < 0.75:
            q = rnd.choice(SQL_EXEC)
            plan.append('print(db.execute(P, %s, %s))' % (lit(q), sql_args(rnd, q)) if rnd.random() < 0.9 else 'print(db.execute(P, %s))' % lit(q))
        elif k < 0.9:
            items = []
            for _ in range(rnd.randint(0, 4)):
                q = rnd.choice(SQL_EXEC + SQL_QUERIES[:6])
                items.append("[%s, %s]" % (lit(q), sql_args(rnd, q)) if rnd.random() < 0.9 else "[%s]" % lit(q))
            plan.append("print(db.transaction(P, [%s]))" % ", ".join(items))
        elif k < 0.95:
            plan.append("print(db.query(P, %s, %s))" % (lit(rnd.choice(SQL_EXEC)), sql_args(rnd, "?")))
        else:
            plan.append("print(db.execute(P, %s, %s))" % (lit(rnd.choice(SQL_QUERIES)), sql_args(rnd, "?")))
    plan.append('print(db.query(P, "SELECT * FROM t ORDER BY id"))')
    plan.append('print(db.query(P, "SELECT count(*) AS c FROM t"))')
    return out + plan


def cmd_sqlite(args):
    import test_native_sqlite as ts
    helper, problem = ts.helper_dir()
    if problem:
        print("SKIPPED: " + problem)
        return 0
    finds, ran = Findings(), 0
    for seed in range(*args.seeds):
        rnd = random.Random(seed * 2654435761 % (2 ** 32) + 3)
        stmts = gen_sqlite(rnd)
        body = "".join('print("@%d")\ntry { %s } catch c { print("ERR " + str(c)) }\n' % (i, s.replace("\n", "\\n") if False else s) for i, s in enumerate(stmts))
        with tempfile.TemporaryDirectory(prefix="fs_", dir="/tmp") as work:
            work = Path(work)
            shutil.copy(helper / "yhp-sqlite", work / "yhp-sqlite")
            res = {}
            texts = {}
            for side in ("ref", "nat"):
                texts[side] = "import std.sqlite as db\nlet P = \"%s\"\n" % (work / (side + ".db")) + body
            (work / "ref.yus").write_text(texts["ref"], encoding="utf-8")
            (work / "nat.yus").write_text(texts["nat"], encoding="utf-8")
            ref = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(work / "ref.yus")], 60, cwd=str(work))
            c = run([args.compiler, "build", str(work / "nat.yus"), "-o", str(work / "nat.elf"), "--profile=v3"], 120)
            if c[0] != 0:
                finds.add("compile", seed, "(program)", "-", dec(c[1] + c[2])[:200])
                continue
            nat = run([str(work / "nat.elf")], 60, env=dict(EMPTY_ENV), cwd=str(work))   # the same working directory as the reference
            r = {"ref": ref, "compile": c, "native": nat}
            # the paths differ between the two sides: normalise them in the outputs
            for side, k in (("ref", "ref"), ("native", "native")):
                pass
            r["ref"] = (ref[0], ref[1].replace(str(work / "ref.db").encode(), b"DB"), ref[2].replace(str(work / "ref.db").encode(), b"DB"))
            r["native"] = (nat[0], nat[1].replace(str(work / "nat.db").encode(), b"DB"), nat[2].replace(str(work / "nat.db").encode(), b"DB"))
            if nat[0] == 0 and ref[0] == 0:
                pass
            compare_blocks(seed, stmts, r, finds)
            if args.keep and finds.total:
                shutil.copy(work / "ref.yus", Path(args.keep) / ("sqlite_%d.yus" % seed))
        ran += 1
    return finds.report(ran)


# ---------------------------------------------------------------------------------------------------------------- process
def pid_state(pid):
    try:
        with open("/proc/%d/stat" % pid) as handle:
            return handle.read().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError, IndexError):
        return None


def wait_gone(pid, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if pid_state(pid) in (None, "Z"):
            return True
        time.sleep(0.02)
    return False


def kill_quietly(pid):
    import signal
    try:
        os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


PROC_OPTION_VALUES = {
    "stdin": ['"pipe"', '"null"', '"inherit"', '"x"', "1", "null", "true"],
    "stdout": ['"pipe"', '"null"', '"inherit"', '"stderr"', '"x"', "1", "null"],
    "stderr": ['"pipe"', '"null"', '"inherit"', '"stdout"', '"x"', "[]", "null"],
    "env": ['{"A": "1"}', "{}", '{"A": 1}', '{"": "x"}', '{"A=B": "x"}', '{"A": "x\\u0000y"}', "[]", '"s"', "null", '{"PATH": "/bin:/usr/bin", "Z": "z"}'],
    "env_extra": ['{"B": "2"}', "{}", '{"B": null}', '{"B": [1]}', "5"],
    "cwd": ['"/tmp"', '"/"', '"/nonexistent_dir_x"', '"/etc/passwd"', '""', "5", "null", '"/tmp/"'],
    "die_with_parent": ["true", "false"],
}
PROC_ARGV = ['["/bin/true"]', '["/bin/false"]', '["/bin/echo", "hi", "\\u00e9"]', '["/bin/cat"]', '["/nonexistent_prog_x"]', '["/tmp"]', '["/etc/passwd"]', '[]', '[""]', '["/bin/echo", ""]',
             '["/bin/echo", "a\\u0000b"]', '["/bin/sh", "-c", "exit 7"]', '["/bin/sh", "-c", "echo out; echo err >&2; exit 3"]', '"/bin/true"', '[1]', '["/bin/echo", 1]', 'null', '["/bin/sh", "-c", "echo $A:$B:$Z:$PWD"]',
             '["/bin/sh", "-c", "kill -9 $$"]', '["/bin/sleep", "0"]', '["/bin/echo", "x" * 100000]']


def gen_proc_stmts(rnd):
    """std.process.run (the only process call the reference has): program lists, timeouts"""
    stmts = []
    for _ in range(rnd.randint(14, 24)):
        argv = rnd.choice(PROC_ARGV)
        t = rnd.choice(["", "", ", 5", ", 0.5", ", 0", ", -1", ", true", ', "5"', ", null", ", 121", ", 1"])
        if rnd.random() < 0.1:
            argv = '["/bin/sleep", "3"]'
            t = rnd.choice([", 1", ", 0.3"])
        stmts.append("print(process.run(%s%s))" % (argv, t))
    return stmts


def cmd_proc(args):
    finds, ran = Findings(), 0
    pair = Pair(args.compiler)
    # (1) differential: spawn option checking and the basic life cycle (die_with_parent is native-only, so it is only ever false/absent here: it is removed when "reference")
    for seed in range(*args.seeds):
        rnd = random.Random(seed * 977 + 1)
        stmts = gen_proc_stmts(rnd)
        text = "import std.process as process\n" + wrap(stmts).replace('catch c { print(\\"ERR \\" + str(c)) }', "")
        body = "import std.process as process\n"
        for i, st in enumerate(stmts):
            body += 'print("@%d")\ntry {\n %s\n} catch c { print("ERR " + str(c)) }\n' % (i, st)
        with tempfile.TemporaryDirectory(prefix="fp_", dir="/tmp") as work:
            res = pair.run(body, work)
            compare_blocks(seed, stmts, res, finds)
        ran += 1
    # (2) die_with_parent: the children die with the parent however it ends; children without the option survive
    sleep = shutil.which("sleep") or "/bin/sleep"
    import signal
    modes = ["exit", "error", "kill9", "term", "segv", "int"]
    rounds = args.pdeath_rounds
    for k in range(rounds):
        rnd = random.Random(k * 31 + 99)
        mode = modes[k % len(modes)]
        n = rnd.choice([1, 2, 5, 20])
        flags = [rnd.random() < 0.7 for _ in range(n)]
        lines = ["import std.process as process", "import std.time as time", "var hs = []"]
        for fl in flags:
            lines.append('hs = hs + [process.spawn(["%s", "60"], {"die_with_parent": %s, "stdin": "null", "stdout": "null", "stderr": "null"})]' % (sleep, "true" if fl else "false"))
        lines.append("for h in hs { print(process.pid(h)) }")
        lines.append('print("ready")')
        if mode == "exit":
            lines.append("print(0)")
        elif mode == "error":
            lines.append('print([1][5])')
        else:
            lines.append("time.sleep(30)")
        with tempfile.TemporaryDirectory(prefix="fp_", dir="/tmp") as work:
            src = Path(work) / "p.yus"
            src.write_text("\n".join(lines) + "\n")
            exe = Path(work) / "p.elf"
            c = run([args.compiler, "build", str(src), "-o", str(exe), "--profile=v3"], 120)
            if c[0] != 0:
                finds.add("compile", k, "pdeath " + mode, "-", dec(c[1] + c[2])[:200])
                continue
            # SIGINT / SIGQUIT back to their default action: a harness started in the background (`cmd &`) inherits them IGNORED, and a
            # program that starts with a signal ignored keeps it ignored (POSIX; CPython and Go do the same) - that is not what this test measures
            proc = subprocess.Popen([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=dict(EMPTY_ENV), cwd=str(work),
                                    preexec_fn=lambda: (signal.signal(signal.SIGINT, signal.SIG_DFL), signal.signal(signal.SIGQUIT, signal.SIG_DFL)))
            pids = []
            for _ in range(n):
                line = proc.stdout.readline()
                if not line.strip().isdigit():
                    break
                pids.append(int(line))
            ready = proc.stdout.readline().strip() == "ready"
            if len(pids) != n or not ready:
                finds.add("pdeath-setup", k, mode, "%d pids + ready" % n, "%r" % pids)
                proc.kill()
                continue
            if mode == "kill9":
                proc.send_signal(signal.SIGKILL)
            elif mode == "term":
                proc.send_signal(signal.SIGTERM)
            elif mode == "segv":
                proc.send_signal(signal.SIGSEGV)
            elif mode == "int":
                proc.send_signal(signal.SIGINT)
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                finds.add("pdeath-parent-hung", k, mode, "parent ends", "still running after 10 s")
                proc.kill()
                proc.wait()
            for fl, pid in zip(flags, pids):
                gone = wait_gone(pid, 4 if fl else 1)
                if fl and not gone:
                    finds.add("pdeath-child-survived", k, "mode=%s n=%d" % (mode, n), "child with die_with_parent gone", "pid %d alive (state %s)" % (pid, pid_state(pid)))
                if not fl and gone:
                    finds.add("pdeath-child-killed-without-option", k, "mode=%s n=%d" % (mode, n), "child survives", "gone")
                kill_quietly(pid)
        ran += 1
    # (3) the race: parent exits at once after spawning many children: none may be left
    for k in range(args.pdeath_races):
        n = 30
        lines = ["import std.process as process", "var hs = []"]
        lines.append("var i = 0\nwhile i < %d {\n hs = hs + [process.spawn([\"%s\", \"60\"], {\"die_with_parent\": true, \"stdin\": \"null\", \"stdout\": \"null\", \"stderr\": \"null\"})]\n i = i + 1\n}" % (n, sleep))
        lines.append("for h in hs { print(process.pid(h)) }")
        with tempfile.TemporaryDirectory(prefix="fp_", dir="/tmp") as work:
            src = Path(work) / "p.yus"
            src.write_text("\n".join(lines) + "\n")
            exe = Path(work) / "p.elf"
            c = run([args.compiler, "build", str(src), "-o", str(exe), "--profile=v3"], 120)
            if c[0] != 0:
                finds.add("compile", k, "pdeath race", "-", dec(c[1] + c[2])[:200])
                break
            done = run([str(exe)], 60, env=dict(EMPTY_ENV), cwd="/")
            pids = [int(x) for x in dec(done[1]).split() if x.isdigit()]
            survivors = [p for p in pids if not wait_gone(p, 4)]
            if len(pids) != n or survivors:
                finds.add("pdeath-race", k, "30 children, parent exits at once", "all gone", "%d pids, survivors %r" % (len(pids), survivors[:5]))
            for p in pids:
                kill_quietly(p)
        ran += 1
    return finds.report(ran)


# ------------------------------------------------------------------------------------------ http client against hostile servers
def gen_response(rnd):
    """(bytes to send, close_early_after) for one canned answer"""
    version = rnd.choice(["HTTP/1.1"] * 8 + ["HTTP/1.0", "HTTP/1.2", "HTTP/2", "HTTP/0.9", "http/1.1", "HTP/1.1", ""])
    status = rnd.choice([200, 200, 200, 201, 204, 301, 302, 304, 400, 404, 500, 503, 100, 101, 199, 99, 600, 999, 1000, 20, 0, -1, "abc", "2 0 0", ""])
    reason = rnd.choice(["OK", "", "Not Found", "x" * 300, "café", "a\tb", "OK\x00"])
    nl = "\r\n" if rnd.random() < 0.92 else "\n"
    head = ["%s %s %s" % (version, status, reason)]
    body = rnd.choice([b"", b"hello", b"x" * 5000, "café".encode(), b"\xff\xfe\xfd", b"a\x00b", bytes(rnd.randrange(256) for _ in range(rnd.randint(0, 64))), b"{\"a\": 1}", b"x" * 70000])
    framing = rnd.choice(["cl", "cl", "cl", "cl-short", "cl-long", "chunked", "chunked", "chunked-bad", "eof", "none", "cl-dup", "cl-bad", "te-cl", "te-odd"])
    headers = []
    if rnd.random() < 0.7:
        headers.append(("Content-Type", rnd.choice(["text/plain", "application/json", "text/html; charset=utf-8", "text/plain; charset=latin-1", "x", ""])))
    for _ in range(rnd.choice([0, 0, 1, 2, 5])):
        headers.append(rnd.choice([("X-A", "1"), ("X-A", "2"), ("x-a", "3"), ("Set-Cookie", "a=b"), ("Set-Cookie", "c=d"), ("X-Empty", ""), ("X-Sp", "  v  "), ("X-U", "café"), ("Location", "http://127.0.0.1:1/"),
                                   ("Connection", "close"), ("Connection", "keep-alive"), ("X-Long", "v" * 9000), ("Bad Name", "x"), ("X-Tab", "a\tb"), ("Content-Encoding", "gzip"), ("Content-Encoding", "identity"), ("Upgrade", "x")]))
    raw_body = body
    if framing == "cl":
        headers.append(("Content-Length", str(len(body))))
    elif framing == "cl-short":
        headers.append(("Content-Length", str(max(0, len(body) - rnd.randint(1, 5)))))
    elif framing == "cl-long":
        headers.append(("Content-Length", str(len(body) + rnd.randint(1, 100))))
    elif framing == "cl-dup":
        headers += [("Content-Length", str(len(body))), ("Content-Length", str(len(body) + 1 if rnd.random() < 0.5 else len(body)))]
    elif framing == "cl-bad":
        headers.append(("Content-Length", rnd.choice(["-1", "x", "", "1e2", "+5", " 5", "0x5", "99999999999999999999", "5 5", "5, 5"])))
    elif framing in ("chunked", "chunked-bad", "te-cl", "te-odd"):
        headers.append(("Transfer-Encoding", "chunked" if framing != "te-odd" else rnd.choice(["Chunked", "chunked, gzip", "gzip, chunked", "identity", "x"])))
        if framing == "te-cl":
            headers.append(("Content-Length", str(len(body))))
        parts = []
        i = 0
        while i < len(body):
            n = rnd.randint(1, 3000)
            chunk = body[i:i + n]
            size = "%x" % len(chunk)
            if framing == "chunked-bad" and rnd.random() < 0.3:
                size = rnd.choice([size.upper(), size + ";ext=1", " " + size, size + " ", "0" + size, "-" + size, "zz", "", "ffffffffffffffffff", "1" + size])
            parts.append(size.encode() + b"\r\n" + chunk + (b"\r\n" if not (framing == "chunked-bad" and rnd.random() < 0.15) else b""))
            i += n
        term = b"0\r\n" + (b"X-Trailer: 1\r\n" if rnd.random() < 0.2 else b"") + b"\r\n"
        if framing == "chunked-bad" and rnd.random() < 0.3:
            term = rnd.choice([b"", b"0\r\n", b"0", b"0\r\n\r", b"0\n\n"])
        raw_body = b"".join(parts) + term
    wire = (nl.join(head + ["%s: %s" % h for h in headers]) + nl + nl).encode("utf-8", "surrogateescape") + raw_body
    if rnd.random() < 0.06:
        wire = wire[:rnd.randint(0, len(wire))]
    if rnd.random() < 0.04:
        wire = b"HTTP/1.1 100 Continue\r\n\r\n" + wire
    return wire


def cmd_http(args):
    import threading
    finds, ran = Findings(), 0
    pair = Pair(args.compiler)
    for seed in range(*args.seeds):
        rnd = random.Random(seed * 40503 + 17)
        n = args.requests
        answers = [gen_response(rnd) for _ in range(n)]
        methods = [rnd.choice(["GET", "GET", "GET", "HEAD", "POST", "DELETE"]) for _ in range(n)]
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(64)
        port = srv.getsockname()[1]
        stop = [False]

        def handle(conn):
            try:
                conn.settimeout(8)
                data = b""
                while b"\r\n\r\n" not in data and len(data) < 70000:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                line = data.split(b"\r\n")[0].split(b" ")
                m = re.match(rb"/r(\d+)", line[1] if len(line) > 1 else b"")
                if m and int(m.group(1)) < n:
                    conn.sendall(answers[int(m.group(1))])
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

        def loop():
            while not stop[0]:
                try:
                    c, _ = srv.accept()
                except OSError:
                    return
                threading.Thread(target=handle, args=(c,), daemon=True).start()

        threading.Thread(target=loop, daemon=True).start()
        stmts = []
        for i in range(n):
            stmts.append('try { let r = http.request("%s", "http://127.0.0.1:%d/r%d", null, null, 3)\n print(r["status"], r["headers"], len(r["body"]), cut(r["body"])) } catch e { print("ERR " + str(e)) }' % (methods[i], port, i))
        text = 'import std.http as http\nimport std.string as string\nfn cut(s) {\n  if len(s) > 30 { return string.slice(s, 0, 30) }\n  return s\n}\n' + wrap(stmts)
        with tempfile.TemporaryDirectory(prefix="fh_", dir="/tmp") as work:
            res = pair.run(text, work)
            compare_blocks(seed, [s.replace("\n", " ") + "   <- wire: %r" % answers[i][:160] for i, s in enumerate(stmts)], res, finds)
        stop[0] = True
        srv.close()
        ran += 1
    return finds.report(ran)

# ---------------------------------------------------------------------------------------------------------- game (round 9)
GAME_HEADER = "import std.game as game\nimport std.collections as collections\n"
GAME_TITLES = ['"T"', '""', '"a<b>&\\"\'"', '"\\u2028 \\u00e9 \\u0436"', '"\\\\"', '"x" + "y"', "1", "null", "[1]", "true", '"\\n\\t\\r"']
GAME_SIZES = ["16", "15", "400", "640", "4096", "4097", "0", "-1", "100.0", "true", '"a"', "null", "2 ** 70", "300", "800"]
GAME_SCENES = ['"level"', '"b"', '""', '"a\\"b"', '"<s>&"', '"\\u00e9\\u0436"', '"\\\\"', '"\\n"', "1", "null", '"\\u2028"', '"x" + "y"']
GAME_ROLES = ['"player"', '"wall"', '"coin"', '"enemy"', '""', "1", "null", "[1]", "{1: 2}", "@{1}", "true", '"Player"']
GAME_NUMS = ["0", "1", "10", "20", "50", "100", "150", "10.5", "0.1", 'float("1e-7")', "100.25", "3.0", "-1", "-0.0", 'float("1e300")', "2 ** 70", "true", "null", '"1"',
             'float("inf")', 'float("nan")', "639", "640", "399", "400", 'float("5e-324")', "123456.789", "0.1 + 0.2", 'float("1e22")', "16", "31.5"]
GAME_COLORS = ['"#112233"', '"#aBcDeF"', '"#12345"', '"#1234567"', '"112233"', '"#gggggg"', '"#ABCDEF"', "1", "null", '"#00000g"', '"#\\u00e9\\u00e9\\u00e9\\u00e9\\u00e9\\u00e9"']
GAME_OK_COLORS = ['"#112233"', '"#aBcDeF"', '"#ABCDEF"', '"#000000"']
GAME_GOOD_NUMS = ["0", "1", "10", "20", "50", "100", "150", "10.5", "0.1", "100.25", "3.0", "31.5", "200", "250.75", "123.456"]


def valid_scenes(rnd, world="w"):
    """statements that give every scene one player and at least one coin (so that game.page renders)"""
    out = []
    small = ["5", "8", "10", "12.5", "20.25", "0.5", "3.0"]
    for scene in rnd.sample(GAME_SCENES[:8] + ['"s1"', '"s2"', '"s3"'], rnd.randint(1, 3)):
        out.append("game.sprite(%s, %s, \"player\", %s, %s, %s, %s, %s)" % (world, scene, rnd.choice(GAME_GOOD_NUMS), rnd.choice(GAME_GOOD_NUMS), rnd.choice(small), rnd.choice(small), rnd.choice(GAME_OK_COLORS)))
        for role in ["coin"] * rnd.randint(1, 3) + ["wall"] * rnd.randint(0, 2):
            out.append("game.sprite(%s, %s, \"%s\", %s, %s, %s, %s, %s)" % (world, scene, role, rnd.choice(GAME_GOOD_NUMS), rnd.choice(GAME_GOOD_NUMS), rnd.choice(small), rnd.choice(small), rnd.choice(GAME_OK_COLORS)))
    return out


def gen_game(rnd):
    stmts = ["var w = game.world(\"T\", 640, 400)\nvar v = game.world(\"V\")"]
    if rnd.random() < 0.7:
        stmts.append("try {\n" + "\n".join(valid_scenes(rnd)) + "\n print(\"built\") } catch c { print(\"ERR \" + str(c)) }")
        stmts.append("try { print(game.page(w)) } catch c { print(\"ERR \" + str(c)) }")
    for _ in range(rnd.randint(16, 30)):
        k = rnd.random()
        if k < 0.15:
            args = [rnd.choice(GAME_TITLES)]
            if rnd.random() < 0.8:
                args.append(rnd.choice(GAME_SIZES))
                if rnd.random() < 0.8:
                    args.append(rnd.choice(GAME_SIZES))
            stmts.append("try { w = game.world(%s)\n print(\"world\") } catch c { print(\"ERR \" + str(c)) }" % ", ".join(args))
        elif k < 0.55:
            stmts.append("try { game.sprite(%s, %s, %s, %s, %s, %s, %s, %s)\n print(\"ok\") } catch c { print(\"ERR \" + str(c)) }" % (
                rnd.choice(["w", "w", "w", "v", "1", "null"]), rnd.choice(GAME_SCENES), rnd.choice(GAME_ROLES), rnd.choice(GAME_NUMS), rnd.choice(GAME_NUMS),
                rnd.choice(GAME_NUMS), rnd.choice(GAME_NUMS), rnd.choice(GAME_COLORS)))
        elif k < 0.85:
            # a valid sprite: player / wall / coin inside the world
            role = rnd.choice(['"player"', '"wall"', '"coin"', '"coin"'])
            small = ["5", "8", "10", "12.5", "20.25", "0.5"]
            stmts.append("try { game.sprite(%s, %s, %s, %s, %s, %s, %s, %s)\n print(\"ok\") } catch c { print(\"ERR \" + str(c)) }" % (
                rnd.choice(["w", "w", "v"]), rnd.choice(GAME_SCENES[:8]), role, rnd.choice(GAME_GOOD_NUMS), rnd.choice(GAME_GOOD_NUMS),
                rnd.choice(small), rnd.choice(small), rnd.choice(GAME_OK_COLORS)))
        else:
            stmts.append("try { print(game.page(%s)) } catch c { print(\"ERR \" + str(c)) }" % rnd.choice(["w", "w", "w", "v", "1", "null"]))
    stmts.append("try { print(game.page(w)) } catch c { print(\"ERR \" + str(c)) }")
    return stmts


def cmd_game(args):
    finds, ran = Findings(), 0
    pair = Pair(args.compiler, extra_flags=(["--no-opt"] if args.no_opt else []))
    for seed in range(*args.seeds):
        rnd = random.Random(seed * 104729 + 7)
        stmts = gen_game(rnd)
        text = GAME_HEADER + wrap(stmts)
        with tempfile.TemporaryDirectory(prefix="ff_", dir="/tmp") as work:
            res = pair.run(text, work)
            before = finds.total
            compare_blocks(seed, stmts, res, finds)
            if finds.total != before and args.keep:
                shutil.copy(Path(work) / "p.yus", Path(args.keep) / ("game_%d.yus" % seed))
        ran += 1
    return finds.report(ran)


# ------------------------------------------------------------------------------------------------------- telegram (round 9)
TG_TEXTS = ["/start", "/start@test_bot", "/start@other_bot", "/START", "/Echo", "/echo a b  c", "/echo\ta", "/echo\nb", "/echo", "/count", "/count extra", "/reset",
            "/form", "Ann", "31", "", "x", "hello", "ORDER 42", "order x", "Order 7 and more", "boom", "once", "blocked", "/who", "/admin", "/combo", "/", "/ ", "/@", "/start@",
            " /start", "é ü 日本", "😀", "/echo 😀 é", "/unknown thing", "/sendfail", "sendfail", "a" * 5000, "/echo " + "w " * 300, " ", "<b>x</b> & y", "/count@test_bot", "/Count"]
TG_DATA = ["buy:1", "other", "", "buy:2", "x" * 70, "é"]


def tg_updates(rnd):
    sys.path.insert(0, str(ROOT))
    from yumiscript_core.telegram_sim import msg
    out, uid = [], 0
    for _ in range(rnd.randint(8, 30)):
        uid += rnd.choice([1, 1, 1, 1, 2, 5])
        chat = rnd.choice([5, 5, 5, 6, 7, 8, -20, 2 ** 40])
        kind = rnd.random()
        if kind < 0.8:
            extra = {}
            if rnd.random() < 0.12:
                extra["photo"] = [{"file_id": "p%d" % uid}]
                if rnd.random() < 0.5:
                    extra["caption"] = rnd.choice(["c", "", "é"])
            out.append(msg(uid, chat, rnd.choice(TG_TEXTS), user=rnd.choice([None, None, 5, 7, 3, 9]), chat_type=rnd.choice(["private", "private", "group", "supergroup"]), **extra))
        elif kind < 0.95:
            out.append({"update_id": uid, "callback_query": {"id": "c%d" % uid, "from": {"id": rnd.choice([5, 7])}, "data": rnd.choice(TG_DATA),
                                                            "message": {"message_id": 90 + uid, "chat": {"id": chat, "type": "private"}}}})
        else:
            out.append(rnd.choice([{"update_id": uid, "edited_message": {"message_id": 1, "chat": {"id": 5, "type": "private"}, "text": "edit"}},
                                   {"update_id": uid, "channel_post": {"message_id": 1, "chat": {"id": -100, "type": "channel"}, "text": "post"}},
                                   {"update_id": uid}]))
    return out


def tg_run(command, env, updates):
    from yumiscript_core.telegram_sim import simulator
    with simulator(updates, None, False) as (url, fake):
        environment = dict(env, TELEGRAM_API_URL=url, TEST_DB="")
        try:
            done = subprocess.run(command, capture_output=True, text=True, env=environment, timeout=120, cwd="/")
        except subprocess.TimeoutExpired:
            return {"code": "timeout", "out": "", "err": "", "calls": []}
        calls = [(m, d) for m, d, _ in fake.calls]
    out = POSITION.sub("", done.stdout.replace(url, "URL"))
    return {"code": done.returncode, "out": out, "err": done.stderr, "calls": calls}


def cmd_telegram(args):
    text = (ROOT / "tests" / "test_native_telegram.py").read_text(encoding="utf-8")
    program = text[text.index("PROGRAM = r'''") + len("PROGRAM = r'''"):]
    program = program[:program.index("\n'''")] + "\n"
    finds, ran = Findings(), 0
    with tempfile.TemporaryDirectory(prefix="fft_", dir="/tmp") as work:
        src = Path(work) / "bot.yus"
        src.write_text(program, encoding="utf-8")
        exe = Path(work) / "bot.elf"
        c = run([args.compiler, "build", str(src), "-o", str(exe), "--profile=v3"], 300)
        if c[0] != 0:
            print("compile failed:", dec(c[1] + c[2])[:300])
            return 1
        for seed in range(*args.seeds):
            rnd = random.Random(seed * 15485863 + 11)
            updates = tg_updates(rnd)
            ref = tg_run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], dict(os.environ), [dict(u) for u in updates])
            nat = tg_run([str(exe)], dict(EMPTY_ENV), [dict(u) for u in updates])
            ran += 1
            if ref["code"] == "timeout" or nat["code"] == "timeout":
                finds.add("timeout", seed, "(%d updates)" % len(updates), str(ref["code"]), str(nat["code"]))
                continue
            if ref["code"] != nat["code"]:
                finds.add("status", seed, "(%d updates)" % len(updates), "rc=%s %s" % (ref["code"], ref["err"][:150]), "rc=%s %s" % (nat["code"], nat["err"][:150]))
            ro, no = ref["out"].split("\n"), nat["out"].split("\n")
            if ro != no:
                i = next((k for k in range(min(len(ro), len(no))) if ro[k] != no[k]), min(len(ro), len(no)))
                finds.add("stdout", seed, "line %d" % i, "\n".join(ro[max(0, i - 1):i + 2]), "\n".join(no[max(0, i - 1):i + 2]))
            if ref["calls"] != nat["calls"]:
                i = next((k for k in range(min(len(ref["calls"]), len(nat["calls"]))) if ref["calls"][k] != nat["calls"][k]), min(len(ref["calls"]), len(nat["calls"])))
                finds.add("calls", seed, "call %d of %d/%d" % (i, len(ref["calls"]), len(nat["calls"])), str(ref["calls"][i:i + 1])[:300], str(nat["calls"][i:i + 1])[:300])
            if finds.total and args.keep:
                (Path(args.keep) / ("telegram_%d.json" % seed)).write_text(json.dumps(updates), encoding="utf-8")
    return finds.report(ran)


# ------------------------------------------------------------------------------------------------------------ ai (round 9)
AI_TEXTS = ["hi", "", "{\"ok\": true}", "[1, 2", "{\"a\": [1, 2.5, null]}", "caf\u00e9 \u0436 \U0001f600", "x" * 3000, "line1\nline2", "NaN", "{\"a\": NaN}", "  {\"a\": 1}  ", "\"s\"",
            "{\"a\": 1, \"a\": 2}", "[]", "null", "{}", "1e999", "\u2028", "\x00"]


def ai_json_answer(rnd):
    content = rnd.choice(AI_TEXTS + [None, 5, [1], {"a": 1}, True])
    shape = rnd.random()
    if shape < 0.55:
        body = {"choices": [{"message": {"content": content}}]}
    elif shape < 0.62:
        body = {"choices": []}
    elif shape < 0.68:
        body = {"choices": "x"}
    elif shape < 0.74:
        body = {"choices": [{"message": {}}]}
    elif shape < 0.80:
        body = {"choices": [{"text": "x"}]}
    elif shape < 0.84:
        body = {"choices": [{"message": {"content": content}}, {"message": {"content": "second"}}], "usage": {"n": 1}}
    elif shape < 0.88:
        body = [1, 2]
    elif shape < 0.92:
        body = {"error": {"message": "bad"}}
    else:
        body = {"choices": [{"message": {"content": content, "role": "assistant"}, "finish_reason": "stop"}], "id": "x", "extra": {"deep": [[[[1]]]]}}
    raw = json.dumps(body, ensure_ascii=rnd.random() < 0.5)
    if rnd.random() < 0.08:
        raw = rnd.choice(["", "not json", raw[:max(0, len(raw) - 3)], raw + " trailing", "\ufeff" + raw, "{" * 50, raw.replace("{", "{ ", 1)])
    return raw.encode("utf-8")


def ai_sse_answer(rnd):
    events = []
    for _ in range(rnd.randint(0, 6)):
        k = rnd.random()
        if k < 0.6:
            payload = {"choices": [{"delta": {"content": rnd.choice(["a", "b", "\u00e9", "", "x" * 50, "\n", "\U0001f600"])}}]}
            events.append("data: " + json.dumps(payload))
        elif k < 0.7:
            events.append("data: " + json.dumps(rnd.choice([{"choices": [{"delta": {}}]}, {"choices": []}, {"choices": [{"delta": {"content": None}}]}, {"choices": [{"delta": {"content": 5}}]},
                                                            {"choices": [{"finish_reason": "stop"}]}, {"x": 1}, [1], "s", None])))
        elif k < 0.78:
            events.append(rnd.choice(["data: not json", "data:", "data: {", ": ping", "event: message", "id: 1", "retry: 5", "data:{\"choices\":[{\"delta\":{\"content\":\"nosp\"}}]}"]))
        elif k < 0.85:
            events.append("data: " + json.dumps({"choices": [{"delta": {"content": "multi"}}]}) + "\ndata: more")
        else:
            events.append("data: [DONE]")
    sep = rnd.choice(["\n\n"] * 6 + ["\r\n\r\n", "\n", "\r\n\n"])
    text = sep.join(events)
    if rnd.random() < 0.8:
        text += sep + "data: [DONE]" + rnd.choice(["\n\n", "\n", "", "\r\n\r\n"])
    elif rnd.random() < 0.5:
        text += sep
    if rnd.random() < 0.05:
        text += "data: " + "z" * rnd.choice([70000, 200000]) + "\n\n"
    return text.encode("utf-8")


def ai_messages(rnd):
    return rnd.choice(['[]', '[{"role": "user", "content": "hi"}]', '[{"role": "user", "content": "caf\\u00e9 \\u0436 \\u2028"}, {"role": "assistant", "content": ""}]',
                       '[{"role": "system", "content": "s", "extra": [1, 2.5, null, true]}]', '[1]', '"text"', 'null', '[{"role": "user", "content": null}]',
                       '[{"content": "no role"}]', '[[]]', '{"a": 1}', '[{"role": "user", "content": "a\\"b\\\\c\\n\\t"}]', '[{"role": "user", "content": 5}]',
                       '[{"role": "user", "content": "x" * 5000}]', '[{"role": "user", "content": float("inf")}]', '[{"role": "user", "content": 2 ** 70}]',
                       '[{"role": "user", "content": 0.1 + 0.2}]', '[{"role": "user", "content": "\\u0000"}]', '(1, 2)', '@{1}'])


def cmd_ai(args):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    finds, ran = Findings(), 0
    for seed in range(*args.seeds):
        rnd = random.Random(seed * 32452843 + 5)
        count = rnd.randint(12, 24)
        plan = []
        for i in range(count):
            kind = rnd.choice(["chat", "chat", "structured", "structured", "stream", "stream", "stream"])
            if kind == "stream":
                status, body, ctype = rnd.choice([200] * 8 + [400, 500, 204]), ai_sse_answer(rnd), rnd.choice(["text/event-stream"] * 4 + ["text/plain", "application/json"])
            else:
                status, body, ctype = rnd.choice([200] * 9 + [400, 401, 429, 500, 503, 204, 302]), ai_json_answer(rnd), "application/json"
            plan.append({"kind": kind, "status": status, "body": body, "ctype": ctype, "model": rnd.choice(["m%d" % i] * 8 + ["m%d" % i + "\u00e9"]), "messages": ai_messages(rnd),
                         "token": rnd.choice(['"ready"', '""', '"a b"', '"t\\u00e9"', '"k" * 300']), "chunks": rnd.random() < 0.3})
        logs = {0: [], 1: []}
        phase = [0]

        class Provider(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                try:
                    raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                    try:
                        message = json.loads(raw)
                        model = message.get("model", "") if isinstance(message, dict) else ""
                    except ValueError:
                        message, model = None, ""
                    logs[phase[0]].append((self.path, raw.decode("utf-8", "replace"), self.headers.get("Authorization"), self.headers.get("Content-Type")))
                    index = next((i for i, p in enumerate(plan) if p["model"] == model), None)
                    if index is None:
                        self.send_error(404)
                        return
                    p = plan[index]
                    self.send_response(p["status"])
                    self.send_header("Content-Type", p["ctype"])
                    if p["status"] == 302:
                        self.send_header("Location", "/elsewhere")
                    if p["chunks"] and p["status"] != 204:
                        self.send_header("Transfer-Encoding", "chunked")
                        self.end_headers()
                        data = p["body"]
                        for j in range(0, len(data), 7):
                            piece = data[j:j + 7]
                            self.wfile.write(b"%x\r\n" % len(piece) + piece + b"\r\n")
                        self.wfile.write(b"0\r\n\r\n")
                    else:
                        self.send_header("Content-Length", str(len(p["body"]) if p["status"] != 204 else 0))
                        self.end_headers()
                        if p["status"] != 204:
                            self.wfile.write(p["body"])
                except (BrokenPipeError, ConnectionError):
                    pass

            def log_message(self, fmt, *a):
                pass

        class QuietServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass

        server = QuietServer(("127.0.0.1", 0), Provider)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        port = server.server_address[1]
        stmts = []
        for p in plan:
            call = {"chat": "print(ai.chat(c, msgs))", "structured": "print(ai.structured(c, msgs))",
                    "stream": "var got = []\n ai.stream(c, msgs, fn(t) => collect(got, t))\n print(got)"}[p["kind"]]
            model = json.dumps(p["model"])
            stmts.append('try { let c = ai.client("http://127.0.0.1:%d/v1", %s, %s)\n let msgs = %s\n %s } catch e { print("ERR " + str(e)) }' % (port, p["token"], model, p["messages"], call))
        header = ("import std.ai as ai\nimport std.collections as collections\nfn collect(got, t) { got.push(t) }\n")
        # lists are values: collect into a list_builder instead
        header = header.replace("fn collect(got, t) { got.push(t) }", "fn collect(got, t) { got.push(t) }")
        text = header + wrap([s.replace("var got = []", "var got = collections.list_builder()").replace("print(got)", "print(got.to_list())") for s in stmts])
        with tempfile.TemporaryDirectory(prefix="fai_", dir="/tmp") as work:
            src = Path(work) / "p.yus"
            src.write_text(text, encoding="utf-8")
            phase[0] = 0
            ref = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], 90, cwd=work)
            exe = Path(work) / "p.elf"
            c = run([args.compiler, "build", str(src), "-o", str(exe), "--profile=v3"], 120)
            nat = None
            if c[0] == 0:
                phase[0] = 1
                nat = run([str(exe)], 90, env=EMPTY_ENV, cwd="/")
            res = {"ref": ref, "compile": c, "native": nat}
            before = finds.total
            compare_blocks(seed, [s.replace("\n", " ") for s in stmts], res, finds)
            if nat is not None and logs[0] != logs[1]:
                i = next((k for k in range(min(len(logs[0]), len(logs[1]))) if logs[0][k] != logs[1][k]), min(len(logs[0]), len(logs[1])))
                finds.add("request", seed, "request %d of %d/%d" % (i, len(logs[0]), len(logs[1])), str(logs[0][i:i + 1])[:400], str(logs[1][i:i + 1])[:400])
            if finds.total != before and args.keep:
                shutil.copy(src, Path(args.keep) / ("ai_%d.yus" % seed))
        server.shutdown()
        server.server_close()
        ran += 1
    return finds.report(ran)



# ------------------------------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("area", choices=["values", "regex", "vm", "web", "sqlite", "proc", "http", "db", "hc", "pr", "game", "telegram", "ai", "web3"])
    ap.add_argument("--seeds", default="0:20")
    ap.add_argument("--compiler", default=YUMIC)
    ap.add_argument("--yumiscript-vm", default=YUMI_VM)
    ap.add_argument("--no-opt", action="store_true")
    ap.add_argument("--gc-stress", action="store_true", help="values: run the native binary with YUMI_GC_STRESS=3")
    ap.add_argument("--pdeath-rounds", type=int, default=12)
    ap.add_argument("--pdeath-races", type=int, default=3)
    ap.add_argument("--mode", choices=["semantic", "robust"], default="semantic", help="web: semantic = well-formed requests, reference vs native; robust = garbage, native invariants only")
    ap.add_argument("--requests", type=int, default=60, help="web: requests per seed")
    ap.add_argument("--rust-vm", action="store_true", help="regex: also run the module on the Rust VM")
    ap.add_argument("--yumiscript-vm-regex", action="store_true", help="regex: also run the module on the YumiScript VM")
    ap.add_argument("--texts", action="store_true", help="also compare the text of caught errors")
    ap.add_argument("--keep", default=None, help="directory: copy programs that diverge")
    args = ap.parse_args()
    TEXTS[0] = args.texts
    a, b = args.seeds.split(":")
    args.seeds = (int(a), int(b))
    if args.keep:
        Path(args.keep).mkdir(parents=True, exist_ok=True)
    # short aliases (db = sqlite, hc = http, pr = proc): handy when other jobs on a shared machine `pkill -f` by word
    fn = globals()["cmd_" + {"db": "sqlite", "hc": "http", "pr": "proc"}.get(args.area, args.area)]
    n = fn(args)
    sys.exit(1 if n else 0)


if __name__ == "__main__":
    main()
