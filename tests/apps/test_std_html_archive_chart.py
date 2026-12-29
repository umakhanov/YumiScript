"""std.html, std.archive, std.chart and http.join (native programs).

HTML: pages written by hand with the mistakes of real pages; character references against Python's html.unescape; joined addresses against urllib.parse.urljoin.
ZIP: archives of std.archive read by Python's zipfile and the other way round, and archives made to do harm.  Charts: well-formed, true to the numbers, the same colours in light and dark.

Run: python3 -m unittest discover -s tests/apps -p test_std_html_archive_chart.py -v"""
import html
import json
import os
import random
import re
import stat
import struct
import subprocess
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from urllib.parse import urljoin

import appsupport as A

ROOT = A.ROOT
SVG = "{http://www.w3.org/2000/svg}"


class Case(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="std_hac_")
        cls.dir = Path(cls.tmp.name)
        cls.programs = {}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def program(self, name, text):
        if name not in self.programs:
            source = self.dir / (name + ".yus")
            source.write_text(text, encoding="utf-8")
            done = subprocess.run(A.compiler_command(source, self.dir / name), capture_output=True, text=True, cwd=ROOT, timeout=900)
            self.assertEqual(done.returncode, 0, done.stdout[-1500:] + done.stderr[-1500:])
            self.programs[name] = self.dir / name
        return self.programs[name]

    def run_it(self, name, text, *args, code=0, **env):
        done = subprocess.run([str(self.program(name, text)), *map(str, args)], capture_output=True, text=True, timeout=120, cwd=self.dir, env={"PATH": "/nonexistent", **env})
        self.assertEqual(done.returncode, code, done.stderr[-1500:])
        return done.stdout if code == 0 else done.stderr

    def write(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path


TREE = '''import std.html as html
import std.cli as cli
import std.files as files
import std.json as json
fn shape(e) {
    var out = []
    for c in e.children { if json.encode(c) != "" { out = out + [c] } }
    return out
}
fn is_text(c) {
    try {
        let t: str = c
        return true
    } catch problem { return false }
}
fn tree(e) {
    var out = [e.tag]
    if len(e.attributes) > 0 { out = out + [e.attributes] }
    for c in e.children { if is_text(c) { out = out + [c] } else { out = out + [tree(c)] } }
    return out
}
for page in json.parse(files.read_text(cli.args()[0])) { print(json.encode(tree(html.parse(page)))) }
'''.replace('''fn shape(e) {
    var out = []
    for c in e.children { if json.encode(c) != "" { out = out + [c] } }
    return out
}
''', '')
FIND = '''import std.html as html
import std.cli as cli
import std.files as files
import std.json as json
let page = html.parse(files.read_text(cli.args()[0]))
for selector in json.parse(files.read_text(cli.args()[1])) {
    try {
        var out = []
        for e in page.find(selector) { out = out + [e.text()] }
        let first = page.first(selector)
        if len(out) == 0 and first != null or len(out) > 0 and first.text() != out[0] { print("FIRST DIFFERS") }
        print(json.encode(out))
    } catch problem { print("ERR", problem) }
}
print(html.escape("<a href=\\"x\\">'&amp;'</a>"), html.escape(5))
'''
LINES = '''import std.html as html
import std.http as http
import std.cli as cli
import std.files as files
import std.json as json
let given = json.parse(files.read_text(cli.args()[0]))

for t in given["texts"] { print(json.encode(html.parse("<p title=\\"" + t + "\\">" + t + "</p>").children[0].children)) }
for pair in given["links"] { print(json.encode(http.join(pair[0], pair[1]))) }
'''


class HtmlTests(Case):
    def test_trees(self):
        pages = [
            ("<p>One<p>Two", ["", ["p", "One"], ["p", "Two"]]),
            ("<ul><li>a<li>b<ul><li>c</ul><li>d</ul>e", ["", ["ul", ["li", "a"], ["li", "b", ["ul", ["li", "c"]]], ["li", "d"]], "e"]),
            ("<table><tr><td>1<td>2<tr><th>3</table>", ["", ["table", ["tr", ["td", "1"], ["td", "2"]], ["tr", ["th", "3"]]]]),
            ("<div><b>bold <i>both</b> rest</div>", ["", ["div", ["b", "bold ", ["i", "both"]], " rest"]]),
            ("a</p></div>b<br/>c<IMG SRC=x.png>d", ["", "a", "b", ["br"], "c", ["img", {"src": "x.png"}], "d"]),
            ("<a HREF='1' href=2 disabled data-x = \"a>b\">t</a>", ["", ["a", {"href": "1", "disabled": "", "data-x": "a>b"}, "t"]]),
            ("<script>if (a < b && c) { '</p>' }</script><style>p > a {}</style>x", ["", ["script", "if (a < b && c) { '</p>' }"], ["style", "p > a {}"], "x"]),
            ("<title>a &amp; <b></title><textarea>&lt;</textarea >x", ["", ["title", "a & <b>"], ["textarea", "<"], "x"]),
            ("<!DOCTYPE html><!-- <p>no</p> --><?php x ?>1 < 2 <3 & 4<", ["", "1 < 2 <3 & 4<"]),
            ("<select><option>a<option selected>b</select>", ["", ["select", ["option", "a"], ["option", {"selected": ""}, "b"]]]),
            ("<dl><dt>a<dd>b<dt>c</dl>", ["", ["dl", ["dt", "a"], ["dd", "b"], ["dt", "c"]]]),
            ("<p>a<div>b</div>c", ["", ["p", "a"], ["div", "b"], "c"]),
            ("<div", ["", ["div"]]), ("<a href=\"x", ["", ["a", {"href": "x"}]]), ("<!-- open", [""]), ("", [""]), ("<>", ["", "<>"]), ("é 世 \U0001F600", ["", "é 世 \U0001F600"]),
        ]
        path = self.write("pages.json", json.dumps([p for p, _ in pages]))
        got = [json.loads(line) for line in self.run_it("tree", TREE, path).splitlines()]
        for (page, want), have in zip(pages, got, strict=True):
            self.assertEqual(have, want, page)

    def test_selectors(self):
        page = self.write("page.html", """<html><head><title>T</title><script>var words</script></head><body>
            <nav id=top class="menu main"><ul><li class="on item"><a href="/a">A</a><li><a href="/b" rel="next">B <b>bold</b></a><li><a name=x>C</a></ul></nav>
            <div><p class=item>P1</p><section><p>P2</p></section><table><tr><td>1</td><td>2</td></tr></table></div></body></html>""")
        cases = {"a": ["A", "B bold", "C"], "a[href]": ["A", "B bold"], "a[rel=next]": ["B bold"], 'a[href="/a"]': ["A"], "li.item": ["A"], ".item": ["A", "P1"], ".on.item": ["A"], "#top": ["A B bold C"], "nav#top.menu ul > li a b": ["bold"],
                 "nav > a": [], "div > p": ["P1"], "div p": ["P1", "P2"], "body  >  div p , title": ["T", "P1", "P2"], "*[name]": ["C"], "tr": ["1 2"], "html ul": ["A B bold C"], "script": [""], "h1": [], "p,a[name]": ["C", "P1", "P2"]}
        wrong = ["", "a:hover", "a >", "> a", "a[", "a[href^=x]", "a,,b", "a > > b", "..x", "a#", "a b,"]
        path = self.write("selectors.json", json.dumps(list(cases) + wrong))
        lines = self.run_it("find", FIND, page, path).splitlines()
        for selector, line in zip(cases, lines):
            self.assertEqual(json.loads(line), cases[selector], selector)
        for selector, line in zip(wrong, lines[len(cases):]):
            self.assertRegex(line, r"^ERR .*std\.html\.find: (this selector is not supported|expected a selector)", selector)
        self.assertEqual(lines[-1], "&lt;a href=&quot;x&quot;&gt;&#39;&amp;amp;&#39;&lt;/a&gt; 5")

    def test_character_references_and_joined_addresses(self):
        rng = random.Random(3986)
        words = ["&amp;", "&lt", "&eacute;", "&eacute", "&nbsp;", "&#233;", "&#xE9;", "&#x1F600;", "&#0;", "&#150;", "&#xD800;", "&#1114112;", "&;", "&", "&#;", "&#x;", "&unknown;", "&hellip;", "&hearts;", "&copy2", "&apos;", "&Omega;", "&check;", " a ", "é", "&#65", "&#65x", "&euro;", "&frac12;"]
        texts = words + ["".join(rng.choices(words, k=4)) for _ in range(300)]
        bases = ["http://a/b/c/d;p?q", "https://site.test", "http://site.test/", "https://site.test/x/y.html#f", "http://h:80?q", "/only/path", "file:///a/b", "mailto:x@y", "HTTP://A/b/"]
        links = ["g:h", "g", "./g", "g/", "/g", "//g", "?y", "g?y", "#s", "g#s", ";x", "", ".", "./", "..", "../", "../g", "../..", "../../g", "../../../g", "/./g", "/../g", "g.", "..g", "./../g", "g/./h", "g/../h", "http:g", "https://o.test/z",
                 "mailto:a@b", "javascript:x", "a:b/c", "//o.test", "x y", "é", "?", "/a//b/../c"]
        joined = [[b, l] for b in bases for l in links]
        path = self.write("given.json", json.dumps({"texts": texts, "links": joined}))
        lines = [json.loads(line) for line in self.run_it("lines", LINES, path).splitlines()]
        for text, got in zip(texts, lines):
            self.assertEqual("".join(got), html.unescape(text).replace("\x00", "\ufffd"), text)
        path = self.write("value.json", json.dumps(["<a href='?a=1&copy=2&lt=3&copy;&reg&ampx'>&copy=2</a>"]))
        self.assertEqual(json.loads(self.run_it("tree", TREE, path)), ["", ["a", {"href": "?a=1&copy=2&lt=3\u00a9\u00ae&ampx"}, "\u00a9=2"]])
        for (base, link), got in zip(joined, lines[len(texts):], strict=True):
            if link in ("?",):       # a lone ? or # is dropped by some versions of Python and kept by others
                continue
            wanted = urljoin(base, link)
            if ".." in link and (base[0] == "/" or base.startswith("file:///")):
                # without a host urljoin lets "../../g" lose the leading slash; RFC 3986 (5.2.4) keeps it, as urljoin itself does with a host
                scheme = base[:-len("/a/b")] if base[0] != "/" else ""
                wanted = urljoin((scheme or "http://") + "h" + base[len(scheme):], link).replace((scheme or "http://") + "h", scheme, 1)
            self.assertEqual(got, wanted, (base, link))

    def test_a_page_made_to_be_deep_or_long(self):
        path = self.write("deep.json", json.dumps(["<div>" * 20000 + "x", "<b" * 20000, "&" * 50000, "<p a=" * 5000, "</div>" * 20000]))
        begin = time.time()
        self.assertEqual(len(self.run_it("deep", TREE.replace("print(json.encode(tree(html.parse(page))))", "print(len(html.parse(page).text()))"), path).splitlines()), 5)
        self.assertLess(time.time() - begin, 60)


ZIP = '''import std.archive as archive
import std.cli as cli
let a = cli.args()
if a[0] == "zip" { print(archive.zip(a[1], a[2])) }
if a[0] == "zip_small" { print(archive.zip(a[1], a[2], 100)) }
if a[0] == "unzip" { print(archive.unzip(a[1], a[2])) }
if a[0] == "unzip_small" { print(archive.unzip(a[1], a[2], 100)) }
if a[0] == "list" { for e in archive.list(a[1]) { print(e["name"], e["size"]) } }
'''


class ArchiveTests(Case):
    def zip(self, *args, **more):
        return self.run_it("zip", ZIP, *args, **more)

    def test_there_and_back(self):
        folder = self.dir / "there"
        (folder / "deep" / "er").mkdir(parents=True)
        (folder / "empty").mkdir()
        files = {"a.txt": b"hello " * 5000, "deep/\u0444\u0430\u0439\u043b.bin": bytes(random.Random(1).randbytes(70000)), "deep/er/zero": b"", "run.sh": b"#!/bin/sh\n"}
        for name, data in files.items():
            (folder / name).write_bytes(data)
        os.chmod(folder / "run.sh", 0o755)
        os.utime(folder / "a.txt", (1700000001, 1700000001))
        os.symlink(folder / "a.txt", folder / "link.txt")
        os.symlink(folder, folder / "loop")
        files["link.txt"] = files["a.txt"]
        target = folder / "made.zip"        # in the folder itself
        for _ in range(2):
            self.assertEqual(self.zip("zip", folder, target, TZ="CET-1"), "5\n")
        with zipfile.ZipFile(target) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual({i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}, files)
            self.assertEqual({i.filename for i in z.infolist() if i.is_dir()}, {"deep/", "deep/er/", "empty/"})
            info = {i.filename: i for i in z.infolist()}
        self.assertEqual(info["a.txt"].date_time, (2023, 11, 14, 23, 13, 20))
        self.assertEqual(stat.S_IMODE(info["run.sh"].external_attr >> 16), 0o755)
        self.assertLess(info["a.txt"].compress_size, 1000)
        self.assertEqual([p.name for p in folder.glob("*.part")], [])
        self.assertEqual(self.zip("list", target).splitlines(), ["%s %d" % (i.filename, i.file_size) for i in info.values() if not i.is_dir()])
        back = self.dir / "back" / "again"
        self.assertEqual(self.zip("unzip", target, back), "5\n")
        self.assertEqual({str(p.relative_to(back)): p.read_bytes() for p in back.rglob("*") if p.is_file()}, files)
        self.assertTrue((back / "empty").is_dir())
        self.assertTrue(os.access(back / "run.sh", os.X_OK) and not os.access(back / "a.txt", os.X_OK) or os.geteuid() == 0 and (back / "run.sh").stat().st_mode & 0o100 and not (back / "a.txt").stat().st_mode & 0o100)

    def test_one_file_and_refusals(self):
        single = self.write("single.txt", "x" * 200)
        self.assertEqual(self.zip("zip", single, self.dir / "single.zip"), "1\n")
        self.assertEqual(self.zip("list", self.dir / "single.zip"), "single.txt 200\n")
        for args, words in ((("zip", self.dir / "none", self.dir / "n.zip"), "no such file or folder"), (("zip_small", single, self.dir / "n.zip"), "over the limit of 100"), (("unzip_small", self.dir / "single.zip", self.dir / "n"), "over the limit of 100"),
                            (("unzip", self.dir / "none.zip", self.dir / "n"), "no such file"), (("unzip", single, self.dir / "n"), "not a ZIP")):
            self.assertIn(words, self.zip(*args, code=1))
        self.assertFalse((self.dir / "n.zip").exists() or (self.dir / "n").exists() or (self.dir / "n.zip.part").exists())

    def made(self, *entries, name="bad.zip"):
        path = self.dir / name
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for entry, data in entries:
                z.writestr(entry, data)
        return path

    def test_an_archive_cannot_write_outside_of_its_folder(self):
        link = zipfile.ZipInfo("link")
        link.create_system, link.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
        for entries, words in (([("ok", "1"), ("../out", "2")], "is refused"), ([("/tmp/out", "2")], "absolute path"), ([("a/../../out", "2")], "is refused"), ([("C:out", "2")], "drive letter"), ([("a\\..\\..\\out", "2")], "backslash"),
                               ([(link, "/etc")], "a link or a device"), ([("a", "1"), ("a/", "")], "there twice"), ([("ok", "1"), ("a\nb", "2")], "control character")):
            target = self.dir / "target"
            path = self.made(*entries)
            self.assertIn(words, self.zip("unzip", path, target, code=1), entries)
            self.assertFalse(target.exists(), entries)      # nothing at all was written
        self.assertFalse((self.dir / "out").exists())

    def test_links_that_are_already_there_are_not_followed(self):
        outside = self.dir / "outside"
        outside.mkdir()
        (outside / "keep").write_text("old")
        target = self.dir / "linked"
        target.mkdir()
        os.symlink(outside, target / "sub")
        self.assertIn("is not a folder", self.zip("unzip", self.made(("sub/keep", "new")), target, code=1))
        os.symlink(outside / "keep", target / "file")
        self.assertEqual(self.zip("unzip", self.made(("file", "new")), target), "1\n")
        self.assertEqual(((outside / "keep").read_text(), (target / "file").read_text(), (target / "file").is_symlink()), ("old", "new", False))

    def test_contents_that_lie_about_their_size(self):
        data = bytearray(self.made(("bomb", b"\0" * 3000000)).read_bytes())
        for at in (data.index(b"PK\3\4") + 22, data.index(b"PK\1\2") + 24):
            data[at:at + 4] = struct.pack("<I", 50)
        path = self.dir / "bomb.zip"
        path.write_bytes(data)
        self.assertIn("std.archive.unzip: bomb", self.zip("unzip_small", path, self.dir / "b", code=1))
        self.assertFalse((self.dir / "b" / "bomb").exists())
        broken = bytearray(self.made(("a", b"hello" * 100)).read_bytes())
        broken[40] ^= 255
        path.write_bytes(broken)
        self.assertIn("std.archive.unzip: a", self.zip("unzip", path, self.dir / "b", code=1))


CHART = '''import std.chart as chart
import std.cli as cli
import std.files as files
import std.json as json
for c in json.parse(files.read_text(cli.args()[0])) {
    try {
        var picture = ""
        if c[0] == "bar" { picture = chart.bar(c[1], c[2], c[3]) }
        if c[0] == "line" { picture = chart.line(c[1], c[2], c[3], 800, 300) }
        if c[0] == "pie" { picture = chart.pie(c[1], c[2], c[3]) }
        print(json.encode(picture))
    } catch problem { print(json.encode("ERR " + str(problem))) }
}
'''


class ChartTests(Case):
    def charts(self, *given):
        path = self.write("charts.json", json.dumps(given))
        return [json.loads(line) for line in self.run_it("chart", CHART, path).splitlines()]

    @staticmethod
    def numbers(path):
        return [float(x) for x in re.findall(r"-?\d+\.?\d*", path)]

    def test_bars_are_as_long_as_their_numbers(self):
        for values in ([100, 250, 50], [0.1, 0.25, 0.05], [-3, 5, 2.5], [1e6, 2.5e6, 5e5], [-5, -10, -1], [0, 0, 1]):
            picture = ET.fromstring(self.charts(["bar", ["Jan", "Feb", "<Mar>"], values, "Sales & <b>"])[0])
            bars = [p for p in picture.iter(SVG + "path")]
            zero = [float(p.get("d")[1:].split("L")[0].split(" ")[1]) for p in bars]
            ends = []
            for p, v in zip(bars, values):
                ys = self.numbers(p.get("d"))[1::2]
                ends.append(min(ys) if v > 0 else max(ys))
            lengths = [z - e for z, e in zip(zero, ends)]
            scale = max(map(abs, lengths)) / max(map(abs, values))
            for length, v in zip(lengths, values):
                self.assertAlmostEqual(length / scale, v, delta=max(map(abs, values)) / 100)
            texts = [t.text for t in picture.iter(SVG + "text")]
            self.assertIn("Sales & <b>", texts)
            self.assertIn("<Mar>", texts)
            self.assertEqual(picture.get("aria-label"), "Sales & <b>")
            self.assertEqual(len([t for t in picture.iter(SVG + "title")]), 3)

    def test_axes_have_round_numbers_that_hold_the_data(self):
        rng = random.Random(5)
        given = []
        for _ in range(60):
            size = 10 ** rng.randint(-3, 7)
            given.append(["line", ["a", "b", "c", "d"], [round(rng.uniform(-size if rng.random() < .4 else size * .7, size), 4) for _ in range(4)], ""])
        for (_, _, values, _), text in zip(given, self.charts(*given), strict=True):
            picture = ET.fromstring(text)
            ticks = [float(t.text.replace("\u202f", "").replace("\u2212", "-")) for t in picture.iter(SVG + "text") if t.get("text-anchor") == "end"]
            self.assertTrue(3 <= len(ticks) <= 7, (values, ticks))
            self.assertTrue(ticks[0] <= min(values) + 1e-4 and ticks[-1] >= max(values) - 1e-4, (values, ticks))
            steps = {round(b - a, 6) for a, b in zip(ticks, ticks[1:])}
            self.assertEqual(len(steps), 1, (values, ticks))
            for c in picture.iter(SVG + "circle"):
                self.assertTrue(0 <= float(c.get("cy")) <= 300 and 0 <= float(c.get("cx")) <= 800)

    def test_lines_with_gaps_and_several_series(self):
        text = self.charts(["line", ["1", "2", "3", "4"], {"Moscow": [1, None, 3, 4], "Kazan": [4, 3, 2, None]}, "Two"])[0]
        picture = ET.fromstring(text)
        lines = [p.get("d") for p in picture.iter(SVG + "path")]
        self.assertEqual([(d.count("M"), d.count("L")) for d in lines], [(2, 1), (1, 2)])
        self.assertEqual([t.text for t in picture.iter(SVG + "title")], ["Moscow, 1: 1", "Moscow, 3: 3", "Moscow, 4: 4", "Kazan, 1: 4", "Kazan, 2: 3", "Kazan, 3: 2"])
        self.assertTrue({"Moscow", "Kazan"} <= {t.text for t in picture.iter(SVG + "text")})

    def test_a_pie_is_whole(self):
        picture = ET.fromstring(self.charts(["pie", ["Tea", "Coffee", "Milk"], [30, 60, 10], "Drinks"])[0])
        parts = [p.get("d") for p in picture.iter(SVG + "path")]
        self.assertEqual([re.search(r"A[\d.]+ [\d.]+ 0 (\d) 1", d).group(1) for d in parts], ["0", "1", "0"])
        start = self.numbers(parts[0])[2:4]
        self.assertEqual(self.numbers(parts[-1])[-2:], start)
        self.assertEqual([t.text for t in picture.iter(SVG + "title")], ["Tea: 30 (30%)", "Coffee: 60 (60%)", "Milk: 10 (10%)"])
        many = ET.fromstring(self.charts(["pie", [str(i) for i in range(12)], list(range(1, 13)), ""])[0])
        titles = [t.text for t in many.iter(SVG + "title")]
        self.assertEqual((len(titles), titles[-1]), (8, "Other: 15 (19.2%)"))
        self.assertEqual(len(list(ET.fromstring(self.charts(["pie", ["a", "b"], [5, 0], ""])[0]).iter(SVG + "circle"))), 1)

    def test_nothing_from_outside_and_both_looks(self):
        text = self.charts(["bar", ["\"><script>x</script>"], {"</style><script>": [1], "b": [2]}, "' onload='x"])[0]
        ET.fromstring(text)
        self.assertNotIn("<script", text)
        self.assertEqual(re.findall(r"https?://[^\"]*", text), ["http://www.w3.org/2000/svg"])
        self.assertIn("prefers-color-scheme:dark", text)

    def test_refusals(self):
        cases = [(["bar", [], [], ""], "at least one name"), (["bar", ["a"], [1, 2], ""], "1 names, but 2 numbers"), (["bar", ["a"], ["x"], ""], "expected numbers"), (["line", ["a"], [None], ""], "no values"), (["bar", ["a"], {}, ""], "no values"),
                 (["bar", ["a"], {str(i): [1] for i in range(9)}, ""], "at most 8"), (["pie", ["a"], [-1], ""], "negative"), (["pie", ["a"], [0], ""], "add up to nothing"), (["pie", ["a"], {"x": [1]}, ""], "one list"), (["bar", ["a"], [True], ""], "expected numbers")]
        for (_, words), got in zip(cases, self.charts(*[c for c, _ in cases]), strict=True):
            self.assertTrue(got.startswith("ERR ") and words in got, got)


if __name__ == "__main__":
    unittest.main()
