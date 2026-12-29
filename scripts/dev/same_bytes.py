#!/usr/bin/env python3
"""same_bytes.py [--targets A,B] [--random N [--seed S]] [--jobs J] [FILE ...]: every program is built twice, with the runtime that the compiler carries as code and with --no-store, which
compiles the runtime again (docs/FAST_BUILD_RU.md).  The two files must be the same, byte for byte; a program that is refused is refused with the same words.

Without FILE: every program of the repository.  --random: programs of the four fuzzers.  Needs a compiler for each target that carries the store of that target:
YUMIC (x86_64-linux), and for another target YUMIC built again with --store-for=TARGET (made here, once)."""
import argparse
import os
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
TARGETS = ["x86_64-linux", "aarch64-linux", "x86_64-windows", "aarch64-macos"]


def run(command):
    done = subprocess.run([str(c) for c in command], capture_output=True, text=True, errors="replace", timeout=900, cwd=ROOT)
    return done.returncode, done.stdout + done.stderr


def random_program(seed):
    sys.path.insert(0, str(ROOT / "scripts/dev"))
    import fuzz_forms
    import fuzz_loops
    import fuzz_shapes
    import fuzz_types
    rng = lambda: random.Random(seed)
    return [lambda: fuzz_forms.program(rng()), lambda: fuzz_shapes.Maker(rng()).program(), lambda: fuzz_types.Maker(rng()).program(), lambda: fuzz_loops.program(rng())][seed % 4]()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--targets", default=",".join(TARGETS))
    parser.add_argument("--random", type=int, default=0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("files", nargs="*")
    args = parser.parse_args()
    targets = args.targets.split(",")
    with tempfile.TemporaryDirectory(prefix="same_") as folder:
        folder = Path(folder)
        compilers = {}
        for target in targets:
            compilers[target] = SEED
            if target != "x86_64-linux":
                compilers[target] = folder / ("yumic_" + target)
                code, said = run([SEED, "build", "selfhost/yumic.yus", "-o", compilers[target], "--profile=v3", "--store-for=" + target])
                if code:
                    print(said)
                    return 1
        if args.random:
            work = list(range(args.seed, args.seed + args.random))
        else:
            work = args.files or [f for f in subprocess.run(["git", "ls-files", "*.yus"], cwd=ROOT, capture_output=True, text=True).stdout.split() if "/rt/" not in f]
        count = {"same": 0, "refused": 0, "bad": 0}

        def one(what):
            out = []
            name = "p%d" % what if args.random else str(abs(hash(what)))
            source = what
            if args.random:
                source = folder / (name + ".yus")
                source.write_text(random_program(what))
            for target in targets:
                files = [folder / (name + "_" + target + end) for end in ("_a", "_b")]
                said = [run([compilers[target], "build", source, "-o", files[0], "--profile=v3", "--target=" + target]), run([compilers[target], "build", source, "-o", files[1], "--profile=v3", "--target=" + target, "--no-store"])]
                if said[0] != said[1]:
                    out.append(("bad", "%s, %s: %s\n  and with --no-store: %s" % (what, target, said[0], said[1])))
                elif said[0][0]:
                    out.append(("refused", ""))
                else:
                    out.append(("same", "") if files[0].read_bytes() == files[1].read_bytes() else ("bad", "%s, %s: other bytes" % (what, target)))
                for f in files:
                    f.unlink(missing_ok=True)
            if args.random:
                source.unlink()
            return out

        with ThreadPoolExecutor(args.jobs) as pool:
            for answers in pool.map(one, work):
                for kind, text in answers:
                    count[kind] += 1
                    if text:
                        print(text[:900], flush=True)
        print("%d programs, %d targets: %d builds the same, %d refused with the same words, %d not the same" % (len(work), len(targets), count["same"], count["refused"], count["bad"]))
        return 1 if count["bad"] else 0


if __name__ == "__main__":
    sys.exit(main())
