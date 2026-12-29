#!/usr/bin/env python3
"""Record, once, what the Python reference answers for the cases of test methods whose YumiScript port runs only the native product (devtools: needed only to TAKE a recording).

usage: record_reference_outputs.py native_system      -> tests/manifests/reference_outputs/native_system.json
       record_reference_outputs.py language_gaps      -> tests/manifests/reference_outputs/language_gaps.json (the PROGRAMS of tests/test_language_gaps.py on the
                                                         reference, AST == VM; tests/g2_programs/test_tools_language_gaps.yus runs them on the native `yumiscript run`)

native_system: the `pair()` cases of tests/test_native_system.py that the native replay could not hold (write_text / write_bytes cases, the 8 MiB limit, GC stress).  For every
case the reference (`python3 yumiscript.py run PROBE -- ARGS`, CPython 3.13) runs in a fresh directory prepared by prepare() of the test; recorded: the normalised standard output, the
exit status, the first line of the normalised standard error and the snapshot of the directory afterwards (path -> kind, permission bits, size and sha256 of the content, or the
target of a link).  tests/g2_programs/test_tools_native_system.yus runs the native probe (built by the YumiScript compiler) on the same cases and compares with these answers.
The normalisation: tmpXXXXXXXX, the working directory as <DIR>, the repository as <ROOT> (the positions are kept); the 8 MiB files live in a directory shown as <BIG>.
"""
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
OUT = ROOT / "tests" / "manifests" / "reference_outputs"


def snapshot(root):
    result = {}
    root = Path(root)
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            result[rel] = ["link", os.readlink(path)]
        elif stat.S_ISDIR(mode):
            result[rel] = ["dir", stat.S_IMODE(mode)]
        else:
            data = path.read_bytes()
            result[rel] = ["file", stat.S_IMODE(mode), len(data), hashlib.sha256(data).hexdigest()]
    return result


def native_system():
    import test_native_system as t
    big = Path(tempfile.mkdtemp(prefix="nsys_big_"))
    mib8 = t.MIB8
    (big / "exact.txt").write_bytes(b"a" * mib8)
    (big / "over.txt").write_bytes(b"a" * (mib8 + 1))
    (big / "exact.bin").write_bytes(bytes(range(256)) * (mib8 // 256))
    (big / "over.bin").write_bytes(b"\x01" * (mib8 + 1))
    (big / "multibyte.txt").write_bytes("é".encode() * (mib8 // 2))
    cases = []

    def case(method, name, args, env=None, setup=True):
        base = Path(tempfile.mkdtemp(prefix="nsys_"))
        d = base / "r"
        d.mkdir()
        if setup:
            t.prepare(d)
        done = t.run_reference(t.PROBES / (name + ".yus"), args, env, d)
        # the reference's positions ("FILE:LINE:COL: ") are kept, with the repository written <ROOT>: the native probe gives the same texts
        norm = lambda text: t.TEMP_NAME.sub("tmpXXXXXXXX", text.replace(str(ROOT.resolve()), "<ROOT>").replace(str(d), "<DIR>")).replace(str(big), "<BIG>")
        cases.append({"method": method, "probe": name, "args": [a.replace(str(big), "<BIG>") for a in args], "env": env or {}, "setup": setup,
                      "out": norm(done.stdout), "code": done.returncode, "err1": t.first_line(norm(done.stderr)), "files": snapshot(d)})
        shutil.rmtree(base, True)

    w = "test_write_text_cases_match_the_reference"
    first = ["new.txt", "empty.txt", "small.txt", "./sub//n.txt", "sub/../up.txt", "日本😀 new.txt", "new\nline2.txt", "nodir/f.txt",
             "sub", "sub/", "small.txt/", "", ".", "small.txt/x", "readonly.txt", "/proc/nonexistent-dir/f", "a" * 300, "x" * 200,
             "it's.txt", "nodir/it's.txt", "//", "/", "executable.sh"]
    case(w, "files_probe", ["write_text", "hello\n日本語", *first])
    case(w, "files_probe", ["write_text", "", "empty-new.txt", "small.txt", "link.txt"])
    case(w, "files_probe", ["write_text", "through links", "link.txt", "dangling", "loop"])
    w = "test_write_bytes_cases_match_the_reference"
    case(w, "files_probe", ["write_bytes", "0,1,2,127,128,254,255", "out.bin", "small.txt", "nodir/f.bin", "sub", "bytes.bin", "日本.bin"])
    case(w, "files_probe", ["write_bytes", "", "empty.bin", "small.txt"])
    w = "test_size_limit_of_8_mib"
    for name in ("exact.txt", "over.txt", "multibyte.txt"):
        case(w, "files_probe", ["size_text", str(big / name)], setup=False)
    for name in ("exact.bin", "over.bin"):
        case(w, "files_probe", ["size_bytes", str(big / name)], setup=False)
    w = "test_file_cli_and_environment_results_do_not_change_under_gc_stress"
    for stress in ("1", "3"):
        env = {"YUMI_GC_STRESS": stress, "PROBE_SET": "value 日本"}
        case(w, "files_probe", ["read_text", "small.txt", "nonutf8.bin", "missing", "sub", "日本😀.txt", "bytes.bin"], env)
        case(w, "files_probe", ["read_bytes", "bytes.bin", "small.txt"], env)
        case(w, "files_probe", ["write_text", "hello\n日本語", "n.txt", "nodir/x", "sub", "small.txt"], env)
        case(w, "files_probe", ["write_bytes", "0,1,2,255", "n.bin", "nodir/x"], env)
        case(w, "cli_probe", ["--a=1", "b c", "日本", "PROBE_SET", "--z", "--", "--q"], env, setup=False)
    shutil.rmtree(big, True)
    return {"source": "tests/test_native_system.py", "reference": "python3 yumiscript.py run (CPython %d.%d)" % sys.version_info[:2], "cases": cases}


def language_gaps():
    """PROGRAMS of tests/test_language_gaps.py on the reference, AST evaluator and bytecode VM (they must agree, as the test asserts); out / err / status with the test's
    normalisation (the program's path as FILE, the random temporary name as /nothing/TMP)"""
    import test_language_gaps as t
    base = Path(tempfile.mkdtemp(prefix="lgaps_"))
    cases = []
    for name, text in t.PROGRAMS.items():
        path = base / (name + ".yus")
        path.write_text(text + "\n", encoding="utf-8")
        norm = lambda r: list(_lg_norm(r, path))
        ast, vm = norm(t.py(path)), norm(t.py(path, vm=True))
        assert ast == vm, (name, ast, vm)
        cases.append({"name": name, "text": text, "out": ast[0], "err": ast[1], "code": ast[2]})
    shutil.rmtree(base, True)
    return {"source": "tests/test_language_gaps.py", "reference": "python3 yumiscript.py run and run --vm (CPython %d.%d)" % sys.version_info[:2], "cases": cases}


def _lg_norm(result, path):
    import re
    out, err, code = result
    err = re.sub(r"/nothing/tmp[a-z0-9_]{8}", "/nothing/TMP", err)
    return out.replace(str(path), "FILE"), err.replace(str(path), "FILE"), code


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for what in sys.argv[1:]:
        data = globals()[what]()
        (OUT / (what + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print("wrote", OUT / (what + ".json"), len(data["cases"]), "cases")


if __name__ == "__main__":
    main()
