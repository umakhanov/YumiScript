"""0.4.8 language gaps (command-line arguments, ord/chr, Unicode classes, growth buffers, bytes, binary files).

Every program runs through the Python reference (AST evaluator and bytecode VM) and the independent Rust runtime; the
output, the error text and the exit status must be identical."""
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import nativebuild

ROOT = Path(__file__).resolve().parents[1]
CARGO = shutil.which("cargo")


def py(path, *args, vm=False):
    cmd = [sys.executable, str(ROOT / "yumiscript.py"), "run", *(["--vm"] if vm else []), str(path)]
    if args:
        cmd += ["--", *args]
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=path.parent)
    return done.stdout, done.stderr, done.returncode


def rust(binary, path, *args):
    cmd = [str(binary), "run", "--max-steps", "5000000", str(path)]
    if args:
        cmd += ["--", *args]
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=path.parent)
    return done.stdout, done.stderr, done.returncode


PROGRAMS = {
    "ord_chr": 'print(ord("A"), ord("я"), ord("😀"), chr(65), chr(1103), chr(128512), chr(0), len(chr(10)))',
    "ord_long": 'print(ord("ab"))',
    "ord_empty": 'print(ord(""))',
    "ord_int": 'print(ord(65))',
    "chr_negative": 'print(chr(-1))',
    "chr_surrogate": 'print(chr(55296))',
    "chr_huge": 'print(chr(1114112))',
    "chr_text": 'print(chr("a"))',
    "chr_bool": 'print(chr(true))',
    "classes": '''import std.string as s
print(s.is_letter("abcЯ"), s.is_letter("ab1"), s.is_letter(""), s.is_digit("123"), s.is_digit("٣٤"), s.is_digit("a"))
print(s.is_alnum("a1é"), s.is_alnum("a_1"), s.is_space(" \\t\\n"), s.is_space(" x"), s.is_space(""))
print(s.is_identifier("name"), s.is_identifier("_x1"), s.is_identifier("1x"), s.is_identifier("значение"), s.is_identifier(""), s.is_identifier("a-b"))
print(s.valid_code(0), s.valid_code(65), s.valid_code(55295), s.valid_code(55296), s.valid_code(57343), s.valid_code(57344), s.valid_code(1114111), s.valid_code(1114112), s.valid_code(-1))
''',
    "class_type": 'import std.string as s\nprint(s.is_letter(5))',
    "valid_type": 'import std.string as s\nprint(s.valid_code("a"))',
    "list_builder": '''import std.collections as c
let b = c.list_builder()
for i in range(6) {
    b.push(i * i)
}
b.extend([100, 200])
print(b.len(), len(b), b.last(), b.get(2), b.pop(), b.to_list())
b.set(0, "z")
b.reserve(100)
print(b.to_list(), b.take(), b.len())
b.push([1, 2])
let copy = b.to_list()
b.clear()
print(copy, b.to_list(), str(b))
''',
    "list_pop_empty": 'import std.collections as c\nlet b = c.list_builder()\nb.pop()',
    "list_last_empty": 'import std.collections as c\nlet b = c.list_builder()\nb.last()',
    "list_get_range": 'import std.collections as c\nlet b = c.list_builder()\nb.push(1)\nb.get(1)',
    "list_get_negative": 'import std.collections as c\nlet b = c.list_builder()\nb.push(1)\nb.get(-1)',
    "list_get_type": 'import std.collections as c\nlet b = c.list_builder()\nb.get("a")',
    "list_set_range": 'import std.collections as c\nlet b = c.list_builder()\nb.set(0, 1)',
    "list_extend_type": 'import std.collections as c\nlet b = c.list_builder()\nb.extend(5)',
    "list_reserve_bad": 'import std.collections as c\nlet b = c.list_builder()\nb.reserve(-1)',
    "unknown_method": 'import std.collections as c\nlet b = c.list_builder()\nb.nothing()',
    "unknown_method_bytes": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u7(1)',
    "identity": '''import std.collections as c
let a = c.list_builder()
let b = a
b.push(1)
print(a.len(), a == b, a == c.list_builder())
''',
    "string_builder": '''import std.collections as c
let sb = c.string_builder()
for i in range(3) {
    sb.push("é" + str(i))
}
sb.push("😀")
print(sb.to_string(), sb.len(), len(sb))
print(sb.take(), sb.len(), sb.to_string() == "")
sb.push("x")
sb.clear()
sb.reserve(10)
print(sb.len(), str(sb))
''',
    "string_push_type": 'import std.collections as c\nlet sb = c.string_builder()\nsb.push(1)',
    "byte_buffer": '''import std.collections as c
let b = c.byte_buffer()
b.put_u8(255)
b.put_u16_le(513)
b.put_u16_be(513)
b.put_u32_le(4294967295)
b.put_u32_be(16909060)
b.put_u64_le(18446744073709551615)
b.put_u64_be(72623859790382856)
b.put_i32_le(-2)
b.put_i64_be(-9223372036854775808)
b.put_i16_le(-3)
b.put_i8(-1)
b.push(7)
b.extend([1, 2, 3])
b.put_text("é😀")
print(b.len(), b.to_list())
print(b.read_u8(0), b.read_u16_le(1), b.read_u16_be(1), b.read_u32_le(5), b.read_u32_be(9), b.read_u64_le(13), b.read_u64_be(21))
print(b.read_i32_le(29), b.read_i64_be(33), b.read_i16_le(41), b.read_i8(43))
b.set_u32_le(0, 305419896)
b.set_i8(0, -5)
print(b.slice(0, 5), b.get(0))
b.set(1, 9)
b.pad_to(16)
b.pad_to(7, 255)
print(b.len(), b.pop(), b.slice(48, 50))
print(b.take() == b.to_list(), b.len())
''',
    "byte_text": '''import std.collections as c
let b = c.byte_buffer()
b.put_text("héllo")
print(b.to_text(), b.to_list())
b.push(255)
b.to_text()
''',
    "byte_push_range": 'import std.collections as c\nlet b = c.byte_buffer()\nb.push(256)',
    "byte_push_bool": 'import std.collections as c\nlet b = c.byte_buffer()\nb.push(true)',
    "byte_extend_bad": 'import std.collections as c\nlet b = c.byte_buffer()\nb.extend([1, 300])',
    "byte_put_range": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u8(256)',
    "byte_put_negative": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u32_le(-1)',
    "byte_put_i8_range": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_i8(128)',
    "byte_put_type": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u16_le("a")',
    "byte_put_big": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u64_le(18446744073709551616)',
    "byte_read_range": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u8(1)\nb.read_u16_le(0)',
    "byte_set_range": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u8(1)\nb.set_u32_le(0, 1)',
    "byte_read_negative": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u32_le(1)\nb.read_u8(-1)',
    "byte_slice_bad": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u8(1)\nb.slice(1, 0)',
    "byte_slice_end": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_u8(1)\nb.slice(0, 2)',
    "byte_get_range": 'import std.collections as c\nlet b = c.byte_buffer()\nb.get(0)',
    "byte_pop_empty": 'import std.collections as c\nlet b = c.byte_buffer()\nb.pop()',
    "byte_pad_bad": 'import std.collections as c\nlet b = c.byte_buffer()\nb.pad_to(0)',
    "byte_pad_fill": 'import std.collections as c\nlet b = c.byte_buffer()\nb.pad_to(4, 256)',
    "byte_text_type": 'import std.collections as c\nlet b = c.byte_buffer()\nb.put_text(1)',
    "encoding": '''import std.encoding as e
print(e.int_to_bytes(258, 2), e.int_to_bytes(258, 2, "big"), e.int_to_bytes(-2, 2, "big", true), e.int_to_bytes(0, 1), e.int_to_bytes(18446744073709551615, 8))
print(e.bytes_to_int([2, 1]), e.bytes_to_int([1, 2], "big"), e.bytes_to_int([255, 254], "big", true), e.bytes_to_int([255]), e.bytes_to_int([255], "little", true))
print(e.bytes_to_int(e.int_to_bytes(-9223372036854775808, 8, "little", true), "little", true), e.bytes_to_int([255, 255, 255, 255, 255, 255, 255, 255]))
''',
    "int_to_bytes_range": 'import std.encoding as e\nprint(e.int_to_bytes(256, 1))',
    "int_to_bytes_size": 'import std.encoding as e\nprint(e.int_to_bytes(1, 9))',
    "int_to_bytes_order": 'import std.encoding as e\nprint(e.int_to_bytes(1, 2, "middle"))',
    "int_to_bytes_signed": 'import std.encoding as e\nprint(e.int_to_bytes(1, 2, "big", 1))',
    "bytes_to_int_empty": 'import std.encoding as e\nprint(e.bytes_to_int([]))',
    "bytes_to_int_bad": 'import std.encoding as e\nprint(e.bytes_to_int([1, 256]))',
    "cli_parse": '''import std.cli as cli
print(cli.parse(["a", "--x=1", "--flag", "--", "--y", "b"]))
print(cli.parse([]), cli.parse(["--k="]))
''',
    "cli_parse_dup": 'import std.cli as cli\nprint(cli.parse(["--a", "--a"]))',
    "cli_parse_empty": 'import std.cli as cli\nprint(cli.parse(["--=1"]))',
    "cli_parse_type": 'import std.cli as cli\nprint(cli.parse(["a", 1]))',
}


@unittest.skipUnless(CARGO, "cargo not installed")
class LanguageGaps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt, cls.binary = nativebuild.binaries()
        cls.dir = tempfile.TemporaryDirectory()
        cls.root = Path(cls.dir.name)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def source(self, name, text):
        path = self.root / (name + ".yus")
        path.write_text(text + "\n", encoding="utf-8")
        return path

    def norm(self, result, path):
        out, err, code = result
        err = re.sub(r"/nothing/tmp[a-z0-9_]{8}", "/nothing/TMP", err)  # the reference shows a random temporary name
        return out.replace(str(path), "FILE"), err.replace(str(path), "FILE"), code

    def test_programs_agree(self):
        for name, text in PROGRAMS.items():
            with self.subTest(name):
                path = self.source(name, text)
                ast = self.norm(py(path), path)
                vm = self.norm(py(path, vm=True), path)
                native = self.norm(rust(self.binary, path), path)
                self.assertEqual(ast, vm, "Python AST and VM differ")
                self.assertEqual(ast, native, "Python and Rust differ")

    def test_error_cases_do_fail(self):
        errors = [n for n in PROGRAMS if any(k in n for k in ("range", "empty", "bad", "type", "negative", "huge", "surrogate", "unknown", "long", "dup", "size", "order", "signed", "int", "bool", "text"))]
        for name in errors:
            if name in {"ord_chr", "list_builder", "byte_buffer", "string_builder", "byte_text", "cli_parse", "encoding", "identity"}:
                continue
            with self.subTest(name):
                path = self.source("e_" + name, PROGRAMS[name])
                _, err, code = py(path)
                self.assertEqual(code, 1, name)
                self.assertTrue(err.startswith("YumiScript error: "), err)

    def test_valid_programs_succeed(self):
        for name in ["ord_chr", "classes", "list_builder", "identity", "string_builder", "byte_buffer", "encoding", "cli_parse"]:
            with self.subTest(name):
                path = self.source("ok_" + name, PROGRAMS[name])
                out, err, code = py(path)
                self.assertEqual((err, code), ("", 0), name)
                self.assertTrue(out)

    def test_command_line_arguments(self):
        text = 'import std.cli as cli\nlet a = cli.args()\nprint(len(a), a)\nprint(cli.program() != "")\nprint(cli.parse(a))\n'
        path = self.source("args", text)
        cases = [(), ("one",), ("", "два", "ж ю"), ("--x=1", "--flag", "--", "--y"), ("a b", "'q'", '"d"')]
        for args in cases:
            with self.subTest(args):
                ast, vm, native = py(path, *args), py(path, *args, vm=True), rust(self.binary, path, *args)
                self.assertEqual(ast, vm)
                self.assertEqual(ast, native)
                self.assertEqual(ast[2], 0)
        out = py(path, "", "ж ю")[0]
        self.assertIn("2 [, ж ю]", out)

    def test_program_without_arguments_has_none(self):
        path = self.source("noargs", 'import std.cli as cli\nprint(cli.args(), len(cli.args()))')
        self.assertEqual(py(path)[0], "[] 0\n")
        self.assertEqual(rust(self.binary, path)[0], "[] 0\n")

    def test_built_executable_receives_arguments(self):
        path = self.source("bundled", 'import std.cli as cli\nprint(cli.args())')
        exe = self.root / "bundled.bin"
        built = subprocess.run([str(self.binary), "build", str(path), "-o", str(exe)], capture_output=True, text=True, timeout=60)
        self.assertEqual(built.returncode, 0, built.stderr)
        done = subprocess.run([str(exe), "x", "", "ж"], capture_output=True, text=True, encoding="utf-8", timeout=60, env={"PATH": "/nonexistent"})
        self.assertEqual((done.stdout, done.returncode), ("[x, , ж]\n", 0))

    def test_binary_files_roundtrip(self):
        out = self.root / "blob.bin"
        text = ('import std.files as files\nlet data = [0, 1, 127, 128, 255, 10, 13, 0]\n'
                f'files.write_bytes("{out}", data)\nprint(files.read_bytes("{out}") == data, len(files.read_bytes("{out}")))\n')
        path = self.source("binio", text)
        for runner in (lambda: py(path), lambda: py(path, vm=True), lambda: rust(self.binary, path)):
            out.unlink(missing_ok=True)
            result = runner()
            self.assertEqual(result, ("true 8\n", "", 0))
            self.assertEqual(out.read_bytes(), bytes([0, 1, 127, 128, 255, 10, 13, 0]))

    def test_binary_file_errors_agree(self):
        missing = self.root / "nothing" / "x.bin"
        cases = {
            "read_missing": f'import std.files as files\nfiles.read_bytes("{missing}")',
            "write_missing_dir": f'import std.files as files\nfiles.write_bytes("{missing}", [1])',
            "write_bad_byte": f'import std.files as files\nfiles.write_bytes("{self.root / "w.bin"}", [1, 256])',
            "write_not_list": f'import std.files as files\nfiles.write_bytes("{self.root / "w.bin"}", "ab")',
        }
        for name, text in cases.items():
            with self.subTest(name):
                path = self.source(name, text)
                self.assertEqual(self.norm(py(path), path), self.norm(rust(self.binary, path), path))
                self.assertEqual(py(path)[2], 1)

    def test_make_executable(self):
        target = self.root / "tool.bin"
        text = f'import std.files as files\nfiles.write_bytes("{target}", [35, 33])\nfiles.make_executable("{target}")\nprint(files.exists("{target}"))'
        path = self.source("chmod", text)
        for runner in (lambda: py(path), lambda: rust(self.binary, path)):
            target.unlink(missing_ok=True)
            self.assertEqual(runner(), ("true\n", "", 0))
            self.assertEqual(oct(target.stat().st_mode & 0o777), "0o755")

    def test_large_list_builder_is_not_quadratic(self):
        path = self.source("many", 'import std.collections as c\nlet b = c.list_builder()\nfor i in range(200000) {\n    b.push(i)\n}\nprint(b.len(), b.get(199999))')
        import time
        start = time.monotonic()
        result = rust(self.binary, path)
        elapsed = time.monotonic() - start
        self.assertEqual(result[0], "200000 199999\n")
        self.assertLess(elapsed, 5.0)


if __name__ == "__main__":
    unittest.main()
