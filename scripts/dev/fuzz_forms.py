#!/usr/bin/env python3
"""fuzz_forms.py [SEED [PROGRAMS]]: functions whose variables are written again and again, each time with a list of another length, a value of another kind or another way to write the same:
in a line, in both branches of an `if`, in loops, in `try`.  The compiler keeps some variables in a special form (the bits of a float, a list of truths with a bit for each, a list of floats
without objects: selfhost/native/check_forms.yus), and whoever writes one must know it.  `functions(rng)` gives such functions to fuzz_loops, fuzz_types and fuzz_shapes too; run
alone it compares like fuzz_shapes.py: the Python reference, native, with the collector at every third allocation, without the optimizer, with --check-elided, and ARM64 under qemu."""
import random
import sys

HEAD = "fn bad_luck(x) { throw \"no \" + str(x) }\nfn doubled(x) { return x * 2 }\nfn tried(f, x) { try { return f(x) } catch e { return [e.kind, e.message] } }\n"


class Forms:
    def __init__(self, rng):
        self.rng = rng
        self.kinds = {}
        # a name is used item by item only (then it may have a special form), or now and then as a whole
        self.whole = {}
        self.number = 0
        for i in range(rng.randint(2, 5)):
            name = "v%d" % i
            self.kinds[name] = rng.choice(["truths", "truths", "floats", "floats", "float", "float", "int", "mixed"])
            self.whole[name] = rng.random() < 0.25
        self.ready = False

    def names(self, *kinds):
        return [n for n, k in self.kinds.items() if k in kinds]

    def size(self):
        r = self.rng
        some = self.names("truths", "floats", "mixed") if self.ready else []
        return r.choice(["3", "5", "n", "n + 1", "(n + 2)", "70", "1", "2 * n"] + (["len(%s)" % r.choice(some), "(len(%s) %% 90 + 1)" % r.choice(some)] if some else []))

    def truth(self):
        r = self.rng
        some = self.names("truths") if self.ready else []
        return r.choice(["true", "false", "n > 2", "n % 2 == 0", "not (n == 3)"] + (["not %s[0]" % r.choice(some), "%s[0] and n > 1" % r.choice(some), "%s[len(%s) - 1]" % ((r.choice(some),) * 2)] if some else []))

    def real(self, depth=0):
        r = self.rng
        some = ["0.5", "-1.5", "2.0", "n / 2", "n * 0.25", "float(n)"]
        if self.ready:
            some += self.names("float") * 2 + ["%s[0]" % x for x in self.names("floats")] * 2
        if depth < 2 and r.random() < 0.5:
            return "(%s %s %s)" % (self.real(depth + 1), r.choice("+-*"), self.real(depth + 1) if r.random() < 0.8 else self.whole_number())
        if depth < 2 and r.random() < 0.1:
            return "(if %s { %s } else { %s })" % (self.truth(), self.real(depth + 1), self.real(depth + 1))
        return r.choice(some)

    def whole_number(self):
        return self.rng.choice(["1", "2", "7", "n", "n + 1", "4611686018427387903 + n", "-3"] + (self.names("int") * 2 if self.ready else []))

    def value(self, kind):
        r = self.rng
        if r.random() < 0.06:
            kind = r.choice(["truths", "floats", "float", "int", "mixed"])
        if kind == "truths":
            return "[%s] * %s" % (r.choice(["true", "false"]), self.size()) if r.random() < 0.9 else r.choice(["[true, false, true]", "[%s] * 3" % self.truth(), "[true]"])
        if kind == "floats":
            return r.choice(["[0.0] * %s" % self.size(), "[%s] * %s" % (self.real(1), self.size()), "[%s, %s]" % (self.real(1), self.real(1)), "[0.5] * 2 + [1.5]"] + (["[1, 2, 3]", "[1, 0.5]"] if r.random() < 0.15 else []))
        if kind == "float":
            return self.real()
        if kind == "int":
            return self.whole_number()
        return r.choice(["[1, 2, 3]", "[1] * %s" % self.size(), "[true, 0.5, 1]", "[null] * 3", "[\"a\"] * 2"])

    def write(self, name):
        kind = self.kinds[name]
        r = self.rng
        if (kind in ("floats", "mixed") or self.whole[name]) and kind not in ("float", "int") and r.random() < 0.2:
            item = self.truth() if kind == "truths" else self.real() if r.random() < 0.95 else r.choice(["1", "\"s\"", "null"])
            return r.choice(["%s.add(%s)" % (name, item), "%s.insert(0, %s)" % (name, item), "%s.remove(0)" % name, "%s += [%s]" % (name, item)])
        same = [n for n in self.names(kind) if n != name and (kind != "truths" or self.whole[n])]
        if same and self.ready and r.random() < 0.12:
            return "%s = %s" % (name, r.choice(same))
        if kind in ("float", "int") or r.random() < 0.6:
            return "%s = %s" % (name, self.value(kind))
        item = self.truth() if kind == "truths" else self.real() if kind == "floats" else r.choice([self.truth(), self.real(), self.whole_number()])
        if r.random() < 0.05:
            item = r.choice(["1", "null", "\"s\""])
        return "%s[%s] = %s" % (name, r.choice(["0", "len(%s) - 1" % name, "0", "n", "-1"]), item)

    def read(self, name):
        r = self.rng
        if self.whole[name] and r.random() < 0.5:
            return r.choice([name, "doubled(%s)" % name if self.kinds[name] in ("float", "int") else "%s + [1]" % name])
        if self.kinds[name] == "float":
            return "(%s * 2.0 + 0.25)" % name
        if self.kinds[name] == "int":
            return "(%s + 1)" % name
        return r.choice(["%s[0]" % name, "len(%s)" % name, "%s[len(%s) - 1]" % (name, name), "%s[-1]" % name])

    def statements(self, indent, depth):
        r = self.rng
        pad = "    " * indent
        out = []
        for _ in range(r.randint(1, 3)):
            kind = r.random()
            name = r.choice(list(self.kinds))
            self.number += 1
            number = self.number
            if kind < 0.45 or depth > 2:
                out.append(pad + self.write(name))
            elif kind < 0.55:
                out.append("%sprint(%s)" % (pad, ", ".join(self.read(n) for n in r.sample(list(self.kinds), r.randint(1, len(self.kinds))))))
            elif kind < 0.7:
                out += ["%sif %s {" % (pad, self.truth())] + self.statements(indent + 1, depth + 1)
                while r.random() < 0.25:
                    out += ["%s} else if %s {" % (pad, self.truth())] + self.statements(indent + 1, depth + 1)
                out += ([pad + "} else {"] + self.statements(indent + 1, depth + 1) if r.random() < 0.6 else []) + [pad + "}"]
            elif kind < 0.83:
                out += ["%sfor i%d in range(%s) {" % (pad, number, r.choice(["2", "3", "n"]))] + self.statements(indent + 1, depth + 1)
                if r.random() < 0.3:
                    out.append("%s    if %s { %s }" % (pad, self.truth(), r.choice(["break", "continue"])))
                out.append(pad + "}")
            elif kind < 0.9:
                out += [pad + "try {"] + self.statements(indent + 1, depth + 1) + ["%s    if %s { bad_luck(n) }" % (pad, self.truth())] + self.statements(indent + 1, depth + 1)
                out += ["%s} catch e%d {" % (pad, number), "%s    print(e%d.message)" % (pad, number)] + self.statements(indent + 1, depth + 1) + [pad + "}"]
            elif self.names("float") and self.names("floats"):
                f, xs = r.choice(self.names("float")), r.choice(self.names("floats"))
                out.append("%sfor x%d in %s { %s = %s + x%d }" % (pad, number, xs, f, f, number))
            else:
                out.append("%sif %s { print([%s]) }" % (pad, self.truth(), self.read(name)))
        return out

    def body(self, indent):
        self.ready = False
        pad = "    " * indent
        out = ["%svar %s%s = %s" % (pad, n, ": float" if k == "float" and self.rng.random() < 0.2 else "", self.value(k)) for n, k in self.kinds.items()]
        self.ready = True
        for _ in range(self.rng.randint(2, 4)):
            out += self.statements(indent, 0)
        return out + ["%sprint(%s)" % (pad, ", ".join(self.read(n) for n in self.kinds))]


def functions(rng, count=2):
    """the text of `count` functions with their calls, for a program that has nothing of these names"""
    out = [HEAD.rstrip("\n")]
    for k in range(count):
        one = Forms(rng)
        out += ["fn form%d(n) {" % k] + one.body(1) + ["    return [%s]" % ", ".join(one.read(n) for n in one.kinds), "}"]
        out += ["print(tried(form%d, %s))" % (k, n) for n in rng.sample(["0", "1", "2", "3", "5", "8", "2.5"], 3)]
    return "\n".join(out) + "\n"


def program(rng):
    text = functions(rng, rng.randint(1, 4))
    # the same at the top of the file
    one = Forms(rng)
    head = text + "let n = %d\n" % rng.randint(1, 4)
    if rng.random() < 0.3:
        return head + "try {\n" + "\n".join(one.body(1)) + "\n} catch e { print(e.message) }\n"
    return head + "\n".join(one.body(0)) + "\n"


if __name__ == "__main__":
    from fuzz_shapes import compare
    sys.exit(compare(lambda seed: program(random.Random(seed))))
