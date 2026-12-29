#!/usr/bin/env python3
"""Round 8 (K/L): scenarios for the editor tools, repeatable.  Findings: docs/FINDINGS_KL.md (KL-47 ... KL-51).

    python3 scripts/kl_editor_checks.py lsp      --compiler YUMIC     LSP session over stdio against the Python reference (yumiscript.py lsp) and the YumiScript server
    python3 scripts/kl_editor_checks.py fmt      --compiler YUMIC     fmt: Python format_source against `yumiscript-edit fmt` over every tracked *.yus, idempotence
    python3 scripts/kl_editor_checks.py rename                          rename property: apply the server's rename edits, run before / after, compare the output
    python3 scripts/kl_editor_checks.py analyzers --compiler YUMIC    `yumiscript lint` against `yumic check --lint` on a list of one-mistake programs
    python3 scripts/kl_editor_checks.py debug    --compiler YUMIC     the debugger of the reference on a program with an import

YUMIC is a native build of selfhost/yumic.yus of this tree (`bootstrap/yumic-seed build selfhost/yumic.yus -o /tmp/yumic --profile=v3`).
Everything runs on loopback pipes in a temporary directory; nothing is written into the repository."""
import argparse
import json
import os
import random
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

UTIL = "fn double(x) {\n    return x * 2\n}\n\nfn greet(name) {\n    return \"hi \" + name\n}\n"
MAIN = ('import "util.yus" as util\nimport std.string as string\n\nfn compute(a, b) {\n    let total = util.double(a) + b\n    return total\n}\n\n'
        'let result = compute(1, 2)\nprint(result, util.greet("x"), string.upper("é"))\nprint(undefined_name)\n')


def build(compiler, source, out):
    done = subprocess.run([compiler, "build", str(ROOT / source), "-o", str(out), "--profile=v3"], capture_output=True, text=True)
    if done.returncode:
        sys.exit("build of %s failed: %s%s" % (source, done.stdout, done.stderr))
    return str(out)


def frame(obj):
    body = json.dumps(obj).encode()
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


class Client:
    def __init__(self, cmd, cwd):
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd)
        self.id = 0
        self.buf = b""

    def send(self, obj):
        self.p.stdin.write(frame(obj))
        self.p.stdin.flush()

    def read(self, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            if b"\r\n\r\n" in self.buf:
                head, rest = self.buf.split(b"\r\n\r\n", 1)
                n = int([line for line in head.split(b"\r\n") if line.lower().startswith(b"content-length")][0].split(b":")[1])
                if len(rest) >= n:
                    self.buf = rest[n:]
                    return json.loads(rest[:n])
            if select.select([self.p.stdout], [], [], 0.2)[0]:
                chunk = os.read(self.p.stdout.fileno(), 65536)
                if not chunk:
                    return None
                self.buf += chunk
        return "TIMEOUT"

    def request(self, method, params):
        self.id += 1
        self.send({"jsonrpc": "2.0", "id": self.id, "method": method, "params": params})
        while True:
            m = self.read()
            if m is None or m == "TIMEOUT" or m.get("id") == self.id:
                return m

    def notify(self, method, params):
        self.send({"jsonrpc": "2.0", "method": method, "params": params})


def cmd_lsp(args):
    work = Path(tempfile.mkdtemp(prefix="kl_lsp_"))
    (work / "util.yus").write_text(UTIL)
    (work / "main.yus").write_text(MAIN)
    server = build(args.compiler, "editors/lsp/yumiscript_lsp.yus", work / "yumiscript-lsp")
    uri = "file://" + str(work / "main.yus")
    for name, cmd in (("python reference: yumiscript.py lsp", [sys.executable, str(ROOT / "yumiscript.py"), "lsp"]), ("YumiScript server (native ELF)", [server])):
        print("=====", name)
        c = Client(cmd, str(work))
        r = c.request("initialize", {"processId": None, "rootUri": "file://" + str(work), "capabilities": {}})
        print("initialize ->", json.dumps(r.get("result", r))[:240])
        c.notify("initialized", {})
        c.notify("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": "yumiscript", "version": 1, "text": MAIN}})
        print("diagnostics ->", json.dumps(c.read())[:200])
        doc = {"textDocument": {"uri": uri}}
        for method, extra in (("completion", {"position": {"line": 4, "character": 10}}), ("definition", {"position": {"line": 8, "character": 15}}),
                              ("definition", {"position": {"line": 4, "character": 22}}), ("references", {"position": {"line": 3, "character": 5}, "context": {"includeDeclaration": True}}),
                              ("rename", {"position": {"line": 5, "character": 13}, "newName": "sum_total"}), ("formatting", {"options": {"tabSize": 4, "insertSpaces": True}}),
                              ("hover", {"position": {"line": 4, "character": 20}})):
            r = c.request("textDocument/" + method, {**doc, **extra})
            print("%-10s ->" % method, json.dumps(r)[:260])
        c.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": 2}, "contentChanges": [{"text": MAIN.replace("print(undefined_name)\n", "")}]})
        print("didChange  ->", json.dumps(c.read())[:160])
        print("shutdown   ->", c.request("shutdown", None))
        c.notify("exit", None)
        try:
            c.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            print("DID NOT EXIT")
            c.p.kill()
        print("exit code", c.p.returncode)
    shutil.rmtree(work, ignore_errors=True)


def cmd_fmt(args):
    from yumiscript_core.frontend import YumiScriptError
    from yumiscript_core.tooling import format_source
    edit = build(args.compiler, "selfhost/cli/edit.yus", Path(tempfile.mkdtemp(prefix="kl_fmt_")) / "yumiscript-edit")
    files = subprocess.run(["git", "ls-files", "*.yus"], capture_output=True, text=True, cwd=ROOT).stdout.split()
    stats = {"files": 0, "parse_error": 0, "would_change": 0, "not_idempotent": 0}
    out = {}
    for rel in files:
        path = ROOT / rel
        if not path.is_file():
            continue
        src = path.read_text(encoding="utf-8")
        stats["files"] += 1
        try:
            once = format_source(src)
            twice = format_source(once)
        except YumiScriptError:
            stats["parse_error"] += 1
            continue
        stats["not_idempotent"] += twice != once
        stats["would_change"] += once != src
        out[rel] = once
    print("python format_source:", stats)
    tmp = Path(tempfile.mkdtemp(prefix="kl_fmt_copies_"))
    copies = {}
    for rel in out:
        copies[rel] = tmp / rel.replace("/", "__")
        shutil.copy(ROOT / rel, copies[rel])
    names = [str(p) for p in copies.values()]
    for i in range(0, len(names), 40):
        subprocess.run([edit, "fmt"] + names[i:i + 40], capture_output=True, text=True)
    different = [rel for rel, p in copies.items() if p.read_text(encoding="utf-8") != out[rel]]
    print("yumiscript-edit fmt against python format_source: compared %d, different %d %s" % (len(copies), len(different), different[:8]))
    shutil.rmtree(tmp, ignore_errors=True)


def cmd_rename(args):
    from yumiscript_core import tooling_lsp
    random.seed(8)
    files = sorted(p for d in ("examples", "tests/fuzz/probes", "selfhost/vm/corpus") for p in (ROOT / d).rglob("*.yus"))

    def to_index(line, ch):
        n = 0
        for i, c in enumerate(line):
            if n >= ch:
                return i
            n += 2 if ord(c) > 0xFFFF else 1
        return len(line)

    def apply(text, edits):
        lines = text.split("\n")
        off = lambda pos: sum(len(x) + 1 for x in lines[:pos["line"]]) + to_index(lines[pos["line"]], pos["character"])
        for a, b, t in sorted(((off(e["range"]["start"]), off(e["range"]["end"]), e["newText"]) for e in edits), reverse=True):
            text = text[:a] + t + text[b:]
        return text

    def run(path):
        r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path)], capture_output=True, text=True, timeout=8, cwd=path.parent, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr.splitlines()[:1]

    stats = {"files": 0, "renames": 0, "refused": 0, "same": 0, "different": 0, "skipped": 0}
    bad = []
    for f in files:
        text = f.read_text(encoding="utf-8")
        if any(w in text for w in ("std.web", "std.http", "std.net", "input(", "std.telegram", "time.sleep")) or len(text) > 6000:
            stats["skipped"] += 1
            continue
        server = tooling_lsp.Server(lambda m: None)
        server.call("initialize", {})
        uri = "file://" + str(f)
        server.call("textDocument/didOpen", {"textDocument": {"uri": uri, "text": text, "version": 1}})
        doc = server.docs[uri]
        if doc.analysis.issues:
            stats["skipped"] += 1
            continue
        try:
            base = run(f)
        except subprocess.TimeoutExpired:
            stats["skipped"] += 1
            continue
        stats["files"] += 1
        syms = list(doc.analysis.symbols)
        random.shuffle(syms)
        for s in syms[:4]:
            ch = len(doc.lines[s.token.line - 1][:s.token.col - 1].encode("utf-16-le")) // 2
            try:
                res = server.call("textDocument/rename", {"textDocument": {"uri": uri}, "position": {"line": s.token.line - 1, "character": ch}, "newName": "zz_renamed_name"})
            except tooling_lsp.RpcError:
                stats["refused"] += 1
                continue
            if not res or "documentChanges" not in res:
                stats["refused"] += 1
                continue
            g = f.parent / ("_ren_" + f.name)
            g.write_text(apply(text, res["documentChanges"][0]["edits"]), encoding="utf-8")
            try:
                out = run(g)
            except subprocess.TimeoutExpired:
                out = (-9, "", [])
            finally:
                g.unlink()
            stats["renames"] += 1
            fix = lambda t: t.replace("zz_renamed_name", s.name).replace("_ren_" + f.name, f.name)
            if (out[0], fix(out[1]), [fix(x) for x in out[2]]) == base:
                stats["same"] += 1
            else:
                stats["different"] += 1
                bad.append((str(f.relative_to(ROOT)), s.name))
    print(stats)
    for b in bad[:15]:
        print("  OUTPUT CHANGED", b)


SNIPPETS = [
    'import "nope.yus" as nope\n', 'import std.nonexistent as ne\n', 'let x = 1\nx = 2\n', 'var unused = 5\n', 'fn f(a, b) { return a }\nf(1)\n', 'fn f(a) { return a }\nf(1, 2, 3)\n',
    'let y = missing + 1\n', 'fn dup() { return 1 }\nfn dup() { return 2 }\n', 'if true { let inner = 1 }\nprint(inner)\n', 'return 5\n', 'break\n', 'while true { continue }\n',
    'let z: int = "s"\n', 'class C(a: int) { fn m() { return self.a } }\nC(1).nothing()\n', 'print(1 +)\n', 'for i in range(3) { print(i) }\nprint(i)\n', 'let s = "abc"\ns[0] = "x"\n',
    'print(len(1, 2))\n', 'print(undefined_fn(3))\n', 'fn g() {\n    let q = 1\n    let q = 2\n}\n', 'let a = 1\nlet a = 2\n', 'fn h(p) {\n    let p = 2\n}\n',
    'import std.string as s\nimport std.string as s\n', 'let l = [1, 2\n', 'let t = "unterminated\n', 'fn k() { return 1 }\nk = 2\n', 'let m = {1: 2, 1: 3}\n',
    'class A(x: int) { }\nclass A(y: int) { }\n', 'enum E { a, a }\n', 'let n = 1 / 0\n', 'import std.string as s\nprint(s.nope("a"))\n', 'import std.string as s\nprint(s.upper())\n',
    'struct S(a: int)\nS(1, 2)\n', 'let f = fn(x) => x\nprint(f(1, 2))\n', 'fn dflt(a, b = 1, c) { return a }\n', 'try { print(1) } catch { }\n', 'throw\n', 'let x = 5\nlet x: str = "a"\n',
]


def cmd_analyzers(args):
    work = Path(tempfile.mkdtemp(prefix="kl_an_"))
    different = 0
    silent = []
    for i, s in enumerate(SNIPPETS):
        f = work / ("snip%d.yus" % i)
        f.write_text(s)
        a = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "lint", str(f)], capture_output=True, text=True)
        b = subprocess.run([args.compiler, "check", "--lint", str(f)], capture_output=True, text=True)
        if (a.returncode, a.stdout) != (b.returncode, b.stdout):
            different += 1
            print("DIFFERENT", repr(s[:50]), repr(a.stdout[:80]), repr(b.stdout[:80]))
        if not a.stdout.strip():
            silent.append(s.split("\n")[0][:50] if "\n" in s[:-1] else s.strip()[:50])
    print("snippets %d, different between the two analyzers: %d; no diagnostic at all for %d (they fail only when run)" % (len(SNIPPETS), different, len(silent)))
    shutil.rmtree(work, ignore_errors=True)


def cmd_debug(args):
    work = Path(tempfile.mkdtemp(prefix="kl_dbg_"))
    (work / "util.yus").write_text("fn twice(x) {\n    let y = x * 2\n    return y\n}\n")
    (work / "prog.yus").write_text('import "util.yus" as util\nlet items = [1, 2, 3]\nvar total = 0\nfor it in items {\n    total = total + util.twice(it)\n}\nprint("total", total)\n')
    script = "break 5\ncontinue\nprint total\nprint it\nprint nothing\nstep\nstep\nstep\nprint y\ncontinue\n"
    r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "debug", "prog.yus"], input=script, capture_output=True, text=True, cwd=work)
    print(r.stdout + r.stderr, "exit code", r.returncode)
    q = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "debug", "prog.yus"], input="quit\n", capture_output=True, text=True, cwd=work)
    print("quit: exit code", q.returncode)
    shutil.rmtree(work, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["lsp", "fmt", "rename", "analyzers", "debug"])
    ap.add_argument("--compiler")
    args = ap.parse_args()
    if args.what in ("lsp", "fmt", "analyzers") and not args.compiler:
        sys.exit("--compiler is required")
    {"lsp": cmd_lsp, "fmt": cmd_fmt, "rename": cmd_rename, "analyzers": cmd_analyzers, "debug": cmd_debug}[args.what](args)


if __name__ == "__main__":
    main()
