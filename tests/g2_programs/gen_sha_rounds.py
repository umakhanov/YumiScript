#!/usr/bin/env python3
"""Prints the unrolled SHA-256 round code used by selfhost/native/rt/kdf.yus (rt_kdf_compress): 8 rounds per loop pass, the eight working variables
renamed instead of moved.  Usage: gen_sha_rounds.py  (the output is pasted between the BEGIN/END markers of kdf.yus)."""
NAMES = "abcdefgh"


def round_code(shift, t_expr):
    a, b, c, d, e, f, g, h = (NAMES[(i - shift) % 8] for i in range(8))
    return f"""        let big1_{shift} = bxor(bxor(ror32({e}, 6), ror32({e}, 11)), ror32({e}, 25))
        let t1_{shift} = {h} + big1_{shift} + bxor({g}, band({e}, bxor({f}, {g}))) + ld(k, ({t_expr}) * 8) + ld(w, ({t_expr}) * 8)
        let big0_{shift} = bxor(bxor(ror32({a}, 2), ror32({a}, 13)), ror32({a}, 22))
        {d} = band({d} + t1_{shift}, 4294967295)
        {h} = band(t1_{shift} + big0_{shift} + bor(band({a}, bor({b}, {c})), band({b}, {c})), 4294967295)
"""


def main():
    out = []
    for r in range(8):
        out.append(round_code(r, "t + %d" % r))
    print("".join(out), end="")


main()
