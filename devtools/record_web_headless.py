#!/usr/bin/env python3
"""record_web_headless.py: records ONCE what the reference interpreter prints for the programs of tests/test_web_headless.py (tests/manifests/web_headless.json: source and stdout of every program);
tests/g2_programs/test_net5_web_headless.yus compiles each program to a page with the NATIVE `yumiscript compile --web` and checks the text a real headless Chromium shows against it.
Run: cd tests && PYTHONPATH=..:. python3 ../devtools/record_web_headless.py"""
import json, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import test_web_headless as t
out = {}
tmp = Path(tempfile.mkdtemp())
for name, source in t.PROGRAMS.items():
    p = tmp / (name + ".yus")
    p.write_text(source)
    ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(p)], capture_output=True, text=True, timeout=120)
    assert ref.returncode == 0, ref.stderr
    out[name] = {"source": source, "stdout": ref.stdout}
(ROOT / "tests/manifests/web_headless.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
print({k: len(v["stdout"]) for k, v in out.items()})
