from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from yumiscript import YumiScriptError, execute
from yumiscript_core.native import build, emit_c


class NativeTests(unittest.TestCase):
    def test_reject_unsupported(self):
        for src in ['let x = []', 'let x = 1; x = 2', 'print(1.0)',
                    'var x = 0; x = true', 'let print = 9', 'print(9223372036854775808)']:
            with self.subTest(src=src), self.assertRaises(YumiScriptError):
                emit_c(src)

    @unittest.skipUnless(any(shutil.which(x) for x in ('cc','gcc','clang')), 'requires C toolchain')
    def test_executables(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'result.exe'
            src = ('var x = 0; var total = 0; while x < 12 { x = x + 1; '
                   'if x == 9 { break }; if x < 2 { continue }; total = total + x * x }; '
                   'print(total); if true { let x = -1; print(x) }; print(x > 0 and not false)')
            expected = io.StringIO()
            with redirect_stdout(expected):
                execute(src)
            build(src, 'test.yus', binary)
            result = subprocess.run([binary], text=True, capture_output=True, check=True)
            self.assertEqual(result.stdout, expected.getvalue())
            build('print(9223372036854775807 + 1)', '', binary)
            result = subprocess.run([binary], text=True, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn('overflow', result.stderr)
