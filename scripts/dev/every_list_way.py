#!/usr/bin/env python3
"""every_list_way.py [--part K/N] [--ways any|known|copies] [--kinds list,map,set] [--quick]: every operation on a list, a map or a set, on every form that the runtime keeps one in, with every kind of value,
two operations behind each other.  Nothing here is random: a program goes through a table.  The same output from the Python reference, a native build, one with --check-elided (there a function
of the runtime that takes the items of a list in a special form for ordinary ones ends the program), one with the collector at every third allocation, and ARM64 under qemu.

  any      the program does not know what it holds: form x operation x value x second operation, the second value goes round (a list in a global variable)
  known    the compiler sees the literal and may keep the variable in a form of its own: form x operation x second operation, both values go round (a function for each)
  more     operations on lists that `any` has not: taken apart, asked with ?[ ], cut at every value, sorted by a key, compound writes, changed through a field, a map, a closure and while it is
           walked, given to the parts of the library that take a list; behind each other and beside twelve of the others.  `more known` is the same with a function for each
  copies   what leaves the program and comes back: json, tasks, threading and, compared inside of the native program, parallel.map

--part K/N does every N-th piece (from 0), --quick a small part of everything (tests/test_every_list_way.py)."""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fuzz_loops import ROOT, SEED, run

HEAD = """import std.collections as collections
import std.json as json
import std.tasks as tasks
import std.threading as threads
import std.statistics as statistics
import std.csv as csv
import std.encoding as encoding
import std.crypto as crypto
class Told(xs: list[float]) {}
class Free(xs) {}
fn same(x) { return x }
fn times(xs, v) {
    if v is int { if v > 99 and len(xs) > 0 { return "too many" } }
    return xs * v
}
// (no order holds a nan: where it goes is nobody's promise, nor is which two items of a mixed list are told)
fn in_order(xs) {
    if has_nan(xs) { return null }
    try { return xs.sort() } catch e { return null }
}
fn best(xs) {
    for k, x in xs { if x != x { return "nothing is more than a nan" } }
    return xs.top(2)
}
fn nest(x) { return [x] }
fn alike(x) { return x == x }
fn told(xs: list[float]) { return xs }
fn told_back(xs) -> list[float] { return xs }
fn asked(xs: list) { var ys = xs ; ys.add(1) ; ys.insert(0, 0.5) ; return ys }
fn build(xs) { let b = collections.list_builder() ; b.extend(xs) ; b.push(0.5) ; b.extend(xs) ; return b.to_list() }
fn cut_down(xs) { var ys = xs ; while len(ys) > 1 { ys.remove(len(ys) - 1) } ; ys += [0.5] ; return ys }
fn walked(xs) { var out = [] ; for x in xs { out.add(x) } ; return out }
fn placed(xs) { var out = [] ; for i, x in xs { out.insert(0, [i, x]) } ; return out }
fn summed(xs) { var s = 0.0 ; for x in xs { s = s + x } ; return s }
fn poked(xs, v) { var ys = xs ; ys[0] = v ; return [xs, ys] }
class Shelf(xs) {
    fn put(v) { self.xs.add(v) ; return self.xs }
    fn set(v) { self.xs[0] = v ; return self.xs }
    fn grow(v) { self.xs += [v] ; self.xs.insert(0, v) ; return self.xs }
}
struct Case2(xs, n)
// (which two items a sort compares first is not promised)
fn said(e) { return if e.message.has("not supported between instances") { "no order between two of them" } else { e.message } }
// (nan has no place in an order: what a sort does with it is not promised)
fn has_nan(xs) { for x in xs { if x != x { return true } ; if x is list { if has_nan(x) { return true } } } ; return false }
fn no_nan(xs) { return if has_nan(xs) { [] } else { xs } }
fn small(xs, v) { if v is int { if v > 99 { return false } } ; if len(xs) > 0 { if xs[0] is int { return xs[0] < 99 } } ; return true }
fn taken_apart(xs) { let a, b, c = xs ; return [c, b, a] }
fn swapped(xs) { var ys = xs ; ys[0], ys[-1] = ys[-1], ys[0] ; return [xs, ys] }
fn matched(xs, v) { match xs { case [0.5] { return "half" } case [v] { return "v" } case list { return "list" } else { return "other" } } }
fn while_walked(xs, v) { var ys = xs ; for x in ys { if len(ys) > 12 { break } ; ys.add(v) } ; return ys }
fn cut_while_walked(xs) { var ys = xs ; var n = 0 ; for x in ys { n += 1 ; if len(ys) > 0 { ys.remove(0) } } ; return [n, ys] }
fn written_while_walked(xs, v) { var ys = xs ; for i, x in ys { ys[i] = v } ; return [xs, ys] }
fn closed(xs, v) { var ys = xs ; let put = fn() { ys.add(v) } ; let set = fn() { ys[0] = v } ; put() ; set() ; put() ; return [xs, ys] }
fn given_back(xs, v) { var ys = xs ; try { ys.add(v) ; return ys } finally { ys.add(0.25) } }
fn by_default(v, xs = [0.5]) { var ys = xs ; ys.add(v) ; return ys }
fn from_builder(xs, v) { let b = collections.list_builder() ; b.push(v) ; b.extend(xs) ; let n = b.len() ; return [n, b.get(0), b.last(), b.pop(), b.to_list()] }
fn thrown(xs) { try { throw xs } catch e { return e } }
fn in_a_loop(xs, v) { var out = [] ; var ys = xs ; for i in range(3) { ys.add(v) ; out.add(ys) ; ys = ys[1:] } ; return out }
fn first_kept(xs, v) { var ys = xs ; ys.insert(1, v) ; return [xs, ys] }
"""
NAN = "(10.0 ** 308 * 10.0 - 10.0 ** 308 * 10.0)"
# what goes in: the first of each row is enough for the known way
VALUES = ["0.5", "-0.0", NAN, "10.0 ** 308 * 10.0", "1", "0", "-1", "2 ** 61", "2 ** 62", "-(2 ** 62)", "2 ** 70", "true", "false", "null", '"t"', "[]", "[0.5]", "[1]", '{"k": 0.5}', "(1, 0.5)"]
# name -> the statements that make xs
FORMS = {
    "empty": "var xs = []",
    "emptied of a float": "var xs = [0.5]\nxs.remove(0)",
    "emptied of an int": "var xs = [1]\nxs.remove(0)",
    "nothing repeated": "var xs = [0.5] * 0",
    "an empty part": "var xs = [0.5, 1.5][2:]",
    "one truth": "var xs = [true] * 1",
    "63 truths": "var xs = [false] * 63\nxs[62] = true",
    "64 truths": "var xs = [true] * 64\nxs[63] = false",
    "65 truths": "var xs = [true] * 65\nxs[64] = false",
    "small ints": "var xs = [3, -1, 2]",
    "ints repeated": "var xs = [0] * 9",
    "floats written": "var xs = [2.5, -1.5, 0.25]",
    "floats repeated": "var xs = [0.0] * 5\nxs[1] = 7.5",
    "floats added": "var xs = []\nfor i in range(9) { xs.add(i * 0.5) }",
    "one float added": "var xs = []\nxs.add(1.5)",
    "floats with a nan": "var xs = [0.5] * 2\nxs.add(" + NAN + ")\nxs.add(-0.0)",
    "floats, then an int": "var xs = [0.5] * 2\nxs.add(1)",
    "big ints": "var xs = [2 ** 61, 2 ** 62, 2 ** 70, -(2 ** 62)]",
    "mixed": 'var xs = [1, 0.5, "t", null, true]',
    "texts": 'var xs = ["b", "a", "c"]',
    "nulls": "var xs = [null] * 3",
    "nested": "var xs = [[0.5], [1], []]",
    "nested floats repeated": "var xs = [[0.0] * 2] * 3",
    "with a map": 'var xs = [{"k": 0.5}]',
    "two names for floats": "var ys = [0.5] * 3\nvar xs = ys\nheld = ys",
    "two names for ints": "var ys = [1, 2]\nvar xs = ys\nheld = [ys]",
}
OTHER_FORMS = {"a tuple": "var xs = (1, 0.5)", "a range": "var xs = range(3)", "a text": 'var xs = "abc"', "a set": "var xs = @{1, 2, 3}"}
# name -> [what is done, what it gives]; xs: the list, v: the value
OPS = {
    "add": ["xs.add(v)", "null"], "+= [v]": ["xs += [v]", "null"], "xs + [v]": ["xs = xs + [v]", "null"], "[v] + xs": ["xs = [v] + xs", "null"], "+ gives": ["", "xs + [v]"],
    "insert 0": ["xs.insert(0, v)", "null"], "insert behind": ["xs.insert(len(xs), v)", "null"], "insert 1": ["xs.insert(1, v)", "null"], "insert -1": ["xs.insert(-1, v)", "null"],
    "write 0": ["xs[0] = v", "null"], "write last": ["xs[-1] = v", "null"], "write len - 1": ["xs[len(xs) - 1] = v", "null"], "write behind": ["xs[len(xs)] = v", "null"],
    "write inside": ["xs[0][0] = v", "null"], "add inside": ["xs[0].add(v)", "null"], "insert inside": ["xs[-1].insert(0, v)", "null"], "grow an item": ["xs[0] = xs[0] + v", "null"],
    "read v": ["", "xs[v]"], "has": ["", "xs.has(v)"], "in": ["", "v in xs"], "find": ["", "xs.find(v)"], "contains": ["", "collections.contains(xs, v)"], "get v": ["", "xs.get(9, v)"],
    "equal": ["", "[xs == [v], [v] == xs, xs != [v]]"], "less": ["", "[xs < [v]]"], "greater": ["", "[v] >= xs"], "* v": ["", "times(xs, v)"], "[v] * 2 + xs": ["", "[v] * 2 + xs"], "keep": ["", "xs.keep(fn(x) => x == v)"],
    "poked": ["", "poked(xs, v)"], "first_kept": ["", "first_kept(xs, v)"], "append": ["", "append(xs, v)"], "becomes [v] * 5": ["xs = [v] * 5", "null"], "becomes [v]": ["xs = [v]", "null"],
}
# without a value
QUIET = {
    "remove 0": ["", "xs.remove(0)"], "remove last": ["", "xs.remove(-1)"], "remove 1": ["", "xs.remove(1)"], "clear": ["xs = []", "null"], "cut 1:": ["xs = xs[1:]", "null"], "cut :1": ["xs = xs[:1]", "null"],
    "cut 0:0": ["xs = xs[0:0]", "null"], "cut -2:": ["xs = xs[-2:]", "null"], "reverse": ["xs = xs.reverse()", "null"], "reversed": ["", "collections.reversed(xs)"], "sort": ["if has_nan(xs) { xs = [] }\nxs = in_order(xs)", "null"],
    "sorted": ["", "[collections.sorted(no_nan(xs)), no_nan(xs).sort(reverse = true)]"], "unique": ["", "collections.unique(xs)"], "ends": ["", "[xs.first(), xs.last(), xs.get(0), xs[0], xs[-1]]"], "length": ["", "[len(xs), xs == [], not xs]"],
    "join": ["", 'xs.join("|")'], "map same": ["xs = xs.map(same)", "null"], "map nest": ["", "xs.map(nest)"], "keep alike": ["xs = xs.keep(alike)", "null"], "sum": ["", "[sum(xs), max(xs), min(xs)]"],
    "summed": ["", "summed(xs)"], "walked": ["", "walked(xs)"], "placed": ["", "placed(xs)"], "times 2": ["xs = xs * 2", "null"], "times 0": ["xs = xs * 0", "null"], "itself": ["xs = xs + xs", "null"], "grow by itself": ["xs += xs", "null"],
    "text": ["", '[str(xs), f"${xs}", "" + str([xs])]'], "json": ["", "json.parse(json.encode(xs))"], "told": ["", "told(xs)"], "told back": ["", "told_back(xs)"], "Told": ["", "Told(xs).xs"], "asked": ["", "asked(xs)"],
    "in a field": ["", "[Free(xs).xs, Free([xs]).xs]"], "built": ["", "build(xs)"], "cut down": ["", "cut_down(xs)"], "in others": ["", '[[xs], (xs, 1), {"k": xs}, [xs] == [xs]]'], "a set of it": ["", "len(@{len(xs), 0.5})"],
    "a key": ["", "{(1, len(xs)): xs}"], "copy, then add": ["let zs = xs\nxs.add(0.25)", "zs"], "copy, then write": ["let zs = xs\nxs[0] = 0.25", "zs"], "copy, then remove": ["let zs = xs\nxs.remove(0)", "zs"],
    "held": ["held = xs", "null"], "put into itself": ["xs.add(xs)", "null"], "a kind": ["", "[xs is list, xs is map]"], "both names": ["", "[xs + [0.5], [0.5] + xs, xs + [], [] + xs, xs + [1], xs == xs]"],
}
MORE = {
    "?[v]": ["", "xs?[v]"], "cut v:": ["", "xs[v:]"], "cut :v": ["", "xs[:v]"], "?[v:]": ["", "xs?[v:]"], "remove v": ["", "xs.remove(v)"], "insert at v": ["xs.insert(v, 0.5)", "null"], "write at v": ["xs[v] = 0.5", "null"],
    "[0] += v": ["xs[0] += v", "null"], "[-1] -= v": ["xs[-1] -= v", "null"], "[0] *= v": ["if small(xs, v) { xs[0] *= v }", "null"], "inside += v": ["xs[0][0] += v", "null"], "inside remove v": ["xs[0].remove(v)", "null"],
    "matched": ["", "matched(xs, v)"], "while walked": ["", "while_walked(xs, v)"], "written while walked": ["", "written_while_walked(xs, v)"], "closed": ["", "closed(xs, v)"], "given back": ["", "given_back(xs, v)"],
    "by default": ["", "[by_default(v), by_default(v, xs), by_default(v)]"], "from builder": ["", "from_builder(xs, v)"], "in a loop": ["", "in_a_loop(xs, v)"], "Shelf put": ["let s = Shelf(xs)\ns.put(v)", "s.put(v)"], "Shelf set": ["let s = Shelf(xs)", "[s.set(v), xs]"],
    "Shelf grow": ["let s = Shelf(xs)", "[s.grow(v), xs]"], "field add": ["let s = Shelf(xs)\ns.xs.add(v)\ns.xs[0] = v", "[s.xs, xs]"], "map add": ['var m = {"k": xs}\nm["k"].add(v)\nm["k"][0] = v', '[m, xs]'], "map +=": ['var m = {"k": xs}\nm["k"] += [v]', "[m, xs]"],
    "nested add": ["var g = [xs, xs]\ng[0].add(v)\ng[1][0] = v", "[g, xs]"], "a struct": ["let s = Case2(xs, v)", "[s, s.xs, s == Case2(xs, v)]"], "union": ["", "len(collections.set_union(xs, [v]))"], "both of": ["", "len(collections.set_intersection(xs, [v, 1]))"],
    "in a set": ["", "len(@{v, len(xs)})"], "find in lists": ["", "[[xs, [v]].find([v]), [v] in [xs, [v]], [xs].has(xs)]"], "between": ["", "[xs == (v,), xs < xs + [v], [xs, v] == [xs, v]]"], "max of": ["", "max(xs + [v])"], "sorted with": ["", "no_nan(xs + [v]).sort()"],
    "sorted down": ["", "collections.sorted(no_nan([v] + xs), reverse = true)"], "by same": ["", "no_nan(xs + [v]).sort(key = same)"], "by text": ["", "(xs + [v]).sort(key = str, reverse = true)"], "unique with": ["", "collections.unique(xs + [v] + xs)"], "?? v": ["", "xs?[7] ?? v"],
    "keep not": ["", "xs.keep(fn(x) => x != v)"], "map with": ["", "xs.map(fn(x) => [x, v])"], "map to v": ["", "xs.map(fn(x) => v)"], "append twice": ["", "append(append(xs, v), v)"], "csv": ["", "csv.encode([xs, [v]])"], "text of": ["", 'f"${xs[0]} ${v}"'],
}
MORE_QUIET = {
    "taken apart": ["", "taken_apart(xs)"], "swapped": ["", "swapped(xs)"], "cut while walked": ["", "cut_while_walked(xs)"], "thrown": ["", "thrown(xs)"], "a key itself": ["", "{xs: 1}"], "in a set itself": ["", "@{xs, 1}"], "sort by": ["xs = xs.sort(key = fn(x) => 0)", "null"],
    "sort by text": ["xs = xs.sort(key = str)", "null"], "mean": ["", "statistics.mean(xs)"], "median": ["", "statistics.median(no_nan(xs))"], "variance": ["", "statistics.variance(xs)"], "stdev": ["", "statistics.stdev(xs)"], "bytes to text": ["", "encoding.text(xs)"],
    "base64": ["", "encoding.base64(xs)"], "sha256_bytes": ["", "crypto.sha256_bytes(xs)"], "join by library": ["", 'string.join(",", xs)'], "json lines": ["", "json.encode(xs, 2)"], "json of it": ["xs = json.parse(json.encode(xs))", "null"], "gone and back": ["xs = xs.map(str).map(float)", "null"],
    "to ints": ["xs = xs.map(int)", "null"], "of a range": ["xs = range(3).map(float)", "null"], "sums": ["", "[sum(xs[1:]), sum(xs + xs), min(xs, xs), max(xs, xs)]"], "sum of texts": ["", 'sum(xs.map(fn(x) => len(str(x))))'], "every other": ["", "range(0, len(xs), 2).map(fn(i) => xs[i])"],
    "own item": ["xs[0] = xs[-1]", "null"], "own item added": ["xs.add(xs[0])", "null"], "own part added": ["xs += xs[:1]", "null"], "own part in": ["xs[0] = xs[:1]", "null"], "removed and put back": ["xs.add(xs.remove(0))", "null"], "a struct of it": ["let s = Case2(xs, 1)\nlet t = s\nxs.add(0.25)", "[s, t, s == t]"],
    "a tuple of it": ["let t = (xs, xs)\nxs.add(0.25)", "t"], "items kept": ["let a = xs[0]\nxs[0] = 9\nxs.remove(0)", "a"], "typed": ["let ys: list = xs", "ys"], "typed ints": ["let ys: list[int] = xs", "ys"], "typed floats": ["let ys: list[float] = xs", "ys"], "typed texts": ["let ys: list[str] = xs", "ys"],
    "typed truths": ["let ys: list[bool] = xs", "ys"], "typed lists": ["let ys: list[list[float]] = xs", "ys"], "bytes": ["let b = collections.byte_buffer()\nb.extend(xs)", "b.to_list()"],
}
BESIDE = ["add", "insert 0", "write 0", "remove 0", "remove last", "cut 1:", "sort", "times 0", "json", "held", "copy, then add", "text"]          # these of the others stand behind and before the new ones

MAPS = {
    "empty map": "var xs = {}", "emptied map": 'var xs = {"a": 0.5}\nxs.remove("a")', "one float": 'var xs = {"a": 0.5}', "ints as keys": "var xs = {1: 1, 0: 2}", "mixed keys": 'var xs = {1: 1, "1": 0.5, null: [0.5], (1, 2): true, 0.25: "x"}',
    "many": "var xs = {}\nfor i in range(20) { xs[i * 7] = i * 0.5 }", "many, some gone": "var xs = {}\nfor i in range(20) { xs[str(i)] = i }\nfor i in range(15) { xs.remove(str(i)) }",
    "lists inside": 'var xs = {"a": [0.5] * 2, "b": []}', "two names for a map": 'var ys = {"a": 1, "b": 2}\nvar xs = ys\nheld = ys',
}
MAP_OPS = {
    "write a": ['xs["a"] = v', "null"], "write v": ["xs[v] = 0.5", "null"], "read v": ["", "xs[v]"], "get v": ["", "xs.get(v, 0.25)"], "in": ["", "[v in xs, xs.has(v)]"], "remove v": ["", "xs.remove(v)"], "add v": ["xs.add(v)", "null"],
    "add v 0.5": ["xs.add(v, 0.5)", "null"], "add a v": ['xs.add("a", v)', "null"], "inside a": ['xs["a"].insert(0, v)', "null"], "+ map": ['xs = xs + {"a": v, "z": v}', "null"], "map +": ['xs = {"a": v, "z": v} + xs', "null"],
    "equal": ["", '[xs == {"a": v}, {"a": v} == xs]'], "becomes": ["xs = {v: v}", "null"],
}
MAP_QUIET = {
    "remove a": ["", 'xs.remove("a")'], "clear": ["xs = {}", "null"], "lists of it": ["", "[xs.keys(), xs.values(), xs.items(), collections.items(xs), len(xs)]"], "sort": ["", "xs.sort()"], "top": ["", "best(xs)"], "text": ["", '[str(xs), f"${xs}"]'],
    "json": ["", "json.parse(json.encode(xs))"], "walked": ["", "walked(xs)"], "placed": ["", "placed(xs)"], "copy, then write": ['let zs = xs\nxs["a"] = 0.75', "zs"], "copy, then remove": ['let zs = xs\nxs.remove("a")', "zs"],
    "held": ["held = xs", "null"], "values grown": ["var zs = xs.values()\nzs.add(0.5)\nzs.insert(0, 1)", "zs"], "in a field": ["", "[Free(xs).xs, [xs] == [xs], xs == xs]"], "grow all": ["for k in xs.keys() { xs[k] = [xs[k], 0.5] }", "null"],
}
SETS = {"empty set": "var xs = @{}", "ints": "var xs = @{3, 1, 2}", "floats": "var xs = @{0.5, 1.5, 0.5}", "mixed set": 'var xs = @{1, "a", 0.5, null}'}
SET_OPS = {"in": ["", "v in xs"], "join v": ["xs = collections.set_union(xs, @{v})", "null"], "both": ["xs = collections.set_intersection(xs, @{v, 1})", "null"], "minus": ["xs = xs - @{v}", "null"], "equal": ["", "xs == @{v}"]}
SET_QUIET = {"in a map": ["", '[len({"k": xs}["k"]), xs == {"k": xs}["k"], [xs] == [xs]]'], "length": ["", "[len(xs), not xs, xs == xs]"], "sorted": ["", "collections.sorted(walked(xs).map(str))"], "list": ["", "len(walked(xs))"], "held": ["held = xs", "null"]}


def lines(text, pad):
    return "".join(pad + line + "\n" for line in text.split("\n") if line)


def shown(kind):
    """what a line shows of xs.  The order of a set is no promise: how many it has"""
    return "(if xs == null { null } else { len(xs) })" if kind == "set" else "xs"


def any_program(kind, form, make, ops, quiet, quick):
    """one form, everything that can be done, with every value; xs lives in a global variable"""
    out = [HEAD + "var xs = null\nvar held = null\nfn make() {\n    held = null\n" + lines(make, "    ") + "    return xs\n}\n"]
    out.append("let values = [%s]\n" % ", ".join(VALUES))
    for table, name in ((ops, "ops"), (quiet, "quiet")):
        for i, (do, gives) in enumerate(table.values()):
            out.append("fn %s%d(v) {\n%s    return %s\n}\n" % (name, i, lines(do, "    "), gives))
        out.append("let %s = [%s]\n" % (name, ", ".join('["%s", %s%d]' % (word.replace('"', "'"), name, i) for i, word in enumerate(table))))
    # (the variables of `make` are its own: the list that it gives is held by nobody else)
    out.append("""fn tried(f, v) { try { return str(f(v)) } catch e { return e.kind + ": " + said(e) } }
var turn = 0
fn after(name, op, v) {
    for second in %s {
        turn += 7
        xs = make()
        let a = tried(op, v)
        let b = str(%s)
        let c = tried(second[1], values[turn %% len(values)])
        print(name, v, "|", a, "|", b, "|", second[0], "|", c, "|", %s, held)
    }
}
for one in ops { for v in values { after(one[0], one[1], v) } }
for one in quiet { after(one[0], one[1], null) }
""" % ("[ops[0], ops[len(ops) - 1], ops[len(ops) div 2], quiet[0]]" if quick else "ops + quiet", shown(kind), shown(kind)))
    return "".join(out).replace("fn make() {\n    held = null\n    var ys", "fn make() {\n    held = null\n    var ys")


def known_programs(kind, form, make, ops, quiet, each):
    """the same with a function for every pair: the compiler sees all of it.  -> [text]"""
    everything = [(n, x, True) for n, x in ops.items()] + [(n, x, False) for n, x in quiet.items()]
    pairs = [(a, b) for a in everything for b in everything]
    out = []
    turn = 0
    for at in range(0, len(pairs), each):
        text = [HEAD + "var held = null\nfn tried(name, f) { held = null ; try { print(name, f(), held) } catch e { print(name, e.kind, said(e), held) } }\n"]
        for k, ((one, first, _), (two, second, _)) in enumerate(pairs[at:at + each]):
            body = lines(make, "    ")
            for j, (do, gives) in enumerate((first, second)):
                turn += 7
                v = VALUES[turn % len(VALUES)]
                put = lambda s: "".join(v_word(part, v) for part in split_words(s))
                # (the variables of the two steps must not meet)
                for name in set(re.findall(r"(?:let|var) (\w+)", do)):
                    do, gives = (re.sub(r"(?<![\w.\"])%s(?!\w)" % name, "%s%d" % (name, j), part) for part in (do, gives))
                body += lines(put(do), "    ") + "    let r%d = %s\n" % (j, put(gives))
            text.append("fn case%d() {\n%s    return [r0, r1, %s]\n}\ntried(\"%s\", case%d)\n" % (k, body, shown(kind), (form + ", " + one + ", " + two).replace('"', "'"), k))
        out.append("".join(text))
    return out


def split_words(text):
    out, word = [], ""
    for c in text:
        if c.isalnum() or c == "_":
            word += c
        else:
            out += [word, c]
            word = ""
    return out + [word]


def v_word(word, v):
    return v if word == "v" and (v[0] in "[{(\"" or v.replace(".", "").isalnum()) else "(%s)" % v if word == "v" else word


def copies_program(native):
    """what leaves the program and comes back; parallel.map is compared here, the reference has none"""
    out = [HEAD + ("import std.parallel as parallel\n" if native else "") + "var held = null\n"]
    for form, make in {**FORMS, **MAPS}.items():
        name = "make%d" % len(out)
        out.append("fn %s() {\n%s    return xs\n}\n" % (name, lines(make, "    ")))
        for w in ("xs", "[xs, xs]", '{"k": xs}', "Free(xs).xs"):
            out.append("fn t%s() {\n    let xs = %s()\n    let one = %s\n" % (len(out), name, w))
            out.append("    print(tasks.map(same, [one, one]), threads.map(same, [one]))\n    let back = tasks.map(asked, [walked(one)])\n    print(back)\n")
            out.append("    if str(parallel.map([one, 1, one], same)) != str([one, 1, one]) { print(\"parallel.map\", one) }\n" if native else "")
            out.append("}\ntry { t%d() } catch e { print(e.kind, e.message) }\n" % (len(out) - 3))
    return "".join(out)


def grouped(a, b):
    """the lines that differ, one example of each operation that is to blame, the most frequent first"""
    kinds = {}
    for i in range(max(len(a), len(b))):
        want, got = a[i] if i < len(a) else "nothing", b[i] if i < len(b) else "nothing"
        if want != got:
            x, y = want.split(" | "), got.split(" | ")
            at = next((k for k, (p, q) in enumerate(zip(x, y)) if p != q), 0)
            blame = (x[0].rsplit(" ", 1)[0] if len(x) != 6 or at < 3 else "then " + x[3]) + (" (the list)" if at in (2, 5) else "")
            kinds.setdefault(blame, []).append((want, got) if len(x) != 6 else (x[0] + " | " + x[at], y[at]))
    return [line for blame, all_of in sorted(kinds.items(), key=lambda kv: -len(kv[1]))
            for line in ("  %s, %d times: want %s" % (blame, len(all_of), all_of[0][0][:300]), "      got  %s" % all_of[0][1][:300])]


def compare(name, text, modes, native_text=None):
    """-> null, or what differs"""
    with tempfile.TemporaryDirectory(prefix="ways_") as folder:
        source = Path(folder) / "p.yus"
        source.write_text(text)
        want = run([sys.executable, ROOT / "yumiscript.py", "run", source])
        if native_text:
            source.write_text(native_text)
        count = want[0].count("\n")
        if want[1] != 0:
            return count, "%s: the reference ends with %s" % (name, want[2][-160:])
        for mode, flags, env, before in modes:
            exe = Path(folder) / mode.replace(" ", "_")
            if flags is not None:
                built = run([SEED, "build", source, "-o", exe, "--profile=v3", *flags])
                if built[1] != 0:
                    return count, "%s does not build: %s" % (name, built[0] + built[2])
                last = exe
            try:
                got = run([*before, last], **env)
            except subprocess.TimeoutExpired:
                return count, "%s: %s NOT MEASURED, it takes more than two minutes" % (name, mode)
            if got[:2] != want[:2]:
                a, b = want[0].splitlines(), got[0].splitlines()
                told = ["%s: %s, %d lines, %d differ, status %s %s" % (name, mode, len(a), sum(x != y for x, y in zip(a, b)) + abs(len(a) - len(b)), got[1], got[2][-200:])]
                told += grouped(a, b)[:2 * int(os.environ.get("SHOW", "4"))]
                return count, "\n".join(told)
    return count, None


def programs(ways, quick, wanted):
    out = []
    kinds = [("list", FORMS, OPS, QUIET), ("list", OTHER_FORMS, OPS, QUIET), ("map", MAPS, MAP_OPS, MAP_QUIET), ("set", SETS, SET_OPS, SET_QUIET)]
    for kind, forms, ops, quiet in kinds:
        if kind not in wanted:
            continue
        for form, make in forms.items():
            if "any" in ways:
                out.append((form, any_program("set" if form == "a set" else kind, form, make, ops, quiet, quick), None))
            if "known" in ways:
                texts = known_programs("set" if form == "a set" else kind, form, make, ops, quiet, 250)
                out += [("%s, known %d" % (form, i), text, None) for i, text in enumerate(texts) if not quick or i == len(out) % len(texts)]
    beside = {name: (OPS.get(name) or QUIET[name]) for name in BESIDE}
    for form, make in {**FORMS, **OTHER_FORMS}.items() if "list" in wanted else []:
        kind = "set" if form == "a set" else "list"
        ops, quiet = {**MORE, **{n: x for n, x in beside.items() if n in OPS}}, {**MORE_QUIET, **{n: x for n, x in beside.items() if n in QUIET}}
        if "more" in ways:
            out.append((form + ", more", any_program(kind, form, make, ops, quiet, quick), None))
        if "more known" in ways:
            texts = known_programs(kind, form, make, ops, quiet, 250)
            out += [("%s, more known %d" % (form, i), text, None) for i, text in enumerate(texts) if not quick or i == len(out) % len(texts)]
    if "copies" in ways:
        out.append(("copies", copies_program(False), copies_program(True)))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", default="0/1")
    parser.add_argument("--ways", default="any,known,more,more known,copies")
    parser.add_argument("--kinds", default="list,map,set")
    parser.add_argument("--turns", action="store_true", help="the usual build of every program and one of the other modes in turn")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    k, n = map(int, args.part.split("/"))
    qemu = os.environ.get("YUMI_QEMU_AARCH64")
    modes = [("native", [], {}, []), ("the collector", None, {"YUMI_GC_STRESS": "997", "YUMI_HEAP_CHECK": "1"}, []), ("--check-elided", ["--check-elided"], {}, [])]
    if not args.quick:
        modes.insert(2, ("--no-opt", ["--no-opt"], {}, []))
    if qemu:
        modes.append(("ARM64", ["--check-elided", "--target=aarch64-linux"], {}, [qemu]))
    else:
        print("left out: ARM64")
    work = programs(args.ways.split(","), args.quick, args.kinds.split(","))[k::n]
    cases = bad = done = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        for count, problem in pool.map(lambda p: compare(p[1][0], p[1][1], [modes[0], modes[1 + p[0] % (len(modes) - 1)]] if args.turns else modes, p[1][2]), enumerate(work)):
            cases += count
            done += 1
            if done % 50 == 0:
                print("... %d of %d programs, %d cases" % (done, len(work), cases), flush=True)
            if problem:
                bad += 1
                print(problem, flush=True)
    print("%d programs, %d cases, %d programs differ" % (len(work), cases, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
