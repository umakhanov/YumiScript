"""KL-47: textDocument/completion, definition, references, rename, formatting of the language server written in YumiScript (editors/lsp/lsp_core.yus)
against the reference server (yumiscript_core/tooling_lsp.py), on one corpus of scenarios.

Run:  python3 -m unittest discover -s tests/editors -t tests/editors -p "test_lsp_features.py" -v      (from the repository root)

How it works.  Every scenario is a document (the files of a small project: util.yus and main.yus with an import, plus snippets for scopes,
shadowing, parameters, lambdas, try / catch, templates, non-ASCII text, syntax errors, and real files of the repository) and a list of requests.
The same JSON-RPC messages go to the reference (python, through its own serve() loop with Content-Length framing) and to lsp_core.yus (the driver
tests/editors/lsp_driver.yus, a native ELF built by a compiler from this tree; YUMIC=path overrides, like in test_lsp.py); the answers must be
equal, request by request: result for result, error code for error code (the text of an error too, except where listed in MESSAGE_DIFFERS).
Position scans: definition and references at every UTF-16 position of the document (also inside a surrogate pair and past the end of a line),
rename at every identifier position with a fresh name, a taken name, a keyword and a builtin; completion at a few positions; formatting.
A second pass runs the driver on the Python reference VM for a subset and requires it to agree with the native ELF (as CoreTests does).

SKIP is not pass: a missing native compiler is an error of the test, not a skip.
Improvements over the reference (KL-49: members after `util.`, locals in completion, definition in another module) are NOT done here; the
tests in ImprovementTests are expected failures that record the gap (unittest.expectedFailure), they do not weaken the parity checks."""
import json
import os
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from test_lsp import compiler, run, DRIVER  # noqa: E402
from yumiscript_core import tooling_lsp  # noqa: E402

UTIL = "fn double(x) {\n    return x * 2\n}\n\nfn greet(name) {\n    return \"hi \" + name\n}\n\nlet LIMIT = 10\nlet _hidden = 3\n"
MAIN = ('import "util.yus" as util\nimport std.string as string\n\nfn compute(a, b) {\n    let total = util.double(a) + b\n    return total\n}\n\n'
        'let result = compute(1, 2)\nprint(result, util.greet("x"), string.upper("é"))\nprint(undefined_name)\n')
MAIN_CLEAN = MAIN.replace("print(undefined_name)\n", "")

SNIPPETS = {
    "scopes": "let g = 1\nfn f(g2, h) {\n    var x = g2 + h\n    if x > g {\n        let y = x\n        x = y + 1\n    }\n    for i in range(3) {\n        x = x + i\n    }\n    return x\n}\nprint(f(1, 2), g)\n",
    "shadow": "let a = 1\nfn f(a) {\n    let b = a\n    return b\n}\nfn g() {\n    let a = 2\n    return a\n}\nprint(a, f(a), g())\n",
    "private": "let _p = 1\nvar _q = 2\n_q = _p + _q\nprint(_q)\nfn _h() { return _p }\nprint(_h())\n",
    "lambda_try": "let k = 2\nlet add = fn(x) { return x + k }\ntry {\n    throw \"e\"\n} catch err {\n    print(err, k)\n}\nprint(add(1))\n",
    "template": "let name = \"w\"\nlet s = \"hello {name}\"\nprint(s, name)\n",
    "unicode": "let été = \"\U0001f600\"; let z = été\nprint(z, été)\nlet w = \"\U0001f600\U0001f600\" + z\n",
    "duplicate": "let a = 1\nlet a = 2\nprint(a)\n",
    "syntax_error": "let x = \nprint(x)\n",
    "unknown_name": "print(nope)\nlet q = 1\nprint(q)\n",
    "immutable": "let c = 1\nc = 2\nprint(c)\n",
    "imports": 'import "util.yus" as util\nimport std.json as json\nlet u = util.double(2)\nprint(json.encode(u), util)\n',
    "empty": "",
    "no_final_newline": "let a = 1\nprint(a)",
    "bad_indent": "fn f(x) {\nreturn x\n      }\n  let y = f(1)\n\n\nprint(y)\n\n\n",
    "crlf": "let a = 1\r\nprint(a)\r\n",
    "nested": "fn outer(a) {\n    fn inner(b) {\n        return a + b\n    }\n    return inner(a)\n}\nprint(outer(1))\n",
    "classes": "class Box {\n    fn show(self) { return 1 }\n}\nlet b = 1\nprint(b)\n",
}

# the text of the error differs only where the two servers take the text from different parsers (the Python parser's message against ours)
MESSAGE_DIFFERS = {"textDocument/formatting"}

NEW_NAMES = ["zz_new", "total", "b", "print", "let", "9bad", "a-b", ""]


def utf16_len(s):
    return len(s.encode("utf-16-le")) // 2


def positions(text, step=1):
    """every UTF-16 position of every line, one past the end of the line, a position past the end, one outside the document"""
    out = []
    lines = text.split("\n")
    for n, line in enumerate(lines):
        for c in range(0, utf16_len(line) + 2, step):
            out.append({"line": n, "character": c})
    out.append({"line": len(lines) + 1, "character": 0})
    out.append({"line": 0, "character": -1})
    return out


def frame(msg):
    body = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


def unframe(data):
    out = []
    while data:
        head, _, rest = data.partition(b"\r\n\r\n")
        n = int([h for h in head.split(b"\r\n") if h.lower().startswith(b"content-length")][0].split(b":")[1])
        out.append(json.loads(rest[:n].decode("utf-8")))
        data = rest[n:]
    return out


def reference_answers(messages):
    """the answers (by request id) of the reference server to the messages"""
    reader, writer = BytesIO(b"".join(frame(m) for m in messages)), BytesIO()
    tooling_lsp.serve(reader, writer)
    return {m["id"]: m for m in unframe(writer.getvalue()) if "id" in m}


def request_messages(uri, text, requests):
    """initialize, open, the requests (ids 1..n), shutdown, exit; requests: [(method, params-without-textDocument)]"""
    msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"processId": None}},
            {"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {"textDocument": {"uri": uri, "languageId": "yumiscript", "version": 1, "text": text}}}]
    for i, (method, params) in enumerate(requests, 1):
        msgs.append({"jsonrpc": "2.0", "id": i, "method": method, "params": {"textDocument": {"uri": uri}, **params}})
    msgs.append({"jsonrpc": "2.0", "id": 10 ** 6, "method": "shutdown"})
    msgs.append({"jsonrpc": "2.0", "method": "exit"})
    return msgs


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="lspfeat_")
        cls.dir = Path(cls.tmp.name)
        cls.exe = cls.dir / "driver.elf"
        rc, out, err = run([compiler(), "build", str(DRIVER), "-o", str(cls.exe), "--profile=v3"])
        assert rc == 0, out + err
        (cls.dir / "util.yus").write_text(UTIL, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def yumiscript_answers(self, messages, vm=False, name="m"):
        path = self.dir / (name + ".jsonl")
        path.write_text("\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n", encoding="utf-8")
        if vm:
            rc, out, err = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(DRIVER), "--", str(path)], cwd=str(self.dir), timeout=900)
        else:
            rc, out, err = run([str(self.exe), str(path)], cwd=str(self.dir), timeout=300)
        self.assertEqual(rc, 0, err)
        return {m["id"]: m for m in (json.loads(l) for l in out.split("\n") if l.startswith("{")) if "id" in m}

    def uri(self, name):
        return "file://" + str(self.dir / name)

    def compare(self, label, name, text, requests, vm=False):
        uri = self.uri(name)
        msgs = request_messages(uri, text, requests)
        ref = reference_answers(msgs)
        got = self.yumiscript_answers(msgs, vm=vm)
        bad = []
        for i, (method, params) in enumerate(requests, 1):
            r, g = ref.get(i), got.get(i)
            if r is None or g is None:
                bad.append((method, params, "missing", r, g))
            elif "error" in r or "error" in g:
                same = "error" in r and "error" in g and r["error"]["code"] == g["error"]["code"] and \
                    (method in MESSAGE_DIFFERS or r["error"]["message"] == g["error"]["message"])
                if not same:
                    bad.append((method, params, "error", r, g))
            elif r["result"] != g["result"]:
                bad.append((method, params, "result", r["result"], g["result"]))
        if bad:
            self.fail("%s: %d of %d requests differ from the reference, first: %s" % (label, len(bad), len(requests), json.dumps(bad[0], ensure_ascii=False)[:1200]))
        return len(requests)


CORPUS = {"main": MAIN, "main_clean": MAIN_CLEAN, "util": UTIL, **SNIPPETS}


def repo_files():
    out = {}
    for rel in ("examples/hello.yus", "examples/calculator.yus", "examples/grade.yus", "examples/model.yus"):
        p = ROOT / rel
        if p.is_file() and len(p.read_text(encoding="utf-8")) < 4000:
            out["repo:" + rel] = p.read_text(encoding="utf-8")
    return out


class PositionTests(Base):
    """definition and references at every position, completion and formatting, on every document of the corpus"""

    def test_definition_and_references_at_every_position(self):
        total = 0
        for name, text in {**CORPUS, **repo_files()}.items():
            reqs = []
            for pos in positions(text):
                reqs.append(("textDocument/definition", {"position": pos}))
                reqs.append(("textDocument/references", {"position": pos, "context": {"includeDeclaration": True}}))
                reqs.append(("textDocument/references", {"position": pos, "context": {"includeDeclaration": False}}))
                reqs.append(("textDocument/references", {"position": pos}))
            total += self.compare("positions in " + name, name.replace(":", "_").replace("/", "_") + ".yus", text, reqs)
        self.assertGreater(total, 1000)

    def test_completion(self):
        for name, text in CORPUS.items():
            reqs = [("textDocument/completion", {"position": p}) for p in (positions(text, 7)[:6])]
            self.compare("completion in " + name, name + ".yus", text, reqs)

    def test_formatting(self):
        for name, text in {**CORPUS, **repo_files()}.items():
            self.compare("formatting of " + name, name.replace(":", "_").replace("/", "_") + ".yus", text,
                         [("textDocument/formatting", {"options": {"tabSize": 4, "insertSpaces": True}})])

    def test_requests_on_a_document_that_is_not_open(self):
        msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 1, "method": "textDocument/definition", "params": {"textDocument": {"uri": "file:///none.yus"}, "position": {"line": 0, "character": 0}}},
                {"jsonrpc": "2.0", "id": 2, "method": "textDocument/formatting", "params": {"textDocument": {"uri": "file:///none.yus"}}}]
        ref, got = reference_answers(msgs), self.yumiscript_answers(msgs)
        for i in (1, 2):
            self.assertEqual(ref[i]["error"], got[i]["error"])
            self.assertEqual(got[i]["error"]["code"], -32602)

    def test_requests_follow_the_open_document_not_the_first_text(self):
        uri = self.uri("changing.yus")
        msgs = request_messages(uri, "let a = 1\nprint(a)\n", [("textDocument/references", {"position": {"line": 0, "character": 4}, "context": {"includeDeclaration": True}})])
        msgs.insert(2, {"jsonrpc": "2.0", "method": "textDocument/didChange", "params": {"textDocument": {"uri": uri, "version": 2}, "contentChanges": [{"text": "let a = 1\nprint(a)\nprint(a)\n"}]}})
        ref, got = reference_answers(msgs), self.yumiscript_answers(msgs)
        self.assertEqual(len(got[1]["result"]), 3)
        self.assertEqual(ref[1]["result"], got[1]["result"])
        closed = request_messages(uri, "let a = 1\n", [])
        closed.insert(2, {"jsonrpc": "2.0", "method": "textDocument/didClose", "params": {"textDocument": {"uri": uri}}})
        closed.insert(3, {"jsonrpc": "2.0", "id": 1, "method": "textDocument/definition", "params": {"textDocument": {"uri": uri}, "position": {"line": 0, "character": 4}}})
        self.assertEqual(self.yumiscript_answers(closed)[1]["error"]["code"], -32602)


class RenameTests(Base):
    def test_rename_at_every_identifier_position(self):
        total = 0
        for name, text in CORPUS.items():
            reqs = []
            for pos in positions(text):
                for new in NEW_NAMES:
                    reqs.append(("textDocument/rename", {"position": pos, "newName": new}))
            # a scan over all positions x all names is large: keep the identifier positions and their neighbours
            keep = [r for r in reqs if self._near_word(text, r[1]["position"])]
            total += self.compare("rename in " + name, name + ".yus", text, keep)
        self.assertGreater(total, 300)

    @staticmethod
    def _near_word(text, pos):
        lines = text.split("\n")
        if not 0 <= pos["line"] < len(lines):
            return pos["character"] == 0
        line = lines[pos["line"]]
        if pos["character"] < 0:
            return True
        idx = len(line.encode("utf-16-le")[:pos["character"] * 2].decode("utf-16-le", "ignore"))
        return 0 <= idx < len(line) and (line[idx].isalnum() or line[idx] == "_")

    def test_accepted_renames_are_valid_edits(self):
        """the answers are equal; at least one rename of a local name is accepted (the comparison above is not only about refusals)"""
        uri = self.uri("accept.yus")
        text = SNIPPETS["scopes"]
        reqs = [("textDocument/rename", {"position": {"line": 2, "character": 8}, "newName": "zz_new"})]
        msgs = request_messages(uri, text, reqs)
        got = self.yumiscript_answers(msgs)
        self.assertIn("result", got[1], got[1])
        edits = got[1]["result"]["documentChanges"][0]["edits"]
        self.assertGreaterEqual(len(edits), 3)
        self.assertEqual(reference_answers(msgs)[1]["result"], got[1]["result"])


class VmTests(Base):
    """the Python reference VM and the native ELF agree on the requests (as CoreTests does for the earlier messages), on a project document"""

    def test_vm_equals_native(self):
        uri = self.uri("main.yus")
        reqs = [("textDocument/definition", {"position": {"line": 8, "character": 15}}),
                ("textDocument/references", {"position": {"line": 3, "character": 5}, "context": {"includeDeclaration": True}}),
                ("textDocument/references", {"position": {"line": 5, "character": 12}, "context": {"includeDeclaration": False}}),
                ("textDocument/rename", {"position": {"line": 5, "character": 13}, "newName": "sum_total"}),
                ("textDocument/completion", {"position": {"line": 4, "character": 10}}),
                ("textDocument/formatting", {"options": {"tabSize": 4, "insertSpaces": True}})]
        msgs = request_messages(uri, MAIN_CLEAN, reqs)
        native, vm = self.yumiscript_answers(msgs), self.yumiscript_answers(msgs, vm=True, name="vm")
        self.assertEqual(native, vm)
        self.assertEqual(native, {i: {**native[i]} for i in native})
        ref = reference_answers(msgs)
        for i in range(1, len(reqs) + 1):
            self.assertEqual(ref[i].get("result"), native[i].get("result"), reqs[i - 1][0])


class ImprovementTests(Base):
    """KL-49: what the reference does not do either (so these are not parity checks); expected failures that record the gap"""

    @unittest.expectedFailure
    def test_definition_of_a_member_in_another_module(self):
        uri = self.uri("main.yus")
        msgs = request_messages(uri, MAIN_CLEAN, [("textDocument/definition", {"position": {"line": 4, "character": 22}})])
        self.assertIsNotNone(self.yumiscript_answers(msgs)[1]["result"])

    @unittest.expectedFailure
    def test_completion_has_local_names(self):
        uri = self.uri("main.yus")
        msgs = request_messages(uri, MAIN_CLEAN, [("textDocument/completion", {"position": {"line": 5, "character": 12}})])
        self.assertIn("total", [i["label"] for i in self.yumiscript_answers(msgs)[1]["result"]])


if __name__ == "__main__":
    unittest.main()
