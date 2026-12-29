"""std.regex.groups(pattern, text): what the groups of every match caught, compared with Python's `re` (a map when the pattern names its groups, a list when it does not).

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_regex_groups
"""
import unittest

from test_native_classes import ClassCase
import test_std_regex as corpus

HARNESS = '''import std.regex as regex
import std.json as json
fn try_it(number, pattern, text) {
    try { print("${number} ${json.encode(regex.groups(pattern, text))}") } catch e { print("${number} ERR") }
}
'''
NAMED = ["(?P<year>\\d+)-(?P<month>\\d+)", "(?P<a>a)|(?P<b>b)", "(?P<word>\\w+)(?: (\\w))?", "(?P<x>)", "(?P<line>^.*$)"]
TEXTS = ["2026-12 and 2027-01", "abba", "one t two", "", "é à Ж", "aaaa"]


class GroupsTests(ClassCase):
    def test_every_match_and_its_groups(self):
        good, bad = corpus.corpus()
        patterns = NAMED + [p for p in good if "(" in p][:220] + ["a", "(?:a)", "[(]"] + bad[:20]
        cases = [(p, t) for n, p in enumerate(patterns) for t in (TEXTS if n < len(NAMED) else (corpus.INPUTS[n % len(corpus.INPUTS)], corpus.INPUTS[(n * 7 + 3) % len(corpus.INPUTS)]))]
        cases = [c for c in cases if not corpus.host_diverges(("find", c))]
        self.assertGreater(len(cases), 300)
        self.same(HARNESS + "\n".join("try_it(%d, %s, %s)" % (k, corpus.lit(p), corpus.lit(t)) for k, (p, t) in enumerate(cases)) + "\n", "regex_groups", stress=(None,))


if __name__ == "__main__":
    unittest.main()
