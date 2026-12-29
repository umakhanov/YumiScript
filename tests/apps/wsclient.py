"""A small RFC 6455 client over raw sockets, written for the tests (an independent implementation: the oracle for ecosystem/websocket).
Everything can be done wrongly on purpose: unmasked frames, reserved bits, bad opcodes, arbitrary lengths."""
import base64
import os
import socket
import struct


class Closed(Exception):
    pass


def accept_of(key):
    import hashlib
    return base64.b64encode(hashlib.sha1(key.encode() + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()).decode()


class WS:
    def __init__(self, port, path="/ws", headers=None, key=None, version="13", connection="Upgrade", upgrade="websocket", method="GET", http_version="HTTP/1.1", timeout=5, handshake=True):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.buf = b""
        self.key = key if key is not None else base64.b64encode(os.urandom(16)).decode()
        self.response = None
        if handshake:
            lines = ["%s %s %s" % (method, path, http_version), "Host: 127.0.0.1:%d" % port]
            if upgrade:
                lines.append("Upgrade: " + upgrade)
            if connection:
                lines.append("Connection: " + connection)
            if self.key:
                lines.append("Sec-WebSocket-Key: " + self.key)
            if version:
                lines.append("Sec-WebSocket-Version: " + version)
            for k, v in (headers or {}).items():
                lines.append("%s: %s" % (k, v))
            self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
            self.response = self.read_http_head()

    def read_http_head(self):
        while b"\r\n\r\n" not in self.buf:
            c = self.sock.recv(65536)
            if not c:
                break
            self.buf += c
        head, _, self.buf = self.buf.partition(b"\r\n\r\n")
        lines = head.decode("latin1").split("\r\n")
        status = int(lines[0].split()[1])
        headers = {}
        for l in lines[1:]:
            k, _, v = l.partition(":")
            headers[k.strip().lower()] = v.strip()
        return {"status": status, "headers": headers, "line": lines[0]}

    # -- sending
    def send_frame(self, opcode, payload=b"", fin=True, mask=True, rsv=0, length_override=None, mask_key=None):
        b0 = (128 if fin else 0) | (rsv << 4) | opcode
        n = len(payload) if length_override is None else length_override
        header = bytes([b0])
        m = 128 if mask else 0
        if n < 126:
            header += bytes([m | n])
        elif n < 65536:
            header += bytes([m | 126]) + struct.pack(">H", n)
        else:
            header += bytes([m | 127]) + struct.pack(">Q", n)
        if mask:
            key = mask_key or os.urandom(4)
            body = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
            self.sock.sendall(header + key + body)
        else:
            self.sock.sendall(header + payload)

    def send_text(self, text, **kw):
        self.send_frame(1, text.encode(), **kw)

    def send_binary(self, data, **kw):
        self.send_frame(2, data, **kw)

    def send_close(self, code=None, reason=b"", raw=None):
        payload = raw if raw is not None else (b"" if code is None else struct.pack(">H", code) + reason)
        self.send_frame(8, payload)

    # -- receiving
    def _need(self, n):
        while len(self.buf) < n:
            c = self.sock.recv(65536)
            if not c:
                raise Closed("connection closed (have %d of %d bytes)" % (len(self.buf), n))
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
        assert not (b1 & 128), "server frames must not be masked"
        self._need(off + n)
        payload = self.buf[off:off + n]
        self.buf = self.buf[off + n:]
        return {"fin": bool(b0 & 128), "rsv": (b0 >> 4) & 7, "opcode": b0 & 15, "payload": payload}

    def recv_message(self, answer_pings=True):
        """The next data message (text -> str, binary -> bytes); control frames on the way are returned as ('ping'|'pong'|'close', payload) when they are the next thing."""
        parts, kind = [], None
        while True:
            f = self.recv_frame()
            op = f["opcode"]
            if op == 9:
                if answer_pings:
                    self.send_frame(10, f["payload"])
                    continue
                return ("ping", f["payload"])
            if op == 10:
                return ("pong", f["payload"])
            if op == 8:
                return ("close", f["payload"])
            if op in (1, 2):
                kind = op
            parts.append(f["payload"])
            if f["fin"]:
                data = b"".join(parts)
                return data.decode() if kind == 1 else data

    def expect_close(self, code):
        m = self.recv_message()
        assert isinstance(m, tuple) and m[0] == "close", m
        got = struct.unpack(">H", m[1][:2])[0] if len(m[1]) >= 2 else None
        assert got == code, "close code %r, expected %r" % (got, code)
        return m[1][2:]

    def at_eof(self, timeout=3):
        """True when the server closes the TCP connection (any further bytes are drained first)."""
        self.sock.settimeout(timeout)
        try:
            while True:
                c = self.sock.recv(65536)
                if not c:
                    return True
        except (socket.timeout, ConnectionResetError):
            return False

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass
