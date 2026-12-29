"""Reference answers for the compiler methods (test_selfhost.SelfHostedCompiler, test_independent_frontend, test_large_sources, test_yumic), used by
devtools/record_frontend_oracle.py --methods frontend.  The inputs are taken from the Python test modules themselves (SYNTAX, ERRORS, BAD_SOURCES, Generator, the size
generator, the repository's *.yus); what is written is only what the Python reference says about them:

  compile_main rows   {"source" | "path"+"src_sha" | "gen", "name", "want": {"sha256"} | {"error": {detail, line, col}}}: the self-hosted compiler driver
                      (selfhost/compile_main.yus built natively by the seed, `compile_main SOURCE OUT --name=NAME`) must print "ok" and write those bytes, or print that error
  cli rows            {"source" | "path"+"src_sha", "want": {"sha256"} | {"stderr"}}: `yumiscript compile FILE -o OUT` of the YumiScript command line (selfhost/cli/yumiscript.yus)
                      with the bytes (the absolute directory of the file written as {DIR} before hashing) or the whole error text of the reference (`YumiScript error: ` + describe)
  gen                 {"kind": "functions", "size": n} | {"kind": "closures", "count": n} | {"kind": "statements", "count": n}: a source the replay generates itself
                      (tests/g2_programs/test_oracle_frontend.yus, the same text as test_large_sources.generate / the limit tests; its sha-256 is recorded and checked)
"""
import hashlib
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from yumiscript_core import bytecode  # noqa: E402
from yumiscript_core.bytecode import MAX_BYTES, MAX_CHUNKS, MAX_INSNS, MAX_OPERAND, compile_source, dumps  # noqa: E402
from yumiscript_core.frontend import YumiScriptError  # noqa: E402
from yumiscript_core.version import VERSION  # noqa: E402
import test_independent_frontend as tif  # noqa: E402
import test_large_sources as tls  # noqa: E402
import test_selfhost as tsh  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


def project_files():
    """the files test_selfhost / test_independent_frontend walk: every *.yus of the repository outside vendor/ and target/"""
    return sorted(p for p in ROOT.rglob("*.yus") if "vendor" not in p.parts and "target" not in p.parts)


def want_blob(source, name):
    result = tsh.reference_blob(source, name)
    if isinstance(result, bytes):
        return {"sha256": sha(result)}
    return result


def driver_row(label, source, name, path=None, gen=None):
    row = {"case": str(label), "name": name, "want": want_blob(source, name)}
    if path is not None:
        row.update({"path": path, "src_sha": sha(source.encode("utf-8"))})
    elif gen is not None:
        row.update({"gen": gen, "src_sha": sha(source.encode("utf-8"))})
    else:
        row["source"] = source
    return row


def cli_row(label, source, directory, rel, path=False):
    """reference(source, DIR/rel) with the file in place (describe reads the line it shows); DIR is written {DIR}"""
    directory = str(Path(directory).resolve())
    # like the Python test (path.resolve()) the name is the file's real path: a linked source is compiled under the name of its target
    wanted, error = tif.reference(source, (Path(directory) / rel).resolve())
    row = {"case": str(label), "rel": rel}
    if error is None:
        row["want"] = {"sha256": sha(wanted.decode("utf-8").replace(directory, "{DIR}").encode("utf-8"))}
    else:
        row["want"] = {"stderr": ("YumiScript error: " + error).replace(directory, "{DIR}")}
    if path:
        row["src_sha"] = sha(source.encode("utf-8"))
    else:
        row["source"] = source
    return row


def cli_inline(label, source, tmp):
    target = Path(tmp) / "case.yus"
    target.write_text(source, encoding="utf-8")
    return cli_row(label, source, tmp, "case.yus")


def selfhost_methods():
    virtual = "/virtual/input.yus"
    out = {}
    out["test_every_construct_compiles_identically"] = {"rows": [driver_row(k, v, virtual) for k, v in tsh.SYNTAX.items()], "all_ok": True}
    out["test_every_error_is_the_same_error"] = {"rows": [driver_row(k, v, virtual) for k, v in tsh.ERRORS.items()], "min_errors": 26}
    rows = []
    for path in project_files():
        rel = str(path.relative_to(ROOT))
        rows.append(driver_row(rel, path.read_text(encoding="utf-8"), rel, path=rel))
    out["test_project_sources_compile_identically"] = {"rows": rows, "min_rows": 61}
    rows = [driver_row(k, v, virtual) for k, v in tif.BAD_SOURCES.items()]
    for seed in range(100):
        generator = tif.Generator(99000 + seed)
        source = generator.program()
        if seed % 2:
            source = generator.mutate(source)
        rows.append(driver_row("seed %d" % seed, source, virtual))
    out["test_malformed_and_generated_programs"] = {"rows": rows, "min_ok": 41, "min_errors": 11}
    big = "9" * 60
    samples = ["print(1 + 2 * 3 - 4)\n", f"print({big} + 1)\n", f"print({big} * {big})\n", "print(1 - 5)\n", "print(true + 1)\n", "print(1.5 + 2)\n",
               "let x = 340282366920938463463374607431768211455 + 1\n", "let y = 340282366920938463463374607431768211456 + 1\n", "print(2 ** 3 + 1 + 1)\n"]
    out["test_arithmetic_folding_and_huge_literals"] = {"rows": [driver_row(s, s, virtual) for s in samples], "all_ok": True}
    few = "".join(f"let f{i} = fn() => {i}\n" for i in range(2100))
    many = "".join(f"let f{i} = fn() => {i}\n" for i in range(16384))
    rows = [driver_row("2100 chunks", few, virtual, gen={"kind": "closures", "count": 2100}),
            driver_row("chunk table", many, virtual, gen={"kind": "closures", "count": 16384}),
            driver_row("infinite float", "print(1" + "0" * 400 + ".5)\n", virtual)]
    assert "sha256" in rows[0]["want"] and "error" in rows[1]["want"] and "error" in rows[2]["want"]
    out["test_limits_are_the_same_errors"] = {"rows": rows, "outcomes": ["ok", "error", "error"]}
    rows = []
    for name in tsh.SELFHOST_MODULES:
        rel = "selfhost/%s.yus" % name
        rows.append(driver_row(rel, (ROOT / rel).read_text(encoding="utf-8"), rel, path=rel))
    # the chain: stage 1 is the driver built from these sources; a later stage is the seed's own compiler (`yumic-seed compile`), which must write the same bytes
    out["test_the_chain_reaches_a_fixed_point_identical_to_the_references"] = {"rows": rows, "all_ok": True, "seed_compile_too": True}
    return {"test_selfhost.SelfHostedCompiler." + k: v for k, v in out.items()}


def independent_methods():
    out = {}
    rows = []
    for path in project_files():
        rel = str(path.relative_to(ROOT))
        rows.append(cli_row(rel, path.read_text(encoding="utf-8"), ROOT, rel, path=True))
    out["test_every_project_source_compiles_identically"] = {"cli": rows, "min_rows": 61}
    with tempfile.TemporaryDirectory() as tmp:
        out["test_malformed_programs_report_the_same_errors"] = {"cli": [cli_inline(k, v, tmp) for k, v in tif.IndependentFrontend.BAD.items()]}
        rows = []
        errors = 0
        for seed in range(500):
            generator = tif.Generator(20261208 + seed)
            source = generator.program()
            if seed % 2:
                source = generator.mutate(source)
            rows.append(cli_inline("seed %d" % seed, source, tmp))
            errors += "stderr" in rows[-1]["want"]
        assert 20 < errors < 450
        out["test_generated_programs_compile_identically"] = {"cli": rows, "min_errors": 21, "max_errors": 449}
    out["test_version_matches_the_project"] = {"version_prefix": "YumiScript %s " % VERSION}
    return {"test_independent_frontend.IndependentFrontend." + k: v for k, v in out.items()}


def large_methods():
    out = {}
    rows = []
    for size in tls.SIZES:
        source, expected, functions = tls.generate(size)
        name = "gen_%d.yus" % size
        row = driver_row(name, source, name, gen={"kind": "functions", "size": size})
        row.update({"stdout": expected + "\n", "functions": functions})
        program = bytecode.loads(dumps(compile_source(source, name)))
        row["chunks"] = len(program.chunks)
        row["bytes"] = len(dumps(compile_source(source, name)))
        rows.append(row)
    out["test_generated_sources_compile_identically_and_run"] = {"rows": rows, "seed_compile_too": True, "run": True}
    rows = []
    for closures in (MAX_CHUNKS - 1, MAX_CHUNKS):
        source = "".join(f"let f{i} = fn() => {i}\n" for i in range(closures))
        name = "closures_%d.yus" % closures
        rows.append(driver_row(name, source, name, gen={"kind": "closures", "count": closures}))
    assert "sha256" in rows[0]["want"] and rows[1]["want"]["error"]["detail"] == "invalid YumiScript bytecode: invalid chunk table"
    out["test_the_compilers_reach_exactly_the_same_limits"] = {"rows": rows, "outcomes": ["ok", "error"], "seed_compile_too": True}
    source = "x\n" * 250_001
    row = driver_row("insns.yus", source, "insns.yus", gen={"kind": "statements", "count": 250_001})
    assert row["want"]["error"]["detail"] == "invalid YumiScript bytecode: instruction limit exceeded"
    out["test_instruction_limit_is_the_same_error_in_all_three_compilers"] = {"rows": [row], "outcomes": ["error"], "seed_compile_too": True}
    # the envelope values: the reference's constants; the self-hosted compiler must carry the same ones
    out["test_the_envelope_values"] = {"envelope": {"MAX_CHUNKS": MAX_CHUNKS, "MAX_INSNS": MAX_INSNS, "MAX_BYTES": MAX_BYTES, "MAX_OPERAND": MAX_OPERAND},
                                       "lines": {"selfhost/compiler.yus": ["let MAX_INSNS = %d" % MAX_INSNS, "let MAX_CHUNKS = %d" % MAX_CHUNKS, "let MAX_BYTES = %d" % MAX_BYTES]}}
    return {"test_large_sources.LargeSources." + k: v for k, v in out.items()}


def yumic_methods():
    source = "fn f(n: int) -> int { return n * 2 }\nprint(f(21))\nprint('привет')\n"
    return {"test_yumic.Yumic.test_compile_is_byte_identical_to_python": {"yumic": {
        "source": source, "rel": "sub/a.yus", "default_out": "sub/a.ybc", "sha_default": sha(dumps(compile_source(source, "sub/a.yus"))),
        "shown": "shown.yus", "sha_shown": sha(dumps(compile_source(source, "shown.yus")))}}}


def record():
    here = os.getcwd()
    os.chdir(ROOT)
    try:
        result = {}
        for part in (selfhost_methods, independent_methods, large_methods, yumic_methods):
            result.update(part())
        return result
    finally:
        os.chdir(here)
