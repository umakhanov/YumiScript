"""Corpus survey: compile every file of the frozen list tests/apps/corpus_181.txt (the 181 files of examples/**, tests/**, ecosystem/** that stage G phase 4
listed) with the native compiler built from THIS tree (profile v3) and report built / refused with the first line of each refusal.
Files of the list that no longer exist are reported as REMOVED (they are neither built nor refused).  The same for every other .yus file of examples/, tests/,
ecosystem/ that is not on the list (NEW).  Usage:  python3 tests/apps/corpus_survey.py [--new] [--json OUT]
Exit status 0 always: this is a measurement, tests/apps/test_corpus.py pins the expected result."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import appsupport as A


def survey(files):
    compiler = A.tree_compiler()
    if compiler is None:
        raise SystemExit("no compiler could be built from this tree (bootstrap/yumic-seed missing?)")
    built, refused, removed = [], {}, []
    out = Path(tempfile.mkdtemp(prefix="corpus_")) / "out.elf"
    for f in files:
        if not (A.ROOT / f).is_file():
            removed.append(f)
            continue
        r = subprocess.run([str(compiler), "build", f, "-o", str(out), "--profile=v3"], capture_output=True, text=True, cwd=A.ROOT, timeout=600)
        if r.returncode == 0:
            built.append(f)
        else:
            first = (r.stderr or r.stdout).strip().splitlines()
            refused[f] = (first[0] if first else "exit %d" % r.returncode)[:240]
    return built, refused, removed


def listed():
    return [l.strip() for l in (A.ROOT / "tests/apps/corpus_181.txt").read_text().splitlines() if l.strip()]


def current_tree():
    out = []
    for top in ("examples", "tests", "ecosystem"):
        for p in sorted((A.ROOT / top).rglob("*.yus")):
            out.append(str(p.relative_to(A.ROOT)))
    return out


if __name__ == "__main__":
    files = listed()
    if "--new" in sys.argv:
        known = set(files)
        files = [f for f in current_tree() if f not in known]
    built, refused, removed = survey(files)
    print("files=%d built=%d refused=%d removed=%d" % (len(files), len(built), len(refused), len(removed)))
    for f, why in refused.items():
        print("REFUSED %s: %s" % (f, why))
    for f in removed:
        print("REMOVED %s" % f)
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps({"built": built, "refused": refused, "removed": removed}, indent=1))
