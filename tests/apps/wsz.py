"""Stage H3: an independent RFC 6455 / RFC 7692 peer over raw sockets, written for the tests, with Python's zlib as the oracle of the DEFLATE bytes.

WSZ is a client (on top of the raw client of wsclient.py): it offers subprotocols and permessage-deflate in the handshake, compresses with zlib (raw DEFLATE, sync flush,
the 00 00 FF FF tail stripped, as RFC 7692 7.2.1 says), sets RSV1 on the first frame only, and inflates what the server sends.  Everything can be done wrongly on purpose.
RawServer is a one-connection-at-a-time WebSocket SERVER with the same zlib handling, for the tests of the YumiScript client.
Python is used only in the tests; the programs under test are native ELFs without Python."""
import base64
import hashlib
import os
import socket
import struct
import threading
import time
import zlib

from wsclient import WS, Closed, accept_of  # noqa: F401  (re-exported)

TAIL = b"\x00\x00\xff\xff"
OFFER_DEFAULT = "permessage-deflate; client_max_window_bits"      # what Chromium and Firefox offer


def deflate_message(data, level=6, wbits=15):
    """RFC 7692 7.2.1: raw DEFLATE, sync flush, the trailing 00 00 FF FF removed (a new compressor per message: no context takeover)."""
    c = zlib.compressobj(level, zlib.DEFLATED, -wbits)
    out = c.compress(data) + c.flush(zlib.Z_SYNC_FLUSH)
    assert out.endswith(TAIL)
    return out[:-4]


def inflate_message(data, limit=None):
    """RFC 7692 7.2.2: append 00 00 FF FF and inflate (zlib is the oracle)."""
    d = zlib.decompressobj(-15)
    out = d.decompress(data + TAIL) if limit is None else d.decompress(data + TAIL, limit)
    return out


class WSZ(WS):
    """handshake(...) is the constructor of WS; extensions / protocols are given as the raw header text.  After the handshake: self.protocol, self.extensions (the
    answer's header values or None) and self.deflate (True when the answer carries permessage-deflate)."""

    def __init__(self, port, protocols=None, extensions=None, **kw):
        headers = dict(kw.pop("headers", None) or {})
        if protocols is not None:
            headers["Sec-WebSocket-Protocol"] = protocols if isinstance(protocols, str) else ", ".join(protocols)
        if extensions is not None:
            headers["Sec-WebSocket-Extensions"] = extensions
        super().__init__(port, headers=headers, **kw)
        r = self.response["headers"] if self.response else {}
        self.protocol = r.get("sec-websocket-protocol")
        self.extensions = r.get("sec-websocket-extensions")
        self.deflate = bool(self.extensions and "permessage-deflate" in self.extensions)

    # -- sending (compressed)
    def send_text_z(self, text, level=6, fragments=1, rsv_on_all=False):
        self.send_message_z(1, text.encode() if isinstance(text, str) else text, level, fragments, rsv_on_all)

    def send_binary_z(self, data, level=6, fragments=1, rsv_on_all=False):
        self.send_message_z(2, data, level, fragments, rsv_on_all)

    def send_message_z(self, opcode, data, level=6, fragments=1, rsv_on_all=False):
        packed = deflate_message(data, level)
        step = max(1, -(-len(packed) // fragments))
        pieces = [packed[i:i + step] for i in range(0, len(packed), step)] or [b""]
        for k, piece in enumerate(pieces):
            op = opcode if k == 0 else 0
            rsv = 4 if (k == 0 or rsv_on_all) else 0
            self.send_frame(op, piece, fin=(k == len(pieces) - 1), rsv=rsv)

    # -- receiving
    def recv_message_z(self, answer_pings=True):
        """Like recv_message, but a message whose first frame has RSV1 is inflated.  Returns (value, compressed)."""
        parts, kind, compressed = [], None, False
        while True:
            f = self.recv_frame()
            op = f["opcode"]
            if op == 9:
                if answer_pings:
                    self.send_frame(10, f["payload"])
                    continue
                return (("ping", f["payload"]), False)
            if op == 10:
                return (("pong", f["payload"]), False)
            if op == 8:
                return (("close", f["payload"]), False)
            if op in (1, 2):
                kind = op
                compressed = bool(f["rsv"] & 4)
                assert f["rsv"] & 3 == 0, "RSV2/3 set by the server"
            else:
                assert f["rsv"] == 0, "RSV bits on a continuation frame"
            parts.append(f["payload"])
            if f["fin"]:
                data = b"".join(parts)
                if compressed:
                    data = inflate_message(data)
                return ((data.decode() if kind == 1 else data), compressed)


class RawServer:
    """A listening raw-socket WebSocket server (one handler thread per connection) for the tests of the YumiScript CLIENT.  `script(sock, request)` runs after the 101 answer;
    `request` is {"line", "path", "headers"} of the handshake; `answer` decides the handshake headers: a dict of extra response headers, or a callable(request) -> dict."""

    def __init__(self, script, answer=None, status=101):
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(16)
        self.port = self.listener.getsockname()[1]
        self.script = script
        self.answer = answer or {}
        self.status = status
        self.requests = []
        self.errors = []
        self.completed = 0          # connections whose script has ended (the tests wait for it before they look at `errors`)
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(conn,), daemon=True).start()

    def serve(self, s):
        s.settimeout(15)
        try:
            raw = b""
            while b"\r\n\r\n" not in raw:
                chunk = s.recv(4096)
                if not chunk:
                    return
                raw += chunk
            head, _, rest = raw.partition(b"\r\n\r\n")
            lines = head.decode("latin1").split("\r\n")
            headers = {}
            for l in lines[1:]:
                k, _, v = l.partition(":")
                headers[k.strip().lower()] = v.strip()
            request = {"line": lines[0], "path": lines[0].split(" ")[1], "headers": headers}
            self.requests.append(request)
            extra = self.answer(request) if callable(self.answer) else self.answer
            key = headers["sec-websocket-key"].encode()
            accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
            out = b"HTTP/1.1 %d Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " % self.status + accept + b"\r\n"
            for k, v in extra.items():
                out += ("%s: %s\r\n" % (k, v)).encode()
            s.sendall(out + b"\r\n")
            ctx = ServerSide(s, rest)
            self.script(ctx, request)
        except (EOFError, OSError, Closed):
            pass
        except Exception as e:   # a failed assertion in a script is reported by the test through self.errors
            self.errors.append(repr(e))
        finally:
            try:
                s.close()
            except OSError:
                pass
            self.completed += 1

    def wait_completed(self, n=1, timeout=10):
        end = time.time() + timeout
        while self.completed < n and time.time() < end:
            time.sleep(0.05)
        return self.completed >= n

    def close(self):
        try:
            self.listener.close()
        except OSError:
            pass


class ServerSide:
    """The connection as the server script sees it: frames in (masked, from the client under test) and frames out (unmasked)."""

    def __init__(self, sock, buf=b""):
        self.sock = sock
        self.buf = buf

    def _need(self, n):
        while len(self.buf) < n:
            c = self.sock.recv(65536)
            if not c:
                raise Closed("eof")
            self.buf += c

    def recv_frame(self):
        self._need(2)
        b0, b1 = self.buf[0], self.buf[1]
        n, off = b1 & 127, 2
        if n == 126:
            self._need(4)
            n, off = struct.unpack(">H", self.buf[2:4])[0], 4
        elif n == 127:
            self._need(10)
            n, off = struct.unpack(">Q", self.buf[2:10])[0], 10
        masked = bool(b1 & 128)
        self._need(off + (4 if masked else 0) + n)
        if masked:
            key = self.buf[off:off + 4]
            data = bytes(c ^ key[i % 4] for i, c in enumerate(self.buf[off + 4:off + 4 + n]))
            off += 4
        else:
            data = self.buf[off:off + n]
        self.buf = self.buf[off + n:]
        return {"fin": bool(b0 & 128), "rsv": (b0 >> 4) & 7, "opcode": b0 & 15, "payload": data, "masked": masked}

    def recv_message(self):
        """The next data message, inflated when RSV1 is set: (opcode, bytes, compressed); control frames on the way are answered (pings) or returned as ('close', payload)."""
        parts, kind, compressed = [], None, False
        while True:
            f = self.recv_frame()
            assert f["masked"], "the client sent an unmasked frame"
            op = f["opcode"]
            if op == 9:
                self.send_frame(10, f["payload"])
                continue
            if op == 10:
                continue
            if op == 8:
                return ("close", f["payload"], False)
            if op in (1, 2):
                kind = op
                compressed = bool(f["rsv"] & 4)
                assert f["rsv"] & 3 == 0
            else:
                assert f["rsv"] == 0
            parts.append(f["payload"])
            if f["fin"]:
                data = b"".join(parts)
                if compressed:
                    data = inflate_message(data)
                return (kind, data, compressed)

    def send_frame(self, opcode, payload=b"", fin=True, rsv=0):
        b0 = (128 if fin else 0) | (rsv << 4) | opcode
        n = len(payload)
        head = bytes([b0])
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += bytes([126]) + struct.pack(">H", n)
        else:
            head += bytes([127]) + struct.pack(">Q", n)
        self.sock.sendall(head + payload)

    def send_message(self, opcode, data, compress=False, level=6, fragments=1):
        if not compress:
            self.send_frame(opcode, data)
            return
        packed = deflate_message(data, level)
        step = max(1, -(-len(packed) // fragments))
        pieces = [packed[i:i + step] for i in range(0, len(packed), step)] or [b""]
        for k, piece in enumerate(pieces):
            self.send_frame(opcode if k == 0 else 0, piece, fin=(k == len(pieces) - 1), rsv=4 if k == 0 else 0)

    def send_close(self, code=1000, reason=b""):
        self.send_frame(8, struct.pack(">H", code) + reason)
