#!/usr/bin/env python3
"""record_build_tools.py: the oracle table of tests/test_build_tools_yumiscript.py (ReleaseTests inventory / package / zip, BootstrapTests Python harness).
Writes tests/manifests/snippets/build_tools.json, read by tests/g2_programs/test_net4_build_tools_ports.yus (no Python at test time).

 release : a fixed tree (FIXTURE below: names that match and miss the patterns of scripts/release.py, excluded internal files, a non-ASCII name, names that sort differently as text
           and as pathlib components, an empty file, the seed with mode 0755; the content of entry i is PATTERN(i, size), the same function is in the YumiScript test) is given to the
           Python script scripts/release.py (its ROOT pointed at the fixture); recorded: the inventory (python_inventory: pathlib order, excluded files left out) and, for every member of
           the ZIP the script writes, name, size, CRC-32, SHA-256, time stamp, create_system, external_attr and UTF-8 flag, in archive order.
 bootstrap: the verdict of the Python harness (`scripts/native_bootstrap.py --quick`, report given with --python-report FILE): "ALL CHECKS PASSED", the hash of the fixed point, and
           the PASS lines (by the start of their names) the test of the YumiScript harness compares.
Run: python3 devtools/record_build_tools.py [--python-report REPORT.md]"""
import hashlib, json, re, sys, tempfile, zlib
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "manifests" / "snippets" / "build_tools.json"
FIXTURE = [
    ["README.md", 40], ["LICENSE", 300], ["yumiscript.py", 123], ["HANDOFF.md", 20], ["AGENTS.md", 21], ["TASKS.md", 22], ["COORDINATION.md", 9],
    ["docs/a.md", 2000], ["docs/history/old.md", 30], ["docs/history/deep/x.md", 31], ["docs/sub/b.md", 77], ["docs/äö-日.md", 60], ["docs/notes.txt", 5],
    ["selfhost/std/io.yus", 900], ["selfhost/std/zz.yus", 1], ["selfhost/a/c.yus", 5], ["selfhost/a-b/c.yus", 6], ["selfhost/a.b/c.yus", 7], ["selfhost/std.yus", 8],
    ["bootstrap/yumic-seed", 4097], ["bootstrap/notes", 12], ["scripts/release.py", 200], ["scripts/__pycache__/release.pyc", 50], ["tests/__pycache__/t.pyc", 51],
    ["tests/test_x.py", 300], ["reports/r.txt", 66], [".gitignore", 14], [".github/workflows/ci.yml", 99], ["unlisted/foo.txt", 10], ["empty/ignored.bin", 0],
    ["examples/hello/main.yus", 33], ["benchmarks/big.json", 150000], ["LICENSE.md", 0], ["empty.md", 0],
]


def pattern(i, size):
    unit = "%d-0123456789abcdef\n" % i
    return (unit * (size // len(unit) + 1))[:size].encode()


def release_table():
    sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT))
    import release
    tmp = Path(tempfile.mkdtemp(prefix="bt-rec-"))
    base = tmp / "tree"
    for i, (name, size) in enumerate(FIXTURE):
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(pattern(i, size))
    release.ROOT = base
    out = tmp / "ref.zip"
    release.build(out)
    members = []
    with ZipFile(out) as z:
        for info in z.infolist():
            data = z.read(info)
            members.append({"name": info.filename, "size": info.file_size, "crc": info.CRC, "sha256": hashlib.sha256(data).hexdigest(), "date_time": list(info.date_time),
                            "create_system": info.create_system, "external_attr": info.external_attr, "utf8_flag": bool(info.flag_bits & 0x800)})
    assert [m["name"] for m in members] == ["yumiscript/" + n for n in (m["name"][11:] for m in members)]
    inventory = [m["name"][len("yumiscript/"):] for m in members]
    excluded = release.EXCLUDED
    assert not any(release.excluded(n) for n in inventory)
    return {"fixture": FIXTURE, "inventory": inventory, "excluded": list(excluded), "zip_members": members}


def bootstrap_table(report):
    text = Path(report).read_text()
    assert "ALL CHECKS PASSED" in text
    m = re.search(r"\bs1 == s2 == s3  \(sha256 (\w+)\)", text)
    starts = ["embedded runtime bundle", "s1 = yumic built by s0", "s1 is byte-identical to s0", "native_main.yus: built by s0, by s1, and by itself", "`check --lint` on", "`build` of",
              "usage and file errors", "in a chroot holding only the compiler binary", "the ELF contains no trace"]
    # the first stage of this harness is built on the Rust VM and has no store of ready runtime code, so it compares s1 without its store; the tool in YumiScript starts from the seed
    here = {"s1 is byte-identical to s0": "s1 without its store is byte-identical to s0"}
    present = [s for s in starts if "- PASS  " + here.get(s, s) in text]
    assert present == starts, set(starts) - set(present)
    return {"verdict": "ALL CHECKS PASSED", "fixed_point_sha256_prefix": m.group(1), "pass_line_starts": starts}


if __name__ == "__main__":
    table = json.loads(OUT.read_text()) if OUT.exists() else {}
    table["release"] = release_table()
    if "--python-report" in sys.argv:
        table["bootstrap"] = bootstrap_table(sys.argv[sys.argv.index("--python-report") + 1])
    OUT.write_text(json.dumps(table, indent=1, ensure_ascii=True) + "\n")
    print("wrote", OUT, "inventory", len(table["release"]["inventory"]), "members")
