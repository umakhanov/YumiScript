"""Tests of ecosystem/templates (HTML template engine in YumiScript) through tests/apps/yus/template_tool.yus, a native ELF.
Expected outputs are written out by hand in this file (the engine has its own small syntax, there is no reference implementation to diff against);
the XSS cases check what a browser would parse.  Run: python3 -m unittest discover -s tests/apps -p test_templates.py -v"""
import html.parser
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import appsupport as A

TOOL = "tests/apps/yus/template_tool.yus"


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = A.build(TOOL)
        cls.tmp = Path(tempfile.mkdtemp(prefix="tpl_"))
        (cls.tmp / "inc").mkdir()
        (cls.tmp / "secret.txt").write_text("OUTSIDE")
        (cls.tmp / "t").mkdir()
        (cls.tmp / "t" / "item.html").write_text("<li>{{ item }}</li>")
        (cls.tmp / "t" / "loop.html").write_text("{% for item in items %}{% include \"item.html\" %}{% endfor %}")
        (cls.tmp / "t" / "self.html").write_text("{% include \"self.html\" %}")
        (cls.tmp / "t" / "ctx.html").write_text("[{{ name }}|{{ loop.index }}]")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def run_tpl(self, source, ctx=None, strict=False, expect_error=False):
        (self.tmp / "src.tpl").write_text(source, encoding="utf-8")
        (self.tmp / "ctx.json").write_text(json.dumps(ctx or {}), encoding="utf-8")
        args = [str(self.tool), str(self.tmp / "src.tpl"), str(self.tmp / "ctx.json"), str(self.tmp / "t")] + (["strict"] if strict else [])
        r = subprocess.run(args, capture_output=True, text=True, timeout=60, env={"PATH": "/nonexistent"})
        if expect_error:
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertTrue(r.stdout.startswith("ERROR template error: "), r.stdout)
            return r.stdout[len("ERROR template error: "):].rstrip("\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.endswith("\n"))
        return r.stdout[:-1]

    def render(self, source, ctx=None, **kw):
        return self.run_tpl(source, ctx, **kw)


class TestSyntax(Case):
    def test_text_and_variables(self):
        self.assertEqual(self.render("plain text"), "plain text")
        self.assertEqual(self.render("Hello {{ name }}!", {"name": "World"}), "Hello World!")
        self.assertEqual(self.render("{{name}}-{{  name  }}", {"name": "x"}), "x-x")
        self.assertEqual(self.render("{{ n }} {{ f }} {{ t }} {{ fl }} {{ z }}", {"n": 3, "f": 2.5, "t": True, "fl": False, "z": None}), "3 2.5 true false ")
        self.assertEqual(self.render("é中😀 {{ s }}", {"s": "Ж"}), "é中😀 Ж")

    def test_paths_and_indexes(self):
        ctx = {"user": {"name": "Ann", "tags": ["a", "b"], "addr": {"city": "Bali"}}, "list": [[1, 2], [3]]}
        self.assertEqual(self.render("{{ user.name }} {{ user.tags.1 }} {{ user.addr.city }} {{ list.0.1 }} {{ list.1.0 }}", ctx), "Ann b Bali 2 3")
        self.assertEqual(self.render("[{{ user.nope }}][{{ user.tags.9 }}][{{ nope.deeper }}][{{ user.name.x }}]", ctx), "[][][][]")

    def test_literals_and_filters(self):
        self.assertEqual(self.render("{{ \"lit\" }} {{ 'x' }} {{ 42 }} {{ 1.5 }} {{ true }}"), "lit x 42 1.5 true")
        ctx = {"s": "  Hi There  ", "l": [1, 2, 3], "e": ""}
        self.assertEqual(self.render("{{ s|trim|upper }}|{{ s|lower }}|{{ l|len }}|{{ s|len }}|{{ e|default(\"none\") }}|{{ s|default(\"no\") }}", ctx), "HI THERE|  hi there  |3|12|none|  Hi There  ")
        self.assertEqual(self.render("{{ q|urlencode }}", {"q": "a b&c/é?"}), "a%20b%26c%2F%C3%A9%3F")

    def test_if_elif_else(self):
        t = "{% if a %}A{% elif b %}B{% else %}C{% endif %}"
        self.assertEqual(self.render(t, {"a": 1}), "A")
        self.assertEqual(self.render(t, {"a": 0, "b": "x"}), "B")
        self.assertEqual(self.render(t, {"a": "", "b": []}), "C")
        self.assertEqual(self.render(t, {}), "C")

    def test_conditions(self):
        c = lambda cond, ctx: self.render("{% if " + cond + " %}T{% else %}F{% endif %}", ctx)
        self.assertEqual(c("n == 3", {"n": 3}), "T")
        self.assertEqual(c("n != 3", {"n": 3}), "F")
        self.assertEqual(c("n >= 3 and n < 5", {"n": 4}), "T")
        self.assertEqual(c("n < 3 or n > 10", {"n": 4}), "F")
        self.assertEqual(c("not x", {"x": 0}), "T")
        self.assertEqual(c("not (a and b)", {"a": 1, "b": 0}), "T")
        self.assertEqual(c("a or b and c", {"a": 0, "b": 1, "c": 0}), "F")      # and binds tighter than or
        self.assertEqual(c("s == 'x'", {"s": "x"}), "T")
        self.assertEqual(c("s == \"x\"", {"s": "y"}), "F")
        self.assertEqual(c("s < 'b'", {"s": "a"}), "T")
        self.assertEqual(c("n == 3.0", {"n": 3}), "T")
        self.assertEqual(c("x == null", {}), "T")
        self.assertEqual(c("n < 'a'", {"n": 1}), "F")                            # ordering across types is false, not an error
        self.assertEqual(c("l", {"l": [0]}), "T")
        self.assertEqual(c("m", {"m": {}}), "F")
        self.assertEqual(c("t == true", {"t": True}), "T")

    def test_for_loops(self):
        t = "{% for x in xs %}{{ loop.index }}/{{ loop.index0 }}/{{ loop.length }}{% if loop.first %}F{% endif %}{% if loop.last %}L{% endif %}:{{ x }};{% endfor %}"
        self.assertEqual(self.render(t, {"xs": ["a", "b", "c"]}), "1/0/3F:a;2/1/3:b;3/2/3L:c;")
        self.assertEqual(self.render("{% for x in xs %}{{ x }}{% else %}empty{% endfor %}", {"xs": []}), "empty")
        self.assertEqual(self.render("{% for x in xs %}{{ x }}{% else %}empty{% endfor %}", {}), "empty")
        self.assertEqual(self.render("{% for k in m %}{{ k }}={{ m.a }};{% endfor %}", {"m": {"a": 1, "b": 2}}), "a=1;b=1;")
        nested = "{% for r in rows %}[{% for c in r %}{{ c }}{{ loop.index }}{% endfor %}]{% endfor %}"
        self.assertEqual(self.render(nested, {"rows": [["a", "b"], ["c"]]}), "[a1b2][c1]")
        self.assertEqual(self.render("{% for u in users %}{{ u.name }},{% endfor %}", {"users": [{"name": "x"}, {"name": "y"}]}), "x,y,")
        # the loop variable does not leak
        self.assertEqual(self.render("{% for x in xs %}{% endfor %}[{{ x }}][{{ loop.index }}]", {"xs": [1]}), "[][]")

    def test_comments_and_raw(self):
        self.assertEqual(self.render("a{# hidden {{ x }} #}b", {"x": 1}), "ab")
        self.assertEqual(self.render("{% raw %}{{ x }} {% if %}{% endraw %}!", {"x": 1}), "{{ x }} {% if %}!")
        self.assertEqual(self.render("single { brace } and {not a tag}"), "single { brace } and {not a tag}")

    def test_line_numbers_in_errors(self):
        msg = self.run_tpl("line1\nline2\n{% if x %}\nno end", {}, expect_error=True)
        self.assertEqual(msg, "{% if %} is not closed by {% endif %} (line 3)")

    def test_syntax_errors(self):
        for src, word in (("{{ x", "unclosed"), ("{% if x %}", "not closed"), ("{% endif %}", "misplaced"), ("{% for x %}{% endfor %}", "for name in"),
                          ("{% for x in y %}", "not closed"), ("{% bogus %}", "unknown or misplaced"), ("{{ }}", "empty"), ("{{ x|nofilter }}", "unknown filter"),
                          ("{{ x y }}", "unexpected text"), ("{% if x == %}a{% endif %}", "expression ends"), ("{{ 'abc }}", "unterminated"),
                          ("{% include 5 %}", "quoted file name"), ("{% raw %}", "not closed"), ("{% if (a %}x{% endif %}", "missing )"),
                          ("{{ a @ b }}", "unexpected character"), ("{% for a-b in y %}{% endfor %}", "bad loop variable")):
            self.assertIn(word, self.run_tpl(src, {}, expect_error=True), src)

    def test_strict_mode(self):
        self.assertIn("undefined name nope", self.run_tpl("{{ nope }}", {}, strict=True, expect_error=True))
        self.assertEqual(self.render("{{ a }}", {"a": 1}, strict=True), "1")


class TestEscaping(Case):
    def test_all_five_characters(self):
        self.assertEqual(self.render("{{ s }}", {"s": "& < > \" '"}), "&amp; &lt; &gt; &quot; &#39;")

    def test_no_double_escaping_confusion(self):
        self.assertEqual(self.render("{{ s }}", {"s": "&amp;"}), "&amp;amp;")
        self.assertEqual(self.render("{{ s }}", {"s": "&lt;script&gt;"}), "&amp;lt;script&amp;gt;")

    def test_template_text_is_not_escaped_but_values_are(self):
        self.assertEqual(self.render("<b class=\"x\">{{ s }}</b>", {"s": "<i>"}), "<b class=\"x\">&lt;i&gt;</b>")

    def test_raw_filter_is_the_only_way_to_skip_escaping(self):
        self.assertEqual(self.render("{{ s|raw }}|{{ s }}", {"s": "<b>"}), "<b>|&lt;b&gt;")
        self.assertEqual(self.render("{{ s|upper|raw }}", {"s": "<b>"}), "<B>")
        self.assertEqual(self.render("{{ s|raw|upper }}", {"s": "<b>"}), "<B>")       # raw is honoured wherever it stands in the chain

    def test_filters_do_not_bypass_escaping(self):
        for f in ("upper", "lower", "trim", "default(\"x\")", "urlencode"):
            out = self.render("{{ s|" + f + " }}", {"s": "<script>"})
            self.assertNotIn("<", out, f)

    def test_xss_payloads_are_inert_in_html_text_and_quoted_attributes(self):
        payloads = ["<script>alert(1)</script>", "\"><script>alert(1)</script>", "' onmouseover='alert(1)", "\" onfocus=\"alert(1)\" autofocus=\"",
                    "<img src=x onerror=alert(1)>", "</textarea><script>1</script>", "<svg/onload=alert(1)>", "javascript:alert(1)//", "&#x3C;script&#x3E;",
                    "<!--", "]]>", " <script>", "<scrıpt>"]
        for p in payloads:
            out = self.render("<div title=\"{{ p }}\" data-x='{{ p }}'>{{ p }}</div><a href=\"/q?x={{ p|urlencode }}\">l</a>", {"p": p})

            class P(html.parser.HTMLParser):
                def __init__(self):
                    super().__init__()
                    self.tags, self.attrs = [], []

                def handle_starttag(self, tag, attrs):
                    self.tags.append(tag)
                    self.attrs.extend(attrs)

            parser = P()
            parser.feed(out)
            self.assertEqual(parser.tags, ["div", "a"], (p, out))                     # no extra element was created
            self.assertEqual({k for k, _ in parser.attrs}, {"title", "data-x", "href"}, (p, out))   # no extra attribute (onmouseover, onfocus ...)
            self.assertEqual(dict(parser.attrs)["title"], p)                          # and the value round-trips exactly

    def test_loop_values_and_nested_data_are_escaped(self):
        out = self.render("{% for u in users %}<li>{{ u.name }}: {{ u.tags.0 }}</li>{% endfor %}", {"users": [{"name": "<b>", "tags": ["<i>"]}]})
        self.assertEqual(out, "<li>&lt;b&gt;: &lt;i&gt;</li>")

    def test_maps_and_lists_print_as_escaped_json(self):
        self.assertEqual(self.render("{{ m }}", {"m": {"a": "<x>"}}), "{&quot;a&quot;:&quot;&lt;x&gt;&quot;}")

    def test_default_filter_argument_is_escaped_too(self):
        self.assertEqual(self.render("{{ missing|default(\"<b>\") }}"), "&lt;b&gt;")

    def test_literals_in_the_template_are_escaped(self):
        self.assertEqual(self.render("{{ \"<b>\" }}"), "&lt;b&gt;")

    def test_context_values_that_look_like_template_syntax_are_not_evaluated(self):
        self.assertEqual(self.render("{{ s }}", {"s": "{{ secret }} {% if x %}"}), "{{ secret }} {% if x %}")
        self.assertEqual(self.render("{{ s }}", {"s": "{% include \"../secret.txt\" %}"}), "{% include &quot;../secret.txt&quot; %}")


class TestIncludes(Case):
    def test_include_with_loop_context(self):
        self.assertEqual(self.render("<ul>{% include \"loop.html\" %}</ul>", {"items": ["a", "<b>"]}), "<ul><li>a</li><li>&lt;b&gt;</li></ul>")

    def test_include_sees_the_current_scope(self):
        self.assertEqual(self.render("{% for n in names %}{% include \"ctx.html\" %}{% endfor %}", {"names": ["x"], "name": "outer"}), "[outer|1]")

    def test_include_errors(self):
        self.assertIn("nested deeper than 8", self.run_tpl("{% include \"self.html\" %}", {}, expect_error=True))
        self.assertIn("cannot read template nope.html", self.run_tpl("{% include \"nope.html\" %}", {}, expect_error=True))

    def test_include_path_traversal_is_refused(self):
        for name in ("../secret.txt", "/etc/passwd", "inc/../../secret.txt", "..", "a\\\\b", ""):
            msg = self.run_tpl("{% include \"" + name + "\" %}", {}, expect_error=True)
            self.assertIn("illegal template name", msg, name)
        # nothing of the outside file ever reaches the output
        self.assertNotIn("OUTSIDE", self.run_tpl("{% include \"../secret.txt\" %}", {}, expect_error=True))


class TestLimits(Case):
    def test_output_limit_and_iteration_limit(self):
        big = list(range(2000))
        src = "{% for a in xs %}{% for b in xs %}{% for c in xs %}x{% endfor %}{% endfor %}{% endfor %}"
        msg = self.run_tpl(src, {"xs": big}, expect_error=True)
        self.assertTrue("too many loop iterations" in msg or "max_output" in msg, msg)


if __name__ == "__main__":
    unittest.main()
