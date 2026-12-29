"""WebSocket codec in pure YumiScript (selfhost/std/_ws.yus), checked against the Python reference (yumiscript_core/web_ext.py) and RFC 6455.

One probe program is compiled with the seed compiler (profile v3) and run natively and by the Python reference runner; both must print
exactly what the Python reference codec / the model below computes.  Vectors are written independently of the code under test (struct)."""
import base64
import hashlib
import io
import json
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from yumiscript_core import web_ext  # noqa: E402

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
RFC_KEY, RFC_ACCEPT = "dGhlIHNhbXBsZSBub25jZQ==", "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
SIZES = [0, 1, 2, 125, 126, 127, 300, 65535, 65536, 70000]


def expected(key):
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode()


def payload_of(size, seed=1):
    return bytes((i * 31 + seed) % 251 for i in range(size))


def client_frame(opcode, payload, fin=True, mask=b"\x11\x22\x33\x44", rsv=0, length_override=None):
    """An independent writer of masked client frames (struct)."""
    head = bytes([(0x80 if fin else 0) | (rsv << 4) | opcode])
    size = len(payload)
    flag = 0x80 if mask is not None else 0
    if size < 126:
        head += bytes([flag | size])
    elif size < 65536:
        head += bytes([flag | 126]) + struct.pack(">H", size)
    else:
        head += bytes([flag | 127]) + struct.pack(">Q", size)
    if mask is None:
        return head + payload
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def ref_decode(data, max_payload=web_ext.MAX_WS_MESSAGE):
    """What the reference reader says about a COMPLETE buffer: 'need' | 'error:CODE' | 'frame:OP:FIN:HEX'."""
    stream = io.BytesIO(data)

    def read(n):
        chunk = stream.read(n)
        if len(chunk) != n:
            raise EOFError
        return chunk
    try:
        fin, opcode, payload = web_ext.ws_read_frame(read, max_payload)
    except EOFError:
        return "need"
    except web_ext.ProtocolError as exc:
        return f"error:{exc.code}"
    return f"frame:{opcode}:{int(fin)}:{payload.hex()}"


def run(lines, tmp_root):
    with tempfile.TemporaryDirectory(dir=tmp_root) as tmp:
        tmp = Path(tmp)
        program = tmp / "probe.yus"
        program.write_text("\n".join(lines) + "\n", encoding="utf-8")
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        built = subprocess.run([str(ROOT / "bootstrap" / "yumic-seed"), "build", str(program), "-o", str(tmp / "probe"), "--profile=v3"],
                               cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
        assert built.returncode == 0, built.stdout + built.stderr
        outputs = {}
        for name, command in (("native", [str(tmp / "probe")]), ("reference", [sys.executable, str(ROOT / "yumiscript.py"), "run", str(program)])):
            done = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
            assert done.returncode == 0, name + ": " + done.stderr
            outputs[name] = done.stdout.split("\n")[:-1]
        return outputs


PRELUDE = ['import std.json as json', 'import "../selfhost/std/_ws.yus" as ws', 'import "../ecosystem/codec.yus" as codec',
           'fn show(r) {', '    if r == null { return "need" }',
           '    if collections.contains(r, "error") { return "error:" + str(r["error"]) }',
           '    var fin = 0', '    if r["fin"] { fin = 1 }',
           '    return "frame:" + str(r["opcode"]) + ":" + str(fin) + ":" + codec.hex(r["payload"])', '}']
PRELUDE.insert(1, 'import std.collections as collections')


class Handshake(unittest.TestCase):
    def test_reference_values(self):
        self.assertEqual(expected(RFC_KEY), RFC_ACCEPT)
        self.assertEqual(web_ext.ws_accept(RFC_KEY), RFC_ACCEPT)

    def test_accept_and_key_validation_match_the_reference(self):
        rng = random.Random(6455)
        keys = [RFC_KEY] + [base64.b64encode(rng.randbytes(16)).decode() for _ in range(12)]
        bad = ["", "abc", "dGhlIHNhbXBsZSBub25jZQ", "dGhlIHNhbXBsZSBub25jZQ===", base64.b64encode(b"x" * 15).decode(),
               base64.b64encode(b"x" * 17).decode(), "!!!!" * 6, "dGhlIHNhbXBsZSBub25j ZQ=="]
        lines = list(PRELUDE)
        want = []
        for key in keys:
            lines.append(f"print(ws.ws_accept_key({json.dumps(key)}))")
            want.append(expected(key))
        for key in keys + bad:
            lines.append(f"print(ws.ws_valid_key({json.dumps(key)}))")
            want.append(str(web_ext.ws_valid_key(key)).lower())
        for name, got in run(lines, ROOT).items():
            self.assertEqual(got, want, name)


class Encoding(unittest.TestCase):
    def test_server_frames_match_the_reference_for_every_length_class(self):
        lines = list(PRELUDE)
        want = []
        for opcode in (1, 2, 9, 10):
            for size in SIZES:
                if opcode >= 8 and size > 125:
                    continue
                data = payload_of(size, opcode)
                lines.append(f"print(codec.hex(ws.ws_frame({opcode}, codec.from_hex({json.dumps(data.hex())}))))")
                want.append(web_ext.ws_frame(opcode, data).hex())
        for name, got in run(lines, ROOT).items():
            self.assertEqual(got, want, name)

    def test_masked_client_frames_and_fragments(self):
        lines = list(PRELUDE)
        want = []
        for size in (0, 5, 126, 70000):
            data = payload_of(size, 3)
            for fin in (True, False):
                lines.append(f'print(codec.hex(ws.ws_frame_ex(2, codec.from_hex({json.dumps(data.hex())}), {str(fin).lower()}, [17, 34, 51, 68])))')
                want.append(client_frame(2, data, fin).hex())
        for name, got in run(lines, ROOT).items():
            self.assertEqual(got, want, name)


class Decoding(unittest.TestCase):
    def vectors(self):
        out = []
        for size in SIZES:
            for opcode in (1, 2):
                out.append(client_frame(opcode, payload_of(size, opcode)))
        out += [client_frame(8, b"\x03\xe8bye"), client_frame(9, b"ping"), client_frame(10, b""), client_frame(0, b"tail", fin=False),
                client_frame(1, b"x", fin=False), client_frame(2, payload_of(300), mask=b"\xff\x00\xaa\x55")]
        # protocol violations the reference also reports
        out += [client_frame(1, b"x", rsv=1), client_frame(1, b"x", rsv=4), client_frame(1, b"unmasked", mask=None),
                client_frame(9, b"y" * 126), client_frame(8, b"z", fin=False), client_frame(9, b"p", fin=False)]
        return out

    def test_complete_frames_and_violations_match_the_reference(self):
        vectors = self.vectors()
        lines = list(PRELUDE)
        want = []
        for data in vectors:
            lines.append(f"print(show(ws.ws_decode(codec.from_hex({json.dumps(data.hex())}), 0, 1048576, true)))")
            want.append(ref_decode(data))
        self.assertFalse(any(w == "need" for w in want))
        for name, got in run(lines, ROOT).items():
            self.assertEqual(got, want, name)

    def test_size_limit_and_every_truncation(self):
        lines = list(PRELUDE)
        want = []
        big = client_frame(2, payload_of(300))
        lines.append(f"print(show(ws.ws_decode(codec.from_hex({json.dumps(big.hex())}), 0, 299, true)))")
        want.append(ref_decode(big, 299))
        lines.append(f"print(show(ws.ws_decode(codec.from_hex({json.dumps(big.hex())}), 0, 300, true)))")
        want.append(ref_decode(big, 300))
        for frame in (client_frame(1, b"hello"), client_frame(2, payload_of(130))):
            for cut in range(len(frame)):
                lines.append(f"print(show(ws.ws_decode(codec.from_hex({json.dumps(frame[:cut].hex())}), 0, 1000, true)))")
                want.append("need")
        for name, got in run(lines, ROOT).items():
            self.assertEqual(got, want, name)

    def test_position_next_and_back_to_back_frames(self):
        first, second = client_frame(1, b"one"), client_frame(2, payload_of(200, 7))
        both = first + second
        lines = list(PRELUDE) + [
            f'let buf = codec.from_hex({json.dumps(both.hex())})',
            'let a = ws.ws_decode(buf, 0, 1000, true)', 'let b = ws.ws_decode(buf, a["next"], 1000, true)',
            'print(a["next"])', 'print(b["next"])', 'print(show(b))', 'print(show(ws.ws_decode(buf, b["next"], 1000, true)))']
        want = [str(len(first)), str(len(both)), ref_decode(second), "need"]
        for name, got in run(lines, ROOT).items():
            self.assertEqual(got, want, name)

    def test_rfc_only_violations(self):
        # the reference answers these with other codes or not at all; the codec follows RFC 6455 (documented in the module header)
        top_bit = bytes([0x82, 0xFF]) + b"\x80" + b"\x00" * 7 + b"\x00" * 4
        reserved_opcode = client_frame(3, b"x")
        unmasked_ok = client_frame(1, b"hi", mask=None)
        lines = list(PRELUDE) + [
            f'print(show(ws.ws_decode(codec.from_hex({json.dumps(top_bit.hex())}), 0, 1000, true)))',
            f'print(show(ws.ws_decode(codec.from_hex({json.dumps(reserved_opcode.hex())}), 0, 1000, true)))',
            f'print(show(ws.ws_decode(codec.from_hex({json.dumps(unmasked_ok.hex())}), 0, 1000, false)))']
        want = ["error:1002", "error:1002", "frame:1:1:" + b"hi".hex()]
        for name, got in run(lines, ROOT).items():
            self.assertEqual(got, want, name)


class CloseAndMessages(unittest.TestCase):
    def test_close_payloads(self):
        cases = [(b"", "1005:"), (b"\x03\xe8", "1000:"), (b"\x03\xe8bye", "1000:bye"), (b"\x0b\xb8" + "тест".encode(), "3000:тест"),
                 (b"\x01", "error:1002"), (b"\x03\xed", "error:1002"), (b"\x03\xe8\xff\xfe", "error:1007"), (b"\x00\x00", "error:1002")]
        lines = list(PRELUDE) + ['fn close_show(r) {', '    if collections.contains(r, "error") { return "error:" + str(r["error"]) }',
                                 '    return str(r["code"]) + ":" + r["reason"]', '}']
        want = []
        for data, text in cases:
            lines.append(f"print(close_show(ws.ws_parse_close(codec.from_hex({json.dumps(data.hex())}))))")
            want.append(text)
        for code, reason in ((1000, ""), (1001, "going away"), (3000, "тест"), (1005, "")):
            lines.append(f"print(codec.hex(ws.ws_close_payload({code}, {json.dumps(reason, ensure_ascii=True)})))")
            want.append("" if code == 1005 else (struct.pack(">H", code) + reason.encode()).hex())
        for code in (999, 1000, 1004, 1005, 1006, 1011, 1012, 2999, 3000, 4999, 5000):
            lines.append(f"print(ws.ws_valid_close_code({code}))")
            want.append(str(code in (1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010, 1011) or 3000 <= code <= 4999).lower())
        for code in (1000, 1001, 1002, 1008, 1011, 2999, 3000, 4999, 5000):
            lines.append(f"print(ws.ws_valid_send_close_code({code}))")
            want.append(str(code in (1000, 1001, 1008, 1011) or 3000 <= code <= 4999).lower())
        for name, got in run(lines, ROOT).items():
            self.assertEqual(got, want, name)

    def test_message_assembly(self):
        def frames(*items):
            return [dict(opcode=op, fin=fin, payload=data) for op, fin, data in items]
        scenarios = {
            "text": (frames((1, True, b"hello")), 100),
            "fragmented text": (frames((1, False, b"hel"), (0, False, b"lo "), (0, True, "мир".encode())), 100),
            "ping between fragments": (frames((2, False, b"ab"), (9, True, b"p"), (0, True, b"cd")), 100),
            "binary": (frames((2, True, bytes(range(5)))), 100),
            "continuation first": (frames((0, True, b"x")), 100),
            "new message inside": (frames((1, False, b"a"), (2, True, b"b")), 100),
            "too big": (frames((1, False, b"a" * 60), (0, True, b"b" * 60)), 100),
            "bad utf8": (frames((1, True, b"\xff\xfe")), 100),
            "close": (frames((8, True, b"\x03\xe8ok")), 100),
            "bad close": (frames((8, True, b"\x03")), 100),
        }

        def model(items, limit):
            kind, parts, out = 0, b"", []
            for f in items:
                op, fin, data = f["opcode"], f["fin"], f["payload"]
                if op == 8:
                    if len(data) == 1:
                        out.append("error:1002")
                    else:
                        out.append("close:" + str(int.from_bytes(data[:2], "big") if data else 1005) + ":" + data[2:].decode())
                    continue
                if op in (9, 10):
                    out.append(("ping:" if op == 9 else "pong:") + data.hex())
                    continue
                if op == 0 and kind == 0:
                    out.append("error:1002")
                    continue
                if op != 0 and kind != 0:
                    out.append("error:1002")
                    continue
                if op != 0:
                    kind = op
                if len(parts) + len(data) > limit:
                    out.append("error:1009")
                    continue
                parts += data
                if not fin:
                    out.append("none")
                    continue
                try:
                    out.append("text:" + parts.decode() if kind == 1 else "binary:" + parts.hex())
                except UnicodeDecodeError:
                    out.append("error:1007")
                kind, parts = 0, b""
            return out

        lines = list(PRELUDE) + ['fn ev(r) {', '    if r == null { return "none" }', '    if collections.contains(r, "error") { return "error:" + str(r["error"]) }',
                                 '    if r["type"] == "text" { return "text:" + r["data"] }', '    if r["type"] == "binary" { return "binary:" + codec.hex(r["data"]) }',
                                 '    if r["type"] == "close" { return "close:" + str(r["code"]) + ":" + r["reason"] }',
                                 '    return r["type"] + ":" + codec.hex(r["data"])', '}']
        want = []
        for name, (items, limit) in scenarios.items():
            lines.append(f"let state_{len(want)} = ws.ws_assembler({limit})")
            first_index = len(want)
            for f in items:
                frame = (f'{{"opcode": {f["opcode"]}, "fin": {str(f["fin"]).lower()}, "payload": codec.from_hex({json.dumps(f["payload"].hex())})}}')
                lines.append(f"print(ev(ws.ws_push(state_{first_index}, {frame})))")
            want += model(items, limit)
            # the model collects one line per frame, so keep the same count of probe lines (computed above)
        for name, got in run(lines, ROOT).items():
            self.assertEqual(got, want, name)


if __name__ == "__main__":
    unittest.main()
