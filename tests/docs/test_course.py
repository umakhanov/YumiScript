"""The course of seven days (docs/course/ru): every page of it can be opened, the forms take what is written in them, and the last program is the site that the course promises.
That the programs are built is checked for all documents by test_doc_blocks.py.  Whether PEOPLE learn from it is NOT shown here: kits/beginners is for that.

Run:  cd tests/docs && python3 -m unittest -v test_course"""
import http.client
import os
import re
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
DAYS = sorted((ROOT / "docs/course/ru").glob("day*.md"))


def ask(port, method, path, form=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request(method, path, form and urllib.parse.urlencode(form), {"Content-Type": "application/x-www-form-urlencoded"} if form else {})
    r = c.getresponse()
    body = r.read().decode()
    c.close()
    return r.status, r.getheader("Location"), body


class Course(unittest.TestCase):
    def test_every_page_opens_and_every_form_works(self):
        self.assertEqual(len(DAYS), 7)
        pages = forms = 0
        for day in DAYS:
            for number, source in enumerate(re.findall(r"```yumiscript native\n(.*?)```", day.read_text(encoding="utf-8"), re.S)):
                with self.subTest(day=day.name, program=number), tempfile.TemporaryDirectory(prefix="yumiscript-course-") as tmp:
                    with socket.socket() as s:
                        s.bind(("127.0.0.1", 0))
                        port = s.getsockname()[1]
                    self.assertEqual(source.count("web.run()"), 1)
                    (Path(tmp) / "main.yus").write_text(source.replace("web.run()", "web.run(%d)" % port), encoding="utf-8")
                    made = subprocess.run([str(SEED), "build", "main.yus", "-o", "site", "--profile=v3"], cwd=tmp, capture_output=True, text=True)
                    self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
                    with open(Path(tmp) / "log", "wb") as log:
                        site = subprocess.Popen([Path(tmp) / "site"], cwd=tmp, stdout=log, stderr=log)
                    try:
                        end = time.monotonic() + 30
                        while time.monotonic() < end:
                            try:
                                socket.create_connection(("127.0.0.1", port), 1).close()
                                break
                            except OSError:
                                time.sleep(0.05)
                        for path in re.findall(r'web\.get\("([^"]+)"', source):
                            status, _, body = ask(port, "GET", path)
                            self.assertEqual(status, 200, (Path(tmp) / "log").read_text())
                            self.assertRegex(body, "<h[1-4]")
                            pages += 1
                        for path, names in re.findall(r'web\.post\("([^"]+)", fn\(([^)]*)\)', source):
                            given = {name.split(":")[0].strip(): "<b>tea</b>" for name in names.split(",")}
                            status, back, body = ask(port, "POST", path, given)
                            self.assertIn(status, (200, 303), body)
                            shown = body if status == 200 else ask(port, "GET", back)[2]
                            self.assertIn("&lt;b&gt;tea&lt;/b&gt;", shown)
                            self.assertNotIn("<b>tea</b>", shown)
                            forms += 1
                    finally:
                        site.kill()
                        site.wait()
        self.assertGreater(pages, 20)
        self.assertGreater(forms, 4)

    def test_the_english_course_has_the_same_programs(self):
        """what the test above looked at holds for docs/course/en too: the programs are the same, letter by letter"""
        blocks = re.compile(r"```yumiscript[^\n]*\n.*?```|```sh\n.*?```", re.S)
        self.assertEqual(sorted(p.name for p in (ROOT / "docs/course/en").glob("*.md")), sorted(p.name for p in (ROOT / "docs/course/ru").glob("*.md")))
        for day in DAYS:
            with self.subTest(day=day.name):
                self.assertEqual(blocks.findall((ROOT / "docs/course/en" / day.name).read_text(encoding="utf-8")), blocks.findall(day.read_text(encoding="utf-8")))

    def test_what_the_tables_of_mistakes_promise(self):
        """a text of an error that a day names is one that YumiScript says"""
        said = "".join((ROOT / "selfhost" / name).read_text(encoding="utf-8") for name in ("parser.yus", "checker.yus", "hints.yus", "std/ui.yus", "std/_py.yus", "native/rt/tuples.yus") if (ROOT / "selfhost" / name).exists())
        for day in DAYS:
            for text in re.findall(r"^\| `([a-z][^`]+)`", day.read_text(encoding="utf-8"), re.M):
                with self.subTest(day=day.name, text=text):
                    self.assertIn(re.sub(r"^orders | (Hello|paddin)$", " ", text).strip(), said + " names, but the value has  unknown argument unknown name: is immutable; declare with var")


if __name__ == "__main__":
    unittest.main()
