"""permessage-deflate (RFC 7692) and subprotocol/extension negotiation in pure YumiScript (selfhost/std/_ws.yus, selfhost/build/deflate.yus), H3.

Oracles: Python's zlib (raw DEFLATE, the same format permessage-deflate uses) and independent tables written from RFC 6455 4.1/4.2.2 and RFC 7692 5-7.
Probe programs are compiled with the seed compiler (profile v3) and run natively; the table tests also run on the Python reference runner, which
executes the same _ws.yus.  The compression/decompression tests are native only (the reference interpreter is far too slow for them).

Covered: the negotiation parsers (offers, parameters, malformed input), the client-side checks of the server's answer, deflate_sync/inflate_message
against zlib for a corpus and several window sizes, limits on the DECOMPRESSED size (1009), the ratio limit, invalid data (1007), a trailing garbage
after a final block, RSV1 rules of the frame decoder and the message assembler (1002), invalid UTF-8 after inflation (1007)."""
import json
import random
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAIL = b"\x00\x00\xff\xff"
BASE = "permessage-deflate; server_no_context_takeover; client_no_context_takeover"


def build(lines, tmp):
    program = tmp / "probe.yus"
    program.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
    built = subprocess.run([str(ROOT / "bootstrap" / "yumic-seed"), "build", str(program), "-o", str(tmp / "probe"), "--profile=v3"],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    assert built.returncode == 0, built.stdout + built.stderr
    return program, env


def run(lines, reference=True, args=()):
    """The output lines of a probe program, native and (when asked) on the reference runner."""
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        tmp = Path(tmp)
        program, env = build(lines, tmp)
        commands = [("native", [str(tmp / "probe")] + [str(a) for a in args])]
        if reference:
            commands.append(("reference", [sys.executable, str(ROOT / "yumiscript.py"), "run", str(program)]))
        outputs = {}
        for name, command in commands:
            done = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
            assert done.returncode == 0, name + ": " + done.stderr
            outputs[name] = done.stdout.split("\n")[:-1]
        return outputs


def client_frame(opcode, payload, fin=True, rsv=0, mask=b"\x11\x22\x33\x44"):
    """An independent writer of masked client frames (struct); rsv is the 3-bit RSV field (4 = RSV1)."""
    head = bytes([(0x80 if fin else 0) | (rsv << 4) | opcode])
    size = len(payload)
    if size < 126:
        head += bytes([0x80 | size])
    elif size < 65536:
        head += bytes([0x80 | 126]) + struct.pack(">H", size)
    else:
        head += bytes([0x80 | 127]) + struct.pack(">Q", size)
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def wire_of(data, level=6, wbits=15):
    """What a conforming sender puts on the wire: raw DEFLATE, sync flush, the 00 00 ff ff tail removed (RFC 7692 7.2.1)."""
    c = zlib.compressobj(level, zlib.DEFLATED, -wbits)
    out = c.compress(data) + c.flush(zlib.Z_SYNC_FLUSH)
    assert out.endswith(TAIL)
    return out[:-4]


def corpus():
    rng = random.Random(7692)
    yield "empty", b""
    yield "one byte", b"a"
    yield "short text", b"Hello"
    yield "run of x", b"x" * 300
    yield "noise 1000", rng.randbytes(1000)
    yield "json", json.dumps([{"id": i, "name": "user%d" % i, "tags": ["a", "b", "c"]} for i in range(200)]).encode()
    yield "repeated 8", b"abcdefgh" * 5000
    yield "noise 70000", rng.randbytes(70000)
    yield "sawtooth 100000", bytes(i % 251 for i in range(100000))
    yield "text 40000", ("The quick brown fox jumps over the lazy dog. " * 900).encode()


HELPERS = ['import std.collections as collections', 'import std.json as json', 'import std.files as files', 'import std.cli as cli',
           'import "../selfhost/std/_ws.yus" as ws',
           'fn show(x) { print(json.encode(x)) }']


class Negotiation(unittest.TestCase):
    """Parsers and checkers of the handshake headers; written from the RFCs, executed natively and by the reference runner."""

    def table(self, call, cases):
        lines = ['import std.json as json', 'import "../selfhost/std/_ws.yus" as ws', 'fn show(x) { print(json.encode(x)) }']
        for case in cases:
            lines.append("show(" + call(json.dumps(case[0])) + ")")
        for name, got in run(lines).items():
            self.assertEqual(len(got), len(cases), name)
            for case, line in zip(cases, got):
                self.assertEqual(json.loads(line), case[1], f"{name}: {case[0]!r}")

    def test_subprotocol_lists(self):
        self.table(lambda a: f"ws.ws_parse_protocols({a})", [
            ("chat", ["chat"]), ("chat, superchat", ["chat", "superchat"]), ("chat,superchat", ["chat", "superchat"]),
            (" chat ,\tsuperchat ", ["chat", "superchat"]), ("a.b-c_d", ["a.b-c_d"]), ("v1+json", ["v1+json"]), ("CHAT, chat", ["CHAT", "chat"]),
            ("", None), ("chat,,x", None), ("chat,", None), (",chat", None), ("chat, chat", None), ("a b", None), ("a;b", None), ("a/b", None),
            ('"chat"', None), ("a=b", None), ("c\u00e4t", None), ("chat\x01", None), ("x" * 5 + "(", None)])

    def test_token_rule(self):
        self.table(lambda a: f"ws.ws_is_token({a})", [
            ("a", True), ("Abc-9", True), ("!#$%&'*+-.^_`|~", True), ("", False), (" ", False), ("a b", False), ("a,b", False), ("a;b", False),
            ("a(b", False), ("a)b", False), ("a<b", False), ("a>b", False), ("a@b", False), ("a:b", False), ("a\\b", False), ('a"b', False),
            ("a/b", False), ("a[b", False), ("a]b", False), ("a?b", False), ("a=b", False), ("a{b", False), ("a}b", False), ("\u00e9", False),
            ("a\x7f", False), ("a\nb", False)])

    def test_server_preference_decides_and_names_are_case_sensitive(self):
        lines = ['import std.json as json', 'import "../selfhost/std/_ws.yus" as ws', 'fn show(x) { print(json.encode(x)) }']
        cases = [(["b", "a"], ["a", "c"], "a"), (["b"], ["a", "c"], None), (["a", "b"], ["b", "a"], "b"), (["a", "b"], ["a", "b"], "a"),
                 (["A"], ["a"], None), ([], ["a"], None), (["a"], [], None), (["x", "y", "z"], ["z", "y"], "z")]
        for offered, supported, _ in cases:
            lines.append(f"show(ws.ws_choose_protocol({json.dumps(offered)}, {json.dumps(supported)}))")
        for name, got in run(lines).items():
            self.assertEqual([json.loads(x) for x in got], [c[2] for c in cases], name)

    def test_extension_header_parsing(self):
        def ext(name, *params):
            return {"name": name, "params": [list(p) for p in params]}
        self.table(lambda a: f"ws.ws_parse_extensions({a})", [
            ("permessage-deflate", [ext("permessage-deflate")]),
            ("permessage-deflate; client_max_window_bits", [ext("permessage-deflate", ("client_max_window_bits", None))]),
            ("permessage-deflate; client_max_window_bits=12; server_no_context_takeover",
             [ext("permessage-deflate", ("client_max_window_bits", "12"), ("server_no_context_takeover", None))]),
            ('permessage-deflate; server_max_window_bits="9"', [ext("permessage-deflate", ("server_max_window_bits", "9"))]),
            ('foo; a="x,y"; b=3, bar', [ext("foo", ("a", "x,y"), ("b", "3")), ext("bar")]),
            ('foo; a="q\\"uote"', [ext("foo", ("a", 'q"uote'))]),
            ("  foo ;  a=1  ,  bar  ", [ext("foo", ("a", "1")), ext("bar")]),
            ("foo,,bar", [ext("foo"), ext("bar")]),
            (",foo,", [ext("foo")]),
            ("", []), ("   ", []),
            ("foo;", None), (";x", None), ("foo;;a", None), ("foo; =3", None), ("foo; a=", None), ('foo; a="abc', None), ('foo; a="abc\\', None),
            ("foo bar", None), ("foo; a=b c", None), ("fo(o", None), ("foo; a=b=c", None), ("foo\x01", None), ("f\u00f6o", None)])

    def test_server_side_negotiation_of_permessage_deflate(self):
        bits = lambda n: BASE + f"; server_max_window_bits={n}"
        yes = lambda response, b=15: {"accepted": True, "response": response, "bits": b}
        no = {"accepted": False}
        self.table(lambda a: f"ws.ws_negotiate_deflate({a})", [
            ("permessage-deflate", yes(BASE)),
            ("permessage-deflate; client_max_window_bits", yes(BASE)),                               # what Chromium and Firefox send
            ("permessage-deflate; client_max_window_bits=12", yes(BASE)),
            ("permessage-deflate; client_no_context_takeover; server_no_context_takeover", yes(BASE)),
            ("permessage-deflate; server_max_window_bits=10", yes(bits(10), 10)),
            ("permessage-deflate; server_max_window_bits=15", yes(bits(15), 15)),
            ("permessage-deflate; server_max_window_bits=8", yes(bits(8), 8)),
            ('permessage-deflate; server_max_window_bits="9"', yes(bits(9), 9)),
            ("PERMESSAGE-DEFLATE", yes(BASE)),
            ("permessage-deflate;client_max_window_bits;server_max_window_bits=11", yes(bits(11), 11)),
            ("foo, permessage-deflate", yes(BASE)),
            ("permessage-deflate; bogus, permessage-deflate; server_max_window_bits=9", yes(bits(9), 9)),
            ("permessage-deflate; bogus, permessage-deflate", yes(BASE)),
            ("permessage-deflate; server_max_window_bits=20, permessage-deflate; server_max_window_bits=12", yes(bits(12), 12)),
            ("permessage-deflate, permessage-deflate; server_max_window_bits=9", yes(BASE)),
            # offers the server has to decline (RFC 7692 5.1): unknown parameter, bad or missing value, repeated parameter
            ("permessage-deflate; bogus", no),
            ("permessage-deflate; server_max_window_bits=7", no),
            ("permessage-deflate; server_max_window_bits=16", no),
            ("permessage-deflate; server_max_window_bits=08", no),
            ("permessage-deflate; server_max_window_bits=+9", no),
            ("permessage-deflate; server_max_window_bits=abc", no),
            ("permessage-deflate; server_max_window_bits", no),
            ("permessage-deflate; client_max_window_bits=7", no),
            ("permessage-deflate; client_max_window_bits=x", no),
            ("permessage-deflate; server_no_context_takeover=1", no),
            ("permessage-deflate; client_no_context_takeover=\"\"", no),
            ("permessage-deflate; server_no_context_takeover; server_no_context_takeover", no),
            ("permessage-deflate; client_max_window_bits; client_max_window_bits", no),
            ("permessage-deflate; server_max_window_bits=9; server_max_window_bits=10", no),
            ("x-webkit-deflate-frame", no),
            ("foo", no),
            ("", no),
            # malformed: null (the caller decides what a malformed header means; the server answers 400 only when deflate is enabled)
            ("permessage-deflate;;", None), ("permessage-deflate; ", None), ("permessage-deflate;=1", None), ('permessage-deflate; a="b', None),
            ("permessage deflate", None), ("permessage-deflate; server_max_window_bits=", None), ("\x01", None)])

    def test_client_checks_the_servers_answer(self):
        def call(case):
            value, offered = case
            return f"ws.ws_check_deflate_response({json.dumps(value)}, {json.dumps(offered)})"
        cases = [
            ((None, True), {"deflate": False}), ((None, False), {"deflate": False}), (("", True), {"deflate": False}),
            (("permessage-deflate; server_no_context_takeover", True), {"deflate": True}),
            ((BASE, True), {"deflate": True}),
            (("permessage-deflate; server_no_context_takeover; client_no_context_takeover; server_max_window_bits=10", True), {"deflate": True}),
            (('permessage-deflate; server_no_context_takeover; server_max_window_bits="9"', True), {"deflate": True}),
            (("Permessage-Deflate; Server_No_Context_Takeover", True), {"deflate": True}),
        ]
        errors = [
            ("permessage-deflate", True),                                                            # context takeover that this client does not implement
            ("permessage-deflate; client_no_context_takeover", True),
            ("permessage-deflate; server_no_context_takeover", False),                              # not offered
            ("foo", True), ("foo", False),
            ("permessage-deflate; server_no_context_takeover, foo", True),
            ("permessage-deflate; server_no_context_takeover, permessage-deflate; server_no_context_takeover", True),
            ("permessage-deflate; server_no_context_takeover; client_max_window_bits=10", True),     # never offered
            ("permessage-deflate; server_no_context_takeover; bogus", True),
            ("permessage-deflate; server_no_context_takeover; server_no_context_takeover", True),
            ("permessage-deflate; server_no_context_takeover; server_max_window_bits=7", True),
            ("permessage-deflate; server_no_context_takeover; server_max_window_bits", True),
            ("permessage-deflate; server_no_context_takeover=1", True),
            ("permessage-deflate; server_no_context_takeover;;", True),
        ]
        lines = ['import std.json as json', 'import "../selfhost/std/_ws.yus" as ws', 'fn show(x) { print(json.encode(x)) }']
        for case, _ in cases:
            lines.append("show(" + call(case) + ")")
        for case in errors:
            lines.append("show(" + call(case) + ")")
        for name, got in run(lines).items():
            self.assertEqual(len(got), len(cases) + len(errors), name)
            for (case, want), line in zip(cases, got):
                self.assertEqual(json.loads(line), want, f"{name}: {case!r}")
            for case, line in zip(errors, got[len(cases):]):
                value = json.loads(line)
                self.assertEqual(list(value), ["error"], f"{name}: {case!r} -> {line}")
                self.assertTrue(value["error"])

    def test_client_offer_and_subprotocol_answer(self):
        lines = ['import std.json as json', 'import "../selfhost/std/_ws.yus" as ws', 'fn show(x) { print(json.encode(x)) }', 'show(ws.ws_deflate_offer())']
        answers = [(None, ["chat", "x"], {"protocol": None}), ("chat", ["chat", "x"], {"protocol": "chat"}), (" x ", ["chat", "x"], {"protocol": "x"}),
                   ("other", ["chat", "x"], "error"), ("chat, x", ["chat", "x"], "error"), ("", ["chat"], "error"), ("CHAT", ["chat"], "error"),
                   ("chat", [], "error"), ("a b", ["a b"], "error")]
        for value, offered, _ in answers:
            lines.append(f"show(ws.ws_check_protocol_response({json.dumps(value)}, {json.dumps(offered)}))")
        for name, got in run(lines).items():
            self.assertEqual(json.loads(got[0]), "permessage-deflate; client_no_context_takeover; server_no_context_takeover", name)
            for (value, offered, want), line in zip(answers, got[1:]):
                parsed = json.loads(line)
                if want == "error":
                    self.assertEqual(list(parsed), ["error"], f"{name}: {value!r}")
                else:
                    self.assertEqual(parsed, want, f"{name}: {value!r}")


class DeflateCodec(unittest.TestCase):
    """deflate_sync / inflate_message through the ws helpers, compared with zlib on both sides (native only: the reference interpreter is too slow)."""

    def test_our_compressor_is_read_by_zlib_and_our_decompressor_reads_zlib(self):
        params = [(8, 15), (48, 15), (1, 15), (8, 9), (8, 10), (48, 12)]
        levels = [(6, 15), (1, 15), (9, 15), (6, 9), (6, 12), (0, 15)]
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            tmp = Path(tmp)
            plan = []
            for name, data in corpus():
                for chain, bits in params:
                    plan.append(("def", name, data, chain, bits))
                for level, wbits in levels:
                    plan.append(("inf", name, data, level, wbits))
            lines = list(HELPERS) + [
                'fn d(dir, i, chain, bits) { files.write_bytes(dir + "/z" + str(i) + ".bin", ws.ws_deflate_message(files.read_bytes(dir + "/d" + str(i) + ".bin"), chain, bits)) }',
                'fn u(dir, i) {',
                '    let r = ws.ws_inflate_message(files.read_bytes(dir + "/c" + str(i) + ".bin"), 100000000, 0)',
                '    if collections.contains(r, "error") { print(str(i) + ":error:" + str(r["error"])) } else { files.write_bytes(dir + "/o" + str(i) + ".bin", r["data"]); print(str(i) + ":ok") }',
                '}',
                'let dir = cli.args()[0]']
            for i, (kind, name, data, a, b) in enumerate(plan):
                if kind == "def":
                    (tmp / f"d{i}.bin").write_bytes(data)
                    lines.append(f"d(dir, {i}, {a}, {b})")
                else:
                    (tmp / f"c{i}.bin").write_bytes(wire_of(data, a, b))
                    lines.append(f"u(dir, {i})")
            out = run(lines, reference=False, args=[tmp])["native"]
            bad = []
            for i, (kind, name, data, a, b) in enumerate(plan):
                if kind == "def":
                    comp = (tmp / f"z{i}.bin").read_bytes()
                    wbits = max(b, 9)
                    z = zlib.decompressobj(-wbits)
                    try:
                        back = z.decompress(comp + TAIL)
                        ok = back == data and not z.eof and not comp.endswith(TAIL)
                    except zlib.error as exc:
                        ok = False
                        print("zlib:", exc)
                    if not ok:
                        bad.append(f"deflate {name} chain={a} bits={b}")
                else:
                    if f"{i}:ok" not in out or (tmp / f"o{i}.bin").read_bytes() != data:
                        bad.append(f"inflate {name} level={a} wbits={b}")
            self.assertEqual(bad, [])
            self.assertEqual(len(out), sum(1 for p in plan if p[0] == "inf"))
            print(f"DEFLATE-ORACLE cases={len(plan)} failures={len(bad)}")

    def test_empty_message_is_one_zero_byte_and_decodes_to_nothing(self):
        # RFC 7692, section 7.2.3, subsection 6: an empty message compresses to a single 0x00 byte (an empty stored-less block after the tail is removed)
        self.assertEqual(wire_of(b""), b"\x00")
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            tmp = Path(tmp)
            (tmp / "w.bin").write_bytes(b"\x00")
            (tmp / "e.bin").write_bytes(b"")
            lines = list(HELPERS) + ['let dir = cli.args()[0]',
                                     'let r = ws.ws_inflate_message(files.read_bytes(dir + "/w.bin"), 10, 128)', 'show(r)',
                                     'files.write_bytes(dir + "/z.bin", ws.ws_deflate_message(files.read_bytes(dir + "/e.bin"), 8, 15))']
            out = run(lines, reference=False, args=[tmp])["native"]
            self.assertEqual(json.loads(out[0]), {"data": []})
            z = zlib.decompressobj(-15)
            self.assertEqual(z.decompress((tmp / "z.bin").read_bytes() + TAIL), b"")

    def test_limits_ratio_and_invalid_data(self):
        zeros = b"\x00" * 100000
        w_zeros = wire_of(zeros, 9)
        ratio_cases = []
        lines = list(HELPERS) + [
            'fn t(name, wire_hex, limit, ratio) {',
            '    let r = ws.ws_inflate_message(files.read_bytes(wire_hex), limit, ratio)',
            '    if collections.contains(r, "error") { print(name + " error " + str(r["error"])) } else { print(name + " ok " + str(len(r["data"]))) }',
            '}', 'let dir = cli.args()[0]']
        expect = []
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            tmp = Path(tmp)

            def case(name, wire, limit, ratio, want):
                (tmp / f"{name}.bin").write_bytes(wire)
                lines.append(f't("{name}", dir + "/{name}.bin", {limit}, {ratio})')
                expect.append(f"{name} {want}")
            case("exact", w_zeros, 100000, 0, "ok 100000")
            case("over", w_zeros, 99999, 0, "error 1009")
            case("half", w_zeros, 50000, 0, "error 1009")
            floor = max(65536, 128 * len(w_zeros))
            case("ratio_default_floor", w_zeros, 10 ** 8, 128, "error 1009" if len(zeros) > floor else "ok 100000")
            case("ratio_off", w_zeros, 10 ** 8, 0, "ok 100000")
            small = b"\x00" * 60000
            case("under_floor", wire_of(small, 9), 10 ** 8, 128, "ok 60000")
            case("ratio_1", wire_of(b"ab" * 40000, 9), 10 ** 8, 1, "error 1009")                      # floor is 64 KiB: 80000 > 65536
            case("ratio_1_small", wire_of(b"ab" * 20000, 9), 10 ** 8, 1, "ok 40000")
            noise = random.Random(5).randbytes(20000)
            case("noise_ratio", wire_of(noise, 6), 10 ** 8, 128, "ok 20000")
            for name, garbage in (("garbage1", b"\xff\xff\xff"), ("garbage2", b"\x07"), ("garbage3", b"\x01\x02\x03\x04"), ("garbage4", b"\x02\x03"), ("truncated", w_zeros[:-3])):
                case(name, garbage, 10 ** 6, 0, "error 1007")
            # block type 3 is reserved; a stored block with a wrong NLEN
            case("reserved_block", b"\x07\x00", 1000, 0, "error 1007")
            case("stored_bad_nlen", b"\x00\x05\x00\x00\x00hello", 1000, 0, "error 1007")
            # a final block is accepted (RFC 7692, section 7.2.3, subsection 4); anything after it is not
            c = zlib.compressobj(6, zlib.DEFLATED, -15)
            final = c.compress(b"final block message " * 20) + c.flush()
            case("final_ok", final, 10 ** 6, 0, "ok 400")
            case("final_trailing", final + b"\x07\x00\xaa", 10 ** 6, 0, "error 1007")
            case("final_trailing_zero", final + b"\x00", 10 ** 6, 0, "error 1007")
            # a stored block (level 0) is a legal message
            case("stored", wire_of(b"stored data" * 10, 0), 1000, 0, "ok 110")
            out = run(lines + ['print("end")'], reference=False, args=[tmp])["native"]
        self.assertEqual(out[:-1], expect)

    def test_distance_beyond_the_window_is_not_produced(self):
        # a window of 2^9 bytes: every match distance of our output must be < 512, which zlib with a 9-bit window verifies (it rejects farther ones)
        data = (b"0123456789abcdef" * 8 + bytes(range(256)) * 2) * 40
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            tmp = Path(tmp)
            (tmp / "d.bin").write_bytes(data)
            lines = list(HELPERS) + ['let dir = cli.args()[0]',
                                     'files.write_bytes(dir + "/z.bin", ws.ws_deflate_message(files.read_bytes(dir + "/d.bin"), 48, 9))']
            run(lines, reference=False, args=[tmp])
            comp = (tmp / "z.bin").read_bytes()
        z = zlib.decompressobj(-9)
        self.assertEqual(z.decompress(comp + TAIL), data)
        self.assertLess(len(comp), len(data) // 2)


class FramesAndAssembler(unittest.TestCase):
    """RSV1 in the frame decoder and the message assembler (RFC 7692 6, 7.2); executed natively and by the reference runner."""

    PRELUDE = ['import std.collections as collections', 'import "../selfhost/std/_ws.yus" as ws', 'import "../ecosystem/codec.yus" as codec',
               'fn show(r) {', '    if r == null { return "need" }',
               '    if collections.contains(r, "error") { return "error:" + str(r["error"]) }',
               '    var fin = 0', '    if r["fin"] { fin = 1 }', '    var z = 0', '    if r["rsv1"] { z = 1 }',
               '    return "frame:" + str(r["opcode"]) + ":" + str(fin) + ":" + str(z) + ":" + codec.hex(r["payload"])', '}',
               'fn ev(r) {', '    if r == null { return "none" }', '    if collections.contains(r, "error") { return "error:" + str(r["error"]) }',
               '    if r["type"] == "text" { return "text:" + r["data"] }', '    if r["type"] == "binary" { return "binary:" + codec.hex(r["data"]) }',
               '    if r["type"] == "close" { return "close:" + str(r["code"]) + ":" + r["reason"] }',
               '    return r["type"] + ":" + codec.hex(r["data"])', '}']

    def test_decode_ex_rsv_rules(self):
        payload = b"abc"
        cases = [  # (frame bytes, allow_rsv1, expected)
            (client_frame(1, payload, rsv=4), True, "frame:1:1:1:" + payload.hex()),
            (client_frame(2, payload, rsv=4), True, "frame:2:1:1:" + payload.hex()),
            (client_frame(0, payload, rsv=4, fin=False), True, "frame:0:0:1:" + payload.hex()),     # the decoder passes it on; the assembler rejects it
            (client_frame(1, payload, rsv=0), True, "frame:1:1:0:" + payload.hex()),
            (client_frame(1, payload, rsv=4), False, "error:1002"),
            (client_frame(1, payload, rsv=2), True, "error:1002"),
            (client_frame(1, payload, rsv=1), True, "error:1002"),
            (client_frame(1, payload, rsv=6), True, "error:1002"),
            (client_frame(1, payload, rsv=5), True, "error:1002"),
            (client_frame(1, payload, rsv=7), True, "error:1002"),
            (client_frame(9, payload, rsv=4), True, "error:1002"),                                  # control frames never carry RSV1
            (client_frame(10, payload, rsv=4), True, "error:1002"),
            (client_frame(8, b"\x03\xe8", rsv=4), True, "error:1002"),
        ]
        lines = list(self.PRELUDE)
        for data, allow, _ in cases:
            lines.append(f'print(show(ws.ws_decode_ex(codec.from_hex("{data.hex()}"), 0, 1048576, true, {str(allow).lower()})))')
        # the old entry point never allows RSV1
        lines.append(f'print(show(ws.ws_decode(codec.from_hex("{client_frame(1, payload, rsv=4).hex()}"), 0, 1048576, true)))')
        want = [c[2] for c in cases]
        want_old = "error:1002"
        for name, got in run(lines).items():
            self.assertEqual(got[:-1], want, name)
            self.assertEqual(got[-1], want_old, name)

    def test_server_frames_with_rsv1(self):
        lines = list(self.PRELUDE)
        want = []
        for opcode, fin, rsv1 in ((1, True, True), (2, True, True), (1, False, True), (0, True, False), (1, True, False)):
            for size in (0, 5, 125, 126, 70000):
                data = bytes((i * 7 + 3) % 251 for i in range(size))
                lines.append(f'print(codec.hex(ws.ws_frame_rsv({opcode}, codec.from_hex("{data.hex()}"), {str(fin).lower()}, null, {str(rsv1).lower()})))')
                b0 = opcode | (0x80 if fin else 0) | (0x40 if rsv1 else 0)
                if size < 126:
                    head = bytes([b0, size])
                elif size < 65536:
                    head = bytes([b0, 126]) + struct.pack(">H", size)
                else:
                    head = bytes([b0, 127]) + struct.pack(">Q", size)
                want.append((head + data).hex())
        for name, got in run(lines).items():
            self.assertEqual(got, want, name)

    def test_assembler_with_compression(self):
        def f(op, data, fin=True, rsv1=False):
            return dict(opcode=op, fin=fin, payload=data, rsv1=rsv1)
        text = "compress me, compress me, compress me - ".encode() * 20
        binary = bytes(range(256)) * 8
        zt, zb = wire_of(text), wire_of(binary)
        half = len(zt) // 2
        scenarios = [
            ("compressed text", [f(1, zt, rsv1=True)], 100000, 128, ["text:" + text.decode()]),
            ("compressed binary", [f(2, zb, rsv1=True)], 100000, 128, ["binary:" + binary.hex()]),
            ("plain text", [f(1, b"plain")], 100000, 128, ["text:plain"]),
            ("plain after compressed", [f(1, zt, rsv1=True), f(1, b"plain"), f(2, zb, rsv1=True)], 100000, 128,
             ["text:" + text.decode(), "text:plain", "binary:" + binary.hex()]),
            ("fragmented compressed", [f(1, zt[:half], False, True), f(0, zt[half:])], 100000, 128, ["none", "text:" + text.decode()]),
            ("three fragments", [f(2, zb[:10], False, True), f(0, zb[10:50], False), f(0, zb[50:])], 100000, 128, ["none", "none", "binary:" + binary.hex()]),
            ("ping between fragments", [f(1, zt[:half], False, True), f(9, b"p"), f(0, zt[half:])], 100000, 128, ["none", "ping:70", "text:" + text.decode()]),
            ("empty compressed message", [f(1, b"\x00", rsv1=True)], 100, 128, ["text:"]),
            ("empty compressed binary", [f(2, b"\x00", rsv1=True)], 100, 128, ["binary:"]),
            ("rsv1 on a continuation", [f(1, zt[:half], False, True), f(0, zt[half:], True, True)], 100000, 128, ["none", "error:1002"]),
            ("rsv1 continuation of a plain message", [f(1, b"ab", False), f(0, b"cd", True, True)], 100000, 128, ["none", "error:1002"]),
            ("bad deflate data", [f(1, b"\xff\xff\xff", rsv1=True)], 100000, 128, ["error:1007"]),
            ("compressed invalid utf-8", [f(1, wire_of(b"\xff\xfe\xfd"), rsv1=True)], 100000, 128, ["error:1007"]),
            ("compressed binary may be anything", [f(2, wire_of(b"\xff\xfe\xfd"), rsv1=True)], 100000, 128, ["binary:fffefd"]),
            ("decompressed too big", [f(1, wire_of(b"a" * 5000), rsv1=True)], 4999, 0, ["error:1009"]),
            ("decompressed exactly the limit", [f(1, wire_of(b"a" * 5000), rsv1=True)], 5000, 0, ["text:" + "a" * 5000]),
            ("ratio bomb", [f(2, wire_of(b"\x00" * 1000000, 9), rsv1=True)], 100000000, 128, ["error:1009"]),
            ("ratio switched off", [f(2, wire_of(b"\x00" * 300000, 9), rsv1=True)], 100000000, 0, ["binary:" + "00" * 300000]),
            ("wire too big", [f(2, b"\x00" * 3000, True, True)], 1000, 0, ["error:1009"]),
            ("close is untouched", [f(8, b"\x03\xe8bye")], 100, 128, ["close:1000:bye"]),
            ("after an error the next message works", [f(1, b"\xff", rsv1=True), f(1, b"ok")], 100, 128, ["error:1007", "text:ok"]),
        ]
        lines = list(self.PRELUDE)
        want = []
        for idx, (name, items, limit, ratio, outs) in enumerate(scenarios):
            lines.append(f"let s{idx} = ws.ws_assembler_z({limit}, {ratio})")
            for item in items:
                frame = ('{"opcode": %d, "fin": %s, "payload": codec.from_hex("%s"), "rsv1": %s}'
                         % (item["opcode"], str(item["fin"]).lower(), item["payload"].hex(), str(item["rsv1"]).lower()))
                lines.append(f"print(ev(ws.ws_push(s{idx}, {frame})))")
            want.append((name, outs))
        flat_names = [n for n, outs in want for _ in outs]
        flat = [o for _, outs in want for o in outs]
        for name, got in run(lines, reference=False).items():
            self.assertEqual(len(got), len(flat), name)
            for scenario, expected, line in zip(flat_names, flat, got):
                self.assertEqual(line, expected, f"{name}: {scenario}")

    def test_plain_assembler_refuses_rsv1(self):
        lines = list(self.PRELUDE) + ['let s = ws.ws_assembler(100)',
                                      'print(ev(ws.ws_push(s, {"opcode": 1, "fin": true, "payload": [97], "rsv1": true})))',
                                      'print(ev(ws.ws_push(s, {"opcode": 1, "fin": true, "payload": [97], "rsv1": false})))',
                                      'print(ev(ws.ws_push(s, {"opcode": 1, "fin": true, "payload": [98]})))']
        for name, got in run(lines).items():
            self.assertEqual(got, ["error:1002", "text:a", "text:b"], name)

    def test_wire_limit_is_a_little_above_the_message_limit(self):
        lines = list(self.PRELUDE) + [f"print(ws.ws_wire_limit({n}))" for n in (0, 1024, 1048576, 16777216)]
        for name, got in run(lines).items():
            # max + max/1024 + 64 (stored blocks add 5 bytes per 64 KiB; a Huffman block a few bytes)
            self.assertEqual(got, [str(n + n // 1024 + 64) for n in (0, 1024, 1048576, 16777216)], name)


if __name__ == "__main__":
    unittest.main()
