#!/usr/bin/env python3
"""Coverage-guided fuzzing of the self-hosted YumiScript compiler (native code), AFL-style, without external tools.

    python3 fuzzing/native/covfuzz.py --seconds 600 [--jobs 4] [--compiler PATH] [--out DIR] [--seed N] [--mode check|compile]

The compiler (selfhost/yumic.yus) is built ONCE with `yumic build --coverage`: every basic block of the compiled YumiScript code
sets a byte of a 1 MiB map (YUMI_COVERAGE_OUT, see selfhost/native/ir3.yus and rt/mem.yus).  Inputs start from examples/**.yus
and are mutated (bytes, tokens, splices); an input that reaches a block no earlier input reached joins the corpus.  A run is a
finding when the compiler ends by a signal, with an exit status other than 0 (accepted) / 1 (diagnostic), with no message on a
non-zero status, or does not finish within the time limit.  Findings are written to OUT/findings/ with the command that reproduces them.
"""
import argparse, os, random, signal, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOKENS = [b"{", b"}", b"(", b")", b"[", b"]", b"fn ", b"let ", b"var ", b"if ", b"else ", b"while ", b"for ", b" in ", b"return ", b"break",
          b"continue", b"class ", b"struct ", b"enum ", b"match ", b"case ", b"try ", b"catch e ", b"throw ", b"import ", b"=>", b"==", b"!=",
          b"<=", b"+", b"-", b"*", b"/", b"%", b"**", b"and ", b"or ", b"not ", b'"', b'f"{', b"}", b"\\", b"\n", b"0x", b"1e999", b"9" * 30,
          b"@{", b"null", b"true", b"//", b"/*", b"\xff", b"\x00", b":", b",", b".", b"?", b"|", b"&", b"..", b"\t", b"    "]


def build(compiler, out):
    exe = out / "yumic-cov"
    if not exe.exists():
        subprocess.run([compiler, "build", str(ROOT / "selfhost/yumic.yus"), "-o", str(exe), "--profile=v3", "--coverage"], check=True,
                       capture_output=True, timeout=900)
    return exe


def mutate(rnd, corpus):
    data = bytearray(rnd.choice(corpus))
    for _ in range(rnd.randint(1, 6)):
        op = rnd.random()
        pos = rnd.randint(0, len(data))
        if op < 0.3:
            data[pos:pos] = rnd.choice(TOKENS)
        elif op < 0.5 and len(data) > 1:
            del data[pos:pos + rnd.randint(1, 24)]
        elif op < 0.65 and len(data) > 0:
            data[min(pos, len(data) - 1)] = rnd.randint(0, 255)
        elif op < 0.8:
            other = rnd.choice(corpus)
            a = rnd.randint(0, len(other))
            data[pos:pos] = other[a:a + rnd.randint(1, 200)]
        elif op < 0.9 and len(data) > 2:
            a = rnd.randint(0, len(data) - 1)
            data[pos:pos] = data[a:a + rnd.randint(1, 64)] * rnd.randint(2, 40)
        else:
            data[pos:pos] = rnd.choice(TOKENS) * rnd.randint(50, 2000)
    return bytes(data[:200000])


def run_one(exe, mode, data, work, timeout):
    src = work / "in.yus"
    src.write_bytes(data)
    cov = work / "cov.map"
    env = {"PATH": "/usr/bin:/bin", "YUMI_COVERAGE_OUT": str(cov)}
    args = [str(exe), "check", str(src)] if mode == "check" else [str(exe), "compile", str(src), "-o", str(work / "out.ybc")]
    t = time.time()
    try:
        p = subprocess.run(args, capture_output=True, timeout=timeout, env=env, cwd=str(work),
                           preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        rc, out = p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        rc, out = "timeout", b""
    bits = cov.read_bytes() if cov.exists() else b""
    return rc, out, bits, time.time() - t


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seconds", type=float, default=600)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--compiler", default=str(ROOT / "bootstrap/yumic-seed"))
    ap.add_argument("--out", type=Path, default=ROOT / "fuzz-out/covfuzz")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--mode", choices=("check", "compile"), default="check")
    ap.add_argument("--timeout", type=float, default=20)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "findings").mkdir(exist_ok=True)
    exe = build(a.compiler, a.out)
    rnd = random.Random(a.seed)
    corpus = [p.read_bytes() for p in sorted((ROOT / "examples").rglob("*.yus")) if p.stat().st_size < 20000]
    seen = bytearray(1 << 20)
    works = [Path(tempfile.mkdtemp(prefix="covfuzz_")) for _ in range(a.jobs)]
    stats = {"execs": 0, "new": 0, "findings": 0, "kinds": {}}
    history = []

    def absorb(bits):
        new = 0
        for i, b in enumerate(bits):
            if b and not seen[i]:
                seen[i] = 1
                new += 1
        return new

    with ThreadPoolExecutor(a.jobs) as pool:
        # the coverage of the initial corpus
        for i in range(0, len(corpus), a.jobs):
            batch = corpus[i:i + a.jobs]
            for data, res in zip(batch, pool.map(lambda x: run_one(exe, a.mode, x[1], works[x[0]], a.timeout), enumerate(batch))):
                absorb(res[2])
                stats["execs"] += 1
        start_cov = sum(seen)
        end = time.time() + a.seconds
        while time.time() < end:
            batch = [mutate(rnd, corpus) for _ in range(a.jobs)]
            results = list(pool.map(lambda x: run_one(exe, a.mode, x[1], works[x[0]], a.timeout), enumerate(batch)))
            for data, (rc, out, bits, secs) in zip(batch, results):
                stats["execs"] += 1
                kind = None
                if rc == "timeout":
                    kind = "timeout"
                elif rc < 0:
                    kind = "signal-%d" % -rc
                elif rc not in (0, 1):
                    kind = "status-%d" % rc
                elif rc != 0 and not out.strip():
                    kind = "silent-failure"
                if kind:
                    stats["findings"] += 1
                    stats["kinds"][kind] = stats["kinds"].get(kind, 0) + 1
                    name = "%s-%d" % (kind, stats["execs"])
                    (a.out / "findings" / (name + ".yus")).write_bytes(data)
                    (a.out / "findings" / (name + ".txt")).write_bytes(b"command: yumic-cov " + a.mode.encode() + b" FILE\nexit: " + str(rc).encode() + b"\n" + out[-2000:])
                n = absorb(bits)
                if n:
                    stats["new"] += 1
                    corpus.append(data)
            if stats["execs"] % 200 < a.jobs:
                history.append((round(time.time() - end + a.seconds), stats["execs"], sum(seen)))
    report = {"mode": a.mode, "seconds": a.seconds, "execs": stats["execs"], "corpus": len(corpus), "inputs_with_new_coverage": stats["new"],
              "blocks_initial_corpus": start_cov, "blocks_total": sum(seen), "findings": stats["findings"], "finding_kinds": stats["kinds"],
              "progress": history[-10:]}
    import json
    (a.out / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report))
    return 1 if stats["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
