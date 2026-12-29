#!/usr/bin/env python3
"""Record the reference answers of tests/test_std_yumiscript.py::PerformanceSanity.test_performance_table for tests/g2_programs/test_perf_table_dynamic.yus
(devtools: needed only to TAKE the recording, never shipped).  G.3.

usage: record_perf_table.py [-o tests/manifests/oracle_methods/perf_table.json]

The inputs of the Python method (about 1 MB of JSON, 1 MB of text, 100k numbers, ...) come from random.Random(SEED + 12) in a fixed order.  They are NOT recorded:
the YumiScript test regenerates them with a port of CPython's Mersenne Twister (random(), randint, choice) and must arrive at the same bytes - the recording holds the
sha-256 of every input file as the Python method writes it, so a different generator is a failure, never a silently different test.  For each of the 17 operations
the recording holds the sha-256 of the reference's result encoded with the reference's own std.json.encode; the YumiScript test runs the YumiScript port of the std modules
(selfhost/std, the code the Python method times) on the regenerated inputs and requires the same sha-256 of std.json.encode of its result.

The generator below is a verbatim copy of the inputs part of the Python method (the method itself is not changed); `check` compares it with the method's source text.
"""
import argparse
import hashlib
import inspect
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from yumiscript_core.stdlib import get_module  # noqa: E402

SEED = 20260412


def inputs():
    rng = random.Random(SEED + 12)
    ref = {name: get_module(name) for name in ("json", "string", "collections", "encoding", "path")}
    # ---- inputs (~1 MB of JSON, ~1 MB of text, 100k numbers)
    def doc_value(depth=0):
        r = rng.random()
        if depth > 4 or r < 0.5:
            return rng.choice([rng.randint(-10 ** 6, 10 ** 6), round(rng.random() * 1000, 3), f"str{rng.randint(0, 10 ** 6)} Жж text", True, None, "plain ascii text here \"quoted\"\n"])
        if r < 0.75:
            return [doc_value(depth + 1) for _ in range(rng.randint(1, 8))]
        return {f"key{i}": doc_value(depth + 1) for i in range(rng.randint(1, 8))}
    document = []
    while len(ref["json"]["encode"](document)) < 1_000_000:
        document.append(doc_value())
    json_text = ref["json"]["encode"](document)
    words = ["hello", "world", "Привет", "мир", "YumiScript", "straße", "ΑΣ", "data", "x"]
    text = " ".join(rng.choice(words) for _ in range(160_000))
    padded = "  \t" + text[:200_000] + " \n "
    numbers = [rng.randint(-10 ** 9, 10 ** 9) for _ in range(100_000)]
    strings = [f"{rng.randint(0, 10 ** 7):07d}{rng.choice('abcЖ')}" for _ in range(20_000)]
    blob = [rng.randint(0, 255) for _ in range(300_000)]
    b64 = ref["encoding"]["base64"](blob)
    paths = ["/".join(rng.choice(["a", "..", ".", "b", "", "cc"]) for _ in range(8)) for _ in range(20_000)]
    utf = list(text[:400_000].encode("utf-8"))
    return ref, document, json_text, text, padded, numbers, strings, blob, b64, paths, utf


def check():
    """the generator above is the method's own (same lines, same order)"""
    import test_std_yumiscript
    method = inspect.getsource(test_std_yumiscript.PerformanceSanity.test_performance_table)
    mine = inspect.getsource(inputs)
    start = mine.index("    # ---- inputs")
    stop = mine.index("    return ref,")
    for line in mine[start:stop].splitlines():
        if line.strip() and line.strip() not in method:
            raise SystemExit("the generator differs from the Python method: " + line.strip())


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", default=str(ROOT / "tests" / "manifests" / "oracle_methods" / "perf_table.json"))
    args = ap.parse_args()
    check()
    ref, document, json_text, text, padded, numbers, strings, blob, b64, paths, utf = inputs()
    enc = ref["json"]["encode"]
    # every input value as the reference's std.json.encode writes it (the texts as they are)
    files = {"document": json_text, "text": text, "padded": padded, "b64": b64, "numbers": enc(numbers), "strings": enc(strings), "blob": enc(blob),
             "paths": enc(paths), "utf": enc(utf)}
    ops = [
        ("json.parse (1 MB)", lambda: ref["json"]["parse"](json_text)),
        ("json.encode (1 MB)", lambda: ref["json"]["encode"](document)),
        ("string.upper (1 MB)", lambda: ref["string"]["upper"](text)),
        ("string.lower (1 MB)", lambda: ref["string"]["lower"](text)),
        ("string.split whitespace (1 MB)", lambda: ref["string"]["split"](text)),
        ("string.split ' ' (1 MB)", lambda: ref["string"]["split"](text, " ")),
        ("string.replace (1 MB)", lambda: ref["string"]["replace"](text, "o", "00")),
        ("string.trim (200 KB)", lambda: ref["string"]["trim"](padded)),
        ("string.join (160k words)", lambda: ref["string"]["join"](",", ref["string"]["split"](text))),
        ("collections.sorted (100k ints)", lambda: ref["collections"]["sorted"](numbers)),
        ("collections.sorted (20k strings)", lambda: ref["collections"]["sorted"](strings)),
        ("collections.unique (100k ints)", lambda: ref["collections"]["unique"](numbers)),
        ("encoding.base64 (300 KB)", lambda: ref["encoding"]["base64"](blob)),
        ("encoding.unbase64 (400 KB text)", lambda: ref["encoding"]["unbase64"](b64)),
        ("encoding.utf8 (400 KB)", lambda: ref["encoding"]["utf8"](text[:400_000])),
        ("encoding.text (400 KB)", lambda: ref["encoding"]["text"](utf)),
        ("path.normalize (20k paths)", lambda: [ref["path"]["normalize"](p) for p in paths]),
    ]
    results = []
    for label, fn in ops:
        value = fn()
        if isinstance(value, (bytes, bytearray)):
            value = list(value)
        results.append({"label": label, "sha256": sha(enc(value))})
    record = {"schema": 1, "method": "test_std_yumiscript.PerformanceSanity.test_performance_table", "recorder": "devtools/record_perf_table.py",
              "seed": SEED + 12, "documents": len(document), "inputs": {name: sha(text_) for name, text_ in files.items()}, "results": results}
    Path(args.out).write_text(json.dumps(record, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
    print("recorded", len(results), "results,", len(document), "documents", file=sys.stderr)


if __name__ == "__main__":
    main()
