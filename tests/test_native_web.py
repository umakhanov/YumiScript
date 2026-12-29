"""Stage G, phase 8: native std.web (tier 1) and std.ui, selfhost/std/web.yus and ui.yus over ecosystem/http.

Two kinds of comparison against the Python reference:
  * API: one program of about 150 calls (route / group / before / after / headers / redirect / abort / allow_origin / public_host / serve and validate argument checks, text
    and JSON building, schema validation of every field type, ui.element / render / page) whose output (printed values and caught error texts) must be the same,
    natively (normal, GC stress, --no-opt) and in the reference;
  * server: the same app is started by the reference (`yumiscript run`, development server) and natively (the compiled program), and the same 70 requests are sent to both over
    loopback; status, every header except Date / Server / Connection / X-Request-ID, and the body (request ids and the port replaced) must be equal.  The native server also runs
    under GC stress.
Known differences (explicit, tested natively): a request with a bad percent-escape is answered 400 by ecosystem/http itself; the detail of a 500 in a JSON error body; unsupported functions (WebSocket, hub, ws_send, ws_broadcast) are compile-time errors.

The HTTP status phrases in the reference come from the host Python (3.13 here): 422 is "Unprocessable Content" on 3.13 and "Unprocessable Entity" before, 413 "Content Too Large"
/ "Payload Too Large"; the reference answers are normalised to the 3.13 phrases before comparing (`host_diverges`), so the oracle is stable across versions for this table.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_web
"""
import http.client
import os
import re
import shutil
import signal
import subprocess
import sys
import unittest
from pathlib import Path

from test_native_classes import ClassCase
from test_native_backend import EMPTY_ENV

ROOT = Path(__file__).resolve().parent.parent
IGNORED = {"date", "server", "connection", "x-request-id", "keep-alive"}
PHRASES_3_12 = {"Unprocessable Entity": "Unprocessable Content", "Request Entity Too Large": "Content Too Large", "Payload Too Large": "Content Too Large"}

APP = r'''import std.web as web
let app = web.app()
fn hello(req) { return web.json({"hello": req["params"]["name"], "n": len(req["params"]["name"])}) }
fn echo(req) {
    var out = {}
    for key in ["method", "path", "params", "query", "body", "raw", "content_type", "client", "files", "session", "sid"] { out[key] = req[key] }
    out["valid"] = req["valid"]
    return web.json(out)
}
fn boom(req) { throw "kaboom" }
fn bad(req) { return 5 }
fn page(req) { return web.html("<b>" + req["path"] + "</b>", 201) }
fn plain(req) { return web.text("plain é \u0001", 202) }
fn empty(req) { return web.text("", 204) }
fn stop(req) { web.abort(418, "short and stout", {"a": "b"}) }
fn bye(req) { return web.redirect("/hello/redirected", 302) }
fn custom(req) { return web.headers(web.text("hdr"), {"X-Mine": "yes", "Cache-Control-X": "1"}) }
fn over(req) { return web.headers(web.text("hdr"), {"X-Mine": "yes"}) }
fn deep(req) { return web.json({"z": [1, 2.5, null, true, "q\"\\"], "a": {}, "e": [], "u": "ü", "big": 123456789012345678901234567890, "t": (1, 2), "k": {"1": 1}}) }
web.route(app, "GET", "/hello/:name", hello)
web.route(app, "GET", "/echo/:a/:b", echo)
web.route(app, "GET", "/echo", echo)
web.route(app, "POST", "/echo", echo)
web.route(app, "PUT", "/echo", echo)
web.route(app, "GET", "/", fn(req) => web.text("root"))
web.route(app, "GET", "/boom", boom)
web.route(app, "GET", "/bad", bad)
web.route(app, "GET", "/page", page)
web.route(app, "GET", "/plain", plain)
web.route(app, "GET", "/empty", empty)
web.route(app, "GET", "/stop", stop)
web.route(app, "GET", "/bye", bye)
web.route(app, "GET", "/custom", custom)
web.route(app, "GET", "/deep", deep)
web.route(app, "POST", "/items", echo, {"body": {"title": {"type": "str", "min": 1, "max": 5}, "n": "int?", "tags": {"type": "list", "items": "str", "max": 2}, "kind": {"type": "str", "enum": ["a", "b"], "default": "a"}}})
web.route(app, "POST", "/form", echo, {"body": {"count": "int", "name": "str", "ok": "bool?", "price": "float?", "mail": "email?"}})
web.route(app, "GET", "/items/:id", echo, {"params": {"id": {"type": "int", "min": 1}}, "query": {"page": {"type": "int", "default": 1, "max": 50}, "q": "str?"}})
let api = web.group(app, "/api")
web.before(api, fn(req) => if_denied(req))
fn if_denied(req) {
    for k in req["query"] { if k == "deny" { return web.text("denied", 403) } }
    return null
}
web.after(api, fn(req, res) => web.headers(res, {"X-After": "group"}))
web.route(api, "GET", "/ping", fn(req) => web.json({"pong": true}))
web.route(api, "GET", "/", fn(req) => web.text("api root"))
let v1 = web.group(api, "/v1")
web.route(v1, "GET", "/who/:id", fn(req) => web.json({"id": req["params"]["id"]}))
web.after(app, fn(req, res) => web.headers(res, {"X-App": "after"}))
web.allow_origin(app, "http://friend.example")
web.serve(app, 0)
'''

API = r'''import std.web as web
import std.ui as ui
let app = web.app()
fn h(req) { return web.text("x") }
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
tryit("route1", fn() => web.route(app, "GET", "/a", h))
tryit("route dup", fn() => web.route(app, "GET", "/a", h))
tryit("route dup2", fn() => web.route(app, "get", "/a", h))
tryit("route shape dup", fn() => web.route(app, "GET", "/p/:x", h))
tryit("route shape dup2", fn() => web.route(app, "GET", "/p/:y", h))
tryit("route bad method", fn() => web.route(app, "FETCH", "/b", h))
tryit("route not callable", fn() => web.route(app, "GET", "/b", 5))
tryit("route not callable str", fn() => web.route(app, "GET", "/b", "h"))
tryit("route null handler", fn() => web.route(app, "GET", "/b", null))
tryit("route no slash", fn() => web.route(app, "GET", "b", h))
tryit("route query", fn() => web.route(app, "GET", "/b?x", h))
tryit("route hash", fn() => web.route(app, "GET", "/b#x", h))
tryit("route int path", fn() => web.route(app, "GET", 5, h))
tryit("route bad param", fn() => web.route(app, "GET", "/q/:1x", h))
tryit("route bad param2", fn() => web.route(app, "GET", "/q/:a-b", h))
tryit("route dup param", fn() => web.route(app, "GET", "/q/:a/:a", h))
tryit("route empty param", fn() => web.route(app, "GET", "/q/:", h))
tryit("route ok param unicode", fn() => web.route(app, "GET", "/q/:é_1", h))
tryit("route target", fn() => web.route(5, "GET", "/c", h))
tryit("route doc type", fn() => web.route(app, "GET", "/d1", h, 5))
tryit("route doc body", fn() => web.route(app, "GET", "/d2", h, {"body": 5}))
tryit("route doc spec", fn() => web.route(app, "GET", "/d3", h, {"body": {"a": 5}}))
tryit("route doc type name", fn() => web.route(app, "GET", "/d4", h, {"query": {"a": "weird"}}))
tryit("route doc opt", fn() => web.route(app, "GET", "/d5", h, {"params": {"a": {"type": "int", "bogus": 1}}}))
tryit("route doc ok", fn() => web.route(app, "GET", "/d6", h, {"params": {"a": {"type": "int?"}}}))
tryit("route doc ok2", fn() => web.route(app, "GET", "/d7", h, {"body": {"a": "str??"}}))
tryit("group ok", fn() => web.group(app, "/g") == null)
tryit("group no slash", fn() => web.group(app, "g"))
tryit("group trailing", fn() => web.group(app, "/g/"))
tryit("group query", fn() => web.group(app, "/g?x"))
tryit("group int", fn() => web.group(app, 5))
tryit("group target", fn() => web.group(5, "/x"))
tryit("before", fn() => web.before(app, 5))
tryit("before target", fn() => web.before(5, h))
tryit("after", fn() => web.after(app, "x"))
tryit("after ok", fn() => web.after(app, fn(req, res) => null))
tryit("text status", fn() => web.text("a", 99))
tryit("text status2", fn() => web.text("a", 600))
tryit("text status3", fn() => web.text("a", "200"))
tryit("text status4", fn() => web.text("a", true))
tryit("text status5", fn() => web.text("a", 1.5))
tryit("html int", fn() => web.html(5, 200) == null)
tryit("json nan", fn() => web.json(0.0 / 0.0))
tryit("json fn", fn() => web.json(h))
tryit("json key", fn() => web.json({1: "a"}) == null)
tryit("json status", fn() => web.json({}, 100))
tryit("json set", fn() => web.json(@{1, 2}))
tryit("headers bad name", fn() => web.headers(web.text("a"), {"Bad Name": "x"}))
tryit("headers reserved", fn() => web.headers(web.text("a"), {"Content-Type": "x"}))
tryit("headers cors", fn() => web.headers(web.text("a"), {"Access-Control-Allow-Origin": "x"}))
tryit("headers value", fn() => web.headers(web.text("a"), {"X-A": "é"}))
tryit("headers value int", fn() => web.headers(web.text("a"), {"X-A": 5}))
tryit("headers not response", fn() => web.headers(5, {}))
tryit("headers not map", fn() => web.headers(web.text("a"), 5))
tryit("redirect bad", fn() => web.redirect("x"))
tryit("redirect proto", fn() => web.redirect("//evil"))
tryit("redirect back", fn() => web.redirect("/a\\b"))
tryit("redirect status", fn() => web.redirect("/a", 200))
tryit("abort status", fn() => web.abort(200))
tryit("abort status str", fn() => web.abort("404"))
tryit("allow origin ok", fn() => web.allow_origin(app, "http://x.example:8080"))
tryit("allow origin path", fn() => web.allow_origin(app, "http://x.example/p"))
tryit("allow origin star", fn() => web.allow_origin(app, "http://*.example"))
tryit("allow origin scheme", fn() => web.allow_origin(app, "ftp://x"))
tryit("allow origin user", fn() => web.allow_origin(app, "http://u@x"))
tryit("allow origin empty", fn() => web.allow_origin(app, "http://"))
tryit("public host", fn() => web.public_host(app, "example.com:443"))
tryit("public host bad", fn() => web.public_host(app, "exa mple"))
tryit("public host bad port", fn() => web.public_host(app, "example.com:123456"))
tryit("serve port", fn() => web.serve(app, -1))
tryit("serve port2", fn() => web.serve(app, 70000))
tryit("serve port3", fn() => web.serve(app, "80"))
tryit("serve port4", fn() => web.serve(app, true))
tryit("validate ok", fn() => web.validate({"a": "5", "b": ["x"]}, {"a": "int", "b": "str?", "c": {"type": "int", "default": 3}}))
tryit("validate errors", fn() => web.validate({"a": "x", "b": [1, 2]}, {"a": "int", "b": "str", "c": "int"}))
tryit("validate schema", fn() => web.validate({}, 5))
tryit("validate data", fn() => web.validate(5, {"a": "int"}))
tryit("validate none", fn() => web.validate(null, {"a": "int?"}))
tryit("validate coerce off", fn() => web.validate({"a": "5", "b": "yes"}, {"a": "int", "b": "bool"}, false))
tryit("validate json", fn() => web.validate({"a": 5, "b": 1.5}, {"a": "str", "b": "str"}, "json"))
tryit("validate coerce", fn() => web.validate({"a": 5, "b": 1.5, "c": true}, {"a": "str", "b": "str", "c": "str"}))
tryit("validate float", fn() => web.validate({"a": "+1.5", "b": "-2", "c": " 3.25 ", "d": "1e5", "e": ".5"}, {"a": "float", "b": "float", "c": "float", "d": "float", "e": "float"}))
tryit("validate int", fn() => web.validate({"a": "+15", "b": "-2", "c": " 3 ", "d": "1234567890123456789", "e": "0x1", "f": ""}, {"a": "int", "b": "int", "c": "int", "d": "int", "e": "int", "f": "int"}))
tryit("validate bool", fn() => web.validate({"a": "On", "b": " NO ", "c": "", "d": "2", "e": true}, {"a": "bool", "b": "bool", "c": "bool", "d": "bool", "e": "bool"}))
tryit("validate list", fn() => web.validate({"a": [1, "2", 3], "b": [], "c": "x"}, {"a": {"type": "list", "items": "int"}, "b": {"type": "list", "min": 1}, "c": "list"}))
tryit("validate list errors", fn() => web.validate({"a": [1, "z"]}, {"a": {"type": "list", "items": "int", "max": 5}}))
tryit("validate map", fn() => web.validate({"m": {"x": "1", "y": 2}}, {"m": {"type": "map", "fields": {"x": "int", "y": "str"}}}))
tryit("validate map err", fn() => web.validate({"m": {"x": "z"}, "n": 5}, {"m": {"type": "map", "fields": {"x": "int", "y": "str"}}, "n": "map"}))
tryit("validate email", fn() => web.validate({"a": "x@y.example", "b": "bad@", "c": "a b@c.de"}, {"a": "email", "b": "email", "c": "email"}))
tryit("validate pattern", fn() => web.validate({"a": "abc12", "b": "ABC"}, {"a": {"type": "str", "pattern": "[a-z]+[0-9]+"}, "b": {"type": "str", "pattern": "[a-z]+"}}))
tryit("validate enum", fn() => web.validate({"a": 2, "b": "x", "c": 5}, {"a": {"type": "int", "enum": [1, 2]}, "b": {"type": "str", "enum": ["y", "z"]}, "c": {"type": "int", "enum": [1.5, 5]}}))
tryit("validate min max", fn() => web.validate({"a": 3, "b": 3, "c": 2.5, "d": "abcd"}, {"a": {"type": "int", "min": 5}, "b": {"type": "int", "max": 2}, "c": {"type": "float", "min": 1, "max": 2}, "d": {"type": "str", "min": 5}}))
tryit("validate any", fn() => web.validate({"a": [1, {"x": null}]}, {"a": "any", "b": "any?", "c": {"type": "any", "default": 0}}))
tryit("validate default", fn() => web.validate({"a": null}, {"a": {"type": "int", "default": 7}, "b": {"default": "z"}, "c": {"type": "str", "required": false}, "d": {"type": "str", "required": 0}}))
tryit("validate type", fn() => web.validate({}, {"a": "nothing"}))
tryit("validate type2", fn() => web.validate({}, {"a": {"type": "x"}}))
tryit("validate opt", fn() => web.validate({}, {"a": {"zzz": 1, "aaa": 2}}))
tryit("validate spec", fn() => web.validate({}, {"a": 5}))
fn nest_schema(n) {
    var spec = "int"
    var i = 0
    while i < n {
        spec = {"type": "list", "items": spec}
        i = i + 1
    }
    return {"a": spec}
}
tryit("validate nest", fn() => web.validate({"a": [[[[[[[[[[1]]]]]]]]]]}, nest_schema(10)))
tryit("validate nest ok", fn() => web.validate({"a": [[[[[[[[1]]]]]]]]}, nest_schema(8)))
tryit("validate toolong", fn() => web.validate({"a": "x" * 10001}, {"a": "str"}))
tryit("validate toolong ok", fn() => web.validate({"a": "x" * 10001}, {"a": {"type": "str", "max": 20000}})["ok"])
tryit("validate multi", fn() => web.validate({"a": ["1", "2"]}, {"a": "int"}))
tryit("validate multi off", fn() => web.validate({"a": ["1", "2"]}, {"a": "int"}, false))
tryit("validate empty list", fn() => web.validate({"a": []}, {"a": "int?"}))
tryit("ui el", fn() => ui.render(ui.element("p", {"class": "x<y", "id": "a\"b"}, ["t & <b>", 5, ui.element("em", {}, ["i"])])))
tryit("ui void", fn() => ui.render(ui.element("input", {"name": "n", "required": true, "disabled": false, "value": null}, [])))
tryit("ui void kids", fn() => ui.element("img", {}, ["x"]))
tryit("ui tag", fn() => ui.element("script", {}, []))
tryit("ui attr", fn() => ui.element("p", {"onclick": "x"}, []))
tryit("ui attrs", fn() => ui.element("p", 5, []))
tryit("ui children", fn() => ui.element("p", {}, "x"))
tryit("ui href", fn() => ui.render(ui.element("a", {"href": "/x/y?z=1&w=%20#f"}, ["l"])))
tryit("ui href2", fn() => ui.element("a", {"href": "//evil"}, []))
tryit("ui href3", fn() => ui.element("a", {"href": "http://x"}, []))
tryit("ui href4", fn() => ui.render(ui.element("a", {"href": "#top"}, [])))
tryit("ui href5", fn() => ui.element("a", {"href": "#"}, []))
tryit("ui href6", fn() => ui.element("a", {"href": "/a b"}, []))
tryit("ui href7", fn() => ui.element("a", {"href": 5}, []))
tryit("ui src", fn() => ui.element("img", {"src": "/i.png", "alt": "x"}, []) == null)
tryit("ui render plain", fn() => ui.render("a<b"))
tryit("ui render num", fn() => ui.render(12))
tryit("ui render null", fn() => ui.render(null))
tryit("ui render list", fn() => ui.render([1, "a"]))
tryit("ui page", fn() => ui.page("T <1>", ui.element("main", {}, ["x"])))
tryit("ui page css", fn() => ui.page("T", ui.element("main", {}, []), "a{b:c}", "var x = 1;"))
tryit("ui page css bad", fn() => ui.page("T", ui.element("main", {}, []), "</STYLE>", ""))
tryit("ui page js bad", fn() => ui.page("T", ui.element("main", {}, []), "", "</script>"))
tryit("ui page type", fn() => ui.page("T", ui.element("main", {}, []), 5, ""))
print(web.json({"a": 1}) == web.json({"a": 1}))
'''

REQS = [
 ("GET", "/hello/world", {}, None), ("GET", "/hello/a%20b%2Fc", {}, None), ("GET", "/hello/%C3%A9%ZZ", {}, None), ("GET", "/hello/", {}, None), ("GET", "/hello", {}, None),
 ("POST", "/hello/x", {}, None), ("DELETE", "/hello/x", {}, None), ("OPTIONS", "/hello/x", {}, None), ("OPTIONS", "/nope", {}, None), ("HEAD", "/hello/x", {}, None), ("HEAD", "/nope", {}, None),
 ("GET", "/", {}, None), ("GET", "/nope", {}, None), ("GET", "/nope", {"Accept": "text/html"}, None), ("GET", "/nope", {"Accept": "application/json"}, None),
 ("GET", "/echo?x=1&x=2&y&z=%C3%A9+q&=e&%41=%42", {}, None), ("GET", "/echo/p/q?w=1", {}, None), ("GET", "/echo/%20/b", {}, None),
 ("POST", "/echo", {"Content-Type": "application/json"}, '{"a": [1, 2.5, "é"], "b": null}'),
 ("POST", "/echo", {"Content-Type": "application/json; charset=utf-8"}, '"just text"'),
 ("POST", "/echo", {"Content-Type": "application/json"}, '{"a": NaN}'), ("POST", "/echo", {"Content-Type": "application/json"}, '{bad'),
 ("POST", "/echo", {"Content-Type": "application/x-www-form-urlencoded"}, "a=1&a=2&b=%C3%A9+x&c"),
 ("POST", "/echo", {"Content-Type": "text/plain"}, "hello"), ("POST", "/echo", {}, "raw without type"), ("POST", "/echo", {"Content-Type": "application/json"}, ""),
 ("PUT", "/echo", {"Content-Type": "application/json"}, '[1,2]'),
 ("POST", "/echo", {"Content-Type": "application/json", "Origin": "http://evil.example"}, "{}"), ("POST", "/echo", {"Content-Type": "application/json", "Origin": "http://friend.example"}, "{}"),
 ("POST", "/echo", {"Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"}, "{}"), ("GET", "/echo", {"Origin": "http://friend.example"}, None), ("OPTIONS", "/echo", {"Origin": "http://friend.example"}, None),
 ("GET", "/echo", {"Host": "evil.example"}, None),
 ("GET", "/boom", {}, None), ("GET", "/boom", {"Accept": "text/html"}, None), ("GET", "/bad", {}, None),
 ("GET", "/page", {}, None), ("GET", "/plain", {}, None), ("GET", "/empty", {}, None), ("HEAD", "/page", {}, None),
 ("GET", "/stop", {}, None), ("GET", "/stop", {"Accept": "application/json"}, None), ("GET", "/stop", {"Accept": "text/html"}, None),
 ("GET", "/bye", {}, None), ("GET", "/custom", {}, None), ("GET", "/deep", {}, None),
 ("POST", "/items", {"Content-Type": "application/json"}, '{"title": "abc", "n": 5, "tags": ["x"], "extra": 1}'),
 ("POST", "/items", {"Content-Type": "application/json"}, '{"title": 7}'), ("POST", "/items", {"Content-Type": "application/json"}, '{"title": "toolong", "tags": ["a", "b", "c"], "kind": "z"}'),
 ("POST", "/items", {"Content-Type": "application/json", "Accept": "application/json"}, '{}'), ("POST", "/items", {"Content-Type": "application/json", "Accept": "text/html"}, '{"n": "x"}'),
 ("POST", "/form", {"Content-Type": "application/x-www-form-urlencoded"}, "count=7&name=bob&ok=yes&price=2.50&mail=a@b.example"),
 ("POST", "/form", {"Content-Type": "application/x-www-form-urlencoded"}, "count=x&name=a&name=b&ok=maybe&mail=bad"),
 ("POST", "/form", {"Content-Type": "application/x-www-form-urlencoded"}, "count=%2B12&name=+x+"),
 ("GET", "/items/7?page=3&q=hi", {}, None), ("GET", "/items/0", {}, None), ("GET", "/items/abc", {}, None), ("GET", "/items/%207", {}, None), ("GET", "/items/7?page=99", {"Accept": "application/json"}, None), ("GET", "/items/5?page=x&q=a&q=b", {"Accept": "application/json"}, None),
 ("GET", "/api/ping", {}, None), ("GET", "/api/", {}, None), ("GET", "/api", {}, None), ("GET", "/api/ping?deny=1", {}, None), ("GET", "/api/v1/who/42", {}, None), ("GET", "/api/v1/who/42?deny", {}, None), ("GET", "/api/nope", {}, None),
 ("GET", "//evil/x", {}, None), ("POST", "/echo", {"Transfer-Encoding": "chunked", "Content-Type": "application/json"}, "3\r\n{}\n\r\n0\r\n\r\n"),
]


def host_diverges(text):
    """The host Python's phrases for statuses (3.12 and older words) mapped to those the native table has (3.13)."""
    for old, new in PHRASES_3_12.items():
        text = text.replace(old, new)
    return text


def start(command, env=None):
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=str(ROOT))
    line = process.stdout.readline().strip()
    if not line.startswith("http://127.0.0.1:"):
        process.kill()
        raise AssertionError("the server did not start: %r %s" % (line, process.stderr.read()[:300]))
    return process, int(line.rsplit(":", 1)[1])


def stop(process):
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    process.stdout.close()
    process.stderr.close()


def ask(port, method, path, headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request(method, path, body=body.encode("utf-8") if isinstance(body, str) else body, headers=headers or {})
    response = connection.getresponse()
    data = response.read().decode("utf-8", "replace")
    pairs = sorted((k.lower(), v) for k, v in response.getheaders() if k.lower() not in IGNORED)
    connection.close()
    data = re.sub(r"\b[0-9a-f]{12}\b", "RID", data).replace(str(port), "PORT")
    return response.status, pairs, data


def answers(command, env=None, requests=None):
    process, port = start(command, env)
    try:
        return [ask(port, *request) for request in (REQS if requests is None else requests)]
    finally:
        stop(process)


class WebCase(ClassCase):
    def test_api_calls_match_the_reference(self):
        done = self.same(API, "web_api")
        self.assertIn("duplicate route", done.stdout)
        self.assertGreaterEqual(done.stdout.count("\n"), 140)

    def test_uncaught_library_failure_is_reported_like_the_reference(self):
        self.same('import std.web as web\nlet app = web.app()\nprint("before")\nweb.group(app, "g")\nprint("after")\n', "web_uncaught", status=1)
        self.same('import std.ui as ui\nprint(ui.render(ui.element("p", {}, ["x"])))\nui.element("script", {}, [])\n', "ui_uncaught", status=1)

    def serve_and_compare(self, stress):
        source = self.snippet(APP, "web_server")
        binary = self.build_v3(source, "web_server")
        reference = answers([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)])
        env = dict(EMPTY_ENV)
        if stress:
            env["YUMI_GC_STRESS"] = str(stress)
        native = answers([str(binary)], env)
        problems = []
        for request, expected, actual in zip(REQS, reference, native):
            expected = (expected[0], expected[1], host_diverges(expected[2]))
            if request[1].startswith("/hello/%C3%A9%ZZ"):
                self.assertEqual(actual[0], 400)  # ecosystem/http answers a bad percent-escape itself
                continue
            if expected != actual:
                problems.append("%s\n  reference %s\n  native    %s" % (request, str(expected)[:500], str(actual)[:500]))
        self.assertEqual(problems, [], "\n".join(problems[:5]))
        self.assertEqual(len(reference), len(REQS))

    def test_server_matches_the_reference(self):
        self.serve_and_compare(None)

    def test_server_matches_the_reference_under_gc_stress(self):
        self.serve_and_compare(3)

    def corpus_app(self, name, text, requests, helper=False):
        """A program of the corpus as it was before 1.0 (tests/fixtures/older_ways: the older ways go on working) served by the reference and natively, the same requests to both."""
        source = self.snippet(text, name)
        binary = self.build_v3(source, name)
        if helper:
            from test_native_sqlite import helper_dir
            directory, problem = helper_dir()
            if problem:
                self.skipTest(problem)
            shutil.copy(directory / "yhp-sqlite", self.tmp / ("yhp-sqlite.%d.tmp" % os.getpid())); os.replace(self.tmp / ("yhp-sqlite.%d.tmp" % os.getpid()), self.tmp / "yhp-sqlite")
        env_ref = dict(os.environ)
        env_nat = dict(EMPTY_ENV)
        env_ref["YUMI_NOTES_DB"] = str(self.tmp / (name + "_ref.sqlite"))
        env_nat["YUMI_NOTES_DB"] = str(self.tmp / (name + "_nat.sqlite"))
        reference = answers([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], env_ref, requests)
        native = answers([str(binary)], env_nat, requests)
        for request, expected, actual in zip(requests, reference, native):
            self.assertEqual((expected[0], expected[1], host_diverges(expected[2])), actual, str(request))
        return native

    def test_corpus_api_and_route_recipe(self):
        api = (ROOT / "tests" / "fixtures" / "older_ways" / "api.yus").read_text() + "\nweb.serve(app, 0)\n"
        requests = [("GET", "/hello/world", {}, None), ("GET", "/hello/a%20b", {}, None), ("POST", "/echo", {"Content-Type": "application/json"}, '{"k": [1, 2], "s": "é"}'),
                    ("POST", "/echo", {"Content-Type": "application/json"}, "{bad"), ("GET", "/echo", {}, None), ("GET", "/nope", {}, None), ("POST", "/hello/x", {}, None)]
        done = self.corpus_app("corpus_api", api, requests)
        self.assertEqual(done[2][0], 201)
        route = (ROOT / "tests" / "fixtures" / "older_ways" / "route.yus").read_text()
        self.corpus_app("corpus_route", route, requests[:2] + requests[4:6])

    def test_corpus_notes_with_sqlite(self):
        notes = (ROOT / "tests" / "fixtures" / "older_ways" / "notes.yus").read_text() + "\nweb.serve(app, 0)\n"
        form = {"Content-Type": "application/x-www-form-urlencoded"}
        requests = [("GET", "/", {}, None), ("POST", "/notes", form, "title=first+note"), ("POST", "/notes", form, "title=%3Cb%3Esecond%3C%2Fb%3E+%26+more"), ("GET", "/", {}, None),
                    ("POST", "/notes", form, "other=1"), ("POST", "/notes", form, "title="), ("POST", "/notes", {"Content-Type": "application/json"}, '{"title": "j"}'), ("GET", "/", {"Accept": "text/html"}, None)]
        done = self.corpus_app("corpus_notes", notes, requests, helper=True)
        self.assertIn("first note", done[3][2])
        self.assertIn("&lt;b&gt;second&lt;/b&gt; &amp; more", done[3][2])

    def test_unsupported_functions_are_compile_errors(self):
        # WebSockets are native since phase H (WS-4/5), so the examples are names that std.web does not have at all
        for name, call in (("no_such_websocket", 'web.no_such_websocket(app, "/ws", null)'), ("no_such_hub", 'web.no_such_hub(app)'),
                           ("no_such_send", 'web.no_such_send(null, "x")'), ("no_such_broadcast", 'web.no_such_broadcast(null, "x")')):
            self.refuses('import std.web as web\nlet app = web.app()\n' + call + '\n', "web_refused_" + name, ": unknown public module member: %s" % name)      # the text of the reference (B7)

    BOOM = ('import std.web as web\nlet app = web.app()\nweb.route(app, "GET", "/boom", fn(req) => fail_now())\nfn fail_now() { throw "kaboom" }\n'
            'web.route(app, "POST", "/up", fn(req) => web.text("x"))\nweb.serve(app, 0)\n')

    def test_error_detail_of_a_failing_handler_and_multipart(self):
        binary = self.build_v3(self.snippet(self.BOOM, "web_detail"), "web_detail")
        process, port = start([str(binary)], dict(EMPTY_ENV))
        try:
            status, _, body = ask(port, "GET", "/boom", {"Accept": "application/json"})
            self.assertEqual(status, 500)
            # what was thrown may hold a password: the visitor gets the request_id, the log the text (SEC-23)
            self.assertNotIn("kaboom", body)
            self.assertIn("request_id", body)
            status, _, body = ask(port, "POST", "/up", {"Content-Type": "multipart/form-data; boundary=x"}, "--x--")
            self.assertEqual(status, 200)  # an empty, terminated multipart body is a valid form (multipart is parsed since phase 10)
            status, _, body = ask(port, "POST", "/up", {"Content-Type": "multipart/form-data; boundary=x"}, "--x")
            self.assertEqual(status, 400)  # not terminated
        finally:
            process.terminate()
            log = str(process.communicate(timeout=30)[1])
        self.assertIn("Thrown: kaboom", log)

    def test_error_detail_is_shown_under_yumiscript_dev(self):
        binary = self.build_v3(self.snippet(self.BOOM, "web_detail_dev"), "web_detail_dev")
        process, port = start([str(binary)], dict(EMPTY_ENV, YUMI_DEV_RELOAD="1"))
        try:
            status, _, body = ask(port, "GET", "/boom", {"Accept": "application/json"})
            self.assertEqual(status, 500)
            self.assertIn("Thrown: kaboom", body)
        finally:
            stop(process)

    def test_run_reads_the_port_from_the_environment(self):
        text = 'import std.web as web\nlet app = web.app()\nweb.route(app, "GET", "/", fn(req) => web.text("run"))\nweb.run(app, 1)\n'
        binary = self.build_v3(self.snippet(text, "web_run"), "web_run")
        env = dict(EMPTY_ENV)
        env["YUMI_PORT"] = "0"
        process, port = start([str(binary)], env)
        try:
            self.assertEqual(ask(port, "GET", "/")[0], 200)
        finally:
            stop(process)
        env["YUMI_WEB_MODE"] = "production"
        done = subprocess.run([str(binary)], capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(done.returncode, 1)
        self.assertIn("production mode is not supported", done.stderr)


if __name__ == "__main__":
    unittest.main()
