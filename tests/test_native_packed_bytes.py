"""Lists of bytes that are kept as bytes (rt/list.yus T_BYTES), texts in order by their first bytes, sets of numbers, random numbers from one block: what a program sees is what it saw before."""
import base64
import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
STRESS = {"YUMI_GC_STRESS": "1", "YUMI_HEAP_CHECK": "1"}

BYTES = r'''
import std.encoding as encoding
import std.crypto as crypto
import std.files as files
import std.json as json
import std.collections as collections
let long = "abcdefghij" * 7 + "Привет"
let b = encoding.utf8(long)
print(len(b), b[0], b[-1], b[69:73])
var c = b
c[0] = 999
c.add("x")
print(b[0], c[0], len(b), len(c), c[-1])
var d = b
d[1] = [1, 2]
print(b[1], d[1], b == encoding.utf8(long), b == d, encoding.utf8(long) == encoding.utf8(long + "!"))
let e = encoding.utf8(long)
print(e == b[:], [for x in e { x }] == e, e + [1] == b + [1], (e + e)[len(e)] == e[0])
print(str(e[:40]) == str([for x in e { x }][:40]), json.encode(e) == json.encode([for x in e { x }]), sum(e), max(e), min(e), 97 in e, 300 in e)
print(encoding.text(e) == long, encoding.text(encoding.utf8("a" * 100)[10:60]), encoding.unbase64(encoding.base64(e)) == e)
var m = {"k": encoding.utf8(long)}
m["k"][3] = -5
print(m["k"][3], encoding.utf8(long)[3])
fn change(xs) { var ys = xs; ys[2] = 0; return ys }
let f = encoding.utf8(long)
print(change(f)[2], f[2])
var all = []
for i in range(200) { all.add(encoding.utf8(long)) }
print(sum(all.map(fn(x) => x[5])), len(all[199]), all[7][:3])
try { print(encoding.text([1, 256] + e)) } catch p { print(p) }
try { print(encoding.text(encoding.unbase64(encoding.base64([255] * 50)))) } catch p { print(p) }
fn typed(xs: list[int]) -> int { return xs[1] }
print(typed(encoding.utf8(long)), e.first(), e.last(), e.reverse()[0], e.sort()[0], len(e.map(fn(x) => x + 1)))
fn total(xs) { var t = 0; for i in range(len(xs)) { t += xs[i] }; return t }
let g = encoding.utf8(long)
print(total(g), total(g), str(g).starts("[97, 98"))
print(crypto.sha256_bytes(encoding.utf8(long)) == crypto.sha256(long), crypto.md5_bytes(e) == crypto.md5(long))
'''

B64 = r'''
import std.encoding as encoding
import std.crypto as crypto
for n in [0, 1, 2, 3, 31, 32, 33, 96, 97, 100, 4095, 4096, 4097, 4098, 4099, 4100, 4104, 9000, 9001, 9002] {
    let b = range(n).map(fn(i) => (i * 7919 + i div 256) % 256)
    let t = encoding.base64(b)
    let u = encoding.base64url(b)
    print(n, crypto.sha256(t), crypto.sha256(u), encoding.unbase64(t) == b, encoding.unbase64url(u) == b)
}
let long = encoding.base64(range(6000).map(fn(i) => i % 256))
for bad in [long[:5000] + "*" + long[5001:], long[:-1], long + "=", long[:4097], long[:100] + "=" + long[101:], long + "é", long[:7999] + "-"] {
    try { print(len(encoding.unbase64(bad))) } catch p { print(str(p)[-60:]) }
}
'''

SORT = r'''
import std.crypto as crypto
var words = []
for i in range(3000) { words.add(crypto.sha256(str(i))[:i % 12] + ["", "а", "Я", "z", "\u0000"][i % 5]) }
let one = words.sort()
print(crypto.sha256(one.map(fn(w) => str(len(w)) + ":" + w).join("|")))
let rows = range(3000).map(fn(i) => [words[i], i])
print(crypto.sha256(rows.sort(key = fn(r) => r[0]).map(fn(r) => str(r[1])).join(",")))
print(crypto.sha256(rows.sort(key = fn(r) => r[0], reverse = true).map(fn(r) => str(r[1])).join(",")))
print(",a,,b,".split(","), "".split(","), "a".split(","), "один два три".split(" "), ("x " * 50).split(" ") == ["x"] * 50 + [""])
'''

SETS = r'''
import std.collections as collections
let xs = range(5000).map(fn(i) => i * 37 % 4999)
let ys = range(5000).map(fn(i) => i * 11 % 7001)
let a = collections.set_union(@{}, xs)
let b = collections.set_union(@{}, ys + ["t", 2.5, 3.0])
print(len(a), len(b), len(collections.set_intersection(a, b)), len(a - b), len(b - a), 3 in a, 3.0 in b, "t" in b)
print(sum([for x in a - b { x }]), sum([for x in collections.set_intersection(a, b) { x }]))
print(collections.set_union(a, [1, 2, 9999]) - a, len(a - a), @{1, 2, 3} - @{2}, a == collections.set_union(@{}, xs))
var m = {}
for i in range(20000) { m["k" + str(i % 700)] = m.get("k" + str(i % 700), 0) + i }
for i in range(0, 700) { if i % 3 != 0 { m.remove("k" + str(i)) } }
print(len(m), m["k3"], sum(m.values()), m.keys()[:3])
var n = {}
for i in range(50000) { n[i * 7] = i }
for i in range(49000) { n.remove(i * 7) }
print(len(n), n.keys()[0], n[49999 * 7])
'''

RANDOM = r'''
import std.random as random
import std.parallel as parallel
var seen = [0] * 7
for i in range(70000) { seen[random.integer(0, 6)] += 1 }
print(min(seen) > 9300, max(seen) < 10700, sum(seen))
print(random.integer(5, 5), random.integer(-3, -3))
var low = 0
for i in range(2000) { let k = random.integer(-10, 10 ** 15); if k < 5 * 10 ** 14 { low += 1 }; if k < -10 or k > 10 ** 15 { print("out") } }
print(low > 850 and low < 1150)
try { random.integer(3, 2) } catch p { print(p) }
try { random.integer("a", 2) } catch p { print("wrong kind") }
random.integer(1, 2)
let parts = parallel.map([1, 2, 3, 4], fn(x) => range(20).map(fn(i) => random.integer(0, 10 ** 12)))
print(parts[0] != parts[1] and parts[1] != parts[2] and parts[2] != parts[3] and parts[0] != parts[3])
print(random.shuffle(range(100).map(fn(i) => i)).sort() == range(100).map(fn(i) => i), len(random.sample([1, 2, 3], 2)))
'''


class PackedBytes(unittest.TestCase):
    maxDiff = None

    def out(self, source, stress=False):
        """the lines of the program; also from a build that makes the checks which are left out otherwise, and with a collection at every allocation"""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "p.yus").write_text(source, encoding="utf-8")
            said = []
            for more, env in [([], {}), (["--check-elided"], {})] + ([([], STRESS)] if stress else []):
                built = subprocess.run([YUMIC, "build", folder + "/p.yus", "-o", folder + "/p", "--profile=v3"] + more, capture_output=True, text=True)
                self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                r = subprocess.run([folder + "/p"], capture_output=True, text=True, cwd=folder, env={**os.environ, **env}, timeout=600)
                self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout[-300:])
                said.append(r.stdout)
            for other in said[1:]: self.assertEqual(said[0], other)
        return said[0].splitlines()

    def test_a_program_sees_an_ordinary_list(self):
        long = "abcdefghij" * 7 + "Привет"; b = list(long.encode())
        got = self.out(BYTES, stress=True)
        t = lambda x: "true" if x else "false"
        self.assertEqual(got[0], "%d 97 130 %s" % (len(b), b[69:73]))
        self.assertEqual(got[1], "97 999 %d %d x" % (len(b), len(b) + 1))
        self.assertEqual(got[2], "98 [1, 2] true false false")
        self.assertEqual(got[3], "true true true true")
        self.assertEqual(got[4], "true true %d %d %d true false" % (sum(b), max(b), min(b)))
        self.assertEqual(got[5], "true %s true" % ("a" * 50))
        self.assertEqual(got[6:8], ["-5 100", "0 99"])
        self.assertEqual(got[8], "%d %d [97, 98, 99]" % (200 * 102, len(b)))
        self.assertIn("expected list of bytes", got[9]); self.assertIn("can't decode byte 0xff in position 0: invalid start byte", got[10])
        self.assertEqual(got[11], "98 97 130 130 97 %d" % len(b))
        self.assertEqual(got[12], "%d %d true" % (sum(b), sum(b)))
        self.assertEqual(got[13], "true true")

    def test_base64_of_every_length(self):
        got = self.out(B64); h = lambda x: hashlib.sha256(x).hexdigest(); k = 0
        for n in [0, 1, 2, 3, 31, 32, 33, 96, 97, 100, 4095, 4096, 4097, 4098, 4099, 4100, 4104, 9000, 9001, 9002]:
            b = bytes((i * 7919 + i // 256) % 256 for i in range(n))
            self.assertEqual(got[k], "%d %s %s true true" % (n, h(base64.b64encode(b)), h(base64.urlsafe_b64encode(b).rstrip(b"="))))
            k += 1
        for line in got[k:]: self.assertRegex(line, "allowed|padding|ASCII|more than a multiple")
        self.assertEqual(len(got) - k, 7)

    def test_texts_in_order(self):
        words = [hashlib.sha256(str(i).encode()).hexdigest()[:i % 12] + ["", "а", "Я", "z", "\0"][i % 5] for i in range(3000)]
        h = lambda s: hashlib.sha256(s.encode()).hexdigest(); got = self.out(SORT)
        self.assertEqual(got[0], h("|".join("%d:%s" % (len(w), w) for w in sorted(words))))
        self.assertEqual(got[1], h(",".join(map(str, sorted(range(3000), key=lambda i: words[i])))))
        self.assertEqual(got[2], h(",".join(map(str, sorted(range(3000), key=lambda i: words[i], reverse=True)))))
        self.assertEqual(got[3], "[, a, , b, ] [] [a] [один, два, три] true")

    def test_sets_and_maps(self):
        xs = {i * 37 % 4999 for i in range(5000)}; ys = {i * 11 % 7001 for i in range(5000)} | {"t", 2.5, 3.0}; t = lambda x: "true" if x else "false"
        got = self.out(SETS)
        self.assertEqual(got[0], "%d %d %d %d %d true true true" % (len(xs), len(ys), len(xs & ys), len(xs - ys), len(ys - xs)))
        self.assertEqual(got[1], "%d %d" % (sum(xs - ys), sum(xs & ys)))
        self.assertEqual(got[2], "@{9999} 0 @{1, 3} true")
        m = {}
        for i in range(20000): m["k%d" % (i % 700)] = m.get("k%d" % (i % 700), 0) + i
        m = {k: v for k, v in m.items() if int(k[1:]) % 3 == 0}
        self.assertEqual(got[3], "%d %d %d [k0, k3, k6]" % (len(m), m["k3"], sum(m.values())))
        self.assertEqual(got[4], "1000 343000 49999")

    def test_random_numbers(self):
        got = self.out(RANDOM)
        self.assertEqual(got[:4], ["true true 70000", "5 -3", "true", got[3]]); self.assertIn("empty range in randrange(3, 3)", got[3])
        self.assertEqual(got[4:], ["wrong kind", "true", "true 2"])


if __name__ == "__main__":
    unittest.main()
