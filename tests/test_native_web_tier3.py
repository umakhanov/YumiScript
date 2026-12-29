"""Stage G, phase 10: native std.web tier 3 (templates, view, render, limits, csp, embed, access_log, timeout, openapi), selfhost/std/web.yus.

Comparisons against the Python reference:
  * API: web.render over a spread of template features and every error text of the tier-3 setters (one program run by the reference and natively: normal, GC stress, --no-opt);
  * server: an app with web.templates (extends/include/blocks), web.view, web.openapi, web.limits, web.csp, web.embed started by the reference (`yumiscript run`) and natively; the same requests,
    status, headers and body must be equal (request ids and the port normalised);
  * access_log: the JSON line on standard error of the native server has the reference's fields.
Known differences (documented in web.yus): templates are parsed again for every render (the reference caches by mtime); `\\w` in filter/tag names is ASCII only; `timeout` answers 504 after
a slow handler returned (a native handler is never interrupted); the access log encodes non-ASCII paths as UTF-8 text.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_web_tier3
"""
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

from test_native_classes import ClassCase
from test_native_backend import EMPTY_ENV
from test_native_web import ROOT, start, stop, host_diverges
from test_native_web_tier2 import CUT, by_the_clock, exchange, run_script, reference_command

API = r'''import std.web as web
let app = web.app()
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
let ctx = {"name": "Bob <b>", "items": [1, 2, 3], "empty": [], "user": {"first": "ann", "tags": ["x", "y"], "age": 31}, "flag": true, "nothing": null, "n": 5, "f": 2.5, "s": "a&b", "pairs": {"k1": "v1", "k2": "v2"}, "words": "hello wide world"}
fn r(source) { return web.render(source, ctx) }
fn rep(text, n) {
    var out = ""
    var i = 0
    while i < n {
        out = out + text
        i = i + 1
    }
    return out
}
tryit("plain", fn() => r("just text"))
tryit("var", fn() => r("Hi {{ name }}!"))
tryit("raw", fn() => r("Hi {{ name|raw }}!"))
tryit("upper", fn() => r("{{ name|upper }} {{ name|lower }} {{ words|title }}"))
tryit("length", fn() => r("{{ items|length }} {{ name|length }} {{ n|length }} {{ nothing|length }}"))
tryit("default", fn() => r("{{ nothing|default('none') }} {{ empty|default('e') }} {{ name|default('x') }} {{ missing|default(0) }}"))
tryit("truncate", fn() => r("{{ words|truncate(8) }} {{ words|truncate }} {{ words|truncate(0) }} {{ words|truncate(100) }}"))
tryit("join", fn() => r("{{ items|join }} {{ items|join('-') }} {{ user.tags|join(' / ') }} {{ nothing|join }}"))
tryit("json", fn() => r("{{ user|json }} {{ s|json }} {{ name|json }}"))
tryit("chain", fn() => r("{{ name|lower|upper|truncate(5) }}"))
tryit("path", fn() => r("{{ user.first }} {{ user.tags.1 }} {{ items.0 }} {{ user.nothing }} {{ missing.deep.er }}"))
tryit("bool", fn() => r("{{ flag }} {{ nothing }} {{ f }} {{ n }}"))
tryit("if", fn() => r("{% if flag %}yes{% else %}no{% endif %}|{% if nothing %}a{% elif n > 3 %}b{% else %}c{% endif %}"))
tryit("compare", fn() => r("{% if n == 5 %}eq{% endif %}{% if n != 5 %}ne{% endif %}{% if n >= 5 %}ge{% endif %}{% if n < 5 %}lt{% endif %}{% if name == 'Bob <b>' %}named{% endif %}"))
tryit("logic", fn() => r("{% if flag and n > 1 %}A{% endif %}{% if nothing or n == 5 %}B{% endif %}{% if not nothing %}C{% endif %}{% if not flag or n < 2 %}D{% endif %}{% if (flag and nothing) or n %}E{% endif %}"))
tryit("in", fn() => r("{% if 2 in items %}in{% endif %}{% if 9 not in items %}notin{% endif %}{% if 'a' in s %}sub{% endif %}"))
tryit("for", fn() => r("{% for x in items %}[{{ x }}]{% endfor %}"))
tryit("for else", fn() => r("{% for x in empty %}[{{ x }}]{% else %}nothing{% endfor %}{% for x in missing %}z{% else %}none{% endfor %}"))
tryit("loop", fn() => r("{% for x in items %}{{ loop.index }}/{{ loop.index0 }}{% if loop.first %}F{% endif %}{% if loop.last %}L{% endif %} {% endfor %}"))
tryit("for map", fn() => r("{% for pair in pairs %}{{ pair.0 }}={{ pair.1 }};{% endfor %}"))
tryit("for nested", fn() => r("{% for a in items %}{% for b in user.tags %}{{ a }}{{ b }} {% endfor %}{% endfor %}"))
tryit("for scalar", fn() => r("{% for x in n %}[{{ x }}]{% endfor %}done"))
tryit("escape", fn() => r("{{ s }} {{ name }} {{ '<i>' }} {{ \"q\\\"uote\" }}"))
tryit("literals", fn() => r("{{ 42 }} {{ 3.5 }} {{ true }} {{ false }} {{ null }} {{ 'it' }}"))
tryit("whitespace", fn() => r("  {{name}}  {{   n   }}  {%if flag%}x{%endif%}"))
tryit("unicode", fn() => r("é {{ words|upper }} ü{{ 'ñ'|upper }}"))
tryit("raw in text", fn() => r("a { b } {x} {# not a comment #} %} }}"))
tryit("comment", fn() => r("a{# gone #}b"))
tryit("elif chain", fn() => r("{% if n == 1 %}1{% elif n == 2 %}2{% elif n == 5 %}5{% else %}x{% endif %}"))
tryit("render ctx null", fn() => web.render("x{{ 1 }}"))
tryit("render ctx empty", fn() => web.render("{{ a }}", {}))
tryit("err unknown tag", fn() => r("{% frobnicate %}"))
tryit("err else", fn() => r("{% else %}"))
tryit("err elif", fn() => r("{% elif x %}"))
tryit("err endif", fn() => r("{% endif %}"))
tryit("err unclosed", fn() => r("{% if flag %}a"))
tryit("err unclosed for", fn() => r("{% for x in items %}a"))
tryit("err for syntax", fn() => r("{% for x items %}a{% endfor %}"))
tryit("err empty tag", fn() => r("{% %}"))
tryit("err unknown filter", fn() => r("{{ name|nope }}"))
tryit("err bad filter", fn() => r("{{ name|up per }}"))
tryit("err bad expr", fn() => r("{{ ?? }}"))
tryit("err incomplete", fn() => r("{% if n == %}a{% endif %}"))
tryit("err paren", fn() => r("{% if (n == 5 %}a{% endif %}"))
tryit("err extra", fn() => r("{% if n 5 %}a{% endif %}"))
tryit("err include", fn() => r("{% include 'x.html' %}"))
tryit("err extends", fn() => r("{% extends 'x.html' %}"))
tryit("err source type", fn() => web.render(5, {}))
tryit("err ctx type", fn() => web.render("x", [1]))
tryit("err ctx str", fn() => web.render("x", "y"))
tryit("view no templates", fn() => web.view(app, "x.html"))
tryit("templates missing dir", fn() => web.templates(app, "/nonexistent-dir-for-yumiscript-test"))
tryit("limits ok", fn() => web.limits(app, 2048, 4096))
tryit("limits body", fn() => web.limits(app, 5000))
tryit("limits upload", fn() => web.limits(app, null, 9999))
tryit("limits none", fn() => web.limits(app))
tryit("limits low", fn() => web.limits(app, 1023))
tryit("limits high", fn() => web.limits(app, 1024, 536870913))
tryit("limits max", fn() => web.limits(app, 536870912, 536870912))
tryit("limits str", fn() => web.limits(app, "x"))
tryit("limits float", fn() => web.limits(app, 2048.0))
tryit("limits bool", fn() => web.limits(app, true))
tryit("limits after error", fn() => web.limits(app, 1024))
tryit("csp ok", fn() => web.csp(app, "default-src 'self'; img-src data:"))
tryit("csp empty", fn() => web.csp(app, ""))
tryit("csp ancestors", fn() => web.csp(app, "frame-ancestors 'none'"))
tryit("csp ancestors case", fn() => web.csp(app, "Frame-Ancestors x"))
tryit("csp comma", fn() => web.csp(app, "a, b"))
tryit("csp non ascii", fn() => web.csp(app, "é"))
tryit("csp newline", fn() => web.csp(app, "a\nb"))
tryit("csp tab", fn() => web.csp(app, "a\tb"))
tryit("csp int", fn() => web.csp(app, 5))
tryit("csp long", fn() => web.csp(app, rep("a", 2001)))
tryit("csp long ok", fn() => web.csp(app, rep("a", 2000)))
tryit("embed ok", fn() => web.embed(app, ["https://a.example", "https://*.b.example:8443"]))
tryit("embed empty", fn() => web.embed(app, []))
tryit("embed http", fn() => web.embed(app, ["http://a.example"]))
tryit("embed path", fn() => web.embed(app, ["https://a.example/x"]))
tryit("embed str", fn() => web.embed(app, "https://a.example"))
tryit("embed mixed", fn() => web.embed(app, ["https://a.example", 5]))
tryit("embed port", fn() => web.embed(app, ["https://a.example:"]))
tryit("log", fn() => web.access_log(app))
tryit("log off", fn() => web.access_log(app, false))
tryit("log int", fn() => web.access_log(app, 0))
tryit("timeout ok", fn() => web.timeout(app, 5))
tryit("timeout float", fn() => web.timeout(app, 0.5))
tryit("timeout zero", fn() => web.timeout(app, 0))
tryit("timeout max", fn() => web.timeout(app, 3600))
tryit("timeout high", fn() => web.timeout(app, 3601))
tryit("timeout neg", fn() => web.timeout(app, -1))
tryit("timeout str", fn() => web.timeout(app, "5"))
tryit("timeout bool", fn() => web.timeout(app, true))
tryit("static prefix", fn() => web.static(app, "assets", "/tmp"))
tryit("static slash", fn() => web.static(app, "/assets/", "/tmp"))
tryit("static query", fn() => web.static(app, "/as?x", "/tmp"))
tryit("static missing", fn() => web.static(app, "/assets", "/nonexistent-dir-for-yumiscript-test"))
tryit("static cache neg", fn() => web.static(app, "/assets", "/tmp", -1))
tryit("static cache big", fn() => web.static(app, "/assets", "/tmp", 31536001))
tryit("static cache str", fn() => web.static(app, "/assets", "/tmp", "5"))
tryit("static cache bool", fn() => web.static(app, "/assets", "/tmp", true))
tryit("static ok", fn() => web.static(app, "/assets", "/tmp", 0, true, "index.html"))
tryit("static root", fn() => web.static(app, "/", "/tmp"))
// uploaded files are objects in the reference (a plain map is refused there); their real behaviour is checked through the upload server (Tier3UploadStaticCase)
tryit("upload_text big", fn() => web.upload_text({"data": [1, 2, 3]}, 2))
tryit("upload_text not map", fn() => web.upload_text(5))
tryit("upload_text no data", fn() => web.upload_text({}))
tryit("upload_text text data", fn() => web.upload_text({"data": "x"}))
tryit("save no file", fn() => web.save_upload(5, "/tmp", [".txt"]))
tryit("save no data", fn() => web.save_upload({"filename": "a.txt"}, "/tmp", [".txt"]))
tryit("openapi ok", fn() => web.openapi(app, "T", "2", "d"))
tryit("openapi title", fn() => web.openapi(app, 5))
tryit("openapi version", fn() => web.openapi(app, "T", 5))
'''


POSITION = re.compile(r"(YumiScriptError: |Thrown: )?([^ :\"]+\.yus:\d+:\d+: )?(uncaught exception: )?")

SERVER = r"""import std.web as web
let app = web.app()
web.templates(app, "TPL")
web.csp(app, "default-src 'self'; img-src data:")
web.embed(app, ["https://portal.example", "https://*.partner.example:8443"])
web.limits(app, 2048, 4096)
web.access_log(app)
fn page(req) { return web.view(app, "page.html", {"title": "<Hi>", "items": ["a", "<b>", "c&d"], "admin": false, "site": "S"}) }
fn inc(req) { return web.view(app, "inc.html", {"who": req["query"]["who"]}, 201) }
fn raw(req) { return web.html(web.render("<p>{{ x|upper }} {{ y|raw }} {{ y }} {{ z|json }}</p>", {"x": "ab", "y": "<i>", "z": {"k": [1, null, "<"]}})) }
fn bad_name(req) { return web.view(app, "../secret.txt") }
fn bad_syntax(req) { return web.view(app, "broken.html") }
fn echo(req) { return web.json({"len": len(req["body"])}) }
fn boom(req) { return web.text(1 / 0) }
fn thrown(req) { throw "kaboom" }
web.route(app, "GET", "/", page, {"summary": "Home page", "tags": ["pages"], "description": "The home page", "responses": {"200": "HTML"}})
web.route(app, "GET", "/inc", inc, {"query": {"who": {"type": "str", "min": 1, "default": "nobody"}}})
web.route(app, "GET", "/raw", raw)
web.route(app, "GET", "/bad-name", bad_name)
web.route(app, "GET", "/bad-syntax", bad_syntax)
web.route(app, "POST", "/echo", echo, {"body": {"title": {"type": "str", "min": 1, "max": 20}, "qty": {"type": "int", "min": 1, "max": 9, "default": 1}, "tags": {"type": "list", "items": "str", "required": false}, "email": "email?", "rate": {"type": "float", "min": 0.5}, "flag": "bool?", "kind": {"type": "str", "enum": ["a", "b"], "required": false}, "nested": {"type": "map", "fields": {"a": "int", "b": "str?"}, "required": false}}})
web.route(app, "GET", "/items/:id/parts/:part", fn(req) => web.json(req["params"]), {"summary": "One part", "query": {"page": {"type": "int", "min": 1, "default": 1}, "q": "str?"}, "auth": true})
web.route(app, "DELETE", "/items/:id", fn(req) => web.text("gone"))
web.route(app, "GET", "/boom", boom)
web.route(app, "GET", "/thrown", thrown)
web.route(app, "GET", "/hidden", fn(req) => web.text("h"), {"hidden": true})
web.openapi(app, "Shop API", "3.1.4", "Some <description>")
web.serve(app, 0)
"""

TEMPLATES = {
    "base.html": '<html><body>{% block content %}base{% endblock %}<footer>{{ site }}</footer></body></html>',
    "page.html": '{% extends "base.html" %}{% block content %}<h1>{{ title }}</h1>{% for x in items %}<li>{{ loop.index }}:{{ x }}</li>{% endfor %}{% if admin %}ADMIN{% else %}USER{% endif %}{% include "inc.html" %}{% endblock %}',
    "inc.html": '<i>{{ who|default("anyone")|upper }}</i>\n',
    "broken.html": '{% if x %}never closed',
}


class Tier3Case(ClassCase):
    def test_api_checks_match_the_reference(self):
        done = self.same(API, "web3_api")
        self.assertGreaterEqual(done.stdout.count("\n"), 90)
        self.assertIn("unknown template filter", done.stdout)

    def templates_dir(self):
        folder = self.tmp / "tpl"
        folder.mkdir(exist_ok=True)
        for name, text in TEMPLATES.items():
            (folder / name).write_text(text)
        return folder

    def compare(self, source_text, name, steps, env=None, stress=None):
        source = self.snippet(source_text, name)
        binary = self.build_v3(source, name)
        env_ref = dict(os.environ)
        env_nat = dict(EMPTY_ENV)
        for target in (env_ref, env_nat):
            target.update(env or {})
        if stress:
            env_nat["YUMI_GC_STRESS"] = str(stress)
        logs = {}
        results = {}
        began = time.monotonic()
        for label, command, environment in (("reference", reference_command(source), env_ref), ("native", [str(binary)], env_nat)):
            process, port = start(command, environment)
            try:
                results[label] = run_script(port, steps)
            finally:
                process.send_signal(15)
                process.wait(10)
                logs[label] = process.stderr.read()
                process.stdout.close()
                process.stderr.close()
        seconds = time.monotonic() - began
        expected, actual = results["reference"], results["native"]
        self.assertEqual(len(expected), len(actual))
        mine = [x for x in steps if x[0] not in ("sleep", "forget", "stash", "restore")]
        problems = []
        for step, want, got in zip(mine, expected, actual):
            want = by_the_clock((want[0], want[1], host_diverges(want[2])), got, seconds)
            # a caught error text carries the source position (FILE:LINE:COL): the program is built by the driver run by the reference (native_main.yus,
            # real module paths, the text of the reference's `yumiscript run`), so the whole text and its length are compared as they are.  The detail of a 500
            # still differs (the reference names the Python class "YumiScriptError: " where the native says "Thrown: ", and adds the throw position and "uncaught
            # exception: " to a thrown value): there only the tail is comparable
            if want[0] == 500:
                want, got = [(x[0], [h for h in x[1] if h[0] != "content-length"], POSITION.sub("", x[2])) for x in (want, got)]
            if want != got:
                problems.append("%s\n  reference %s\n  native    %s" % (step[:2], str(want)[:700], str(got)[:700]))
        self.assertEqual(problems, [], "\n".join(problems[:6]))
        return actual, logs

    def server_text(self):
        return SERVER.replace("TPL", str(self.templates_dir()))

    def test_templates_view_openapi_csp_embed_limits_match_the_reference(self):
        json_headers = {"Content-Type": "application/json"}
        small = json.dumps({"title": "t", "qty": 2})
        steps = [("GET", "/", {}, None), ("GET", "/", {"Accept": "text/html"}, None), ("HEAD", "/", {}, None), ("GET", "/inc?who=%3Cann%3E", {}, None), ("GET", "/inc", {}, None),
                 ("GET", "/raw", {}, None), ("GET", "/bad-name", {}, None), ("GET", "/bad-name", {"Accept": "application/json"}, None), ("GET", "/bad-syntax", {}, None),
                 ("GET", "/openapi.json", {}, None), ("GET", "/docs", {}, None), ("GET", "/hidden", {}, None), ("GET", "/nope", {}, None),
                 ("POST", "/echo", json_headers, small), ("POST", "/echo", json_headers, "x" * 2048), ("POST", "/echo", json_headers, "x" * 2049),
                 ("POST", "/echo", {"Content-Type": "multipart/form-data; boundary=zz"}, "z" * 4097),
                 ("POST", "/echo", {"Content-Type": "text/plain"}, "z" * 2049), ("POST", "/echo", {"Content-Type": "text/plain"}, "z" * 2048),
                 ("POST", "/echo", {"Host": "evil.example", **json_headers}, "x" * 3000),
                 ("GET", "/boom", {}, None), ("GET", "/thrown", {"Accept": "application/json"}, None)]
        done, logs = self.compare(self.server_text(), "web3_server", steps)
        by_path = {}
        for step, answer in zip(steps, done):
            by_path.setdefault(step[1], answer)
        headers = dict(by_path["/"][1])
        self.assertEqual(headers["content-security-policy"], "default-src 'self'; img-src data:; frame-ancestors 'self' https://portal.example https://*.partner.example:8443")
        self.assertNotIn("x-frame-options", headers)
        self.assertIn("<h1>&lt;Hi&gt;</h1>", by_path["/"][2])
        self.assertEqual(done[3][0], 201)
        self.assertEqual(done[15][0], 413)
        self.assertEqual(done[13][0], 422)  # JSON within the limit that fails the schema (rate is required)
        self.assertEqual(done[14][0], 400)  # within the limit but not JSON
        self.assertEqual(json.loads(by_path["/openapi.json"][2])["openapi"], "3.0.3")
        # the access log: one JSON line per request with the reference's fields; 500s add an error line
        lines = [json.loads(line) for line in logs["native"].splitlines() if line.startswith("{")]
        info = [x for x in lines if x["level"] == "info"]
        self.assertEqual(len(info), len(steps))
        self.assertTrue(all(set(x) == {"level", "request", "method", "path", "status", "ms"} for x in info))
        self.assertEqual([x["status"] for x in info][:3], [200, 200, 200])
        self.assertGreaterEqual(len([x for x in lines if x["level"] == "error"]), 2)  # every 500 adds one; the next check compares them all with the reference's
        reference_lines = [json.loads(line) for line in logs["reference"].splitlines() if line.startswith("{")]
        self.assertEqual([(x["level"], x.get("method"), x.get("path"), x.get("status")) for x in lines], [(x["level"], x.get("method"), x.get("path"), x.get("status")) for x in reference_lines])

    def test_csp_without_embed_and_embed_without_csp(self):
        plain = 'import std.web as web\nlet app = web.app()\nweb.route(app, "GET", "/", fn(req) => web.text("x"))\nweb.serve(app, 0)\n'
        only_csp = plain.replace("web.route", 'web.csp(app, "default-src \'none\'")\nweb.route')
        only_embed = plain.replace("web.route", 'web.embed(app, ["https://a.example"])\nweb.route')
        steps = [("GET", "/", {}, None), ("GET", "/missing", {}, None)]
        done, _ = self.compare(plain, "web3_plain", steps)
        self.assertEqual(dict(done[0][1])["x-frame-options"], "DENY")
        done, _ = self.compare(only_csp, "web3_csp", steps)
        self.assertEqual(dict(done[0][1])["content-security-policy"], "default-src 'none'; frame-ancestors 'none'")
        done, _ = self.compare(only_embed, "web3_embed", steps)
        self.assertEqual(dict(done[0][1])["content-security-policy"], "frame-ancestors 'self' https://a.example")

    def test_timeout_answers_504_after_a_slow_handler(self):
        source = ('import std.web as web\nimport std.time as time\nlet app = web.app()\nweb.timeout(app, 1)\n'
                  'web.route(app, "GET", "/slow", fn(req) => web.text(sleepy()))\nweb.route(app, "GET", "/", fn(req) => web.text("x"))\nweb.serve(app, 0)\n')
        source = source.replace("let app", 'fn sleepy() {\n    time.sleep(1.3)\n    return "late"\n}\nlet app', 1)
        done, _ = self.compare(source, "web3_timeout", [("GET", "/", {}, None), ("GET", "/slow", {}, None), ("GET", "/slow", {"Accept": "application/json"}, None), ("GET", "/", {}, None)])
        self.assertEqual([d[0] for d in done], [200, 504, 504, 200])

    def test_server_under_gc_stress(self):
        steps = [("GET", "/", {}, None), ("GET", "/inc?who=x", {}, None), ("GET", "/raw", {}, None), ("GET", "/openapi.json", {}, None), ("GET", "/docs", {}, None)]
        self.compare(self.server_text(), "web3_server_gc", steps, stress=3)


UPLOADS = r'''import std.web as web
import std.collections as coll
let app = web.app()
web.limits(app, 4096, 20000)
fn meta(items) {
    var out = []
    for f in items { out = out + [{"filename": f["filename"], "content_type": f["content_type"], "size": f["size"], "sum": sum_bytes(f["data"])}] }
    return out
}
fn sum_bytes(data) {
    var total = 0
    for b in data { total = total + b }
    return total
}
fn dump(req) {
    var shown = {}
    for name in req["files"] { shown[name] = meta(req["files"][name]) }
    return web.json({"body": req["body"], "files": shown, "raw": req["raw"], "type": req["content_type"]})
}
fn save(req) {
    let f = req["files"]["doc"][0]
    try {
        let saved = web.save_upload(f, "UPLOAD_DIR", [".txt", ".png"], 100)
        return web.json({"size": saved["size"], "length": len(saved["name"])}, 201)
    } catch e { return web.json({"error": e}, 400) }
}
fn text_of(req) {
    try { return web.text(web.upload_text(req["files"]["doc"][0], 20)) } catch e { return web.json({"error": e}, 400) }
}
web.route(app, "POST", "/dump", dump)
web.route(app, "POST", "/save", save)
web.route(app, "POST", "/text", text_of)
web.serve(app, 0)
'''

CRLF = "\r\n"


def part(name, content, filename=None, ctype=None, extra="", disposition="form-data"):
    head = 'Content-Disposition: %s; name="%s"' % (disposition, name)
    if filename is not None:
        head += '; filename="%s"' % filename
    head += extra
    if ctype:
        head += CRLF + "Content-Type: " + ctype
    return head + CRLF + CRLF + content


def multipart(parts, boundary="zz", end=True, preamble="", epilogue=""):
    body = preamble
    for item in parts:
        body += "--" + boundary + CRLF + item + CRLF
    if end:
        body += "--" + boundary + "--" + CRLF
    return body + epilogue


MP = {"Content-Type": "multipart/form-data; boundary=zz"}
STATIC = r'''import std.web as web
let app = web.app()
web.static(app, "/assets", "PUBLIC")
web.static(app, "/dl", "PUBLIC", 60, true)
web.static(app, "/site", "PUBLIC", 0, false, "index.html")
web.route(app, "GET", "/assets/dynamic", fn(req) => web.text("dynamic route wins"))
web.before(app, fn(req) => web.json({"blocked": true}, 403) if false else null)
web.serve(app, 0)
'''


class Tier3UploadStaticCase(ClassCase):
    compare = Tier3Case.compare

    def test_multipart_uploads_match_the_reference(self):
        folder = self.tmp / "uploads"
        folder.mkdir()
        source = UPLOADS.replace("UPLOAD_DIR", str(folder))
        long_text = "x" * 150
        steps = [
            ("POST", "/dump", MP, multipart([part("a", "1"), part("a", "2"), part("b", "é")])),
            ("POST", "/dump", MP, multipart([part("doc", "hello", "n.txt", "text/plain"), part("f", "x")])),
            ("POST", "/dump", MP, multipart([part("doc", "\x00\x01\xff", "bin", None)])),
            ("POST", "/dump", MP, multipart([part("doc", "A", "dir/sub\\win.png", "image/PNG; x=1")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", "  spaced.txt  ")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", "")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", "a" * 150 + ".txt")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", "q\\\"uote.txt")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", None, None, "; filename*=UTF-8''%C3%A9%20x.txt")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", None, None, "; filename*=iso-8859-1''%E9.txt")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", None, None, "; filename")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", "a.txt", None, "; x=\"a;b\"")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", "a.txt", "TEXT/Plain")])),
            ("POST", "/dump", MP, multipart([part("doc", "A", "a.txt", "nonsense")])),
            ("POST", "/dump", MP, multipart([part("NAME", "A")]).replace("name=", "NAME=")),
            ("POST", "/dump", MP, multipart([part("a", "1")], preamble="ignored preamble" + CRLF, epilogue="tail" + CRLF)),
            ("POST", "/dump", MP, multipart([part("a", "1")], end=False)),
            ("POST", "/dump", MP, multipart([part("a", "1")]).replace("--zz--", "--zz--junk")),
            ("POST", "/dump", MP, "no boundary at all"),
            ("POST", "/dump", {"Content-Type": "multipart/form-data"}, multipart([part("a", "1")])),
            ("POST", "/dump", {"Content-Type": "multipart/form-data; boundary=\"zz\""}, multipart([part("a", "1")])),
            ("POST", "/dump", {"Content-Type": "multipart/form-data; BOUNDARY=zz"}, multipart([part("a", "1")])),
            ("POST", "/dump", {"Content-Type": "multipart/form-data; boundary=a b"}, multipart([part("a", "1")], "a b")),
            ("POST", "/dump", {"Content-Type": "multipart/form-data; boundary=" + "z" * 71}, multipart([part("a", "1")], "z" * 71)),
            ("POST", "/dump", {"Content-Type": "multipart/form-data; boundary=\"z;z\""}, multipart([part("a", "1")], "z;z")),
            ("POST", "/dump", {"Content-Type": "multipart/mixed; boundary=zz"}, multipart([part("a", "1")])),
            ("POST", "/dump", MP, multipart([part("a", "1", disposition="attachment")])),
            ("POST", "/dump", MP, multipart([part("a", "1", disposition="FORM-DATA")])),
            ("POST", "/dump", MP, multipart(["Content-Type: text/plain" + CRLF + CRLF + "x"])),
            ("POST", "/dump", MP, multipart(["Content-Disposition: form-data" + CRLF + CRLF + "x"])),
            ("POST", "/dump", MP, multipart(['Content-Disposition: form-data; name=""' + CRLF + CRLF + "x"])),
            ("POST", "/dump", MP, multipart(['Content-Disposition: form-data; name="' + "n" * 201 + '"' + CRLF + CRLF + "x"])),
            ("POST", "/dump", MP, multipart(['Content-Disposition: form-data; name*=utf-8\'\'a' + CRLF + CRLF + "x"])),
            ("POST", "/dump", MP, multipart(['Content-Disposition: form-data;' + CRLF + ' name="folded"' + CRLF + CRLF + "x"])),
            ("POST", "/dump", MP, multipart([CRLF + "just content"])),
            ("POST", "/dump", MP, multipart(["no header separator"])),
            ("POST", "/dump", MP, "--zz" + CRLF + "garbage" + CRLF + "--zz--" + CRLF),
            ("POST", "/dump", MP, multipart([part("f%d" % i, "x", "f.txt") for i in range(10)])),
            ("POST", "/dump", MP, multipart([part("f%d" % i, "x", "f.txt") for i in range(11)])),
            ("POST", "/dump", MP, multipart([part("f%d" % i, "x") for i in range(100)])),
            ("POST", "/dump", MP, multipart([part("f%d" % i, "x") for i in range(101)])),
            ("POST", "/dump", MP, multipart([part("big", "y" * 262144)])),
            ("POST", "/dump", MP, multipart([part("big", "y" * 262145)])),
            ("POST", "/dump", MP, multipart([part("bad", "\xff\xfe")]).encode("latin-1")),
            ("POST", "/dump", MP, multipart([part("doc", "z" * 19000, "z.txt")])),
            ("POST", "/dump", MP, multipart([part("doc", "z" * 21000, "z.txt")])),
            ("POST", "/dump", MP, multipart([part("a", "line1" + CRLF + "line2" + CRLF)])),
            ("POST", "/dump", MP, multipart([part("a", "")])),
            ("POST", "/dump", MP, multipart([part("a", "has --zz inside")]).replace("has --zz inside", "has \r\n--zznot inside")),
            ("POST", "/dump", {"Content-Type": "application/x-www-form-urlencoded"}, "a=1&a=2&b="),
            ("POST", "/save", MP, multipart([part("doc", "tiny", "ok.txt")])),
            ("POST", "/save", MP, multipart([part("doc", "tiny", "OK.PNG")])),
            ("POST", "/save", MP, multipart([part("doc", "tiny", "bad.exe")])),
            ("POST", "/save", MP, multipart([part("doc", long_text, "big.txt")])),
            ("POST", "/text", MP, multipart([part("doc", "short text", "t.txt")])),
            ("POST", "/text", MP, multipart([part("doc", long_text, "t.txt")])),
        ]
        done, logs = self.compare(source, "web3_uploads", steps)
        self.assertEqual(done[0][0], 200)
        self.assertIn('"a": ["1", "2"]', done[0][2])
        self.assertEqual([d[0] for d in done[16:18]], [400, 200])  # an unterminated body is refused, text after the closing delimiter is ignored
        self.assertTrue(any(d[0] == 201 for d in done[-6:]))
        self.assertEqual(len(list((self.tmp / "uploads").iterdir())), 4)  # the native run saved the files that the reference run saved (a second set)

    def test_static_files_match_the_reference(self):
        public = self.tmp / "public"
        (public / "sub").mkdir(parents=True)
        (public / "app.css").write_text("body { color: red }\n")
        (public / "index.html").write_text("<h1>index</h1>")
        (public / "sub" / "a.txt").write_text("sub file\n")
        (public / "sub" / "index.html").write_text("sub index")
        (public / ".hidden").write_text("secret")
        (public / "data.json").write_text('{"a": 1}')
        (public / "icon.svg").write_text("<svg/>")
        (public / "pic.png").write_bytes(bytes(range(256)) * 3)
        (public / "weird.unknownext").write_text("???")
        (public / "UPPER.CSS").write_text("a{}")
        (public / "app.js").write_text("let x = 1")
        (public / "archive.txt.gz").write_bytes(b"\x1f\x8b\x08\x00")
        (public / "a b.txt").write_text("with space")
        (self.tmp / "secret.txt").write_text("outside")
        source = STATIC.replace("PUBLIC", str(public)).replace('web.before(app, fn(req) => web.json({"blocked": true}, 403) if false else null)\n', "")
        etag = 'W/"%x-%x"' % ((public / "app.css").stat().st_mtime_ns, (public / "app.css").stat().st_size)
        steps = [("GET", "/assets/app.css", {}, None), ("HEAD", "/assets/app.css", {}, None), ("GET", "/assets/app.css", {"If-None-Match": etag}, None),
                 ("GET", "/assets/app.css", {"If-None-Match": "W/\"other\""}, None), ("GET", "/assets/sub/a.txt", {}, None), ("GET", "/assets/missing.txt", {}, None),
                 ("GET", "/assets/../secret.txt", {}, None), ("GET", "/assets/%2e%2e/secret.txt", {}, None), ("GET", "/assets/sub/../app.css", {}, None),
                 ("GET", "/assets/.hidden", {}, None), ("GET", "/assets/sub/.", {}, None), ("GET", "/assets/", {}, None), ("GET", "/assets", {}, None), ("GET", "/assets/sub", {}, None),
                 ("GET", "/assets/sub/", {}, None), ("GET", "/assets//app.css", {}, None), ("GET", "/assets/data.json", {}, None), ("GET", "/assets/icon.svg", {}, None),
                 ("GET", "/assets/pic.png", {}, None), ("HEAD", "/assets/pic.png", {}, None), ("GET", "/assets/weird.unknownext", {}, None), ("GET", "/assets/UPPER.CSS", {}, None),
                 ("GET", "/assets/app.js", {}, None), ("GET", "/assets/archive.txt.gz", {}, None), ("GET", "/assets/a%20b.txt", {}, None),
                 ("GET", "/assets/a%5Cb", {}, None), ("GET", "/assets/dynamic", {}, None), ("POST", "/assets/app.css", {}, None), ("OPTIONS", "/assets/app.css", {}, None),
                 ("GET", "/dl/app.css", {}, None), ("GET", "/dl/app.css", {"If-None-Match": etag}, None), ("GET", "/site/", {}, None), ("GET", "/site", {}, None), ("GET", "/site/sub/", {}, None),
                 ("GET", "/site/app.css", {}, None), ("GET", "/assets/app.css?x=1", {}, None), ("GET", "/assets/app.css", {"Accept": "text/html"}, None),
                 ("GET", "/assets/app.css", {"Content-Type": "text/plain"}, "body"), ("GET", "/nope", {}, None)]
        done, logs = self.compare(source, "web3_static", steps)
        by = lambda i: dict(done[i][1])
        self.assertEqual(done[0][0], 200)
        self.assertEqual(by(0)["content-type"], "text/css; charset=utf-8")
        self.assertEqual(by(0)["cache-control"], "public, max-age=3600")
        self.assertEqual(done[2][0], 304)
        self.assertEqual(done[5][0], 404)
        self.assertEqual(by(29)["content-disposition"], "attachment")
        self.assertEqual(by(29)["content-security-policy"], "sandbox")
        self.assertEqual(done[26][2], "dynamic route wins")


STREAMS = r"""import std.web as web
import std.time as time
let app = web.app()
fn gen_stream(out) {
    web.write(out, "a")
    web.write(out, "b")
    web.write(out, "c")
}
fn gen_bytes(out) {
    web.write(out, [104, 105, 10])
    web.write(out, "é")
}
fn gen_events(out) {
    var i = 0
    while i < 3 {
        web.event(out, {"n": i}, "tick", str(i))
        i = i + 1
        if not web.pause(out, 0.25) { return }
    }
}
fn gen_variants(out) {
    web.event(out, "plain")
    web.event(out, "multi\nline\r\nend\rlast")
    web.event(out, [1, "x"], null, null, 1500)
    web.event(out, "n", "named", 7)
    web.event(out, "", "empty")
    web.heartbeat(out)
}
fn gen_bad(out) {
    try { web.event(out, "x", "bad\nname") } catch e { web.write(out, "caught: " + e + "|") }
    try { web.event(out, "x", null, "a\rb") } catch e { web.write(out, "caught: " + e + "|") }
    try { web.event(out, "x", null, null, -1) } catch e { web.write(out, "caught: " + e + "|") }
    try { web.event(out, "x", null, null, "5") } catch e { web.write(out, "caught: " + e + "|") }
    try { web.write({}, "x") } catch e { web.write(out, "caught: " + e + "|") }
    try { web.heartbeat(5) } catch e { web.write(out, "caught: " + e + "|") }
    web.write(out, "alive=" + str(web.alive(out)) + " other=" + str(web.alive(5)) + "|")
    try { web.pause(out, "x") } catch e { web.write(out, "caught: pause|") }
}
fn gen_crash(out) {
    web.write(out, "before|")
    throw "stream failed"
}
fn gen_long(out) {
    web.write(out, "start|")
    var n = 0
    while web.pause(out, 0.05) and n < 400 { n = n + 1 }
    web.write(out, "end")
}
fn slow_events(out) {
    web.event(out, "first")
    if not web.pause(out, 0.8) { return }
    web.event(out, "second")
}
web.route(app, "GET", "/stream", fn(req) => web.stream(gen_stream))
web.route(app, "GET", "/stream-csv", fn(req) => web.stream(gen_stream, "text/csv", 202))
web.route(app, "GET", "/bytes", fn(req) => web.stream(gen_bytes, "application/octet-stream"))
web.route(app, "GET", "/events", fn(req) => web.sse(gen_events))
web.route(app, "GET", "/variants", fn(req) => web.sse(gen_variants))
web.route(app, "GET", "/bad", fn(req) => web.stream(gen_bad))
web.route(app, "GET", "/crash", fn(req) => web.stream(gen_crash))
web.route(app, "GET", "/long", fn(req) => web.stream(gen_long))
web.route(app, "GET", "/slow", fn(req) => web.sse(slow_events))
web.route(app, "GET", "/ping", fn(req) => web.text("pong"))
web.route(app, "GET", "/api", fn(req) => web.stream(5))
web.route(app, "GET", "/api2", fn(req) => web.stream(gen_stream, "bad media!"))
web.route(app, "GET", "/api3", fn(req) => web.stream(gen_stream, "text/plain", 99))
web.route(app, "GET", "/api4", fn(req) => web.sse("x"))
web.serve(app, 0)
"""


class Tier3StreamCase(ClassCase):
    compare = Tier3Case.compare

    def test_streams_match_the_reference(self):
        steps = [("GET", "/stream", {}, None), ("GET", "/stream-csv", {}, None), ("HEAD", "/stream", {}, None), ("GET", "/bytes", {}, None), ("GET", "/events", {}, None),
                 ("HEAD", "/events", {}, None), ("GET", "/variants", {}, None), ("GET", "/bad", {}, None), ("GET", "/crash", {}, None), ("GET", "/ping", {}, None),
                 ("GET", "/api", {}, None), ("GET", "/api2", {}, None), ("GET", "/api3", {}, None), ("GET", "/api4", {}, None), ("GET", "/stream", {"Accept": "text/html"}, None)]
        CUT.clear()
        done, logs = self.compare(STREAMS, "web3_streams", steps)
        self.assertEqual(CUT, ["/crash"])  # a client of the native server sees that the failed stream was cut; a whole stream is never reported so
        self.assertEqual(done[0][2], "abc")
        self.assertEqual(done[1][0], 202)
        self.assertEqual(done[4][2].count("event: tick"), 3)
        self.assertEqual(done[8][2], "before|")
        self.assertIn('"message": "stream: ', logs["native"])  # the failed callback is logged like the reference does

    def read(self, port, path, into):
        import http.client
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        connection.request("GET", path)
        response = connection.getresponse()
        into.append((response.status, response.read().decode()))
        connection.close()

    def test_other_requests_are_served_during_a_stream(self):
        import threading
        binary = self.build_v3(self.snippet(STREAMS, "web3_streams2"), "web3_streams2")
        process, port = start([str(binary)], dict(EMPTY_ENV))
        try:
            first, second, third = [], [], []
            worker = threading.Thread(target=self.read, args=(port, "/slow", first))
            worker.start()
            time.sleep(0.2)
            started = time.monotonic()
            self.read(port, "/ping", second)
            took = time.monotonic() - started
            self.assertEqual(second, [(200, "pong")])
            self.assertLess(took, 0.5)  # answered while the stream waits
            # a second stream meanwhile works like in the reference (until 1.0 it was answered 503)
            self.read(port, "/slow", third)
            worker.join(10)
            self.assertEqual(third, first)
            self.assertIn("data: first", first[0][1])
            self.assertIn("data: second", first[0][1])
            # after the first stream ended the next one works
            again = []
            self.read(port, "/stream", again)
            self.assertEqual(again, [(200, "abc")])
        finally:
            stop(process)

    def test_client_disconnect_ends_the_stream(self):
        import socket
        binary = self.build_v3(self.snippet(STREAMS, "web3_streams3"), "web3_streams3")
        process, port = start([str(binary)], dict(EMPTY_ENV))
        try:
            client = socket.create_connection(("127.0.0.1", port), timeout=10)
            client.sendall(b"GET /long HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % port)
            client.recv(200)
            client.close()
            time.sleep(0.5)
            again = []
            started = time.monotonic()
            self.read(port, "/ping", again)
            self.assertEqual(again, [(200, "pong")])
            self.assertLess(time.monotonic() - started, 2)  # the loop is free again, not waiting for the 20 s of the stream
        finally:
            stop(process)


SHUTDOWN = r"""import std.web as web
import std.files as files
fn fail_hook() { throw "hook failed" }
let app = web.app()
web.on_shutdown(app, fn() => files.write_text("MARK1", "first"))
web.on_shutdown(app, fn() => fail_hook())
web.on_shutdown(app, fn() => files.write_text("MARK2", "third"))
web.route(app, "GET", "/", fn(req) => web.text("x"))
web.route(app, "GET", "/events", fn(req) => web.sse(fn(out) => keep(out)))
fn keep(out) {
    web.event(out, "hello")
    while web.pause(out, 0.1) { web.heartbeat(out) }
    web.event(out, "unreachable?")
}
web.serve(app, 0)
print("after serve")
"""


class Tier3ShutdownCase(ClassCase):
    def test_shutdown_hooks_run_on_sigterm_like_the_reference(self):
        import signal as sig
        source_text = SHUTDOWN
        results = {}
        for label in ("reference", "native"):
            marks = [self.tmp / (label + "_mark1"), self.tmp / (label + "_mark2")]
            text = source_text.replace("MARK1", str(marks[0])).replace("MARK2", str(marks[1]))
            source = self.snippet(text, "web3_shutdown_" + label)
            command = reference_command(source) if label == "reference" else [str(self.build_v3(source, "web3_shutdown_native"))]
            process, port = start(command, dict(os.environ) if label == "reference" else dict(EMPTY_ENV))
            answer = exchange(port, "GET", "/")[0]
            process.send_signal(sig.SIGTERM)
            code = process.wait(15)
            rest = process.stdout.read()
            errors = [line for line in process.stderr.read().splitlines() if line.startswith("{")]
            process.stdout.close()
            process.stderr.close()
            results[label] = (answer[0], code, rest, [(m.read_text() if m.exists() else None) for m in marks], [json.loads(e)["level"] for e in errors], ["shutdown hook: " in e for e in errors])
        self.assertEqual(results["native"], results["reference"])
        self.assertEqual(results["native"][1], 0)
        self.assertEqual(results["native"][2], "after serve\n")
        self.assertEqual(results["native"][3], ["first", "third"])  # the failing hook did not stop the next one
        self.assertEqual(results["native"][5], [True])

    def test_sigterm_ends_a_running_stream_and_the_server(self):
        import signal as sig
        import socket
        text = SHUTDOWN.replace("MARK1", str(self.tmp / "m1")).replace("MARK2", str(self.tmp / "m2"))
        binary = self.build_v3(self.snippet(text, "web3_shutdown_stream"), "web3_shutdown_stream")
        process, port = start([str(binary)], dict(EMPTY_ENV))
        client = socket.create_connection(("127.0.0.1", port), timeout=10)
        client.sendall(b"GET /events HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % port)
        time.sleep(0.4)
        process.send_signal(sig.SIGTERM)
        self.assertEqual(process.wait(10), 0)
        client.close()
        self.assertEqual((self.tmp / "m1").read_text(), "first")
        process.stdout.close()
        process.stderr.close()


if __name__ == "__main__":
    unittest.main()
