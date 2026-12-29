#!/usr/bin/env python3
"""The tools and helpers of a tree, built by its own bootstrap/yumic-seed:  tools.py TREE OUTPUT_DIRECTORY   (for compare.py)"""
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS = {"yumic": "yumic.yus", "yumiscript": "cli/yumiscript.yus", "yumiscript-vm": "vm/yumiscript_vm.yus", "yumiscript-edit": "cli/edit.yus", "yumiscript-ypm": "ypm/main.yus",
         "yumiscript-sim": "cli/sim.yus", "helpers/yhp-sqlite": "helpers/yhp_sqlite.yus", "helpers/yhp-sqlite-lib": "helpers/yhp_sqlite_lib.yus", "helpers/yhp-tls": "helpers/yhp_tls.yus",
         "helpers/yhp-tlsd": "helpers/yhp_tlsd.yus", "helpers/yhp-sign": "helpers/yhp_sign.yus"}
tree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
(out / "helpers").mkdir(parents=True, exist_ok=True)
for name, source in TOOLS.items():
    subprocess.run(["nice", "-n", "10", str(tree / "bootstrap" / "yumic-seed"), "build", str(tree / "selfhost" / source), "-o", str(out / name), "--profile=v3"],
                   check=True, stdout=subprocess.PIPE, cwd=tree)
shutil.copytree(tree / "yumiscript_core" / "templates", out / "templates", dirs_exist_ok=True)
print("built", ", ".join(TOOLS))
