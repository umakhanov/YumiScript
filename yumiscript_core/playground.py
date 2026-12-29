"""Checked browser target and a loopback-only source editor."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import secrets
import sys
import webbrowser

from .frontend import YumiScriptError, Parser
from .native import Emitter

JS_RUNTIME = """
const checked = x => {
  if (BigInt.asIntN(64, x) !== x) throw Error("integer overflow");
  return x;
};
const add = (a,b) => checked(a+b);
const sub = (a,b) => checked(a-b);
const mul = (a,b) => checked(a*b);
"""


def javascript(source):
    emitter = Emitter('js')
    for node in Parser(source, '<browser>').program():
        emitter.statement(node)
    return JS_RUNTIME + '\n' + '\n'.join(emitter.lines)


WORKER_HEAD = '''let count = 0;
const output = s => {
  if (++count > 5000) throw Error("output limit reached");
  postMessage(s);
};
'''
WORKER_TAIL = '\npostMessage(null);'
RUNNER = '''
let active, timer;
function run(code) {
  if (active) active.terminate();
  clearTimeout(timer);
  const out = document.querySelector("pre");
  out.textContent = "";
  const url = URL.createObjectURL(new Blob([code], {type:"text/javascript"}));
  const worker = new Worker(url);
  active = worker;
  URL.revokeObjectURL(url);
  function stop() { clearTimeout(timer); worker.terminate(); }
  worker.onmessage = e => {
    if (e.data === null) stop();
    else out.append(document.createTextNode(e.data + "\\n"));
  };
  worker.onerror = e => { out.append(e.message); stop(); };
  timer = setTimeout(() => { out.append("Execution time limit reached"); stop(); }, 3000);
}
'''
STYLE = '''body{font:16px system-ui;margin:2em auto;padding:0 1em;max-width:56em}
textarea,pre{font:16px monospace;box-sizing:border-box;width:100%;padding:1em;background:#f2f5f8}
button{font:inherit;padding:.45em 1em}pre{min-height:4em;white-space:pre-wrap}'''


def standalone_html(source):
    code = WORKER_HEAD + javascript(source) + WORKER_TAIL
    return ('<!doctype html><meta charset=utf-8><title>YumiScript</title><style>' + STYLE
            + '</style><h1>YumiScript</h1><pre></pre><script>' + RUNNER
            + '\nrun(' + json.dumps(code).replace('<', '\\u003c') + ');</script>')


PAGE = '''<!doctype html><meta charset="utf-8"><title>YumiScript Playground</title>
<style>STYLE_HERE</style><h1>YumiScript Playground</h1>
<p>Browser target · int, bool, arithmetic, conditions and while loops.</p>
<textarea rows="9" aria-label="YumiScript source">var n = 1
while n &lt; 6 {
    print(n * n)
    n = n + 1
}</textarea>
<p><button>Run</button></p><pre aria-live="polite"></pre><script>
RUNNER_HERE
const token = location.hash.slice(1);
document.querySelector("button").onclick = async () => {
  try {
    const response = await fetch("/compile", {method:"POST",
      headers:{"X-YumiScript-Token":token},body:document.querySelector("textarea").value});
    const result = await response.text();
    if (response.ok) run(result);
    else document.querySelector("pre").textContent = result;
  } catch (e) { document.querySelector("pre").textContent = e.message; }
};
</script>'''.replace('STYLE_HERE', STYLE).replace('RUNNER_HERE', RUNNER)


class PlaygroundHandler(BaseHTTPRequestHandler):
    def send_body(self, status, body, content_type='text/plain'):
        data = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type + '; charset=utf-8')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        return self.headers.get('Host') == self.server.authority

    def do_GET(self):
        if self.path != '/' or not self.valid_host():
            self.send_body(404, 'Unknown page')
            return
        self.send_body(200, PAGE, 'text/html')

    def do_POST(self):
        if self.path != '/compile' or not self.valid_host() or not secrets.compare_digest(
            self.headers.get('X-YumiScript-Token', '').encode(), self.server.token.encode()
        ):
            self.send_body(403, 'Forbidden')
            return
        try:
            length = int(self.headers.get('Content-Length', '-1'))
            if not 0 <= length <= 8192:
                self.send_body(413, 'Maximum 8192 UTF-8 bytes')
                return
            raw = self.rfile.read(length)
            code = javascript(raw.decode('utf-8'))
        except (YumiScriptError, UnicodeError, RecursionError, ValueError) as exc:
            self.send_body(400, str(exc))
            return
        self.send_body(200, WORKER_HEAD + code + WORKER_TAIL)

    def log_message(self, fmt, *args):
        pass


def make_server():
    server = HTTPServer(('127.0.0.1', 0), PlaygroundHandler)
    server.token = secrets.token_urlsafe(24)
    server.authority = f'127.0.0.1:{server.server_port}'
    return server


def launch():
    with make_server() as server:
        url = f'http://{server.authority}/#{server.token}'
        print(url, flush=True)
        webbrowser.open(url)
        server.serve_forever()
