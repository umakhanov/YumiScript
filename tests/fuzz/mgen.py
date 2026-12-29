"""Deterministic generator of small valid YumiScript programs in the native v3 subset.

`generate(seed, ext=False)` returns a `Program` (a list of top-level chunks; chunks can be removed independently by the
minimiser).  The same seed always gives the same text.

Design rules (so that a divergence is a real finding and not noise):
  * only constructs that the native profile v3 documents as supported (see selfhost/native/README.md);
  * declarations (`let`/`var`/`fn`) use *safe* expressions that cannot raise, so every program reaches its end;
  * statements that may raise (index out of range, `%` by zero, bad `int("x")`, `chr` out of range, ...) are wrapped
    in `try { } catch e { print(e) }`, so the text of the error is compared too;
  * loops are bounded by a dedicated counter, recursion by a depth argument;
  * `ext=True` adds constructs that only a compiler newer than bootstrap/yumic-seed knows (`round`, `str * int`).
Not generated on purpose: scientific float literals (the lexer rejects them), sin/cos/log and non-integral float
powers (documented 1-ulp differences), `int(a / b)` with operands above 2^53 (documented), lone surrogates.
"""
import random

INT_EDGES = [0, 1, -1, 2, -2, 7, 10, 255, 256, 65535, 65536, 2**31 - 1, 2**31, 2**32, 2**53 - 1, 2**53, 2**53 + 1,
             2**62 - 2, 2**62 - 1, 2**62, 2**62 + 1, -2**62 + 1, -2**62, -2**62 - 1, 2**63 - 1, 2**63, -2**63, -2**63 - 1,
             2**64, 2**64 - 1, 10**18, 10**19, 10**30, -10**30, 3**40, 2**100, -2**100 + 1]
STR_ATOMS = ["", "a", "abc", "hello world", "x y", "é", "naïve", "日本語", "日本", "Ωmega", "ß", "😀", "a😀b",
             "é", "😀😀", "0", "12", "-5", " 7 ", "ab,cd", "ÀÉÎ", " ", "tab\\there", "q\\\"uote", "back\\\\slash"]
FLOAT_ATOMS = ["0.0", "-0.0", "1.0", "0.5", "-2.5", "0.1", "0.2", "3.14159", "100.0", "123456789.125", "0.000001",
               "1234567890123456.0", "9007199254740992.0", "4503599627370497.5", "99999999999999999999.0",
               "100000000000000000000000.0", "0.30000000000000004"]
HUGE_FLOAT = "100000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000.0"


class Program:
    def __init__(self, seed, header, chunks):
        self.seed, self.header, self.chunks = seed, header, chunks

    def text(self, keep=None):
        chunks = self.chunks if keep is None else [c for i, c in enumerate(self.chunks) if i in keep]
        return self.header + "\n".join(chunks) + "\n"


def lit_str(s):
    return '"' + s + '"'


class Gen:
    def __init__(self, seed, ext=False, quiet=True):
        self.r = random.Random(seed)
        self.ext = ext
        self.quiet = quiet      # skip the constructs of the already filed wording/semantics findings (the K/L findings list (KL-nn ids, K/L report) KL-01..KL-08)
        self.n = 0
        self.vars = []          # (name, type, mutable)
        self.funcs = []         # (name, [param types], result type)
        self.chunks = []

    # ---- helpers
    def fresh(self, prefix="v"):
        self.n += 1
        return "%s%d" % (prefix, self.n)

    def pick(self, seq):
        return seq[self.r.randrange(len(seq))]

    def chance(self, p):
        return self.r.random() < p

    def vars_of(self, *types):
        return [v for v in self.vars if v[1] in types]

    # ---- literals
    def int_lit(self, small=False):
        if small or self.chance(0.5):
            v = self.r.randint(-20, 100) if self.chance(0.7) else self.r.randint(-5000, 5000)
        else:
            v = self.pick(INT_EDGES)
        return "(%d)" % v if v < 0 else str(v)

    def small_lit(self):
        return self.int_lit(small=True)

    def str_lit(self):
        s = self.pick(STR_ATOMS)
        if self.chance(0.25):
            s += self.pick(STR_ATOMS)
        return lit_str(s)

    def float_lit(self):
        f = self.pick(FLOAT_ATOMS)
        return "(%s)" % f if f.startswith("-") else f

    # ---- expressions: ty in int, sint, float, str, bool, ilist, slist, smap
    def expr(self, ty, d=3):
        f = getattr(self, "e_" + ty)
        return f(d)

    def e_sint(self, d):
        c = self.r.random()
        vs = self.vars_of("sint")
        if d <= 0 or c < 0.25:
            return self.pick(vs)[0] if vs and self.chance(0.5) else self.small_lit()
        if c < 0.45:
            return "(%s %s %s)" % (self.e_sint(d - 1), self.pick(["+", "-"]), self.e_sint(d - 1))
        if c < 0.55:
            return "len(%s)" % self.expr(self.pick(["str", "ilist", "slist", "smap"]), d - 1)
        if c < 0.65:
            return "(%s %% %s)" % (self.e_sint(d - 1), self.nonzero_small(d - 1))
        if c < 0.72:
            return "ord(%s[0])" % self.nonempty_str(d - 1)
        if c < 0.8:
            return "int(%s / %s)" % (self.e_sint(d - 1), self.nonzero_small(d - 1))
        if c < 0.86:
            return "(%s * %s)" % (self.small_lit(), self.e_sint(d - 1))
        if c < 0.92:
            return "%s(%s)" % (self.pick(["min", "max", "sum"]), self.expr("ilist", d - 1)) if False else "len(%s)" % self.expr("slist", d - 1)
        return "(0 - %s)" % self.e_sint(d - 1)

    def nonzero_small(self, d):
        # divisor that is never zero: literal, or e*e+1
        if self.chance(0.6):
            v = self.r.choice([1, 2, 3, 7, -3, -1, 10, 64, 1000])
            return "(%d)" % v if v < 0 else str(v)
        return "(%s * %s + 1)" % (self.e_sint(max(d - 1, 0)), self.e_sint(max(d - 1, 0)))

    def e_int(self, d):
        c = self.r.random()
        vs = self.vars_of("int", "sint")
        if d <= 0 or c < 0.2:
            return self.pick(vs)[0] if vs and self.chance(0.5) else self.int_lit()
        a = lambda: self.e_int(d - 1)
        if c < 0.45:
            return "(%s %s %s)" % (a(), self.pick(["+", "-", "*"]), a())
        if c < 0.55:
            return "(%s %% %s)" % (a(), self.nonzero_int(d - 1))
        if c < 0.62:
            return "(0 - %s)" % a()
        if c < 0.68:
            return "(%s ** %s)" % (self.int_lit(small=True) if self.chance(0.7) else a(), self.r.randint(0, 12)) if self.chance(0.9) else "(2 ** %d)" % self.r.randint(60, 130)
        if c < 0.75:
            return "int(str(%s))" % a()
        if c < 0.82:
            return "%s(%s)" % (self.pick(["min", "max", "sum"]), self.expr("ilist", d - 1))
        if c < 0.9:
            return self.e_sint(d - 1)
        if c < 0.95:
            return "int(%s)" % self.e_float(d - 1) if False else "int(%s / %s)" % (self.e_sint(d - 1), self.nonzero_small(d - 1))
        return "(%s - %s)" % (self.int_lit(), a())

    def nonzero_int(self, d):
        if self.chance(0.6):
            return str(self.pick([1, 2, 3, 7, 10, 64, 1000, 2**62, 2**62 - 1, 2**64, 10**20, 4294967296]))
        e = self.e_int(max(d - 1, 0))
        return "(%s * %s + 1)" % (e, e)

    def e_float(self, d):
        c = self.r.random()
        vs = self.vars_of("float")
        if d <= 0 or c < 0.3:
            return self.pick(vs)[0] if vs and self.chance(0.5) else self.float_lit()
        a = lambda: self.e_float(d - 1)
        if c < 0.55:
            return "(%s %s %s)" % (a(), self.pick(["+", "-", "*"]), a())
        if c < 0.7:
            return "(%s / %s)" % (self.e_sint(d - 1), self.nonzero_small(d - 1))
        if c < 0.8:
            return "(%s / %s)" % (a(), self.pick(["2.0", "3.0", "0.1", "7.0", "(-4.0)", "1000000.0"]))
        if c < 0.88:
            return "float(%s)" % self.e_int(d - 1)
        if c < 0.93:
            return "(%s * %s)" % (HUGE_FLOAT, HUGE_FLOAT) if self.chance(0.3) else "(%s + 0.5)" % self.e_sint(d - 1)
        if c < 0.97 and self.ext:
            return "round(%s, %d)" % (a(), self.r.randint(0, 4))
        return "float(str(%s))" % a() if False else "(%s + 0.0)" % a()

    def e_str(self, d):
        c = self.r.random()
        vs = self.vars_of("str")
        if d <= 0 or c < 0.2:
            return self.pick(vs)[0] if vs and self.chance(0.5) else self.str_lit()
        a = lambda: self.e_str(d - 1)
        if c < 0.38:
            return "(%s + %s)" % (a(), a())
        if c < 0.5:
            return "str(%s)" % self.expr(self.pick(["int", "float", "bool", "ilist", "slist", "smap", "str", "sint"]), d - 1)
        if c < 0.58:
            return "chr(%s)" % self.pick(["65", "233", "0x65" if False else "101", "26085", "128512", "955", "32", "8364", "127", "1114111", "55295", "57344"])
        if c < 0.68:
            s = self.nonempty_str(d - 1)
            return "%s[%s]" % (s, self.pick(["0", "-1"])) if self.chance(0.5) else "string.slice(%s, 0, %s)" % (a(), "0")
        if c < 0.76:
            return "string.slice(%s, %s, %s)" % (a(), self.pick(["0", "1", "-1"]), self.pick(["1", "2", "3", "100"])) if False else "string.join(%s, %s)" % (self.str_lit(), self.expr("slist", d - 1))
        if c < 0.84:
            x = self.pick(["a", "b"])
            return "f'%s $%s %s'" % (self.pick(["p", "é", "日", "val"]), self.safe_name("str") or "nm", self.pick(["!", "", "x"])) if self.vars_of("str") else "f'plain %s'" % self.pick(["é", "x"])
        if c < 0.9:
            return "string.%s(%s)" % (self.pick(["upper", "lower"]), a()) if self.ext else "string.join(\"-\", string.chars(%s))" % a()
        if c < 0.95 and self.ext:
            return "(%s * %d)" % (a(), self.r.randint(0, 4))
        return "encoding.text(encoding.utf8(%s))" % a()

    def safe_name(self, ty):
        vs = self.vars_of(ty)
        return self.pick(vs)[0] if vs else None

    def nonempty_str(self, d):
        return "(%s + %s)" % (self.str_lit_nonempty(), self.e_str(max(d - 1, 0)))

    def str_lit_nonempty(self):
        return lit_str(self.pick([s for s in STR_ATOMS if s]))

    def e_bool(self, d):
        c = self.r.random()
        if d <= 0 or c < 0.1:
            return self.pick(["true", "false"])
        if c < 0.3:
            return "(%s %s %s)" % (self.e_int(d - 1), self.pick(["<", "<=", ">", ">=", "==", "!="]), self.e_int(d - 1))
        if c < 0.4:
            return "(%s %s %s)" % (self.e_str(d - 1), self.pick(["<", "<=", ">", ">=", "==", "!="]), self.e_str(d - 1))
        if c < 0.5:
            return "(%s %s %s)" % (self.e_float(d - 1), self.pick(["<", "<=", ">", ">=", "==", "!="]), self.e_float(d - 1))
        if c < 0.6:
            return "(%s %s %s)" % (self.e_bool(d - 1), self.pick(["and", "or"]), self.e_bool(d - 1))
        if c < 0.67:
            return "(not %s)" % self.e_bool(d - 1)
        if c < 0.75:
            return "(%s == %s)" % (self.expr("ilist", d - 1), self.expr("ilist", d - 1))
        if c < 0.83:
            return "collections.contains(%s, %s)" % (self.expr("smap", d - 1), self.e_str(d - 1))
        if c < 0.9:
            return "collections.contains(%s, %s)" % (self.expr("ilist", d - 1), self.e_sint(d - 1))
        if c < 0.95:
            return "string.%s(%s, %s)" % (self.pick(["starts_with", "ends_with"]), self.e_str(d - 1), self.e_str(d - 1))
        return "(%s == %s)" % (self.e_int(d - 1), self.e_float(d - 1))

    def e_ilist(self, d):
        c = self.r.random()
        vs = self.vars_of("ilist")
        if d <= 0 or c < 0.3:
            if vs and self.chance(0.5):
                return self.pick(vs)[0]
            return "[%s]" % ", ".join(self.int_lit() for _ in range(self.r.randint(1, 5)))
        if c < 0.45:
            return "(%s + %s)" % (self.e_ilist(d - 1), self.e_ilist(d - 1))
        if c < 0.58:
            return "collections.%s(%s)" % (self.pick(["sorted", "reversed", "unique"]), self.e_ilist(d - 1))
        if c < 0.68:
            return "append(%s, %s)" % (self.e_ilist(d - 1), self.e_int(d - 1))
        if c < 0.78:
            return "[%s]" % ", ".join(self.e_int(d - 1) for _ in range(self.r.randint(1, 4)))
        if c < 0.86 and self.ext:
            return "(%s * %d)" % (self.e_ilist(d - 1), self.r.randint(1, 3))
        return "[%s, %s]" % (self.e_sint(d - 1), self.e_int(d - 1))

    def e_slist(self, d):
        c = self.r.random()
        vs = self.vars_of("slist")
        if d <= 0 or c < 0.3:
            if vs and self.chance(0.5):
                return self.pick(vs)[0]
            return "[%s]" % ", ".join(self.str_lit() for _ in range(self.r.randint(1, 4)))
        if c < 0.5:
            return "string.chars(%s)" % self.e_str(d - 1)
        if c < 0.65:
            return "collections.%s(%s)" % (self.pick(["sorted", "reversed", "unique"]), self.e_slist(d - 1))
        if c < 0.8:
            return "(%s + %s)" % (self.e_slist(d - 1), self.e_slist(d - 1))
        return "append(%s, %s)" % (self.e_slist(d - 1), self.e_str(d - 1))

    def e_smap(self, d):
        c = self.r.random()
        vs = self.vars_of("smap")
        if d <= 0 or c < 0.5:
            if vs and self.chance(0.5):
                return self.pick(vs)[0]
            keys = ["k%d" % i for i in range(self.r.randint(0, 3))]
            if self.chance(0.3):
                keys.append(self.pick(["é", "日本", "a b"]))
            return "{%s}" % ", ".join('"%s": %s' % (k, self.e_int(d - 1)) for k in keys)
        return "{%s}" % ", ".join('"%s": %s' % (self.pick(["a", "b", "c", "日", "é"]), self.e_int(d - 1)) for _ in range(self.r.randint(1, 3)))

    # ---- raising expressions (only used inside try)
    def risky(self, d=2):
        c = self.r.randrange(20)
        if self.quiet and c in (4, 10, 11, 16, 17):    # chr/ord/min wording, encoding.text, `<` list/int text: filed
            c = self.pick([0, 1, 5, 7, 8, 9, 12, 13, 14, 18, 19])
        if c == 0:
            return "%s[%s]" % (self.e_ilist(d), self.pick(["5", "100", "-100", "len(%s)" % self.e_ilist(1), str(2**40)] + ([] if self.quiet else [str(2**62), str(2**70), "(0 - 2 ** 70)"])))
        if c == 1:
            return "(%s %% %s)" % (self.e_int(d), self.pick(["0", "(%s - %s)" % ("3", "3")]))
        if c == 2:
            return "%s[%s]" % (self.e_smap(d), self.str_lit() if not self.quiet else lit_str(self.pick(["zz", "é", "日本", "a b", "Ωmega", "x"])))
        if c == 3:
            return "int(%s)" % self.pick(['"x1"', '""', '"1.5"', '"9223372036854775808"', '"99999999999999999999999"', '"0x10"'] if self.quiet else ['"x1"', '""', '"1.5"', '" 12 "', '"+7"', '"-0"', '"१२"', '"9223372036854775808"', '"99999999999999999999999"', '"0x10"', '"1_000"', '"٣"'])
        if c == 4:
            return "chr(%s)" % self.pick(["1114112", "-1", "55296", "57343", str(2**40), str(2**70)])
        if c == 5:
            return "string.slice(%s, %s, %s)" % (self.str_lit(), self.pick(["3", "-1", "2", "100"]), self.pick(["1", "0", "-50"]))
        if c == 6:
            return "%s[%s]" % (self.str_lit_nonempty(), self.pick(["50", "-50", "len(\"x\") + 100"] + ([] if self.quiet else [str(2**62)])))
        if c == 7:
            return "(%s + %s)" % (self.e_str(1), self.e_sint(1))
        if c == 8:
            return "(%s + %s)" % (self.e_sint(1), self.e_str(1))
        if c == 9:
            return "(%s / %s)" % (self.e_float(1), self.pick(["0", "0.0", "(1 - 1)"]))
        if c == 10:
            return "ord(%s)" % self.pick(['""', '"ab"', "5", "null"])
        if c == 11:
            return "%s < %s" % (self.e_ilist(1), self.e_sint(1))
        if c == 12:
            return "throw_value(%s)" % self.pick(["1", '"s"', "[1, 2]", '{"a": 1}', "null", "1.5", "true"])
        if c == 13:
            return "null[0]"
        if c == 14:
            return "float(%s)" % self.pick(['"abc"', '""', '"1e5"', '"inf"', '"nan"', '"1_0"', '" 2.5 "'])
        if c == 15:
            return "(%s ** %s)" % (self.pick(["0", "2", "10", "(-3)"]), self.pick(["(-1)", "(-2)", "100000"])) if False else "(0 ** 0)"
        if c == 16:
            return "min(%s)" % self.pick(["[]", "[1, \"a\"]", "[[1], 2]"])
        if c == 17:
            return "encoding.text(%s)" % self.pick(["[255]", "[195]", "[256]", "[-1]", "[237, 160, 128]", "[240, 159, 152]"])
        if c == 18:
            return "-%s" % self.pick(['"a"', "[1]", "null"])
        return "%s[%s]" % (self.e_slist(d), self.pick(["7", "-9"]))

    # ---- statements
    def declare(self):
        ty = self.pick(["sint", "int", "int", "float", "str", "str", "bool", "ilist", "slist", "smap"])
        name = self.fresh("v")
        mutable = self.chance(0.5)
        e = self.expr(ty, self.r.randint(1, 3))
        kind = "var" if mutable else "let"
        self.vars.append((name, ty, mutable))
        return "%s %s = %s" % (kind, name, e)

    def printer(self):
        args = []
        for _ in range(self.r.randint(1, 3)):
            ty = self.pick(["int", "sint", "float", "str", "bool", "ilist", "slist", "smap"])
            args.append(self.expr(ty, self.r.randint(1, 3)))
        return "print(%s)" % ", ".join(args)

    def try_stmt(self):
        body = self.risky()
        if self.chance(0.5):
            body = "print(%s)" % body
        else:
            body = "let _t = %s\n    print(_t)" % body
        if self.chance(0.2):
            return "try {\n    %s\n} catch e {\n    print(\"caught\", e)\n} finally {\n    print(\"fin\")\n}" % body
        return "try {\n    %s\n} catch e {\n    print(\"caught\", e)\n}" % body

    def assign(self):
        vs = [v for v in self.vars if v[2]]
        if not vs:
            return self.printer()
        name, ty, _ = self.pick(vs)
        if ty == "smap":
            return "%s[%s] = %s" % (name, self.pick(['"a"', '"k0"', '"新"', '"é"']), self.e_int(2))
        if ty in ("ilist", "slist"):
            if self.chance(0.4):
                if ty == "ilist":
                    return "%s[%s] = %s" % (name, "len(%s) - 1" % name if self.chance(0.5) else "0", self.e_int(2))
                return "%s[0] = %s" % (name, self.e_str(2))
        t = "int" if ty == "sint" else ty
        # a "sint" variable may only receive small values, so keep its class
        e = self.expr("sint" if ty == "sint" else t, 2)
        return "%s = %s" % (name, e)

    def while_loop(self):
        i = self.fresh("i")
        n = self.r.randint(0, 6)
        body = []
        for _ in range(self.r.randint(1, 3)):
            body.append(self.printer() if self.chance(0.7) else self.assign())
        if self.chance(0.3):
            body.append("if %s == %d { break }" % (i, self.r.randint(0, 5)))
        inc = "    %s = %s + 1" % (i, i)
        if self.chance(0.2):
            body.insert(0, "%s = %s + 1\n    if %s %% 2 == 0 { continue }" % (i, i, i))
            inc = ""
        loop_body = "\n".join("    " + b.replace("\n", "\n    ") for b in body)
        return "var %s = 0\nwhile %s < %d {\n%s\n%s\n}" % (i, i, n, loop_body, inc) if inc else \
            "var %s = 0\nwhile %s < %d {\n%s\n}" % (i, i, n, loop_body)

    def for_loop(self):
        x = self.fresh("x")
        kind = self.r.randrange(5)
        if kind == 0:
            src = "range(%d)" % self.r.randint(0, 5)
        elif kind == 1:
            src = "range(%d, %d)" % (self.r.randint(-3, 2), self.r.randint(-2, 5))
        elif kind == 2:
            src = self.e_ilist(1)
        elif kind == 3:
            src = self.e_str(1)
        else:
            src = self.e_smap(1)
        self.vars.append((x, "int", False)) if False else None
        return "for %s in %s {\n    print(%s, %s)\n}" % (x, src, x, "len(%s)" % x if kind in (3, 4) else "%s" % x)

    def if_stmt(self):
        s = "if %s {\n    %s\n}" % (self.e_bool(2), self.printer())
        if self.chance(0.5):
            s += " else if %s {\n    %s\n}" % (self.e_bool(1), self.printer())
        if self.chance(0.6):
            s += " else {\n    %s\n}" % self.printer()
        return s

    def func(self):
        name = self.fresh("f")
        kind = self.r.randrange(4)
        if kind == 0:
            body = "fn %s(n, x) {\n    if n <= 0 { return x }\n    return %s(n - 1, %s)\n}" % (name, name, self.pick([
                "x + n", "x * 2 + n", "x - n * n", "x * 3", "x + 1 - n"]))
            call = "print(%s(%d, %s))" % (name, self.r.randint(0, 40), self.e_int(1))
        elif kind == 1:
            body = "fn %s(s, k) {\n    var out = \"\"\n    var j = 0\n    while j < k {\n        out = out + s\n        j = j + 1\n    }\n    return out\n}" % name
            call = "print(%s(%s, %d), len(%s(%s, %d)))" % (name, self.e_str(1), self.r.randint(0, 4), name, self.str_lit(), self.r.randint(0, 50))
        elif kind == 2:
            body = "fn %s(xs) {\n    var t = 0\n    for x in xs { t = t + x }\n    return t\n}" % name
            call = "print(%s(%s))" % (name, self.e_ilist(2))
        else:
            body = "fn %s(a, b) {\n    if a > b { throw \"bad \" + str(a) }\n    return [a, b]\n}" % name
            call = "try {\n    print(%s(%s, %s))\n} catch e {\n    print(\"caught\", e)\n}" % (name, self.e_sint(1), self.e_sint(1))
        return body, call

    def builder_stmt(self):
        b = self.fresh("b")
        pushes = "\n".join("%s.push(%s)" % (b, self.e_int(1)) for _ in range(self.r.randint(1, 4)))
        extra = self.pick(["print(%s.pop(), %s.len())" % (b, b), "print(%s.last(), %s.get(0))" % (b, b),
                           "%s.set(0, 99)\nprint(%s.to_list())" % (b, b), "print(%s.to_list())" % b])
        return "let %s = collections.list_builder()\n%s\n%s" % (b, pushes, extra)

    def sbuilder_stmt(self):
        b = self.fresh("sb")
        return "let %s = collections.string_builder()\n%s.push(%s)\n%s.push(%s)\nprint(%s.len(), %s.to_string())" % (
            b, b, self.e_str(1), b, self.e_str(1), b, b)

    def program(self, lo=8, hi=22):
        n_chunks = self.r.randint(lo, hi)
        for _ in range(n_chunks):
            c = self.r.random()
            if c < 0.2:
                self.chunks.append(self.declare())
            elif c < 0.45:
                self.chunks.append(self.printer())
            elif c < 0.6:
                self.chunks.append(self.try_stmt())
            elif c < 0.66:
                self.chunks.append(self.assign())
            elif c < 0.72:
                self.chunks.append(self.while_loop())
            elif c < 0.78:
                self.chunks.append(self.for_loop())
            elif c < 0.83:
                self.chunks.append(self.if_stmt())
            elif c < 0.89:
                body, call = self.func()
                self.chunks.append(body)
                self.chunks.append(call)
            elif c < 0.95:
                self.chunks.append(self.builder_stmt())
            else:
                self.chunks.append(self.sbuilder_stmt())
        if self.chance(0.12) and hi == 22:
            self.chunks.append("print(%s)" % self.risky())   # uncaught: compares stderr text and exit status
        return self.chunks


HEADER = ('import std.string as string\nimport std.collections as collections\nimport std.encoding as encoding\n')


def generate(seed, ext=False, quiet=True, oop=False):
    """oop=True: a few ordinary chunks plus scenarios with classes, structs, interfaces, enums / match, closures,
    function values and default parameters (tests/fuzz/mgen_oop.py)"""
    g = Gen(seed, ext, quiet)
    if oop:
        import mgen_oop
        chunks = g.program(3, 7)
        chunks.extend(mgen_oop.scenarios(g))
    else:
        chunks = g.program()
    # `throw_value(x)` marker: the helper below throws any value
    header = HEADER + "fn throw_value(v) { throw v }\n"
    return Program(seed, header, chunks)


if __name__ == "__main__":
    import sys
    sys.stdout.write(generate(int(sys.argv[1]) if len(sys.argv) > 1 else 1).text())
