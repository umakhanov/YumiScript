"""Time of check, build and tests of examples/large, the best of three (docs/stages/s_large.md).

    YUMI_BIN=DIRECTORY python3 devtools/large/measure.py        DIRECTORY: made by `yumiscript dist` (it has helpers/)
"""
import os
import resource
import subprocess
import tempfile
import time
from pathlib import Path

LARGE = Path(__file__).resolve().parents[2] / "examples" / "large"
TOOLS = Path(os.environ["YUMI_BIN"]).resolve()


def best(name, *commands):
    times = []
    for _ in range(3):
        start = time.monotonic()
        for command in commands:
            subprocess.run([str(c) for c in command], cwd=LARGE, env=ENV, capture_output=True, check=True)
        times.append(time.monotonic() - start)
    print(f"{min(times):7.2f} s  {name}", flush=True)


with tempfile.TemporaryDirectory() as work:
    ENV = dict(os.environ, TMPDIR=work, YUMI_HELPER_DIR=str(TOOLS / "helpers"))
    program, yumic = Path(work) / "program", TOOLS / "yumic"
    print("load", os.getloadavg()[0])
    best("check of every file", *[[yumic, "check", f] for f in sorted(LARGE.rglob("*.yus"))])
    for source in ["src/main.yus", "src/cli.yus"] + sorted(str(t.relative_to(LARGE)) for t in (LARGE / "tests").glob("test_*.yus")):
        best("build " + source, [yumic, "build", source, "-o", program, "--profile=v3"])
        if source.startswith("tests/"):
            best("run " + source, [program])
    print("largest memory of a build or a test, MB:", resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024)
