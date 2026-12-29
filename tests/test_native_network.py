"""Stage G.4: std.network (selfhost/std/network.yus, compiled with the program) in profile v3, differential against the reference (Python ipaddress).

Compared: stdout, exit status, first stderr line, on fixed and random (token fuzz) addresses and networks, including invalid ones.  Not compared: a wrong
number of arguments (refused by the native compiler at build time).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_network
"""
import random
import unittest

from test_native_closures import ClosureCase
from test_native_config import mn

PRELUDE = '''import std.network as network
fn t(f) {
    try { print(f()) } catch e { print("ERR", e) }
}
'''

V4_TOKENS = ["0", "1", "10", "127", "255", "256", "01", "300", "1000", "a", "", " ", "+1", "٣"]
V6_TOKENS = ["0", "1", "ffff", "FFFF", "db8", "2001", "fe80", "10000", "g", "", "::", ":", "1.2.3.4", "0.0.0.0", "255.255.255.255", "1.2.3", "%eth0", "%", "%a%b"]
MASKS = ["0", "8", "16", "24", "32", "33", "64", "128", "129", "", "-1", "+8", " 8", "08", "255.0.0.0", "255.255.255.0", "0.0.0" ".255", "0.255.255" ".255", "255.0.255.0",
         "255.255.255.255", "0.0.0.0", "1.2.3", "x", "/8"]


def v4(rng):
    return ".".join(rng.choice(V4_TOKENS[:6] if rng.random() < 0.8 else V4_TOKENS) for _ in range(rng.choice([4, 4, 4, 3, 5])))


def v6(rng):
    n = rng.choice([8, 8, 6, 3, 9, 10])
    out = ":".join(rng.choice(V6_TOKENS[:6] if rng.random() < 0.8 else V6_TOKENS) for _ in range(n))
    if rng.random() < 0.3:
        out = out.replace(":0:0:", "::", 1)
    return out


def address(rng):
    r = rng.random()
    if r < 0.4:
        return v4(rng)
    if r < 0.8:
        return v6(rng)
    return rng.choice(["1.2.3.4", "::1", "::", "2001:db8::1", "fe80::1%eth0", "::ffff:10.1.2.3", "10.1.2.3", "255.255.255.255", "0.0.0.0"])


def network(rng):
    base = address(rng)
    r = rng.random()
    if r < 0.15:
        return base
    return base + "/" + rng.choice(MASKS)


class NetworkTests(ClosureCase):
    def test_fixed(self):
        values = ['"1.2.3.4"', '"0' '1.2.3.4"', '"::ffff:1.2.3.4"', '"fe80::1%eth0"', '"2001:DB8:0:0:0:0:0:1"', '"1:0:0:2:0:0:0:3"', '"::"', '"::1"', '"::1.2.3.4"',
                  "16909060", "2 ** 100", "2 ** 128", "-1", "true", "false", '"x"', "null", "[1]", "1.5", '""', '" 1.2.3.4"', '"1.2.3.4 "', '"1.2.3.4/8"',
                  '"1:2:3:4:5:6:7:8"', '"1:2:3:4:5:6:7::"', '"::2:3:4:5:6:7:8"', '"1::2::3"', '":1:2:3:4:5:6:7"', '"1:2:3:4:5:6:7:8:9"']
        body = PRELUDE
        for v in values:
            body += "t(fn() => network.ip(%s))\n" % v
        nets = ['"10.0.0.0/8"', '"10.0.0.5"', '"10.0.0.0/255.0.0.0"', '"10.0.0.0/0.255.255' '.255"', '"10.0.0.0/255.0.255.0"', '"2001:db8::/32"', '"10.0.0.0/33"',
                '"zz"', "167772160", '"10.0.0.0/8/9"', '"0.0.0.0/0"', '"::/0"', '"::1/128"', '"10.1.2.3/8"', "null", "[1]", "true"]
        addrs = ['"10.1.2.3"', '"11.1.2' '.3"', '"10.0.0.5"', '"2001:db8:1::1"', '"::1"', '"zz"', "167772161", "1", "null"]
        for n in nets:
            for a in addrs:
                body += "t(fn() => network.contains(%s, %s))\n" % (n, a)
        self.same(body, "net_fixed", stress=(None,))

    def test_random(self):
        rng = random.Random(20261207)
        body = PRELUDE
        for _ in range(250):
            body += "t(fn() => network.ip(%s))\n" % mn(address(rng))
        for _ in range(250):
            body += "t(fn() => network.contains(%s, %s))\n" % (mn(network(rng)), mn(address(rng)))
        self.same(body, "net_random", stress=(None,))


if __name__ == "__main__":
    unittest.main()
