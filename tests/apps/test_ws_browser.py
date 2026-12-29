"""Stage H3: a real browser (headless Chromium) against the native WebSocket servers: new WebSocket(url, ["proto-a", "proto-b"]).

Chromium's own WebSocket implementation is the oracle that nobody here wrote: it offers `permessage-deflate; client_max_window_bits` by default, validates the server's
Sec-WebSocket-Protocol and Sec-WebSocket-Extensions answers, inflates what the server compressed, compresses what it sends, and applies the closing handshake as the
WHATWG spec says.  Checked in the page (JavaScript, no Python in the loop): the chosen subprotocol, ws.extensions, text and binary messages of 0, 1, 125, 126, 65535, 65536
and 1048576 bytes echoed back unchanged, server-initiated Ping answered with Pong, server-initiated Close with a code and a reason (also without a code), compressed messages
of 300 KB to 1 MiB that arrive intact, a fragmented message, the 1009 close for a message over the limit, refusals of the handshake.  A small recording proxy between the
page and the server (Python sockets) reads the frames on the wire and proves that frames really carried RSV1 in both directions.
Servers: tests/apps/yus/ws_compat_server.yus (ecosystem/websocket) and tests/apps/yus/ws_web_app.yus (std.web).
Needs Playwright and a Chromium executable (YUMI_TEST_CHROME); without them every test is SKIPPED with that reason (a skip is NOT a pass).
Run: YUMI_TEST_CHROME=/path/to/chrome python3 -m unittest discover -s tests/apps -p test_ws_browser.py -v"""
import os
import shutil
import socket
import struct
import threading
import time
import unittest

import appsupport as A
from test_ws_compat import WebServer

try:
    from playwright.sync_api import sync_playwright
except ImportError:      # pragma: no cover
    sync_playwright = None

COMPAT = "tests/apps/yus/ws_compat_server.yus"
WEBAPP = "tests/apps/yus/ws_web_app.yus"


def chrome_path():
    for name in (os.environ.get("YUMI_TEST_CHROME", ""), "google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name) if name else None
        if found:
            return found
    return None


class Spy:
    """A recording TCP proxy: it forwards everything and parses the WebSocket frames of both directions after the HTTP handshake.  The HTTP request is forwarded with its
    own port number replaced by the server's, so that a server that checks Host and Origin (std.web) sees consistent values."""

    def __init__(self, target_port):
        self.target = target_port
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(16)
        self.port = self.listener.getsockname()[1]
        self.frames = {"c2s": [], "s2c": []}       # (opcode, rsv, fin, payload length)
        self.heads = {"c2s": [], "s2c": []}
        threading.Thread(target=self.accept_loop, daemon=True).start()

    def accept_loop(self):
        while True:
            try:
                c, _ = self.listener.accept()
            except OSError:
                return
            try:
                s = socket.create_connection(("127.0.0.1", self.target), timeout=10)
            except OSError:
                c.close()
                continue
            state = {"ws": None}
            threading.Thread(target=self.pipe, args=(c, s, "c2s", state), daemon=True).start()
            threading.Thread(target=self.pipe, args=(s, c, "s2c", state), daemon=True).start()

    def pipe(self, src, dst, direction, state):
        buf, in_frames = b"", False
        try:
            while True:
                chunk = src.recv(65536)
                if not chunk:
                    break
                if direction == "c2s" and not in_frames:
                    # the HTTP part of the request is translated to the server's own address (Host and Origin name the proxy's port): std.web checks both
                    chunk = chunk.replace(b"127.0.0.1:%d" % self.port, b"127.0.0.1:%d" % self.target)
                    if state["ws"] is None and b"\r\n\r\n" in chunk:
                        state["ws"] = b"upgrade: websocket" in chunk.split(b"\r\n\r\n")[0].lower()
                dst.sendall(chunk)
                if not state["ws"]:
                    continue                # plain HTTP (the page itself) is forwarded without being looked at
                buf += chunk
                if not in_frames:
                    if b"\r\n\r\n" not in buf:
                        continue
                    head, _, buf = buf.partition(b"\r\n\r\n")
                    self.heads[direction].append(head.decode("latin1"))
                    in_frames = True
                while len(buf) >= 2:
                    b1 = buf[1]
                    n, off = b1 & 127, 2
                    if n == 126:
                        if len(buf) < 4:
                            break
                        n, off = struct.unpack(">H", buf[2:4])[0], 4
                    elif n == 127:
                        if len(buf) < 10:
                            break
                        n, off = struct.unpack(">Q", buf[2:10])[0], 10
                    total = off + (4 if b1 & 128 else 0) + n
                    if len(buf) < total:
                        break
                    self.frames[direction].append((buf[0] & 15, (buf[0] >> 4) & 7, bool(buf[0] & 128), n))
                    buf = buf[total:]
        except OSError:
            pass
        finally:
            for s in (src, dst):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def close(self):
        self.listener.close()


JS = r"""
() => {
  const BLOCK = '{"id":1234567,"name":"user-1234567","tags":["alpha","beta","gamma"],"ok":true},';
  window.genText = n => BLOCK.repeat(Math.floor(n / BLOCK.length) + 1).slice(0, n);
  window.pattern = n => { const a = new Uint8Array(n); for (let k = 0; k < n; k++) a[k] = (k * 7 + Math.floor(k / 251)) % 251; return a; };
  window.noise = (n, seed) => { const a = new Uint8Array(n); let x = BigInt(seed || 12345); for (let k = 0; k < n; k++) { x = (x * 1103515245n + 12345n) % 2147483648n; a[k] = Number((x / 65536n) % 256n); } return a; };
  window.rnd = (n, seed) => { const a = new Uint8Array(n); let s = seed >>> 0 || 1; for (let k = 0; k < n; k++) { s ^= s << 13; s >>>= 0; s ^= s >>> 17; s ^= s << 5; s >>>= 0; a[k] = s & 255; } return a; };
  window.jsonish = n => { let out = [], size = 0, i = 0; while (size < n) { const s = '{"id":' + i + ',"name":"user-' + (i * 7919 % 100003) + '","score":' + (i * 31 % 977) + '.' + (i % 10) + ',"tags":["a' + (i % 13) + '","b"]},'; out.push(s); size += s.length; i++; } return out.join('').slice(0, n); };
  window.same = (a, b) => { if (a.length !== b.length) return false; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false; return true; };
  window.open = (url, protocols) => new Promise(res => {
    const ws = protocols ? new WebSocket(url, protocols) : new WebSocket(url);
    ws.binaryType = "arraybuffer";
    const st = { ws, queue: [], waiters: [], closed: null, opened: false };
    ws.onmessage = e => { const m = { type: typeof e.data === "string" ? "text" : "binary", data: typeof e.data === "string" ? e.data : new Uint8Array(e.data) }; if (st.waiters.length) st.waiters.shift()(m); else st.queue.push(m); };
    ws.onclose = e => { st.closed = { code: e.code, reason: e.reason, wasClean: e.wasClean }; st.waiters.splice(0).forEach(w => w({ type: "close", ...st.closed })); if (!st.opened) res(st); };
    ws.onopen = () => { st.opened = true; res(st); };
  });
  window.next = (st, ms) => new Promise(res => {
    if (st.queue.length) return res(st.queue.shift());
    if (st.closed) return res({ type: "close", ...st.closed });
    const t = setTimeout(() => res({ type: "timeout" }), ms || 30000);
    st.waiters.push(m => { clearTimeout(t); res(m); });
  });
  window.sizes = [0, 1, 125, 126, 65535, 65536, 1048576];
  return true;
}
"""


@unittest.skipIf(sync_playwright is None, "Playwright is not installed: NOT MEASURED")
@unittest.skipIf(chrome_path() is None, "no Chromium executable (set YUMI_TEST_CHROME): NOT MEASURED")
class TestChromium(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compat = A.build(COMPAT)
        cls.deflate_srv = A.Server(compat, [0, "deflate=1", "protocols=proto-b,proto-a"])
        cls.plain_srv = A.Server(compat, [0, "deflate=0", "protocols=proto-b,proto-a"])
        cls.required_srv = A.Server(compat, [0, "deflate=1", "protocols=only-this", "required=1"])
        cls.web_srv = WebServer(A.build(WEBAPP), [0, "deflate=1"])
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=chrome_path(), args=["--no-sandbox"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        for s in (cls.deflate_srv, cls.plain_srv, cls.required_srv, cls.web_srv):
            s.close()

    def page(self, port):
        """A page loaded from `port` (the server itself or a Spy in front of it): its origin is that address, which is what std.web checks the Origin header against."""
        ctx = self.browser.new_context()
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.set_default_timeout(180000)
        page.goto("http://127.0.0.1:%d/health" % port)
        page.evaluate(JS)
        return page

    # ------------------------------------------------------------------ subprotocols
    def test_the_chosen_subprotocol(self):
        page = self.page(self.deflate_srv.port)
        url = "ws://127.0.0.1:%d/ws" % self.deflate_srv.port
        got = page.evaluate("async (url) => { const out = {}; for (const offer of [['proto-a', 'proto-b'], ['proto-a'], ['x', 'proto-b'], ['nothing-in-common']]) { const st = await open(url, offer); out[offer.join(',')] = [st.opened, st.ws.protocol]; if (st.opened) st.ws.close(); } return out; }", url)
        # the application's order of preference (proto-b first) decides, not the order of the browser's list
        self.assertEqual(got["proto-a,proto-b"], [True, "proto-b"])
        self.assertEqual(got["proto-a"], [True, "proto-a"])
        self.assertEqual(got["x,proto-b"], [True, "proto-b"])
        # nothing in common: the server accepts the upgrade without a Sec-WebSocket-Protocol header (RFC 6455 4.2.2 leaves that to the application), and Chromium, which
        # offered protocols, treats the missing answer as a failed handshake (the connection never opens)
        self.assertEqual(got["nothing-in-common"], [False, ""])

    def test_the_subprotocol_is_visible_to_the_handler_of_the_server(self):
        page = self.page(self.deflate_srv.port)
        url = "ws://127.0.0.1:%d/ws" % self.deflate_srv.port
        info = page.evaluate("async (url) => { const st = await open(url, ['proto-a']); st.ws.send('!info'); const m = await next(st); st.ws.close(); return m.data; }", url)
        self.assertEqual(info, '{"protocol":"proto-a","compressed":true}')

    def test_a_required_subprotocol_that_is_missing_refuses_the_handshake(self):
        page = self.page(self.required_srv.port)
        url = "ws://127.0.0.1:%d/ws" % self.required_srv.port
        got = page.evaluate("async (url) => { const a = await open(url, ['other']); const b = await open(url); const c = await open(url, ['only-this']); const r = [a.opened, a.closed.code, b.opened, c.opened, c.ws.protocol]; c.ws.close(); return r; }", url)
        self.assertEqual(got, [False, 1006, False, True, "only-this"])

    def test_subprotocols_on_the_std_web_route(self):
        page = self.page(self.web_srv.port)
        url = "ws://127.0.0.1:%d/strict" % self.web_srv.port
        got = page.evaluate("""async (url) => {
            const a = await open(url, ['chat.v1', 'chat.v2']); const first = (await next(a)).data; const p = a.ws.protocol; const e = a.ws.extensions; a.ws.close();
            const b = await open(url, ['nothing']); const c = await open(url);
            return [p, first, e, b.opened, c.opened]; }""", url)
        self.assertEqual(got[0], "chat.v2")
        self.assertEqual(got[1], "protocol=chat.v2 compressed=true")
        self.assertIn("permessage-deflate", got[2])
        self.assertEqual(got[3:], [False, False])

    # ------------------------------------------------------------------ extensions
    def test_chromium_negotiates_permessage_deflate_when_the_server_enabled_it(self):
        for srv, want in ((self.deflate_srv, True), (self.plain_srv, False), (self.web_srv, True)):
            path = "/echo" if srv is self.web_srv else "/ws"
            spy = Spy(srv.port)
            self.addCleanup(spy.close)
            page = self.page(spy.port)
            ext = page.evaluate("async (url) => { const st = await open(url); const e = st.ws.extensions; st.ws.close(); return e; }", "ws://127.0.0.1:%d%s" % (spy.port, path))
            offer = [h for h in spy.heads["c2s"][0].split("\r\n") if h.lower().startswith("sec-websocket-extensions")]
            self.assertEqual(offer, ["Sec-WebSocket-Extensions: permessage-deflate; client_max_window_bits"], spy.heads["c2s"][0])
            if want:
                self.assertEqual(ext, "permessage-deflate; server_no_context_takeover; client_no_context_takeover")
            else:
                self.assertEqual(ext, "")

    # ------------------------------------------------------------------ messages
    def echo_sizes(self, srv, path, binary):
        spy = Spy(srv.port)
        self.addCleanup(spy.close)
        page = self.page(spy.port)
        url = "ws://127.0.0.1:%d%s" % (spy.port, path)
        result = page.evaluate("""async ([url, binary]) => {
            const st = await open(url); const bad = [];
            for (const n of sizes) {
              const text = jsonish(n); st.ws.send(text); const m = await next(st);
              if (m.type !== 'text' || m.data !== text) bad.push(['text', n, m.type, m.data && m.data.length]);
              if (binary) {
                for (const [kind, data] of [['noise', rnd(n, 99 + n)], ['pattern', pattern(n)]]) {
                  if (kind === 'pattern' && n > 100000) continue;     // 1 MiB of a 251-byte pattern is a compression ratio of 250: over the default limit of 128
                  st.ws.send(data); const b = await next(st);
                  if (b.type !== 'binary' || !same(b.data, data)) bad.push([kind, n, b.type, b.data && b.data.length]);
                }
              }
            }
            const ext = st.ws.extensions; st.ws.close(); return {bad, ext}; }""", [url, binary])
        self.assertEqual(result["bad"], [])
        return result["ext"], spy

    def test_echo_of_texts_and_binaries_of_every_size_with_deflate(self):
        ext, spy = self.echo_sizes(self.deflate_srv, "/ws", True)
        self.assertIn("permessage-deflate", ext)
        # the wire shows compressed frames in both directions: Chromium compressed what it sent, the server what it answered
        c2s = [f for f in spy.frames["c2s"] if f[0] in (1, 2)]
        s2c = [f for f in spy.frames["s2c"] if f[0] in (1, 2)]
        self.assertTrue(any(f[1] == 4 for f in c2s), c2s[:20])
        self.assertTrue(any(f[1] == 4 for f in s2c), s2c[:20])
        self.assertTrue(all(f[1] in (0, 4) for f in c2s + s2c))
        # a 1-byte or 0-byte message is below the server's threshold: its answer is plain
        small = [f for f in s2c if f[3] <= 1]
        self.assertTrue(small and all(f[1] == 0 for f in small), small)

    def test_echo_of_texts_and_binaries_of_every_size_without_deflate(self):
        ext, spy = self.echo_sizes(self.plain_srv, "/ws", True)
        self.assertEqual(ext, "")
        self.assertTrue(all(f[1] == 0 for f in spy.frames["c2s"] + spy.frames["s2c"]))

    def test_echo_of_texts_through_std_web(self):
        ext, spy = self.echo_sizes(self.web_srv, "/echo", False)
        self.assertIn("permessage-deflate", ext)
        self.assertTrue(any(f[1] == 4 for f in spy.frames["s2c"]))

    def test_large_compressible_messages_arrive_intact(self):
        spy = Spy(self.deflate_srv.port)
        self.addCleanup(spy.close)
        page = self.page(spy.port)
        url = "ws://127.0.0.1:%d/ws" % spy.port
        bad = page.evaluate("""async (url) => {
            const st = await open(url, ['proto-a']); const bad = [];
            st.ws.send('!gen 300000'); let m = await next(st); if (m.type !== 'text' || m.data !== genText(300000)) bad.push(['gen', m.type, m.data && m.data.length]);
            st.ws.send('!genbin 1000000'); m = await next(st); if (m.type !== 'binary' || !same(m.data, pattern(1000000))) bad.push(['genbin', m.type, m.data && m.data.length]);
            st.ws.send('!rand 500000'); m = await next(st); if (m.type !== 'binary' || !same(m.data, noise(500000))) bad.push(['rand', m.type, m.data && m.data.length]);
            st.ws.send('!gen 1048576'); m = await next(st); if (m.type !== 'text' || m.data !== genText(1048576)) bad.push(['gen1m', m.type, m.data && m.data.length]);
            st.ws.close(); return bad; }""", url)
        self.assertEqual(bad, [])
        s2c = [f for f in spy.frames["s2c"] if f[0] in (1, 2)]
        self.assertEqual([f[1] for f in s2c], [4, 4, 0, 4])           # the random bytes do not get shorter: sent plain
        self.assertLess(s2c[0][3], 5000)                             # 300000 bytes of JSON: a few KB on the wire
        self.assertLess(s2c[1][3], 20000)

    def test_ping_is_answered_with_pong_by_the_browser(self):
        for srv in (self.deflate_srv, self.plain_srv):
            page = self.page(srv.port)
            got = page.evaluate("async (url) => { const st = await open(url); st.ws.send('!ping xyz'); const a = await next(st); const b = await next(st, 10000); st.ws.close(); return [a.data, b.data]; }", "ws://127.0.0.1:%d/ws" % srv.port)
            self.assertEqual(got, ["pinged", "pong:xyz"])

    def test_server_initiated_close_with_a_code_and_a_reason(self):
        for srv, path in ((self.deflate_srv, "/ws"), (self.plain_srv, "/ws"), (self.web_srv, "/echo")):
            page = self.page(srv.port)
            got = page.evaluate("""async (url) => {
                const out = [];
                for (const cmd of ['!close 4001 goodbye', '!close 1000 normal closure', '!close 3999 ' + 'r'.repeat(120), '!close 1001 going away']) {
                  const st = await open(url); st.ws.send(cmd); const m = await next(st, 20000); out.push([m.type, m.code, m.reason, m.wasClean]); }
                return out; }""", "ws://127.0.0.1:%d%s" % (srv.port, path))
            self.assertEqual(got, [["close", 4001, "goodbye", True], ["close", 1000, "normal closure", True], ["close", 3999, "r" * 120, True], ["close", 1001, "going away", True]])

    def test_a_close_without_a_status_code_is_seen_as_1005(self):
        page = self.page(self.plain_srv.port)
        got = page.evaluate("async (url) => { const st = await open(url); st.ws.send('!close 0'); const m = await next(st, 20000); return [m.type, m.code, m.wasClean]; }", "ws://127.0.0.1:%d/ws" % self.plain_srv.port)
        self.assertEqual(got, ["close", 1005, True])

    def test_the_browser_closes_with_a_code_and_the_server_answers(self):
        page = self.page(self.deflate_srv.port)
        got = page.evaluate("async (url) => { const st = await open(url); st.ws.close(4004, 'client done'); const m = await next(st, 20000); return [m.type, m.code, m.reason, m.wasClean]; }", "ws://127.0.0.1:%d/ws" % self.deflate_srv.port)
        # the server echoes the status code (RFC 6455 5.5.1 says it SHOULD); the reason is not repeated
        self.assertEqual(got, ["close", 4004, "", True])

    def test_a_fragmented_message_arrives_whole(self):
        page = self.page(self.deflate_srv.port)
        got = page.evaluate("async (url) => { const st = await open(url); st.ws.send('!frag'); const m = await next(st); st.ws.close(); return [m.type, m.data]; }", "ws://127.0.0.1:%d/ws" % self.deflate_srv.port)
        self.assertEqual(got, ["text", "abc"])

    def test_a_message_over_the_limit_is_closed_with_1009(self):
        for srv, path in ((self.deflate_srv, "/ws"), (self.plain_srv, "/ws"), (self.web_srv, "/echo")):
            page = self.page(srv.port)
            got = page.evaluate("async (url) => { const st = await open(url); st.ws.send(jsonish(1048577)); const m = await next(st, 30000); return [m.type, m.code]; }", "ws://127.0.0.1:%d%s" % (srv.port, path))
            self.assertEqual(got, ["close", 1009], (srv, path))

    def test_the_servers_are_alive_after_all_this(self):
        for s in (self.deflate_srv, self.plain_srv, self.required_srv):
            self.assertTrue(s.alive())
        self.assertTrue(self.web_srv.alive())

    def test_two_sockets_of_a_std_web_room_in_one_page(self):
        page = self.page(self.web_srv.port)
        url = "ws://127.0.0.1:%d/room" % self.web_srv.port
        got = page.evaluate("""async (url) => {
            const a = await open(url); const b = await open(url); await next(a); await next(b);
            const text = jsonish(5000); a.ws.send(text);
            const reply = await next(a); const heard = await next(b);
            a.ws.send('!count'); const count = await next(a);
            a.ws.close(); b.ws.close();
            return [reply.data, heard.data === text, count.data, a.ws.extensions.includes('permessage-deflate')]; }""", url)
        self.assertEqual(got, ["sent 1", True, "2", True])


if __name__ == "__main__":
    unittest.main()
