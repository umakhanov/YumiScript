#!/usr/bin/env python3
"""Record the Python reference's answer for the ports of tests/test_release_repro.py (devtools: needed only to TAKE a recording, never shipped). G.3.

usage: record_release_repro.py [COMMIT]     (default: the commit named in tests/manifests/snippets/release_repro.json, or HEAD)

`git archive COMMIT` is extracted twice (umask 022 and 077, like Reproducible.test_git_archive_extracted_twice_gives_identical_archives); in each tree the Python reference
scripts/release.py (through tests/release_support.python_zip, the helper of the Python test) writes the reference ZIP; both must be byte-identical (the Python method's own
determinism check), every member must be DEFLATED (AgainstPython), and the members are written again STORED with the same ZipInfo fields (the Python test's
restored_stored).  Written to tests/manifests/snippets/release_repro.json: the commit, the sha-256 and size of the restored STORED ZIP, the size of the deflated reference
its member count and, per member of the reference, [name, CRC-32, size, date_time, create_system] (for the DEFLATED ZIP port of
tests/test_native_zip_deflate.py DeflatedZip.test_same_members_order_crc_sizes_modes_and_times_as_the_reference_zip).  The YumiScript port (tests/g2_programs/test_release_repro_ports.yus) extracts the same commit, runs the NATIVE release tool and compares bytes.
The recording depends only on the commit (fixed) and on scripts/release.py / the release tool's rules: record again when those change.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from release_support import python_zip  # noqa: E402
from test_release_repro import restored_stored  # noqa: E402

OUT = ROOT / "tests" / "manifests" / "snippets" / "release_repro.json"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main(argv):
    commit = argv[1] if len(argv) > 1 else (json.loads(OUT.read_text())["commit"] if OUT.exists() else "HEAD")
    commit = subprocess.run(["git", "rev-parse", commit], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    archive = subprocess.run(["git", "archive", commit], cwd=ROOT, capture_output=True, check=True).stdout
    with tempfile.TemporaryDirectory(prefix="rec-repro-") as tmp:
        base = Path(tmp)
        refs = []
        for number, umask in enumerate((0o022, 0o077)):
            tree = base / ("tree%d" % number)
            tree.mkdir()
            subprocess.run(["tar", "-x", "--no-same-permissions", "-C", str(tree)], input=archive, check=True, preexec_fn=lambda m=umask: os.umask(m))
            out = base / ("out%d" % number)
            out.mkdir()
            ref = base / ("ref%d.zip" % number)
            python_zip(tree, ref, cwd=out)
            refs.append(ref)
        assert sha(refs[0]) == sha(refs[1]), "scripts/release.py is not deterministic on this host"
        with zipfile.ZipFile(refs[0]) as r:
            infos = r.infolist()
            assert all(i.compress_type == zipfile.ZIP_DEFLATED for i in infos)
        restored = base / "restored.zip"
        restored_stored(refs[0], restored)
        data = {"schema": 1, "commit": commit, "restored_sha256": sha(restored), "restored_size": restored.stat().st_size,
                "reference_size": refs[0].stat().st_size, "members": len(infos),
                "reference_members": [[i.filename, i.CRC, i.file_size, list(i.date_time), i.create_system] for i in infos]}
    OUT.write_text(json.dumps(data) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in data.items() if k != "reference_members"}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
