#!/usr/bin/env python3
"""Record the oracle values of tests/test_release_wheel.py for its YumiScript port tests/g2_programs/test_release_wheel_native.yus (devtools: needed only to TAKE a recording). G.3.

usage: record_wheel_oracle.py        (writes tests/manifests/snippets/wheel_oracle.json)

The Python methods read the expected wheel with Python's own tools: the members that setuptools would pack (tomllib + glob over pyproject.toml, expected_members() of the test
module itself), the [project] fields of pyproject.toml, the PEP 440 spelling of the version.  Those values are written here; the YumiScript test builds the wheel with the
NATIVE release tool, reads it with the YumiScript ZIP reader and compares every member, RECORD row (its own SHA-256, not the tool's check), field and refusal with them.
"""
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import test_release_wheel as t  # noqa: E402


def main():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    data = {"schema": 1, "version": t.VERSION, "wheel_version": t.WHEEL_VERSION, "name": t.NAME, "dist": t.DIST, "members": t.expected_members(),
            "project": {"name": project["name"], "description": project["description"], "requires-python": project["requires-python"]},
            "extras": sorted(project["optional-dependencies"]), "requires_dist": sum(len(v) for v in project["optional-dependencies"].values())}
    out = ROOT / "tests/manifests/snippets/wheel_oracle.json"
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("wrote", out, len(data["members"]), "members")
    return 0


if __name__ == "__main__":
    sys.exit(main())
