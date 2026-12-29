"""Stage G.4: std.xml (selfhost/std/xml.yus, compiled with the program) in profile v3, differential against the reference (ElementTree over expat).

Compared: stdout (the parsed tree or the whole error text with expat's "line L, column C"), exit status, first stderr line.  Three groups: a fixed list of documents
and malformed documents (every error class of expat that the reference can show: no element, unclosed token, junk after the root, invalid token, duplicate or
mismatched names, namespaces, entities, declarations, DOCTYPE, nesting over 128, ...), a seeded random mutation of well-formed documents, and valid documents with
namespaces / entities / CDATA / mixed content.

Known difference (documented in docs/RUST_VM_COVERAGE.md): non-ASCII name characters follow the XML 1.0 5th edition ranges, expat's tables are older, so a few
exotic characters outside those ranges can differ.  The generator for the random group lives in this file.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_xml
"""
import random
import unittest

from test_native_closures import ClosureCase

PRELUDE = '''import std.xml as xml
fn t(s) {
    print("@@")
    try { print(xml.parse(s)) } catch e { print("ERR", e) }
}
'''

FIXED = [
    '',
    ' ',
    '<a',
    '<a>',
    '<a>x',
    '<a/>x',
    '<a/><b/>',
    'x<a/>',
    '<a b=c/>',
    "<a b='1' b='2'/>",
    "<a b='<'/>",
    '<a>&foo;</a>',
    '<a>&#0;</a>',
    '<a>&#x110000;</a>',
    '<a>&#;</a>',
    '<a>&amp</a>',
    '<a>&</a>',
    '<a>]]></a>',
    '<a><![CDATA[x</a>',
    '<a><!-- -- --></a>',
    '<a><!-- x</a>',
    '<a><?pi x</a>',
    '<a></b>',
    '<a></a',
    '<a></a >',
    '<a b></a>',
    '<a b=></a>',
    "<a b='1'c='2'/>",
    '<a\x01/>',
    '<a>\x01</a>',
    '<1/>',
    '<a:b/>',
    "<a xmlns:p='u' p:x='1'><p:b/></a>",
    '<:a/>',
    '<a:/>',
    '<a:b:c/>',
    "<?xml version='1.0'?><a/>",
    " <?xml version='1.0'?><a/>",
    "<a/><?xml version='1.0'?>",
    '<?xml?><a/>',
    '<a>\r\n\r\nx\ry</a>',
    "<a b='x\ty\nz'/>",
    '<!DOCTYPE a><a/>',
    '<a><!DOCTYPE a></a>',
    '<a>\xe9&#233;</a>',
    '\xe9<a/>',
    '<a>\ufffe</a>',
    '<a b="1" ></a >',
    "<a b = '1'/>",
    '<a/ >',
    '<a></a>\n<!-- c -->\n',
    '<a></a><!-- -- -->',
    '<a>x</a>y',
    '<?pi?><a/>',
    '<?pi x?>\n<a/>',
    "<?xml version='1.0' encoding='latin-1'?><a>\xe9</a>",
    "<a xmlns='u'><b/></a>",
    "<a xmlns=''><b/></a>",
    '<x:a/>',
    "<a x:y='1'/>",
    "<a xmlns:p=''/>",
    "<a xmlns:xml='z'/>",
    "<a xmlns:xmlns='z'/>",
    "<a xmlns='http://www.w3.org/XML/1998/namespace'/>",
    "<a xml:lang='en'/>",
    '<a\n\n  </a>',
    '<a>\n<b>\n</a>',
    '<!-- x --><a/>',
    '<!-- x',
    '<!x><a/>',
    '<![CDATA[x]]><a/>',
    '<a/>\x00',
    '<a>\u2028</a>',
    '<\xe9/>',
    "<a \xe9='1'/>",
    '<a>&#x41;&#65;</a>',
    '<a>&#X41;</a>',
    '<a>&#65</a>',
    '<a>t1<b>x</b>t2<c/>t3<!--c-->t4<![CDATA[<q>]]>t5</a>',
    '<r><a x=\'1\' y="2"/><a/></r>',
    "<a xmlns='u' xmlns:p='v'><p:b p:c='1' d='2'/><e/></a>",
    "<a><b xmlns='w'><c/></b><d/></a>",
    '<a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a>',
    '<a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a><a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a></a>',
    '</a>',
    '<a></a></a>',
    '<',
    '<a><',
    '<a>&',
    '<a>&#',
    '<a>&#x',
    '<a>&amp',
    "<a b='&",
    "<a b='&amp;&lt;&#65;&#x42;'/>",
    '<a b="it\'s"/>',
    '<a/><!-- x -->\n<?pi?>',
    '<a/><?xml x?>',
    '<a><?xml x?></a>',
    '<a><?XML x?></a>',
    "<?xml version='1.0' standalone='yes'?><a/>",
    "<?xml version='1.0' encoding='utf-8' standalone='no'?>\n<a/>",
    "<?xml encoding='utf-8'?><a/>",
    "<?xml version='1.0' ?><a/>",
    '<?xml version=1.0?><a/>',
    "<!DOCTYPE a [<!ENTITY e 'x'>]><a>&e;</a>",
    "<!DOCTYPE a SYSTEM 'x.dtd'><a/>",
    '<!DOCTYP a><a/>',
    '<!DOCTYPE><a/>',
    '<!DOCTYPE a',
    '<!-x--><a/>',
    '<a><!-x--></a>',
    '<a><![CDAT[x]]></a>',
    '<a><![CDATA[x]]></a>',
    '<a><![CDATA[x]]]]></a>',
    '<a><![CDATA[\r\n]]></a>',
    '<a>\ud7ff\ue000\U00010000</a>',
    '<a>\x7f</a>',
    "<a b='\x08'/>",
    '<?pi x\x01?><a/>',
    '<?pi?x?><a/>',
    '<?pi',
    '<?1?><a/>',
    '<a>x<?pi y?>z</a>',
    '<a><?pi?>t</a>',
    '\ufeff<a/>',
    "\ufeff<?xml version='1.0'?><a/>",
    '<a>\xb7</a>',
    '<\xb7/>',
    '<a\xb7/>',
    '<a.b-c_d/>',
    '<-a/>',
    '<.a/>',
    "<a b:c='1'/>",
    "<a xmlns:b='u' b:c='1' b:c='2'/>",
    "<a xmlns:b='u' xmlns:c='u' b:x='1' c:x='2'/>",
    "<a xmlns:p='u'><p:b></p:b></a>",
    "<a xmlns:p='u'><p:b></q:b></a>",
    '<a></ a>',
    '</>',
    '<a></>',
    "<a b='1'></a b='1'>",
    '<a  b = "1"  />',
    '<a b="1"\n  c=\'2\'\r\n/>',
    'abc',
    'p:',
    'p',
    'a:b',
    'a::',
    '<a/>p',
    '<a/>p:',
    '<a/>p:q',
    '#abc',
    '#',
    '-',
    '1',
    "'abc",
    "'abc'",
    "'abc'x",
    "<a/>'x'",
    '<a/>>',
    '<a/>]',
    '<a/>%',
    '%',
    '%a;',
    "<?xml version='1.0'?>",
    "<?xml version='1.1'?><a/>",
    "<?xml version='1.'?><a/>",
    "<?xml version='2.0'?><a/>",
    "<?xml version='1.0' encoding='1x'?><a/>",
    "<?xml version='1.0' encoding='x y'?><a/>",
    "<?xml version='1.0'standalone='yes'?><a/>",
    "<?xml version='1.0' standalone='maybe'?><a/>",
    "<?xml version='1.0' standalone='yes' encoding='utf-8'?><a/>",
    "<?xml version='1.0' foo='x'?><a/>",
    "<?xml version='1.0' version='1.0'?><a/>",
    "<?xml  version = '1.0'  ?><a/>",
    "<?xml version='1.0'encoding='u'?><a/>",
    '<?xml version="1.0"?><a/>',
    "<?xml version='1.0' encoding=''?><a/>",
    "<?xml version=''?><a/>",
    "<?xml version='1.0' ?>",
    "<?xml version='1.0'",
    "<?xml\tversion='1.0'?><a/>",
    "<?xml\nversion='1.0'?><a/>",
    'p: x',
    'p:>',
    'p:1',
    'p:-',
    'p:.',
    'p:\xe9',
    'p:<a/>',
    "p:'",
    'p:\n',
    'p::',
    'p:::',
    'a:b:',
    'a:b:c',
    ':',
    ':a',
    '::',
    ':a:',
    '-:',
    '-:a',
    '1:a',
    '1:',
    '.:',
    'a.b:',
    'a-:',
    'ab:c:',
    '<a/>p:',
    '<a/>p: x',
    '<a/>p:>',
    '<a/>p::',
    '#a:',
    '#a:b',
    'x:y z',
    '<a>x]',
    '<a>x]]',
    '<a>]',
    '<a>x&',
    '<a>\r',
    '<a>x\r',
    '<a>\r\n',
    '<a><![CDATA[x]',
    '<a><![CDATA[x]]',
    '<a><![CDATA[]]',
    '<a><![CDATA[x]]]',
    "<a b='1\r",
    "<a b='x&foo;'/>",
    "<a b='&#0;'/>",
    '<a\r',
    '\r',
    ' \r',
    '<a/>\r',
    '<a/>\r\n',
    '<?pi x\r',
    '<a><!-- x\r',
    "<a b='&amp;&foo;' b='1'/>",
    "<a b='1' b='&foo;'/>",
    '<a b=\'&foo;\' c="<"/>',
]

SEEDS = [
    '<a>',
    '</a>',
    '<b/>',
    '<b>',
    '</b>',
    'x',
    ' ',
    '\n',
    '&amp;',
    '&lt;',
    '&#65;',
    '&#x41;',
    '&foo;',
    '&',
    '<!--',
    '-->',
    '--',
    '<![CDATA[',
    ']]>',
    '<?',
    '?>',
    '<?pi ',
    "<a b='1'>",
    "b='2'",
    "='",
    '"',
    "'",
    '<',
    '>',
    '/',
    ':',
    'p:',
    "xmlns:p='u'",
    "xmlns='v'",
    '\r',
    '\t',
    '\xe9',
    '\x01',
    '=',
    '<a:b>',
    '</a:b>',
    '[',
    ']',
    '!',
    '#',
    ';',
    'xml',
    '<!DOCTYPE a>',
    "<?xml version='1.0'?>",
]

BASES = ["<a><b x='1'>t</b>u<c/></a>", "<a xmlns:p='u'><p:b p:c='1'/></a>", "<?xml version='1.0'?>\n<a>x&amp;y<![CDATA[z]]><!--c--></a>", "<r><a/><a b='2'/></r>"]


def mn(text):
    """a YumiScript string literal"""
    out = ['"']
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ord(ch) < 32 or ch == "\x7f":
            out.append("\\x%02x" % ord(ch))
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def program(cases):
    return PRELUDE + "".join("t(%s)\n" % mn(c) for c in cases)


def mutated(seed, count):
    rnd = random.Random(seed)
    out = []
    for _ in range(count):
        if rnd.random() < 0.5:
            s = "".join(rnd.choice(SEEDS) for _ in range(rnd.randint(1, 8)))
        else:
            s = rnd.choice(BASES)
            for _ in range(rnd.randint(1, 3)):
                k = rnd.randint(0, len(s))
                r = rnd.random()
                if r < 0.4:
                    s = s[:k] + rnd.choice(SEEDS) + s[k:]
                elif r < 0.7:
                    s = s[:k] + s[k + rnd.randint(1, 3):]
                else:
                    s = s[:k]
        out.append(s)
    return out


class XmlTests(ClosureCase):
    def test_fixed_documents_and_errors(self):
        self.same(program(FIXED), "xml_fixed", stress=(None, 3))

    def test_random_mutations(self):
        for seed in (101, 102, 103):
            self.same(program(mutated(seed, 400)), "xml_mut%d" % seed, stress=(None,))

    def test_valid_documents(self):
        docs = [
            "<a/>", "<a></a>", "<a>text</a>", "<a>t1<b>x</b>t2<c/>t3</a>", "<a x='1' y=\"2\">z</a>",
            "<?xml version='1.0' encoding='UTF-8'?>\n<!-- c -->\n<?pi data?>\n<root>\n  <item id='1'>one</item>\n  <item id='2'>two &amp; three</item>\n</root>\n<!-- end -->",
            "<a xmlns='urn:x' xmlns:p='urn:p'><p:b p:c='1' d='2'/><e><f xmlns=''/></e></a>",
            "<a>&lt;&gt;&amp;&quot;&apos;&#65;&#x42;&#128512;</a>", "<a><![CDATA[<raw> & stuff]]>tail<![CDATA[more]]></a>",
            "<a b='line1\nline2\ttab\r\nend'/>", "<a>\r\nx\ry\r</a>", "<a>\u00e9\u4e2d\U0001f600</a>", "<\u00e9 \u4e2d='1'/>",
            "<a>" * 128 + "</a>" * 128, "<a xml:lang='en'><b xml:space='preserve'> </b></a>",
            "<r>" + "".join("<i n='%d'>v%d</i>" % (k, k) for k in range(300)) + "</r>",
        ]
        self.same(program(docs), "xml_valid", stress=(None, 3))

    def test_arguments(self):
        body = '''import std.xml as xml
fn t(f) {
    try { print(f()) } catch e { print("ERR", e) }
}
t(fn() => xml.parse(5))
t(fn() => xml.parse(null))
t(fn() => xml.parse(["<a/>"]))
t(fn() => xml.parse(true))
t(fn() => xml.parse(1.5))
t(fn() => xml.parse("x" * 9000000))
t(fn() => len(xml.parse("<a>" + "x" * 8388600 + "</a>")["text"]))
'''
        self.same(body, "xml_args", stress=(None,))


if __name__ == "__main__":
    unittest.main()
