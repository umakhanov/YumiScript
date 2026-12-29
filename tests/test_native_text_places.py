"""Texts with letters beyond ASCII: a sign has 1 to 4 bytes, and the runtime remembers where the last one that was asked for stands (rt/str.yus).  The answers must be those of the list of
signs whatever the order of the questions, with several texts at a time, with texts that die and leave their place to others, and a walk through a long text must not take the square of its length.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_text_places
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "security"))
import test_new_in_080 as before  # noqa: E402

ANSWERS = '''let alphabet = ["a", "é", "€", "😀", "я", "\\u0301", "z"]
var seed = 7
fn next(n) {
    seed = (seed * 1103515245 + 12345) % 2147483648
    return seed div 65536 % n
}
fn made(n, kinds) {
    var out = []
    for i in range(n) { out.add(alphabet[next(kinds)]) }
    return out
}
var wrong = 0
var asked = 0
for turn in range(60) {
    var signs = []
    var texts = []
    for t in range(6) {
        let list = made(next(400), 1 + next(7))
        signs.add(list)
        texts.add(list.join(""))
    }
    for q in range(300) {
        let t = next(6)
        let n = len(signs[t])
        if len(texts[t]) != n { wrong += 1 }
        if n > 0 {
            let i = next(n)
            let j = i + next(n - i + 1)
            for k in [i, n - 1 - i, i, (i + 1) % n, (i + n - 1) % n, 0, n - 1] { if texts[t][k] != signs[t][k] { wrong += 1 } }
            if texts[t][i:j] != signs[t][i:j].join("") { wrong += 1 }
            if texts[t][-1 - i] != signs[t][-1 - i] { wrong += 1 }
            asked += 9
        }
    }
}
print(wrong, asked > 100000)
try { print(("é" * 100)[100]) } catch e { print(e) }
print(("é" * 100)[99:100], ("é" * 100)[100:] == "", len("é" * 63 + "a"), len("😀" * 1000 + "a"))
'''

WALK = '''import std.time as time
fn walk(s) {
    var n = 0
    for i in range(len(s)) { if s[i] == "x" { n += 1 } }
    for i in range(len(s) - 1, -1, -1) { if s[i] == "x" { n += 1 } }
    return n
}
fn best(s) {
    var least = 1000.0
    for turn in range(5) {
        let start = time.monotonic()
        walk(s)
        least = min(least, time.monotonic() - start)
    }
    return least
}
for sign in ["é", "😀"] { print(best(sign * 40000) / best(sign * 20000) < 3, best(sign * 100000) < 1.0) }
'''


# find, `in`, replace and split against the plain way, with two and three letters so that texts repeat themselves, and wanted texts on both sides of 32 bytes (rt_seek takes another way there)
SEEK = '''var seed = 11
fn next(n) {
    seed = (seed * 1103515245 + 12345) % 2147483648
    return seed div 65536 % n
}
let signs = ["a", "b", "é", "a"]
fn made(n, kinds) {
    var out = []
    for i in range(n) { out.add(signs[next(kinds)]) }
    return out.join("")
}
fn first(s, p, from) {
    var i = from
    while i + len(p) <= len(s) {
        if s[i:i + len(p)] == p { return i }
        i += 1
    }
    return null
}
var wrong = 0
var found = 0
fn check(s, p) {
    let at = first(s, p, 0)
    if s.find(p) != at { wrong += 1 }
    if (p in s) != (at != null) { wrong += 1 }
    if at != null { found += 1 }
    var pieces = []
    var from = 0
    while true {
        let next_one = first(s, p, from)
        if next_one == null { break }
        pieces.add(s[from:next_one])
        from = next_one + len(p)
    }
    pieces.add(s[from:])
    if s.split(p) != pieces or s.replace(p, "<>") != pieces.join("<>") { wrong += 1 }
}
for turn in range(1500) {
    let kinds = 1 + next(4)
    let unit = made(1 + next(9), kinds)
    var s = made(next(60), kinds) + unit * next(20) + made(next(60), kinds) + unit * next(20)
    if len(s) < 3 { s = "abab" * 30 }
    let a = next(len(s))
    check(s, s[a:a + 1 + next(len(s) - a)])                  // a part of it
    check(s, unit * (1 + next(12)))
    check(s, unit * next(8) + made(1 + next(3), kinds))
    check(s, "a" * next(40) + "b" + "a" * next(40))
}
print(wrong, found > 1500)
print("abc".find(""), "" in "abc", "".find("a"), ("a" * 40).find("a" * 41), ("é" * 50 + "a" * 40).find("a" * 40))
'''


class TextPlaces(before.Base):
    def built(self, text, name):
        return self.program(text, name)

    def test_every_order_of_questions(self):
        binary = self.built(ANSWERS, "places")
        for stress in (None, "200"):
            with self.subTest(stress=stress):
                done = self.run_it(binary, env={"YUMI_GC_STRESS": stress} if stress else {})
                self.assertEqual((done.returncode, done.stdout), (0, "0 true\nplaces.yus:37:13: string index out of range\né true 64 1001\n"), done.stderr)

    def test_a_text_in_a_text(self):
        done = self.run_it(self.built(SEEK, "seek"))
        self.assertEqual((done.returncode, done.stdout), (0, "0 true\n0 true null null 50\n"), done.stderr)

    def test_a_walk_takes_as_long_as_the_text(self):
        done = self.run_it(self.built(WALK, "walk"))
        self.assertEqual((done.returncode, done.stdout), (0, "true true\n" * 2), done.stderr)


if __name__ == "__main__":
    unittest.main()
