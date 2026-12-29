"""The language server written in YumiScript (editors/lsp): message logic on both implementations, and the framed session.

Run:  python3 -m unittest discover -s tests/editors -t tests/editors -p "test_lsp.py" -v      (from the repository root)

* CoreTests: lsp_core.yus is driven by tests/editors/lsp_driver.yus with scripted JSON-RPC messages; the Python reference
  and the native ELF (built by a compiler from this tree, YUMIC=path overrides) must print the same lines, and the lines must be
  the documented answers (initialize, diagnostics with UTF-16 columns, severities, import diagnostics for a path with
  a space, didChange / didClose, errors, shutdown / exit codes);
* SessionTests: yumiscript_lsp.yus speaks Content-Length framing on stdin / stdout (std.io.read_exact since G2 round 5): the real session runs on
  the Python reference and as a native ELF built by a compiler built from this tree (the bootstrap seed predates read_exact; YUMIC=path
  overrides); `yumiscript lsp` (yumiscript-edit) runs the same loop: tests/test_ypm_commands.py LspTests.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SERVER = ROOT / "editors" / "lsp" / "yumiscript_lsp.yus"
DRIVER = HERE / "lsp_driver.yus"
ENV = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}


def run(cmd, data=b"", cwd=None, timeout=120):
    p = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout, cwd=cwd, env=ENV)
    return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")


_TREE_COMPILER = []


def compiler():
    """YUMIC if set, else a compiler built from this tree by the bootstrap seed (the seed itself predates std.io.read_exact, which the framed session needs)"""
    if os.environ.get("YUMIC"):
        return os.environ["YUMIC"]
    if not _TREE_COMPILER:
        directory = tempfile.TemporaryDirectory(prefix="lsptree_")
        out = Path(directory.name) / "yumic"
        rc, so, se = run([str(ROOT / "bootstrap" / "yumic-seed"), "build", str(ROOT / "selfhost" / "yumic.yus"), "-o", str(out), "--profile=v3"], cwd=str(ROOT))
        assert rc == 0, so + se
        _TREE_COMPILER.extend([str(out), directory])
    return _TREE_COMPILER[0]


def req(id, method, params=None):
    return {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}


def note(method, params):
    return {"jsonrpc": "2.0", "method": method, "params": params}


def open_doc(uri, text, version=1):
    return note("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": "yumiscript", "version": version, "text": text}})


def utf16(line, index):
    return len(line[:index].encode("utf-16-le")) // 2


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="lsptest_")
        cls.dir = Path(cls.tmp.name)
        cls.exe = cls.dir / "driver.elf"
        rc, out, err = run([compiler(), "build", str(DRIVER), "-o", str(cls.exe), "--profile=v3"])
        assert rc == 0, out + err

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def drive(self, messages, name="m"):
        """-> list of outputs (parsed JSON, or 'exit=N'); asserts that reference and native print the same"""
        path = self.dir / (name + ".jsonl")
        path.write_text("\n".join(json.dumps(m) if isinstance(m, dict) else m for m in messages) + "\n", encoding="utf-8")
        rc, ref, err = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(DRIVER), "--", str(path)], cwd=str(self.dir))
        self.assertEqual(rc, 0, err)
        nrc, nat, nerr = run([str(self.exe), str(path)], cwd=str(self.dir))
        self.assertEqual(nrc, 0, nerr)
        self.assertEqual(nat, ref, "native and reference differ")
        return [line if line.startswith("exit=") else json.loads(line) for line in ref.split("\n") if line]


class CoreTests(Base):
    def test_initialize(self):
        out = self.drive([req(7, "initialize", {"processId": None})])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["id"], 7)
        caps = out[0]["result"]["capabilities"]
        self.assertEqual(caps["textDocumentSync"], {"openClose": True, "change": 1})
        self.assertEqual(caps["positionEncoding"], "utf-16")

    def test_diagnostics_with_utf16_columns(self):
        text = 'let s = "\U0001F600"; let s = 1\nlet ok = 2\n'
        out = self.drive([open_doc("file:///tmp/none.yus", text, 4)])
        self.assertEqual(len(out), 1)
        params = out[0]["params"]
        self.assertEqual((out[0]["method"], params["uri"], params["version"]), ("textDocument/publishDiagnostics", "file:///tmp/none.yus", 4))
        (d,) = params["diagnostics"]
        first = text.split("\n")[0]
        col = first.rindex("s")        # the redeclared name
        self.assertEqual(d["range"]["start"], {"line": 0, "character": utf16(first, col)})
        self.assertEqual(d["range"]["end"], {"line": 0, "character": utf16(first, col) + 1})
        self.assertEqual((d["code"], d["severity"], d["source"]), ("E101", 1, "yumiscript"))
        self.assertIn("duplicate declaration", d["message"])

    def test_error_and_warning_severities(self):
        out = self.drive([open_doc("untitled:Untitled-1", "let x = 1   \nlet = 3\n")])
        got = sorted((d["code"], d["severity"], d["range"]["start"]["line"], d["range"]["start"]["character"])
                     for d in out[0]["params"]["diagnostics"])
        self.assertEqual(got, [("E001", 1, 1, 4), ("W301", 2, 0, 9)])

    def test_clean_document_has_no_diagnostics_and_change_replaces_the_text(self):
        uri = "file:///tmp/c.yus"
        out = self.drive([open_doc(uri, "let x = 1\nlet x = 2\n"),
                          note("textDocument/didChange", {"textDocument": {"uri": uri, "version": 2},
                                                          "contentChanges": [{"text": "let a = 1\n"}, {"text": "let y = 2\n"}]}),
                          note("textDocument/didClose", {"textDocument": {"uri": uri}})])
        self.assertEqual([len(o["params"]["diagnostics"]) for o in out], [1, 0, 0])
        self.assertEqual(out[1]["params"]["version"], 2)
        self.assertIsNone(out[2]["params"]["version"])

    def test_imports_are_resolved_relative_to_the_file_even_when_the_path_has_a_space(self):
        d = self.dir / "a b"
        d.mkdir(exist_ok=True)
        (d / "lib.yus").write_text("fn f() { return 1 }\n", encoding="utf-8")
        good = d / "main.yus"
        good.write_text('import "lib.yus" as lib\nprint(lib.f())\n', encoding="utf-8")
        bad = d / "bad.yus"
        bad.write_text('import "missing.yus" as m\nprint(m.f())\n', encoding="utf-8")
        uri = lambda p: "file://" + quote(str(p))
        out = self.drive([open_doc(uri(good), good.read_text()), open_doc(uri(bad), bad.read_text())])
        self.assertEqual(out[0]["params"]["diagnostics"], [])
        codes = [x["code"] for x in out[1]["params"]["diagnostics"]]
        self.assertEqual(codes, ["E210"])

    def test_errors_of_the_protocol(self):
        out = self.drive([req(1, "no/such"), note("$/cancelRequest", {"id": 1}), "{not json", '[1, 2]', '{"jsonrpc":"2.0","id":5,"result":null}',
                          '{"id": 9}'])
        self.assertEqual(out[0]["error"]["code"], -32601)
        self.assertEqual(out[0]["id"], 1)
        self.assertEqual((out[1]["error"]["code"], out[1]["id"]), (-32700, None))
        self.assertEqual((out[2]["error"]["code"], out[2]["id"]), (-32600, 9))
        self.assertEqual(len(out), 3)

    def test_shutdown_and_exit_codes(self):
        out = self.drive([req(1, "shutdown"), req(2, "initialize"), open_doc("file:///x.yus", "let a = 1\n"), note("exit", {})], "down")
        self.assertEqual(out[0], {"jsonrpc": "2.0", "id": 1, "result": None})
        self.assertEqual(out[1]["error"]["code"], -32600)
        self.assertEqual(out[2], "exit=0")
        self.assertEqual(self.drive([note("exit", {})], "nodown"), ["exit=1"])


class SessionTests(Base):
    MESSAGES = [req(1, "initialize", {}), note("initialized", {}),
                open_doc("file:///tmp/s.yus", 'let x = "é"\nlet x = 2\n'),
                note("textDocument/didChange", {"textDocument": {"uri": "file:///tmp/s.yus", "version": 2}, "contentChanges": [{"text": "let y = 1\n"}]}),
                req(2, "shutdown"), note("exit", {})]

    @staticmethod
    def framed(messages):
        data = b""
        for m in messages:
            body = json.dumps(m, ensure_ascii=False).encode("utf-8")
            data += b"Content-Length: %d\r\n\r\n" % len(body) + body
        return data

    @staticmethod
    def unframe(data):
        out = []
        while data:
            head, _, rest = data.partition(b"\r\n\r\n")
            n = int(re.search(rb"Content-Length: (\d+)", head).group(1))
            out.append(json.loads(rest[:n].decode("utf-8")))
            data = rest[n:]
        return out

    def check_session(self, rc, out, err):
        self.assertEqual((rc, err), (0, ""))
        got = self.unframe(out.encode("utf-8"))
        self.assertEqual([m.get("id", m.get("method")) for m in got],
                         [1, "textDocument/publishDiagnostics", "textDocument/publishDiagnostics", 2])
        self.assertEqual(len(got[1]["params"]["diagnostics"]), 1)
        self.assertEqual(got[1]["params"]["diagnostics"][0]["range"]["start"], {"line": 1, "character": 4})
        self.assertEqual(got[2]["params"]["diagnostics"], [])

    def test_reference_session(self):
        cmd = [sys.executable, str(ROOT / "yumiscript.py"), "run", str(SERVER)]
        rc, out, err = run(cmd, self.framed(self.MESSAGES), cwd=str(self.dir))
        self.check_session(rc, out, err)

    def test_native_session(self):
        exe = self.dir / "server.elf"
        rc, out, err = run([compiler(), "build", str(SERVER), "-o", str(exe), "--profile=v3"])
        self.assertEqual(rc, 0, out + err)
        rc, out, err = run([str(exe)], self.framed(self.MESSAGES), cwd=str(self.dir))
        self.check_session(rc, out, err)

    def test_read_line_at_the_end_of_input_agrees_kl21(self):
        """KL-21: the reference and the native code both raise "std.io.read_line: EOF when reading a line" (tests/test_native_stdio.py covers the VM too)."""
        src = self.dir / "eof.yus"
        src.write_text('import std.io as io\ntry { print(io.read_line()) } catch e { print(e) }\n', encoding="utf-8")
        rc, ref, err = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], cwd=str(self.dir))
        exe = self.dir / "eof.elf"
        crc, cout, cerr = run([compiler(), "build", str(src), "-o", str(exe), "--profile=v3", "--absolute-paths"])
        self.assertEqual(crc, 0, cout + cerr)
        nrc, nat, nerr = run([str(exe)])
        self.assertEqual((rc, nrc), (0, 0))
        # full texts: both put the call site (the real path of eof.yus, line 2, column 13) in front
        self.assertEqual(ref.strip(), str(src.resolve()) + ":2:13: std.io.read_line: EOF when reading a line")
        self.assertEqual(nat, ref)


if __name__ == "__main__":
    unittest.main()
