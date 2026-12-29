"""Stage J: native std.ai (selfhost/std/ai.yus) against the Python reference (yumiscript_core/apps_ai.py), over a fake OpenAI-compatible provider on loopback.

Nothing leaves the machine and no real key exists: the provider is a raw-socket server in this process that answers canned bytes chosen by the `model` field of the
request body (JSON answers, error statuses, framing errors, server-sent events with every kind of oddity, size limits).  One scenario program is run by the reference
(`yumiscript run`) and by the native build (normal, and under GC stress); stdout and exit status must be identical (the reference prefixes run-time errors with
FILE:LINE:COL, which is removed), and the requests the provider saw (method, path, Host, Content-Type, Authorization, body) must be identical byte for byte.

Known differences, tested explicitly (docs/stages/j.md): bodies over 8 MiB (chat, structured); NaN in a response; a non-UTF-8 body;
the extra headers std.http writes.  NOT tested: the 30 s time-out (it would make the test 30 s long), https providers (needs the yhp-tls helper and a certificate: the
helper path is covered by tests/test_native_http.py), a real provider.

Run: python3 -m unittest discover -s tests/apps -p test_ai_native.py -v
"""
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import appsupport as A

ROOT = A.ROOT
POSITION = re.compile(r"[^\s:]+\.yus:\d+:\d+: ")
EMPTY = {"PATH": "/nonexistent"}


def strip_positions(text):
    return POSITION.sub("", text)


def ok_body(content):
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


def http(body, status=200, reason="OK", headers=None, content_type="application/json"):
    head = "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n" % (status, reason, content_type, len(body))
    for k, v in (headers or {}).items():
        head += "%s: %s\r\n" % (k, v)
    return head.encode() + b"\r\n" + body


def sse(raw, status=200):
    return ("HTTP/1.1 %d OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n" % status).encode() + raw


def event(content=None, **delta):
    d = dict(delta)
    if content is not None:
        d["content"] = content
    return b"data: " + json.dumps({"choices": [{"delta": d}]}).encode() + b"\n\n"


def reset(conn, request):
    conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    conn.close()


def chunked(parts, finish=True):
    out = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n"
    for p in parts:
        out += b"%x\r\n" % len(p) + p + b"\r\n"
    return out + (b"0\r\n\r\n" if finish else b"")


GOOD = ok_body("hello")
LINE = lambda n: b"data: " + json.dumps({"choices": [{"delta": {"content": "a" * (n - len(b'data: {"choices": [{"delta": {"content": ""}}]}\n'))}}]}).encode() + b"\n"

# model -> canned bytes (or a function(conn, request)); the kinds of calls made for each model are listed in RUNS
SCENARIOS = {
    "ok": http(GOOD),
    "unicode": http(ok_body("héllo 世 \U0001F600 \u0001 \\ \" /")),
    "empty_content": http(ok_body("")),
    "s503": http(b"{}", 503, "Unavailable"),
    "s301": http(b"moved", 301, "Moved", {"Location": "/elsewhere"}),
    "s404": http(b"nope", 404, "Not Found", content_type="text/plain"),
    "s204": b"HTTP/1.1 204 No Content\r\n\r\n",
    "s199": http(GOOD, 299, "Odd"),
    "badjson": http(b"{oops"),
    "emptybody": http(b""),
    "nochoices": http(b"{}"),
    "toplist": http(b"[]"),
    "emptychoices": http(b'{"choices": []}'),
    "choicesdict": http(b'{"choices": {"0": 1}}'),
    "choicesstr": http(b'{"choices": "abc"}'),
    "nomessage": http(b'{"choices": [{}]}'),
    "messagestr": http(b'{"choices": [{"message": "x"}]}'),
    "nocontent": http(b'{"choices": [{"message": {}}]}'),
    "nullcontent": http(b'{"choices": [{"message": {"content": null}}]}'),
    "numcontent": http(b'{"choices": [{"message": {"content": 5}}]}'),
    "listcontent": http(b'{"choices": [{"message": {"content": ["a"]}}]}'),
    "bom": http(b"\xef\xbb\xbf" + GOOD),
    "spaces": http(b" \n\t" + GOOD + b" \n"),
    "extra_fields": http(json.dumps({"id": "x", "usage": {"n": 1}, "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}]}).encode()),
    "chunked": chunked([GOOD[:10], GOOD[10:]]),
    "chunked_short": chunked([GOOD[:10]], finish=False),
    "short": b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % (len(GOOD) + 20) + GOOD,
    "closed_empty": b"",
    "rst": reset,
    "garbage": b"hello there\r\n\r\n",
    "bigbody": http(b'{"choices": [{"message": {"content": "' + b"a" * (4 * 1024 * 1024) + b'"}}]}'),
    "exact_limit": http(b'{"choices": [{"message": {"content": "' + b"a" * (4 * 1024 * 1024 - len(b'{"choices": [{"message": {"content": ""}}]}')) + b'"}}]}'),
    # structured
    "st_ok": http(ok_body('{"a": 1, "b": [1, 2.5, null, true], "c": {"d": "e"}}')),
    "st_list": http(ok_body("[1]")),
    "st_str": http(ok_body('"x"')),
    "st_bad": http(ok_body("not json")),
    "st_trunc": http(ok_body('{"a":')),
    "st_empty": http(ok_body("")),
    "st_trailing": http(ok_body('{"a": 1,}')),
    "st_extra": http(ok_body('{"a": 1} x')),
    # streams
    "t_ok": sse(event("Hel") + event("lo") + b"data: [DONE]\n\n"),
    "t_crlf": sse(b'data: {"choices":[{"delta":{"content":"a"}}]}\r\n\r\ndata: [DONE]\r\n\r\n'),
    "t_multi": sse(b'data: {"choices":[{"delta":\ndata: {"content":"x"}}]}\n\ndata: [DONE]\n\n'),
    "t_comments": sse(b": keepalive\nevent: message\nid: 1\nretry: 5\n" + event("c") + b": more\n\ndata: [DONE]\n\n"),
    "t_nodone": sse(event("a") + event("b")),
    "t_unterminated": sse(event("a") + b"data: [DONE]"),
    "t_unterminated2": sse(event("a") + b"data: [DONE]\n"),
    "t_nodelta": sse(event("a") + b'data: {"choices": [{}]}\n\n' + event("never")),
    "t_emptychoices": sse(b'data: {"choices": []}\n\n' + event("a") + b"data: [DONE]\n\n"),
    "t_nochunk": sse(event(role="assistant") + b'data: {"choices": [{"delta": {"content": null}}]}\n\n' + event("") + event("z") + b"data: [DONE]\n\n"),
    "t_numchunk": sse(event("a") + b'data: {"choices": [{"delta": {"content": 5}}]}\n\n'),
    "t_badjson": sse(event("a") + b"data: {oops\n\n"),
    "t_nochoices": sse(event("a") + b'data: {"x": 1}\n\n'),
    "t_listevent": sse(b"data: [1]\n\n"),
    "t_falsy_choices": sse(b'data: {"choices": 0}\n\ndata: {"choices": ""}\n\ndata: {"choices": null}\n\n' + event("a") + b"data: [DONE]\n\n"),
    "t_truthy_choices": sse(event("a") + b'data: {"choices": "abc"}\n\n'),
    "t_dictchoices": sse(b'data: {"choices": {"a": 1}}\n\n'),
    "t_deltastr": sse(b'data: {"choices": [{"delta": "x"}]}\n\n'),
    "t_done_nospace": sse(event("a") + b"data:[DONE]\n\n"),
    "t_spaces": sse(b'data:      {"choices":[{"delta":{"content":"s"}}]}\n\ndata: [DONE]\n\n'),
    "t_tab": sse(b'data:\t{"choices":[{"delta":{"content":"t"}}]}\n\ndata: [DONE]\n\n'),
    "t_blank_first": sse(b"\n\n\n" + event("a") + b"\n\ndata: [DONE]\n\n"),
    "t_after_done": sse(event("a") + b"data: [DONE]\n\n" + b"data: {oops\n\n"),
    "t_utf8": sse(event("héllo 世 \U0001F600") + b'data: {"choices":[{"delta":{"content":"\\u00e9\\ud83d\\ude00"}}]}\n\ndata: [DONE]\n\n'),
    "t_status500": sse(event("a"), 500),
    "t_longline": sse(b"data: " + b"x" * 70000 + b"\n\n"),
    "t_line_ok": sse(LINE(65535) + b"\ndata: [DONE]\n\n"),
    "t_line_edge": sse(LINE(65536) + b"\ndata: [DONE]\n\n"),
    "t_line_over": sse(LINE(65537) + b"\ndata: [DONE]\n\n"),
    "t_big": sse(event("abcdefghij" * 5) * 60000 + b"data: [DONE]\n\n"),
    "t_bytes_edge": sse((b"data: " + b"\xc3\xa9" * 30000 + b"\n") * 1),
    "t_data_no_blank": sse(event("a") + b'data: {"choices":[{"delta":{"content":"b"}}]}\n'),
    "t_boom": sse(event("boom") + event("after") + b"data: [DONE]\n\n"),
}
# the documented differences (EXPECTED_DIFFERENCES below)
SCENARIOS.update({
    "diff_nan": http(b'{"choices": [{"message": {"content": "x"}}], "n": NaN}'),
    "diff_500_badutf8": http(b"\xff\xfe", 500, "Oops"),
    "diff_over8": http(b'{"choices": [{"message": {"content": "' + b"a" * (9 * 1024 * 1024) + b'"}}]}'),
    "st_diff_nan": http(ok_body('{"a": NaN}')),
    "t_diff_badutf8": sse(event("a") + b": \xff\n" + b"data: [DONE]\n\n"),
    "t_diff_nan": sse(b'data: {"choices": [{"delta": {"content": "a"}}], "n": NaN}\n\ndata: [DONE]\n\n'),
})

# scenarios that move megabytes: skipped in the GC-stress run (AI_LIGHT=1), where every allocation is checked
HEAVY = {"bigbody", "exact_limit", "diff_over8", "t_big", "t_bytes_edge", "t_longline", "t_line_ok", "t_line_edge", "t_line_over"}

# (kind, model); kinds: c = chat, s = structured, t = stream
RUNS = []
for name in SCENARIOS:
    if name.startswith("t_"):
        RUNS.append(("t", name))
    elif name.startswith("st_"):
        RUNS += [("s", name), ("c", name)]
    else:
        RUNS += [("c", name), ("s", name), ("t", name)]


class Provider:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        self.seen = []
        self.lock = threading.Lock()
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.handle, args=(conn,), daemon=True).start()

    def handle(self, conn):
        try:
            conn.settimeout(10)
            data = b""
            while b"\r\n\r\n" not in data:
                more = conn.recv(65536)
                if not more:
                    return
                data += more
            head, _, rest = data.partition(b"\r\n\r\n")
            lines = head.split(b"\r\n")
            headers = {}
            for line in lines[1:]:
                name, _, value = line.partition(b":")
                headers[name.strip().lower().decode()] = value.strip().decode("latin-1")
            length = int(headers.get("content-length", "0"))
            while len(rest) < length:
                more = conn.recv(1 << 20)
                if not more:
                    break
                rest += more
            method, target, _ = lines[0].decode().split(" ", 2)
            body = rest.decode("utf-8", "replace")
            try:
                model = json.loads(rest)["model"]
            except Exception:
                model = None
            with self.lock:
                self.seen.append({"method": method, "target": target, "host": headers.get("host"), "type": headers.get("content-type"),
                                  "auth": headers.get("authorization"), "body": body if len(body) < 3000 else body[:200] + "...%d" % len(body)})
            answer = SCENARIOS.get(model, http(b"unknown model", 400, "Bad"))
            if callable(answer):
                answer(conn, rest)
            else:
                conn.sendall(answer)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self):
        self.sock.close()


def run_program(argv, env, stdin_text=None, timeout=900):
    return subprocess.run(argv, capture_output=True, text=True, env=env, cwd=ROOT, timeout=timeout, input=stdin_text)


def runs_program():
    """The YumiScript program: for every (kind, model) one call, printing the result or the caught error."""
    lines = ['import std.ai as ai', 'import std.system as system', 'let base = system.getenv("AI_BASE", "")', 'var chunks = []', 'var seen = 0',
             'fn add(t) {', '    seen = seen + 1', '    if seen <= 200 { chunks = append(chunks, t) }', '}', 'fn boom(t) { if t == "boom" { throw "callback says " + t } }',
             'fn clip(v) {', '    let s = str(v)', '    if len(s) > 160 { return substr(s) }', '    return s', '}',
             'fn substr(s) { return str(len(s)) + ":" + s[0] + s[1] + s[2] + s[3] + s[4] + s[5] + s[6] + s[7] + "..." }',
             'fn chat(model) {', '    try { print("chat", model, "=>", clip(ai.chat(ai.client(base + "/v1", "", model), [{"role": "user", "content": "hi"}]))) } catch e { print("chat", model, "ERR", e) }', '}',
             'fn structured(model) {', '    try { print("structured", model, "=>", clip(ai.structured(ai.client(base + "/v1", "", model), []))) } catch e { print("structured", model, "ERR", e) }', '}',
             'fn stream(model) {', '    chunks = []', '    seen = 0', '    var f = add',
             '    if model == "t_boom" { f = fn(t) => boom(t) }',
             '    try { ai.stream(ai.client(base + "/v1", "", model), [], f); print("stream", model, "=> done", seen, clip(chunks)) } catch e { print("stream", model, "ERR", e, "after", seen, clip(chunks)) }', '}']
    lines.append('let light = system.getenv("AI_LIGHT", "") != ""')
    for kind, model in RUNS:
        call = '%s("%s")' % ({"c": "chat", "s": "structured", "t": "stream"}[kind], model)
        lines.append(("if not light { %s }" % call) if model in HEAVY else call)
    lines += [
        # request building: what the provider is sent
        'fn say(label, f) {', '    try { print(label, "=>", clip(f())) } catch e { print(label, "ERR", e) }', '}',
        'let ok = ai.client(base + "/v1", "tok-1", "ok")',
        'say("req_plain", fn() => ai.chat(ok, []))',
        'say("req_text", fn() => ai.chat(ok, [{"role": "user", "content": "h\\u00e9llo \\u4e16 \\U0001F600 \\u0001 \\u007f \\\\ \\" / \\n\\t"}]))',
        'say("req_values", fn() => ai.chat(ok, [1, 2.5, null, true, false, (1, 2), {"k": [], "z": {}}, {1: 2, 2.5: 3, true: 4, null: 5}, 10 ** 30, -7]))',
        'say("req_floats", fn() => ai.chat(ok, [float("1e16"), float("1e-05"), 0.1, 100.0, float("1.5e300"), float("-0.0")]))',
        'say("req_nan", fn() => ai.chat(ok, [float("nan")]))',
        'say("req_inf", fn() => ai.chat(ok, [float("-inf")]))',
        'say("req_set", fn() => ai.chat(ok, [@{1}]))',
        'say("req_fn", fn() => ai.chat(ok, [fn() => 1]))',
        'say("req_badkey", fn() => ai.chat(ok, [{(1, 2): 1}]))',
        'say("req_notlist", fn() => ai.chat(ok, "x"))',
        'say("req_tuple", fn() => ai.chat(ok, (1, 2)))',
        'say("req_noclient", fn() => ai.chat(5, []))',
        'let light2 = system.getenv("AI_LIGHT", "") != ""',
        'fn if_heavy(make) {', '    if light2 { return "skipped" }', '    return ai.chat(ok, [make()])', '}',
        'fn big() {', '    var s = "xxxx"', '    var i = 0', '    while i < 20 {', '        s = s + s', '        i = i + 1', '    }', '    return s', '}',
        'say("req_big", fn() => if_heavy(big))',
        'say("stream_cb", fn() => ai.stream(ok, [], 5))',
        'say("stream_cb_none", fn() => ai.stream(ok, [], null))',
        'say("struct_req", fn() => ai.structured(ai.client(base + "/v1", "", "st_ok"), [{"role": "user", "content": "json please"}]))',
        'say("stream_req", fn() => ai.stream(ai.client(base + "/v1", "tok-2", "t_ok"), [{"role": "user", "content": "s"}], add))',
        # Authorization and URL shapes
        'say("tok_none", fn() => ai.chat(ai.client(base + "/v1", "", "ok"), []))',
        'say("tok_space", fn() => ai.chat(ai.client(base + "/v1", "a b~!", "ok"), []))',
        'say("path_slash", fn() => ai.chat(ai.client(base + "/v1/", "", "ok"), []))',
        'say("path_empty", fn() => ai.chat(ai.client(base, "", "ok"), []))',
        'say("path_slashes", fn() => ai.chat(ai.client(base + "/a/b//", "", "ok"), []))',
        'say("path_upper", fn() => ai.chat(ai.client(base + "/V1/X", "", "ok"), []))',
        'say("path_space", fn() => ai.chat(ai.client(base + "/a b", "", "ok"), []))',
        'say("path_pct", fn() => ai.chat(ai.client(base + "/a%20b/%7e", "", "ok"), []))',
        'say("path_query_empty", fn() => ai.chat(ai.client(base + "/v1?", "", "ok"), []))',
        'say("path_frag_empty", fn() => ai.chat(ai.client(base + "/v1#", "", "ok"), []))',
        'say("port_zero", fn() => ai.chat(ai.client("http://127.0.0.1:0/v1", "", "ok"), []))',
        'say("port_bad", fn() => ai.chat(ai.client("http://127.0.0.1:abc/v1", "", "ok"), []))',
        'say("port_big", fn() => ai.chat(ai.client("http://127.0.0.1:70000/v1", "", "ok"), []))',
        'say("port_closed", fn() => ai.chat(ai.client(system.getenv("AI_CLOSED", ""), "", "ok"), []))',
        'say("localhost", fn() => ai.chat(ai.client(system.getenv("AI_LOCALHOST", ""), "", "ok"), []))',
        'say("https_unreachable_scheme", fn() => ai.client("http://example.com/v1", "", "m"))',
        # pure functions
        'say("image", fn() => ai.image("image/png", "aGVsbG8="))',
        'say("image_pad", fn() => ai.image("image/jpeg", "aGVsbG8"))',
        'say("dot", fn() => ai.dot([1, 2, 3], [0.5, 0.25, 0.125]))',
        'say("dot_len", fn() => ai.dot([1], [1, 2]))',
    ]
    return "\n".join(lines) + "\n"


class AiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="j_ai_"))
        cls.source = cls.dir / "ai_scenarios.yus"
        cls.source.write_text(runs_program(), encoding="utf-8")
        out = cls.dir / "ai_scenarios"
        done = subprocess.run(A.compiler_command(cls.source, out, absolute=True), capture_output=True, text=True, cwd=ROOT, timeout=900)
        if done.returncode:
            raise AssertionError("native build failed: " + done.stdout[-1500:] + done.stderr[-1500:])
        cls.elf = out
        cls.provider = Provider()
        closed = socket.socket()
        closed.bind(("127.0.0.1", 0))
        cls.closed_port = closed.getsockname()[1]
        closed.close()

    @classmethod
    def tearDownClass(cls):
        cls.provider.close()

    def env(self, extra=None):
        env = dict(EMPTY)
        env["AI_BASE"] = "http://127.0.0.1:%d" % self.provider.port
        env["AI_CLOSED"] = "http://127.0.0.1:%d/v1" % self.closed_port
        env["AI_LOCALHOST"] = "http://localhost:%d/v1" % self.provider.port
        env.update(extra or {})
        return env

    def run_reference(self, extra=None):
        env = self.env(extra)
        env["PATH"] = os.environ.get("PATH", "/usr/bin:/bin")
        self.provider.seen.clear()
        done = run_program([sys.executable, str(ROOT / "yumiscript.py"), "run", str(self.source)], env)
        return done, list(self.provider.seen)

    def run_native(self, extra=None):
        self.provider.seen.clear()
        done = run_program([str(self.elf)], self.env(extra))
        return done, list(self.provider.seen)

    def documented(self, diffs):
        """the differing lines must carry the same positions on both sides (the documented differences are in the message only); compared without them"""
        for r, n in diffs:
            if " ERR " in r and " ERR " in n:      # both sides failed: at the same call site
                self.assertEqual(POSITION.findall(r), POSITION.findall(n), "positions differ: %r / %r" % (r, n))
        return [(strip_positions(r), strip_positions(n)) for r, n in diffs]

    @staticmethod
    def key(req):
        return (req["body"], req["target"], req["method"])

    def test_scenarios_match_the_reference(self):
        ref, ref_seen = self.run_reference()
        self.assertEqual(ref.returncode, 0, ref.stderr[-800:])
        nat, nat_seen = self.run_native()
        self.assertEqual(nat.returncode, 0, nat.stderr[-800:])
        # full lines, positions included (the native build names the program by its real path, like `yumiscript run`; the scratch directory is taken out)
        here = str(self.dir) + "/"
        ref_lines = ref.stdout.replace(here, "").splitlines()
        nat_lines = nat.stdout.replace(here, "").splitlines()
        self.assertEqual(len(ref_lines), len(nat_lines))
        diffs = self.documented([(r, n) for r, n in zip(ref_lines, nat_lines) if r != n])
        self.assertEqual(diffs, EXPECTED_DIFFERENCES, "differences from the reference that are not documented")
        self.assertGreater(len(ref_lines), 150)
        # what the provider received: every request, in order
        self.assertEqual(len(ref_seen), len(nat_seen))
        for r, n in zip(ref_seen, nat_seen):
            for field in ("method", "target", "host", "type", "auth", "body"):
                self.assertEqual(r[field], n[field], "request field %s of %r" % (field, r["body"][:80]))

    def test_native_under_gc_stress(self):
        ref, _ = self.run_reference({"AI_LIGHT": "1"})
        nat, _ = self.run_native({"YUMI_GC_STRESS": "3", "AI_LIGHT": "1"})
        self.assertEqual(nat.returncode, 0, nat.stderr[-800:])
        here = str(self.dir) + "/"
        ref_lines = ref.stdout.replace(here, "").splitlines()
        diffs = self.documented([(r, n) for r, n in zip(ref_lines, nat.stdout.replace(here, "").splitlines()) if r != n])
        self.assertEqual(diffs, [d for d in EXPECTED_DIFFERENCES if not any(h in d[0] for h in HEAVY)])


# The differences from the reference that docs/stages/j.md documents (the header of selfhost/std/ai.yus too): (reference line, native line) pairs, exactly.
EXPECTED_DIFFERENCES = [
    ('chat diff_nan => x',
     'chat diff_nan ERR invalid AI response'),
    ('structured diff_nan ERR Expecting value: line 1 column 1 (char 0)',
     'structured diff_nan ERR invalid AI response'),
    ('chat diff_500_badutf8 ERR AI provider returned HTTP 500',
     'chat diff_500_badutf8 ERR invalid AI response'),
    ('structured diff_500_badutf8 ERR AI provider returned HTTP 500',
     'structured diff_500_badutf8 ERR invalid AI response'),
    ('chat diff_over8 ERR AI response exceeds size limit',
     'chat diff_over8 ERR AI provider connection failed'),
    ('structured diff_over8 ERR AI response exceeds size limit',
     'structured diff_over8 ERR AI provider connection failed'),
    ('structured st_diff_nan => {a: nan}',
     'structured st_diff_nan ERR invalid JSON number: NaN'),
    ('stream t_diff_badutf8 => done 1 [a]',
     'stream t_diff_badutf8 ERR invalid AI stream event after 1 [a]'),
    ('stream t_diff_nan => done 1 [a]',
     'stream t_diff_nan ERR invalid AI stream event after 0 []'),
]


if __name__ == "__main__":
    unittest.main()
