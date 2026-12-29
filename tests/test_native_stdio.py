"""std.io.read_line (end of input) and std.io.read_exact: the Python reference, the native profile and the YumiScript VM must agree.

The probe is tests/g2_programs/stdio_probe.yus.  Three implementations run it with the same standard input: `python3 yumiscript.py run` (the
reference), the executable built by yumic (native profile v3) and yumiscript-vm on the bytecode.  The compiler and the VM are built from this
tree with the bootstrap seed.  The reference puts "FILE:LINE:COL: " before a message; the probe removes it.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_stdio
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
SOURCE = ROOT / "tests" / "g2_programs" / "stdio_probe.yus"
_tmp = None
NATIVE = None
VM = None
BYTECODE = None


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))


def setUpModule():
    global _tmp, NATIVE, VM, BYTECODE
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-stdio-")
    work = Path(_tmp.name)
    build(SEED, ROOT / "selfhost" / "yumic.yus", work / "stage")
    build(work / "stage", ROOT / "selfhost" / "yumic.yus", work / "yumic")
    build(work / "stage", ROOT / "selfhost" / "vm" / "yumiscript_vm.yus", work / "yumiscript-vm")
    build(work / "yumic", SOURCE, work / "probe")
    r = subprocess.run([str(work / "yumic"), "compile", str(SOURCE), "-o", str(work / "probe.ybc")], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    NATIVE = [str(work / "probe")]
    VM = [str(work / "yumiscript-vm"), str(work / "probe.ybc"), "--"]
    BYTECODE = work / "probe.ybc"


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def frame(body):
    data = body.encode("utf-8") if isinstance(body, str) else body
    return b"Content-Length: %d\r\n\r\n" % len(data) + data


class Agree(unittest.TestCase):
    def outputs(self, args, data):
        results = []
        for command in ([sys.executable, str(ROOT / "yumiscript.py"), "run", str(SOURCE), "--", *args], NATIVE + list(args), VM + list(args)):
            r = subprocess.run(command, input=data, capture_output=True, timeout=120, env={"PATH": "/usr/bin:/bin"})
            results.append((r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8", "replace")))
        names = ("reference", "native", "vm")
        for name, result in zip(names[1:], results[1:]):
            self.assertEqual(results[0], result, "reference against " + name)
        return results[0]

    def test_frames_of_the_language_server_protocol(self):
        data = frame('{"a": "é"}') + frame("") + frame("x" * 70000) + frame("日本語")
        code, out, err = self.outputs(["frames"], data)
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(json.loads(lines[0]), [len('{"a": "é"}'.encode()), len('{"a": "é"}'), '{"a": "é"}'])
        self.assertEqual(lines[-1], "end: std.io.read_line: EOF when reading a line")

    def test_a_body_larger_than_the_buffer_and_pipe_chunks(self):
        body = ("0123456789" * 30000)
        code, out, err = self.outputs(["frames"], frame(body))
        self.assertEqual(json.loads(out.splitlines()[0])[:2], [300000, 300000])

    def test_input_that_ends_inside_a_body(self):
        code, out, err = self.outputs(["frames"], b"Content-Length: 10\r\n\r\nshort")
        self.assertIn("body: std.io.read_exact: unexpected end of stream after 5 of 10 bytes", out)

    def test_exact_then_a_line(self):
        code, out, err = self.outputs(["exact", "5"], "héllo\nrest\n".encode())
        self.assertEqual(out.splitlines()[0], json.dumps([4, "héll"], ensure_ascii=False, separators=(",", ":")))

    def test_exact_zero_and_exact_everything(self):
        self.outputs(["exact", "0"], b"abc\n")
        self.outputs(["exact", "4"], b"abc\n")
        self.outputs(["exact", "5"], b"abc\n")

    def test_invalid_utf8_is_replaced(self):
        code, out, err = self.outputs(["exact", "3"], b"a\xffb\n")
        self.assertIn("�", out)

    def test_bad_counts_and_end_of_input(self):
        code, out, err = self.outputs(["errors"], b"abc")
        lines = out.splitlines()
        self.assertEqual(lines[0], "error: std.io.read_exact: byte count must be an integer in 0..67108864")
        self.assertEqual(lines[1], lines[0])
        self.assertEqual(lines[2], '"abc"')

    def test_read_line_at_the_end_of_input_raises_the_reference_text(self):
        """KL-21: all three raise "std.io.read_line: EOF when reading a line"; a last line without a newline is still returned"""
        code, out, err = self.outputs(["lines"], b"one\ntwo\r\nlast")
        self.assertEqual(out.splitlines(), ['"one"', '"two\\r"', '"last"', "end: std.io.read_line: EOF when reading a line"])
        code, out, err = self.outputs(["lines"], b"")
        self.assertEqual(out.splitlines(), ["end: std.io.read_line: EOF when reading a line"])
        code, out, err = self.outputs(["lines"], b"\n\n")
        self.assertEqual(out.splitlines(), ['""', '""', "end: std.io.read_line: EOF when reading a line"])


if __name__ == "__main__":
    unittest.main()
