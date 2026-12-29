"""libFuzzer-style harness (Atheris) for the Python reference front end and bytecode loader of YumiScript.

Targets (chosen by the first input byte): the lexer + parser, the bytecode compiler, and `bytecode.loads` of a
mutated program image.  Any exception other than the documented YumiScriptError family (diagnostics, limits) is a bug.

  python3 fuzzing/python/fuzz_frontend.py -atheris_runs=100000      # with atheris installed (OSS-Fuzz / ClusterFuzzLite)
  python3 fuzzing/python/fuzz_frontend.py --selftest 20000 [--seed N] # without atheris: the same targets, random mutations
"""
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.setrecursionlimit(20000)
from yumiscript_core.frontend import YumiScriptError, Parser  # noqa: E402
from yumiscript_core import bytecode  # noqa: E402

EXPECTED = (YumiScriptError,)
_SEED_IMAGE = None


def seed_image():
    global _SEED_IMAGE
    if _SEED_IMAGE is None:
        _SEED_IMAGE = bytecode.dumps(bytecode.compile_source('let x = [1, 2, 3]\nfn f(a) { return a * 2 }\nprint(f(x[1]))\n', "seed.yus"))
    return _SEED_IMAGE


def one_input(data: bytes):
    if not data:
        return
    kind, rest = data[0] % 3, data[1:]
    try:
        if kind == 2:
            image = bytearray(seed_image())
            for i in range(0, len(rest) - 2, 3):
                image[(rest[i] << 8 | rest[i + 1]) % len(image)] = rest[i + 2]
            bytecode.loads(bytes(image))
            return
        source = rest.decode("utf-8", "replace")
        if kind == 0:
            Parser(source, "fuzz.yus").program()
        else:
            bytecode.compile_source(source, "fuzz.yus")
    except EXPECTED:
        pass
    except RecursionError:
        # deep nesting must be refused by the front end's own limits (YumiScriptError), never by Python's stack
        raise


def selftest(runs, seed):
    rnd = random.Random(seed)
    corpus = [p.read_bytes() for p in sorted((ROOT / "examples").rglob("*.yus"))[:400]]
    tokens = [b"{", b"}", b"(", b")", b"[", b"]", b"fn ", b"let ", b"var ", b"if ", b"else ", b"while ", b"for ", b" in ", b"return ",
              b'"', b"f\"{", b"\\", b"\n", b"0x", b"1e999", b"9" * 40, b"match ", b"class ", b"=>", b"#", b"//", b"/*", b"\xff", b"\x00"]
    bad = 0
    for n in range(runs):
        base = bytearray(rnd.choice(corpus))
        for _ in range(rnd.randint(1, 8)):
            op = rnd.random()
            pos = rnd.randint(0, len(base))
            if op < 0.4:
                base[pos:pos] = rnd.choice(tokens) * rnd.randint(1, 3)
            elif op < 0.7 and len(base) > 1:
                del base[pos:pos + rnd.randint(1, 16)]
            elif op < 0.85:
                base[pos:pos] = bytes([rnd.randint(0, 255)])
            else:
                base[pos:pos] = rnd.choice(tokens) * rnd.randint(50, 3000)
        data = bytes([n % 3]) + bytes(base)
        try:
            one_input(data)
        except Exception as exc:  # noqa: BLE001 - a finding
            bad += 1
            out = ROOT / "fuzz-out" / "python"
            out.mkdir(parents=True, exist_ok=True)
            (out / ("crash-%d-%d" % (seed, n))).write_bytes(data)
            print("FINDING run %d: %s: %s" % (n, type(exc).__name__, str(exc)[:200]))
    print("selftest: %d runs, %d findings" % (runs, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        seed = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 0
        sys.exit(selftest(int(sys.argv[i + 1]), seed))
    import atheris  # noqa: E402
    atheris.instrument_all()
    atheris.Setup(sys.argv, one_input)
    atheris.Fuzz()
