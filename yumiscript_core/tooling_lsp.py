"""Small JSON-RPC language server. Uses only client-supplied open documents."""
import json
import re
from dataclasses import dataclass

from .frontend import KEYWORDS, YumiScriptError
from .tooling import BUILTINS, analyze, format_source

MAX_MESSAGE = 8 * 1024 * 1024


def position(line, column, lines):
    prefix = lines[line - 1][:column - 1] if 0 < line <= len(lines) else ""
    return {"line": max(0, line-1), "character": len(prefix.encode("utf-16-le")) // 2}


def span(line, col, length, lines):
    return {"start": position(line, col, lines), "end": position(line, col+length, lines)}


@dataclass
class Document:
    text: str
    version: int
    uri: str

    def __post_init__(self):
        self.lines = self.text.split("\n")
        self.analysis = analyze(self.text, self.uri)

    def range_for(self, tok, name):
        return span(tok.line, tok.col, len(name), self.lines)

    def symbol(self, pos):
        line, offset = pos["line"], pos["character"]
        if not (0 <= line < len(self.lines)) or offset < 0:
            return None
        raw = self.lines[line].encode("utf-16-le")
        if offset * 2 > len(raw):
            return None
        try:
            col = 1 + len(raw[:offset*2].decode("utf-16-le"))
        except UnicodeDecodeError:
            return None
        return self.analysis.symbol_at(line+1, col)

    def diagnostics(self):
        return [{"range": span(i.line, i.col, i.length, self.lines),
                 "severity": 2 if i.warning else 1, "source": "yumiscript",
                 "code": i.code, "message": i.message} for i in self.analysis.issues]


CAPABILITIES = {
    "positionEncoding": "utf-16", "textDocumentSync": {"openClose": True, "change": 1},
    "completionProvider": {}, "definitionProvider": True, "referencesProvider": True,
    "renameProvider": True, "documentFormattingProvider": True
}


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Server:
    def __init__(self, emit):
        self.emit = emit
        self.docs = {}
        self.initialized = False
        self.stopping = False

    def change(self, uri, text, version):
        previous = self.docs.get(uri)
        if previous and version <= previous.version:
            return
        doc = Document(text, version, uri)
        self.docs[uri] = doc
        self.publish(uri, version, doc.diagnostics())

    def publish(self, uri, version, issues):
        self.emit({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics",
                   "params": {"uri": uri, "version": version, "diagnostics": issues}})

    def call(self, method, params):
        if method == "initialize":
            if self.initialized:
                raise RpcError(-32600, "already initialized")
            self.initialized = True
            return {"capabilities": CAPABILITIES, "serverInfo": {"name": "YumiScript"}}
        if not self.initialized:
            raise RpcError(-32002, "server not initialized")
        if self.stopping:
            raise RpcError(-32600, "server has shut down")
        if method == "shutdown":
            self.stopping = True
            return None
        if method in ("initialized", "$/cancelRequest", "$/setTrace"):
            return None
        td = params.get("textDocument", {})
        uri = td.get("uri")
        if method == "textDocument/didOpen":
            self.change(uri, td["text"], td["version"])
            return None
        if method == "textDocument/didChange":
            self.change(uri, params["contentChanges"][-1]["text"], td["version"])
            return None
        if method == "textDocument/didClose":
            closed = self.docs.pop(uri, None)
            if closed:
                self.publish(uri, closed.version, [])
            return None
        if not method.startswith("textDocument/"):
            raise RpcError(-32601, f"unknown method {method}")
        doc = self.docs.get(uri)
        if doc is None:
            raise RpcError(-32602, "document is not open")
        if method == "textDocument/formatting":
            formatted = format_source(doc.text)
            if formatted == doc.text:
                return []
            end = position(len(doc.lines), len(doc.lines[-1])+1, doc.lines)
            return [{"range": {"start": {"line": 0, "character": 0}, "end": end}, "newText": formatted}]
        if method == "textDocument/completion":
            names = BUILTINS | KEYWORDS | doc.analysis.top.names.keys()
            return [{"label": n} for n in sorted(names)]
        if method not in ("textDocument/definition", "textDocument/references", "textDocument/rename"):
            raise RpcError(-32601, f"unknown method {method}")
        sym = doc.symbol(params["position"])
        if not sym:
            return [] if method == "textDocument/references" else None
        if method == "textDocument/definition":
            return {"uri": uri, "range": doc.range_for(sym.token, sym.name)}
        usages = [sym.token, *sym.uses]
        if method == "textDocument/references":
            if not params.get("context", {}).get("includeDeclaration", True):
                usages = sym.uses
            return [{"uri": uri, "range": doc.range_for(t, sym.name)} for t in usages]
        name = params["newName"]
        if name == sym.name:
            return {"changes": {}}
        if not re.fullmatch(r"[^\W\d]\w*", name) or name in KEYWORDS | BUILTINS:
            raise RpcError(-32602, "expected a non-reserved YumiScript identifier")
        if not doc.analysis.rename_complete or doc.analysis.issues:
            raise RpcError(-32602, "rename requires a fully indexed valid document")
        if any(t.kind == "ID" and t.value == name for t in doc.analysis.tokens):
            raise RpcError(-32602, f"rename could capture existing name {name}")
        # Only same-document lexical names can be renamed safely. Globals
        # can be imported from other files without opening them in this server.
        if sym.parameter:
            raise RpcError(-32602, "renaming named parameters requires a project index")
        if doc.analysis.top.names.get(sym.name) is sym and not sym.name.startswith("_"):
            raise RpcError(-32602, "rename of public module exports requires a project index")
        edits = [{"range": doc.range_for(t, sym.name), "newText": name} for t in usages]
        return {"documentChanges": [{"textDocument": {"uri": uri, "version": doc.version}, "edits": edits}]}


def read_message(stream):
    headers = {}
    consumed = 0
    while True:
        line = stream.readline(4097)
        if line == b"" and not headers:
            return None
        consumed += len(line)
        if not line.endswith(b"\n") or consumed > 8192:
            raise ValueError("invalid LSP header")
        if not line.strip():
            break
        name, sep, value = line.partition(b":")
        if not sep or name.lower() in headers:
            raise ValueError("invalid LSP header field")
        headers[name.lower()] = value.strip()
    count = int(headers.get(b"content-length", b"-1"))
    if not 0 <= count <= MAX_MESSAGE:
        raise ValueError("invalid content length")
    data = stream.read(count)
    if len(data) != count:
        raise ValueError("truncated message")
    return json.loads(data)


def write_message(stream, body):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    stream.write(f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
    stream.flush()


def serve(reader, writer):
    server = Server(lambda msg: write_message(writer, msg))
    while True:
        try:
            msg = read_message(reader)
        except (ValueError, RecursionError):
            return 1
        if msg is None:
            return 0 if server.stopping else 1
        if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
            return 1
        if msg["method"] == "exit":
            return 0 if server.stopping else 1
        try:
            result = server.call(msg["method"], msg.get("params") or {})
            response = {"result": result}
        except (ValueError, KeyError, IndexError, TypeError, YumiScriptError, RecursionError, RpcError) as exc:
            response = {"error": {"code": exc.code if isinstance(exc, RpcError) else -32602, "message": str(exc)}}
        if "id" in msg:
            write_message(writer, {"jsonrpc": "2.0", "id": msg["id"], **response})
