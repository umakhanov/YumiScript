import hashlib, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class ReleaseSplitlines(unittest.TestCase):
    def test_separators(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            binary=d/"release"
            r=subprocess.run([str(ROOT/"bootstrap/yumic-seed"),"build",str(ROOT/"selfhost/build/release.yus"),"-o",str(binary),"--profile=v3"],capture_output=True,text=True,cwd=ROOT,timeout=120)
            self.assertEqual(r.returncode,0,r.stderr)
            (d/"a").write_bytes(b"abc")
            (d/"b").write_bytes(b"def")
            one=hashlib.sha256(b"abc").hexdigest()+"  a"
            two=hashlib.sha256(b"def").hexdigest()+"  b"
            sums=d/"SHA256SUMS"
            for sep in ("\n","\r","\r\n","\v","\f","\x1c","\x1d","\x1e","\x85"," "," "):
                for body in (one+sep+two+sep,one+sep+"bad"):
                    with self.subTest(sep=repr(sep),valid=not body.endswith("bad")):
                        sums.write_bytes(body.encode("utf-8"))
                        py=subprocess.run([sys.executable,str(ROOT/"platform/verify_sums.py"),str(sums),str(d)],capture_output=True,text=True,timeout=30)
                        native=subprocess.run([str(binary),"verify",str(sums),str(d)],capture_output=True,text=True,timeout=30)
                        self.assertEqual((native.returncode,native.stdout,native.stderr),(py.returncode,py.stdout,py.stderr))
                        self.assertEqual(native.returncode,2 if body.endswith("bad") else 0)
    def test_blank_lines_keep_the_line_numbers(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            binary=d/"release"
            r=subprocess.run([str(ROOT/"bootstrap/yumic-seed"),"build",str(ROOT/"selfhost/build/release.yus"),"-o",str(binary),"--profile=v3"],capture_output=True,text=True,cwd=ROOT,timeout=120)
            self.assertEqual(r.returncode,0,r.stderr)
            (d/"a").write_bytes(b"abc")
            one=hashlib.sha256(b"abc").hexdigest()+"  a"
            sums=d/"SHA256SUMS"
            for text in (one+"\n\nbad\n", one+"\n\n\n# note\nbad", "\n"+one+"\u2028\r\n\rbad", one+"\n\n"):
                with self.subTest(text=repr(text)):
                    sums.write_bytes(text.encode("utf-8"))
                    py=subprocess.run([sys.executable,str(ROOT/"platform/verify_sums.py"),str(sums),str(d)],capture_output=True,text=True,timeout=30)
                    native=subprocess.run([str(binary),"verify",str(sums),str(d)],capture_output=True,text=True,timeout=30)
                    self.assertEqual((native.returncode,native.stdout,native.stderr),(py.returncode,py.stdout,py.stderr))
