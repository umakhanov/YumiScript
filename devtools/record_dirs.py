#!/usr/bin/env python3
"""Records, once, tests/manifests/analyzer_dirs.json: the answer of the reference oracle yumiscript_core.fsprobe (is_dir, is_file; ERR when it raises)
for every path of the tree tests/g2_programs/dirs_tree.sh makes, probed as an unprivileged user (as tests/test_analyzer_dirs.py does)."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
RELATIVE = ["file", "dir", "flink", "dlink", "deeplink", "selfdir", "dangling", "loop1", "noperm", "with space", "été", ".hidden", "nothing",
            ".", "..", "dir/..", "dir/../dir", "sub/deep/", "file/", "file/.", "flink/", "dir/inner/", "dir/inner", "dlink/", "deeplink/", "selfdir/",
            "selfdir/dir", "noperm/x", "noperm/", "a" * 300, "dir//", "dir/.", "./dir"]
ORACLE = ("import sys\nsys.path.insert(0, %r)\nfrom yumiscript_core import fsprobe\nfor p in sys.argv[1:]:\n"
          "    try: print(str(fsprobe.is_dir(p)).lower(), str(fsprobe.is_file(p)).lower())\n    except Exception: print('ERR')\n") % str(ROOT)
def unprivileged():
    if os.getuid() == 0:
        os.setgid(65534); os.setuid(65534)
with tempfile.TemporaryDirectory(prefix="yumiscript-dirs-") as base:
    os.chmod(base, 0o755)
    tree = Path(base) / "tree"
    subprocess.run(["sh", str(ROOT / "tests/g2_programs/dirs_tree.sh"), str(tree)], check=True)
    rel = RELATIVE + ["@/", "@/tmp/", "@/nonexistent/"]
    paths = [p[1:] if p.startswith("@") else str(tree) + "/" + p for p in rel]
    out = subprocess.run([sys.executable, "-c", ORACLE] + paths, capture_output=True, text=True, preexec_fn=unprivileged).stdout.splitlines()
    assert len(out) == len(paths)
    doc = {"paths": rel, "answers": out}
    subprocess.run(["chmod", "755", str(tree / "noperm")])
(ROOT / "tests/manifests/analyzer_dirs.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
print(len(out), "answers", sum(1 for a in out if a == "ERR"), "ERR")
