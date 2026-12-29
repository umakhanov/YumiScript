from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
import unittest

from yumiscript import execute, root


class Provider(BaseHTTPRequestHandler):
    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if message['model'] == 'unavailable':
            self.send_error(503)
            return
        self.send_response(200)
        self.end_headers()
        if message.get('stream'):
            self.wfile.write(b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n')
        else:
            body = {'choices':[{'message':{'content':'{"ok":true}'}}]}
            self.wfile.write(json.dumps(body).encode())

    def log_message(self, fmt, *args):
        pass


class ProviderTests(unittest.TestCase):
    def test_sse_structured_and_failure(self):
        with HTTPServer(('127.0.0.1', 0), Provider) as server:
            thread = Thread(target=server.serve_forever, kwargs={'poll_interval':0.05}, daemon=True)
            thread.start()
            source = '''
import std.ai as ai
let client = ai.client(endpoint, "", "ready")
let result = ai.structured(client, [])
var chunks = []
fn add(text) { chunks = append(chunks, text) }
ai.stream(client, [], add)
var caught = ""
try { ai.chat(ai.client(endpoint, "", "unavailable"), []) } catch e { caught = e }
'''
            env = root()
            env.define('endpoint', f'http://127.0.0.1:{server.server_port}/v1')
            try:
                execute(source, env)
            finally:
                server.shutdown()
                thread.join(3)
            self.assertEqual(env.get('result'),{'ok':True})
            self.assertEqual(env.get('chunks'),['hi'])
            self.assertIn('HTTP 503',env.get('caught'))
