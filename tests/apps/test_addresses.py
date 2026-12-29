"""Where a link, a form and a redirect may lead: addresses of the site, http, https, mail and telephone, and nothing that a browser would take for a script or for another server.
And a word of a visitor inside an address (http.quote) does not change where it leads.

Run:  cd tests/apps && python3 -m unittest -v test_addresses"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import appsupport as A
import refsupport as R

sys.path.insert(0, str(A.ROOT))
from yumiscript_core import apps_ui, apps_web  # noqa: E402

NEVER = ["javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "\tjavascript:alert(1)", "\njavascript:alert(1)", "java\tscript:alert(1)", "java\nscript:alert(1)", "java\rscript:alert(1)",
         "javascript&colon;alert(1)", "\x01javascript:alert(1)", "data:text/html,<script>1</script>", "DATA:text/html,x", "vbscript:x", "file:///etc/passwd", "blob:x", "//host", "///host", "/\\host", "\\\\host",
         "\\/host", "/\t/host", "/\n/host", "/%09/host", "/%0a/host", "/%0D/host", "/%2Fhost", "/%2f/host", "/%5chost", "/%5C/host", " //host", " /page", "", "page", "?x=1", "https:/host", "https:host", "http:\\\\host"]
SITE = ["/", "/book/cut/2026-12-25/10:30", "/a%20b", "/a%2Fb", "/a?x=1&y=2#z", "/@me", "/a//b", "/%", "/%2", "/%d0%90"]
OUTSIDE = ["https://yumiscript.dev/x", "http://127.0.0.1:8080/", "mailto:a@example.com", "tel:+15550101"]
GUESTS = ["a/b", "../../owner", "?x=1", "#top", "a?b#c/d&e=f", "//host", "javascript:alert(1)", "Аня Ёлкина", "100%", "%2F", "a b", "\"><script>", "\\host", "日本", "a+b", "&amp;"]

PROGRAM = '''import std.http as http
import std.json as json
import std.ui as ui
import std.web as web

fn passes(make) {
    try {
        make()
        return true
    } catch problem { return false }
}

fn attempt(to) {
    return web.json({
        "link": passes(fn() => ui.html("x", ui.link("x", to))),
        "link_to": passes(fn() => ui.html("x", ui.link_to(to, [ui.text("x")]))),
        "form": passes(fn() => ui.html("x", ui.form(to, [ui.submit("x")]))),
        "element": passes(fn() => ui.element("a", {"href": to}, ["x"])),
        "action": passes(fn() => ui.element("form", {"action": to}, ["x"])),
        "redirect": passes(fn() => web.redirect(to))
    })
}

fn links(guest) {
    let to = "/guest/" + http.quote(guest) + "/visits?for=" + http.quote(guest)
    return web.page(ui.html("Links", ui.column([ui.link("go", to), ui.form(to, [ui.submit("go")])])))
}

fn go(guest) { return web.redirect("/guest/" + http.quote(guest) + "/visits?for=" + http.quote(guest)) }

fn visits(name, req) { return web.json({"path": name, "query": req["query"]["for"]}) }

let app = web.app()
web.post(app, "/try", attempt)
web.post(app, "/links", links)
web.post(app, "/go", go)
web.get(app, "/guest/:name/visits", visits)
web.run(app, 0)
'''


class Addresses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(prefix="addresses_")
        cls.addClassCleanup(cls.dir.cleanup)
        source = Path(cls.dir.name) / "a.yus"
        source.write_text(PROGRAM)
        done = subprocess.run(A.compiler_command(source, Path(cls.dir.name) / "a", True), cwd=A.ROOT, capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stdout + done.stderr
        cls.process = subprocess.Popen([Path(cls.dir.name) / "a"], cwd=cls.dir.name, stdout=subprocess.PIPE, text=True, env={"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(A.helper_dir())})
        cls.addClassCleanup(lambda: (cls.process.terminate(), cls.process.wait(20), cls.process.stdout.close()))
        cls.base = cls.process.stdout.readline().strip()

    def ask(self, path, **body):
        return R.Client(self.base).post(path, form=body)

    def test_where_they_may_lead(self):
        for wanted, addresses in ((dict.fromkeys(("link", "link_to", "form", "element", "action", "redirect"), False), NEVER), (dict.fromkeys(("link", "link_to", "form", "element", "action", "redirect"), True), SITE),
                                  ({"link": True, "link_to": True, "form": True, "element": False, "action": False, "redirect": False}, OUTSIDE)):
            for to in addresses:
                with self.subTest(to=to):
                    self.assertEqual(json.loads(self.ask("/try", to=to).text), wanted)
                    for name, make in (("element", lambda: apps_ui.element("a", {"href": to}, ["x"])), ("redirect", lambda: apps_web.redirect(to))):       # the reference says the same
                        try:
                            make()
                            passed = True
                        except ValueError:
                            passed = False
                        self.assertEqual(passed, wanted[name], name)

    def test_a_word_of_a_visitor_stays_a_word(self):
        import html
        import re
        for guest in GUESTS:
            with self.subTest(guest=guest):
                page = self.ask("/links", guest=guest).text
                found = [html.unescape(one) for one in re.findall(r'(?:href|action)="(/guest[^"]*)"', page)] + [self.ask("/go", guest=guest).header("Location")]
                self.assertEqual(len(found), 3, page)
                for to in found:
                    self.assertEqual(json.loads(R.Client(self.base).get(to).text), {"path": guest, "query": [guest]}, to)
        self.assertEqual(R.Client(self.base).get(self.ask("/go", guest="\t/host").header("Location")).status, 404)         # the server lets no control character into an argument


if __name__ == "__main__":
    unittest.main()
