"""Scenario generator for classes, structs, interfaces, enums / match, closures, function values and default parameters.

Used by `mgen.generate(seed, oop=True)`.  Every scenario is a list of chunks (a declaration, then uses).  Rules as in mgen.py:
a statement that may raise is wrapped in `try { } catch e { print("caught", e) }`, so the text of the error is compared
too; loops are bounded; nothing prints a function value (reference and native show it differently by design).

The syntax follows tests/test_native_classes.py and tests/test_native_closures.py (the stage G tests of these features):
  class Name(field: type = default, _private) extends Base implements Iface { fn method() { ... } }
  struct Name(a: int) { ... }       read-only fields
  interface Name { fn m() }         abstract class / abstract fn
  enum E { a, b }                   match x { case E.a { ... } else { ... } }
  fn(x) => expr                     lambdas;  fn name(a, b = 2)  default parameters
"""


def scenarios(g):
    """returns a list of chunks; g is the mgen.Gen (random source, name supply)"""
    makers = [plain_class, inheritance, interface_abstract, struct_readonly, enum_match, closures, default_params,
              private_members, aliasing, callbacks, linked_nodes, method_recursion, errors_in_methods, enum_in_class,
              match_values, static_like_helpers, bigint_fields, misuse, dynamic_constructors, closures_in_objects,
              nested_objects, match_control_flow]
    chunks = []
    for _ in range(g.r.randint(4, 8)):
        chunks.extend(g.pick(makers)(g))
    return chunks


def ri(g, lo=-5, hi=20):
    return g.r.randint(lo, hi)


def word(g):
    return g.pick(["ann", "bo", "é", "日本", "x y", "", "Ωm", "tab", "ß"])


def try_print(expr):
    return 'try {\n    print(%s)\n} catch e {\n    print("caught", e)\n}' % expr


def via(g, name, args, over=False):
    """`let aN = name` and a try/print of `aN(args)`: the call through a variable is checked at run time (a direct call with
    the wrong number of arguments is refused by the native compiler: "call of X with N arguments instead of M")"""
    if over and g.quiet:
        return []       # too many constructor arguments: wording differs (filed as KL-22); `--noisy` generates it
    a = g.fresh("al")
    return ["let %s = %s" % (a, name), try_print("%s(%s)" % (a, args))]


def try_do(stmt):
    return 'try {\n    %s\n} catch e {\n    print("caught", e)\n}' % stmt


# ------------------------------------------------------------------------------------------------ classes
def plain_class(g):
    c, d1 = g.fresh("Pt"), ri(g)
    o = g.fresh("o")
    k1, k2 = ri(g), ri(g)
    decl = ("class %s(a: int, b: int = %d) {\n"
            "    fn sum() { return self.a + self.b }\n"
            "    fn bump(k) {\n        self.a = self.a + k\n        return self.a\n    }\n"
            "    fn scaled(k) { return %s(self.a * k, self.b * k) }\n"
            "    fn show() { return str(self.a) + \":\" + str(self.b) }\n}" % (c, d1, c))
    use = ["let %s = %s(%d)" % (o, c, ri(g)),
           "print(%s.a, %s.b, %s.sum(), %s.show())" % (o, o, o, o),
           "print(%s.bump(%d), %s.bump(%d), %s)" % (o, k1, o, k2, o),
           "print(%s.scaled(%d).show(), %s == %s, %s == %s(%s.a, %s.b), %s != %s(1, 2))" % (o, ri(g), o, o, o, c, o, o, o, c),
           "%s.b = %s.a * 2 + %d\nprint(%s.sum(), [%s, %s.scaled(2)])" % (o, o, ri(g), o, o, o)]
    if g.chance(0.5):
        use.extend(via(g, c, "1, 2, 3", over=True))
        use.extend(via(g, c, ""))
    if g.chance(0.4):
        use.append(try_do('%s.a = "text"' % o))
        use.append(try_print("%s.sum() + %s.show()" % (o, o)))
    return [decl] + use


def inheritance(g):
    base, mid, leaf = g.fresh("Base"), g.fresh("Mid"), g.fresh("Leaf")
    n, e1, e2 = ri(g), ri(g, 0, 9), ri(g, 0, 9)
    decl = ("class %s(name: str, n: int = %d) {\n"
            "    fn tag() { return \"B\" }\n"
            "    fn desc() { return self.name + \"/\" + self.tag() + str(self.n) }\n"
            "    fn up() {\n        self.n = self.n + 1\n        return self.n\n    }\n}\n"
            "class %s(extra: int = %d) extends %s {\n"
            "    fn tag() { return \"M\" + str(self.extra) }\n"
            "    fn grow() {\n        self.extra = self.extra * 2 + 1\n        return self.extra\n    }\n}\n"
            "class %s extends %s {\n"
            "    fn tag() { return \"L\" }\n"
            "    fn desc() { return \"leaf:\" + self.name }\n}" % (base, n, mid, e1, base, leaf, mid))
    objs = g.fresh("objs")
    use = ["let %s = [%s(%s), %s(%s, %d, %d), %s(%s, 1, %d)]" % (objs, base, '"' + word(g) + '"', mid, '"m"', n, e2, leaf, '"l"', e1),
           "for it in %s { print(it.desc(), it.up(), it.n) }" % objs,
           "print(%s[1].grow(), %s[1].grow(), %s[2].extra, %s[2].tag(), %s[0].tag())" % (objs, objs, objs, objs, objs),
           "print(%s[1], %s[2] == %s[2], %s[0] == %s[1])" % (objs, objs, objs, objs, objs)]
    if g.chance(0.5):
        use.append(try_print("%s[0].grow()" % objs))
        use.extend(via(g, leaf, ""))
    return [decl] + use


def interface_abstract(g):
    shape, base, a, b = g.fresh("Shape"), g.fresh("Abs"), g.fresh("Sq"), g.fresh("Rc")
    w, h = ri(g, 0, 9), ri(g, 0, 9)
    decl = ("interface %s {\n    fn area()\n    fn name()\n}\n"
            "abstract class %s(id: int) {\n    abstract fn area()\n"
            "    fn label() { return \"#\" + str(self.id) + \" \" + str(self.area()) }\n}\n"
            "class %s(side: int) extends %s implements %s {\n"
            "    fn area() { return self.side * self.side }\n    fn name() { return \"sq\" }\n}\n"
            "class %s(w: int, h: int) extends %s implements %s {\n"
            "    fn area() { return self.w * self.h }\n    fn name() { return \"rc\" }\n}\n"
            "fn %s(s: %s) { return s.area() }" % (shape, base, a, base, shape, b, base, shape, "area_" + shape, shape))
    shapes = g.fresh("shapes")
    use = ["let %s = [%s(1, %d), %s(2, %d, %d)]" % (shapes, a, w, b, h, w + 1),
           "for s in %s { print(s.name(), s.area(), s.label()) }" % shapes,
           "print(area_%s(%s(7, %d)))" % (shape, a, w),
           try_print("%s(1)" % base), try_print("%s()" % shape),
           try_print("area_%s(%d)" % (shape, ri(g))),
           "class %s(v: int) { fn area() { return 0 } }" % ("Other" + shape),
           try_print("area_%s(%s(1))" % (shape, "Other" + shape))]
    return [decl] + use


def struct_readonly(g):
    s, o = g.fresh("St"), g.fresh("s")
    decl = "struct %s(a: int, b: str = \"d\") {\n    fn swap() { return %s(self.a + 1, self.b + \"!\") }\n    fn show() { return str(self.a) + self.b }\n}" % (s, s)
    use = ["let %s = %s(%d)" % (o, s, ri(g)),
           "print(%s.a, %s.b, %s.swap().show(), %s, %s == %s(%s.a), %s == %s)" % (o, o, o, o, o, s, o, o, o),
           try_do("%s.a = %d" % (o, ri(g))),
           try_do('%s.b = "new"' % o),
           *via(g, s, '"x"'), *via(g, s, "1, 2"), *via(g, s, '1, "x", 3', over=True),
           try_print("%s.nothing" % o)]
    if g.chance(0.5):
        mk = g.fresh("mk")
        use.append("let %s = %s\nprint(%s(5, \"z\").show())" % (mk, s, mk))
        use.append(try_print("%s()" % mk))
    return [decl] + use


# ------------------------------------------------------------------------------------------------ enums / match
def enum_match(g):
    e, f = g.fresh("Lv"), g.fresh("Col")
    names = g.pick([["low", "mid", "high"], ["a", "b", "c", "d"], ["on", "off"]])
    other = g.pick([["red", "green"], ["x"]])
    fn = g.fresh("nm")
    arms = "".join("        case %s.%s { return %s }\n" % (e, nm, '"%s%d"' % (nm[0], i)) for i, nm in enumerate(names[:-1]))
    decl = ("enum %s { %s }\nenum %s { %s }\n"
            "fn %s(l) {\n    match l {\n%s        else { return \"other\" }\n    }\n}" % (e, ", ".join(names), f, ", ".join(other), fn, arms))
    allv = "[%s]" % ", ".join("%s.%s" % (e, nm) for nm in names)
    use = ["for l in %s { print(%s(l), l, str(l)) }" % (allv, fn),
           "print(%s.%s == %s.%s, %s.%s != %s.%s, %s.%s == %s.%s)" % (e, names[0], e, names[0], e, names[0], e, names[-1], e, names[0], f, other[0]),
           "let tbl_%s = {%s.%s: %d, %s.%s: %d}\nprint(tbl_%s[%s.%s], %s)" % (e, e, names[0], ri(g), e, names[-1], ri(g), e, e, names[-1], allv),
           "fn typed_%s(l: %s) { return \"ok\" }\nprint(typed_%s(%s.%s))" % (e, e, e, e, names[0]),
           try_print("typed_%s(%s.%s)" % (e, f, other[0])),
           try_print("typed_%s(%d)" % (e, ri(g))),
           try_print("%s.none" % e),
           try_print("%s.%s.name" % (e, names[0])),
           "print(len(%s))" % allv]
    return [decl] + use


def match_values(g):
    var = g.fresh("seen")
    mmname = g.fresh("mm")
    vals = [str(ri(g, 0, 4)), '"a"', "true", "null", '"é"', "2.5", "[1]"]
    items = g.r.sample(vals, 5)
    arms = g.pick([("case 1", "case 2", 'case "a"'), ("case 0", "case 3", 'case "é"'), ("case true", "case 2", "case null")])
    body = "".join("        %s { %s = %s + [\"%s\"] }\n" % (arm, var, var, "arm%d" % i) for i, arm in enumerate(arms))
    use = ["var %s = []\nfor x in [%s] {\n    match x {\n%s        else { %s = %s + [\"other\"] }\n    }\n}\nprint(%s)" % (
        var, ", ".join(items), body, var, var, var),
        "match %d { case %d { print(\"hit\") } }" % (ri(g, 0, 3), ri(g, 0, 3)),
        "fn %s(v) {\n    match v {\n        case 1 { return \"one\" }\n        case \"1\" { return \"str one\" }\n        else { return \"?\" }\n    }\n}\nprint(%s(1), %s(\"1\"), %s(1.0), %s(true), %s(null))" % (mmname, mmname, mmname, mmname, mmname, mmname)]
    return use


def enum_in_class(g):
    e, c, o = g.fresh("St"), g.fresh("Job"), g.fresh("j")
    decl = ("enum %s { idle, busy, done }\n"
            "class %s(id: int, state: %s = %s.idle) {\n"
            "    fn step() {\n        match self.state {\n"
            "            case %s.idle {\n                self.state = %s.busy\n                return \"started \" + str(self.id)\n            }\n"
            "            case %s.busy {\n                self.state = %s.done\n                return \"finished\"\n            }\n"
            "            else { return \"nothing\" }\n        }\n    }\n}" % (e, c, e, e, e, e, e, e))
    use = ["let %s = %s(%d)" % (o, c, ri(g)),
           "print(%s.step(), %s.step(), %s.step(), %s.state, %s)" % (o, o, o, o, o),
           try_do("%s.state = %d" % (o, ri(g))),
           *via(g, c, "1, 5")]
    return [decl] + use


# ------------------------------------------------------------------------------------------------ closures and values
def closures(g):
    mk, ad, comp = g.fresh("counter"), g.fresh("adder"), g.fresh("compose")
    step, n0 = ri(g, 1, 5), ri(g, -3, 3)
    decl = ("fn %s(start) {\n    var n = start\n    fn inc() {\n        n = n + %d\n        return n\n    }\n    return inc\n}\n"
            "fn %s(k) { return fn(x) => x + k }\n"
            "fn %s(f, g) { return fn(x) => f(g(x)) }" % (mk, step, ad, comp))
    c1, c2, f = g.fresh("c"), g.fresh("c"), g.fresh("f")
    use = ["let %s = %s(%d)\nlet %s = %s(%d)\nprint(%s(), %s(), %s(), %s(), %s())" % (c1, mk, n0, c2, mk, n0 + 10, c1, c1, c2, c1, c2),
           "let %s = %s(%s(%d), %s(%d))\nprint(%s(1), %s(%s(%d)(0)))" % (f, comp, ad, ri(g), ad, ri(g), f, f, ad, ri(g)),
           "fn %s_all(fs, x) {\n    var out = []\n    for f in fs { out = out + [f(x)] }\n    return out\n}\nprint(%s_all([%s(1), fn(v) => v * v, fn(v) => -v], %d))" % (f, f, ad, ri(g)),
           "fn %s_mut() {\n    var x = %d\n    let get = fn() => x\n    x = x + %d\n    print(get())\n    x = x * 2\n    print(get())\n}\n%s_mut()" % (f, ri(g), ri(g), f),
           "let tbl_%s = {\"add\": fn(a, b) => a + b, \"neg\": fn(a) => -a}\nprint(tbl_%s[\"add\"](%d, %d), tbl_%s[\"neg\"](%d))" % (f, f, ri(g), ri(g), f, ri(g)),
           *via(g, f, "1, 2")]
    if g.chance(0.4):
        use.append("var fs_%s = []\nfor i in range(%d) { fs_%s = fs_%s + [fn() => i] }\nprint(fs_%s[0](), fs_%s[%d]())" % (f, 3, f, f, f, f, 2))
    return [decl] + use


def default_params(g):
    f, h, lam, cfg = g.fresh("dflt"), g.fresh("dh"), g.fresh("lam"), g.fresh("Cfg")
    d1, d2 = ri(g), ri(g)
    decl = ("fn %s(a, b = %d, c = \"s\") { return str(a) + \"/\" + str(b) + \"/\" + c }\n"
            "fn %s(x, y = [%d]) { return [x, y] }" % (f, d1, h, d2))
    use = ["print(%s(1), %s(1, 2), %s(1, 2, \"z\"))" % (f, f, f),
           "print(%s(1), %s(1, [2, 3]), %s(%s(7)[0]))" % (h, h, h, h),
           *via(g, f, ""), *via(g, f, "1, 2, 3, 4"),
           "let %s = fn(p, q = %d) => p * q\nprint(%s(%d), %s(%d, %d))" % (lam, ri(g), lam, ri(g), lam, ri(g), ri(g)),
           "class %s(n: int = %d, label = \"x\", scale = %d) { fn calc() { return self.n * self.scale } }\nprint(%s().calc(), %s(%d).label, %s(1, \"y\", %d).calc())" % (cfg, ri(g), ri(g), cfg, cfg, ri(g), cfg, ri(g)),
           ]
    return [decl] + use


def private_members(g):
    c, o = g.fresh("Acct"), g.fresh("a")
    decl = ("class %s(owner: str, _bal: int = 0) {\n"
            "    fn dep(n) {\n        self._bal = self._bal + n\n        return self._bal\n    }\n"
            "    fn bal() { return self._bal }\n    fn _audit() { return \"ok \" + self.owner }\n"
            "    fn report() { return self._audit() }\n}" % c)
    use = ["let %s = %s(\"%s\")" % (o, c, word(g)),
           "print(%s.dep(%d), %s.dep(%d), %s.bal(), %s.report(), %s.owner)" % (o, ri(g), o, ri(g), o, o, o),
           try_print("%s._bal" % o), try_do("%s._bal = 1" % o), try_print("%s._audit()" % o),
           try_print("%s.nothing" % o), try_print("%s.nothing()" % o), try_do("%s.nothing = 3" % o),
           try_print("%s.dep()" % o), try_print("%s.dep(1, 2)" % o)]
    return [decl] + use


def aliasing(g):
    c, p, q, lst, m = g.fresh("Box"), g.fresh("p"), g.fresh("q"), g.fresh("l"), g.fresh("m")
    decl = "class %s(items: list[int], f: int = 0) {\n    fn first() { return self.items[0] }\n    fn each() {\n        var out = []\n        for i in self.items { out = out + [i * 2] }\n        return out\n    }\n}" % c
    use = ["let %s = %s([%d, %d])\nlet %s = %s\n%s.f = %d\nprint(%s.f, %s == %s)" % (p, c, ri(g), ri(g), q, p, q, ri(g), p, p, q),
           "let %s = %s.items\n%s.items = [%d]\nprint(%s, %s.items, %s.each())" % (lst, p, p, ri(g), lst, p, p),
           "let %s = {}\nvar mm_%s = %s\nmm_%s[%s] = %d\nprint(mm_%s[%s], %s == %s, %s != %s([1]))" % (m, m, m, m, p, ri(g), m, p, p, p, p, c),
           "let bf_%s = %s.first\nprint(bf_%s())" % (p, p, p),
           try_print("%s([])" % c + ".first()"),
           *via(g, c, "5")]
    return [decl] + use


def callbacks(g):
    c, o = g.fresh("Cb"), g.fresh("cb")
    decl = "class %s(cb) {\n    fn run(v) { return self.cb(v) }\n    fn twice(v) { return self.cb(self.cb(v)) }\n}" % c
    use = ["let %s = %s(fn(v) => v * %d + 1)" % (o, c, ri(g, 1, 4)),
           "print(%s.run(%d), %s.twice(%d))" % (o, ri(g), o, ri(g)),
           "let fn_%s = %s.run\nprint(fn_%s(%d))" % (o, o, o, ri(g)),
           try_print("%s(%d).run(1)" % (c, ri(g))),
           try_print("%s.run()" % o),
           "class Hold%s(f) { fn go() { return self.f() } }\nprint(Hold%s(fn() => \"%s\").go())" % (c, c, word(g))]
    return [decl] + use


def linked_nodes(g):
    c, h, i = g.fresh("Node"), g.fresh("head"), g.fresh("i")
    n = g.r.choice([30, 120, 400, 900])
    decl = ("class %s(value: int, nxt = null) {\n    fn total() {\n        var t = 0\n        var cur = self\n"
            "        while cur != null {\n            t = t + cur.value\n            cur = cur.nxt\n        }\n        return t\n    }\n"
            "    fn depth() {\n        if self.nxt == null { return 1 }\n        return 1 + self.nxt.depth()\n    }\n}" % c)
    use = ["var %s = null\nvar %s = 0\nwhile %s < %d {\n    %s = %s(%s, %s)\n    %s = %s + 1\n}\nprint(%s.total(), %s.value, %s)" % (
        h, i, i, n, h, c, i, h, i, i, h, h, "%s.depth() > 0" % h if n <= 120 else "len(str(%s.value))" % h),
        "var names_%s = []\nfor j in range(%d) { names_%s = names_%s + [%s(j).total() + len(str(%s(j)))] }\nprint(len(names_%s), names_%s[%d])" % (h, g.r.randint(5, 60), h, h, c, c, h, h, 4)]
    return [decl] + use


def method_recursion(g):
    c, o = g.fresh("Calc"), g.fresh("calc")
    decl = ("class %s(base: int = %d) {\n    fn fib(n) {\n        if n < 2 { return n + self.base - self.base }\n        return self.fib(n - 1) + self.fib(n - 2)\n    }\n"
            "    fn chain(k) {\n        if k <= 0 { return self }\n        return %s(self.base + 1).chain(k - 1)\n    }\n}" % (c, ri(g), c))
    use = ["let %s = %s()\nprint(%s.fib(%d), %s.chain(%d).base, %s.chain(0) == %s)" % (o, c, o, g.r.randint(0, 15), o, g.r.randint(0, 6), o, o)]
    return [decl] + use


def errors_in_methods(g):
    c, o = g.fresh("Thrower"), g.fresh("t")
    decl = ("class %s(limit: int) {\n    fn check(n) {\n        if n > self.limit { throw \"over \" + str(n) }\n        return n\n    }\n"
            "    fn safe(n) {\n        var r = null\n        try {\n            r = self.check(n)\n        } catch e {\n            r = \"safe:\" + str(e)\n        } finally {\n            print(\"fin\", n)\n        }\n        return r\n    }\n"
            "    fn div(a) { return 100 / a }\n    fn idx(k) { return [1, 2, 3][k] }\n}" % c)
    use = ["let %s = %s(%d)" % (o, c, ri(g, 0, 8)),
           "print(%s.safe(%d), %s.safe(%d))" % (o, ri(g), o, ri(g)),
           try_print("%s.check(%d)" % (o, ri(g, 5, 30))),
           try_print("%s.div(%d)" % (o, ri(g, -1, 1))),
           try_print("%s.idx(%d)" % (o, ri(g, 0, 5))),
           try_print("%s.check(\"x\")" % o)]
    return [decl] + use


def static_like_helpers(g):
    c = g.fresh("Util")
    decl = "class %s(k: int = %d) {\n    fn scale(xs) {\n        var out = []\n        for x in xs { out = out + [x * self.k] }\n        return out\n    }\n    fn describe() { return \"%s\" + str(self.k) }\n}" % (c, ri(g, 0, 5), word(g))
    use = ["print(%s().scale([1, 2, 3]), %s(%d).describe(), %s(2).scale([]))" % (c, c, ri(g), c),
           "let objs_%s = [%s(1), %s(2), %s(3)]\nvar acc_%s = 0\nfor o in objs_%s { acc_%s = acc_%s + len(o.scale([1, 2])) + o.k }\nprint(acc_%s)" % (c, c, c, c, c, c, c, c, c)]
    return [decl] + use


# ------------------------------------------------------------------------------------------------ round 5b: harder shapes
def big(g):
    return g.pick(["0", "1", "-1", "4611686018427387903", "4611686018427387904", "-4611686018427387904", "9223372036854775807",
                   "9223372036854775808", "2 ** 70", "-(2 ** 70)", "10 ** 30", "3 ** 40"])


def bigint_fields(g):
    c, o = g.fresh("Num"), g.fresh("n")
    decl = ("class %s(a: int, b: int = 1) {\n    fn add() { return self.a + self.b }\n    fn mul() { return self.a * self.b }\n"
            "    fn neg() { return -self.a }\n    fn grow(k) {\n        self.a = self.a * k + self.b\n        return self.a\n    }\n"
            "    fn cmp(o) { return [self.a < o.a, self.a == o.a, self.a >= o.b] }\n}" % c)
    use = ["let %s = %s(%s, %s)" % (o, c, big(g), big(g)),
           "print(%s.add(), %s.mul(), %s.neg(), %s.a %% 7, %s.a / 3 > 0 or true)" % (o, o, o, o, o),
           "print(%s.grow(%s), %s.grow(2), %s)" % (o, big(g), o, o),
           "print(%s.cmp(%s(%s, %s)), %s == %s(%s.a, %s.b))" % (o, c, big(g), big(g), o, c, o, o),
           "let nums_%s = [%s(%s), %s(%s), %s(%s)]\nvar acc_%s = 0\nfor x in nums_%s { acc_%s = acc_%s + x.add() }\nprint(acc_%s)" % (
               c, c, big(g), c, big(g), c, big(g), c, c, c, c, c)]
    return [decl] + use


def misuse(g):
    c, o, e = g.fresh("Thing"), g.fresh("th"), g.fresh("En")
    decl = "class %s(v: int = 1) { fn get() { return self.v } }\nenum %s { p, q }" % (c, e)
    use = ["let %s = %s(%d)" % (o, c, ri(g))]
    exprs = ["%s + 1", "1 + %s", "%s + %s", "-%s", "%s[0]", "%s < %s", "%s * 2", "str(%s) + 1", "%s.get() + %s",
             "not %s", "%s and true", "%s.v.v", "%s.get.v", "sum([%s])"]
    if not g.quiet:     # wording of the reference differs from the native one (KL-23 .. KL-26): len(object), int(object), list[object], map[object]
        exprs += ["len(%s)", "int(%s)", "[1, 2][%s]", "{\"a\": 1}[%s]"]
    for expr in exprs:
        use.append(try_print(expr.replace("%s", o)))
    use.append("for item in [%s.get(), %s.v] { print(item) }" % (o, o))
    use.append(try_do("for item in %s { print(item) }" % o))
    use.append(try_do("if %s { print(\"truthy\") } else { print(\"falsy\") }" % o))
    for expr in (["len(%s.p)" % e] if not g.quiet else []) + ["%s.p + 1" % e, "%s.p < %s.q" % (e, e), "-%s.p" % e, "%s.p[0]" % e, "%s.p.q" % e, "str(%s.p) + \"!\""  % e]:
        use.append(try_print(expr))
    use.append(try_print("5()"))
    use.append(try_print("null()"))
    use.append(try_print("%s()" % o))
    use.append(try_print("(null).foo"))
    use.append(try_print("(5).x"))
    use.append(try_print("null.m()"))
    return [decl] + use


def dynamic_constructors(g):
    a, b, e, mk, ct = g.fresh("Ca"), g.fresh("Cb"), g.fresh("Mk"), g.fresh("mkr"), g.fresh("ctors")
    decl = ("class %s(x: int, y: int = %d) { fn s() { return self.x + self.y } }\n"
            "struct %s(x: int) { fn s() { return self.x * 2 } }\n"
            "enum %s { one, two }\n"
            "fn %s(ctor, v) { return ctor(v) }" % (a, ri(g), b, e, mk))
    use = ["let %s = [%s, %s]\nfor k in %s { print(%s(k, %d).s()) }" % (ct, a, b, ct, mk, ri(g)),
           "let table_%s = {\"a\": %s, \"b\": %s}\nprint(table_%s[\"a\"](1, 2).s(), table_%s[\"b\"](4).s())" % (a, a, b, a, a),
           "let objs_%s = [%s[0](1), %s[1](2), %s[0](3, 4)]\nvar sum_%s = 0\nfor o in objs_%s { sum_%s = sum_%s + o.s() }\nprint(sum_%s)" % (a, ct, ct, ct, a, a, a, a, a),
           "let sfns_%s = [%s(%d).s, %s(%d).s]\nprint(sfns_%s[0](), sfns_%s[1]())" % (a, a, ri(g), b, ri(g), a, a),
           "let vals_%s = [%s.one, %s.two, %s.one]\nprint(vals_%s, vals_%s[0] == vals_%s[2], vals_%s[0] == vals_%s[1])" % (e, e, e, e, e, e, e, e, e),
           try_print("%s(5, 1)" % mk),
           try_print("%s(%s, \"x\")" % (mk, a))]
    return [decl] + use


def closures_in_objects(g):
    c, o, f = g.fresh("Acc"), g.fresh("acc"), g.fresh("mkf")
    n = ri(g, 1, 5)
    decl = ("class %s(total: int = 0) {\n    fn adder() {\n        return fn(k) => k + self.total\n    }\n"
            "    fn bumper() {\n        let me = self\n        fn bump(k) {\n            me.total = me.total + k\n            return me.total\n        }\n        return bump\n    }\n"
            "    fn counters(n) {\n        var out = []\n        var i = 0\n        while i < n {\n            let step = i\n            out = out + [fn() => self.total + step]\n            i = i + 1\n        }\n        return out\n    }\n}\n"
            "fn %s(o) {\n    var calls = 0\n    fn go(k) {\n        calls = calls + 1\n        return o.bumper()(k) + calls\n    }\n    return go\n}" % (c, f))
    use = ["let %s = %s(%d)" % (o, c, ri(g)),
           "let up_%s = %s.bumper()\nprint(up_%s(%d), up_%s(%d), %s.total, %s.adder()(%d))" % (o, o, o, ri(g), o, ri(g), o, o, ri(g)),
           "let cs_%s = %s.counters(%d)\nprint(cs_%s[0](), cs_%s[%d](), len(cs_%s))\n%s.total = %d\nprint(cs_%s[1]())" % (o, o, n + 1, o, o, n, o, o, ri(g), o),
           "let go_%s = %s(%s)\nprint(go_%s(1), go_%s(2), go_%s(3), %s.total)" % (o, f, o, o, o, o, o),
           "var objs_%s = []\nfor i in range(%d) { objs_%s = objs_%s + [%s(i).bumper()] }\nprint(objs_%s[0](5), objs_%s[%d](5))" % (c, n + 2, c, c, c, c, c, n)]
    return [decl] + use


def nested_objects(g):
    inner, outer, o = g.fresh("In"), g.fresh("Out"), g.fresh("o")
    decl = ("class %s(v: int) { fn dbl() { return self.v * 2 } }\n"
            "class %s(first, items: list[int] = [], tag = \"t\") {\n"
            "    fn total() {\n        var t = self.first.v\n        for i in self.items { t = t + i }\n        return t\n    }\n"
            "    fn swap_first(n) {\n        let old = self.first\n        self.first = %s(n)\n        return old\n    }\n}" % (inner, outer, inner))
    use = ["let %s = %s(%s(%d), [%d, %d])" % (o, outer, inner, ri(g), ri(g), ri(g)),
           "print(%s.total(), %s.first.dbl(), %s, %s.tag)" % (o, o, o, o),
           "let old_%s = %s.swap_first(%d)\nprint(old_%s.v, %s.first.v, old_%s == %s.first, old_%s == %s(old_%s.v))" % (o, o, ri(g), o, o, o, o, o, inner, o),
           "%s.first.v = %d\nprint(%s.total(), %s.first)" % (o, ri(g), o, o),
           "let grid_%s = [[%s(1), %s(2)], [%s(3)]]\nprint(grid_%s[0][1].dbl(), len(grid_%s[1]), grid_%s)" % (o, inner, inner, inner, o, o, o),
           "let m_%s = {\"k\": %s(%s(7)), \"j\": %s(%s(8), [1])}\nprint(m_%s[\"k\"].total(), m_%s[\"j\"].total(), m_%s)" % (o, outer, inner, outer, inner, o, o, o),
           try_print("%s(%d).total()" % (outer, ri(g))),
           try_print("%s.first.nothing" % o)]
    return [decl] + use


def match_control_flow(g):
    e, f, o = g.fresh("Op"), g.fresh("run"), g.fresh("res")
    decl = ("enum %s { add, sub, skip, stop }\n"
            "fn %s(ops) {\n    var acc = %d\n    var steps = 0\n    for op in ops {\n        steps = steps + 1\n        match op {\n"
            "            case %s.add { acc = acc + steps }\n"
            "            case %s.sub { acc = acc - steps }\n"
            "            case %s.skip { continue }\n"
            "            case %s.stop { break }\n"
            "            else { acc = acc * 2 }\n        }\n    }\n    return [acc, steps]\n}" % (e, f, ri(g), e, e, e, e))
    use = ["print(%s([%s.add, %s.sub, %s.skip, %s.add, %s.stop, %s.add]))" % (f, e, e, e, e, e, e),
           "print(%s([]), %s([%s.skip, %s.skip]), %s([1, \"x\", %s.add]))" % (f, f, e, e, f, e),
           "fn nested_%s(a, b) {\n    match a {\n        case 1 {\n            match b {\n                case 1 { return \"11\" }\n                else { return \"1?\" }\n            }\n        }\n        case 2 { return \"2\" }\n    }\n    return \"none\"\n}\nprint(nested_%s(1, 1), nested_%s(1, 2), nested_%s(2, 9), nested_%s(3, 1))" % (e, e, e, e, e),
           "var out_%s = []\nvar k_%s = 0\nwhile k_%s < 6 {\n    k_%s = k_%s + 1\n    match k_%s %% 3 {\n        case 0 { out_%s = out_%s + [\"fizz\"] }\n        case 1 { if k_%s > 3 { break } }\n        else { out_%s = out_%s + [k_%s] }\n    }\n}\nprint(out_%s, k_%s)" % ((e,) * 14)]
    return [decl] + use
