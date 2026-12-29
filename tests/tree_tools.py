"""The command line tools built from this tree with the bootstrap seed (shared by the tests that need a real `yumiscript`):

    seed -> compiler (stage) -> yumic, yumiscript-vm, yumiscript-ypm, yumiscript-edit, yumiscript-sim, yumiscript, the helpers; the templates are copied next to them.

`build_tools(folder)` returns the folder with the tools; `folder/yumiscript` is the command line.
"""
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))


def build_tools(base):
    base = Path(base)
    tools = base / "tools"
    (tools / "helpers").mkdir(parents=True)
    stage = base / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", tools / "yumic")
    for name, source in (("yumiscript-vm", "vm/yumiscript_vm.yus"), ("yumiscript-ypm", "ypm/main.yus"), ("yumiscript-edit", "cli/edit.yus"), ("yumiscript-sim", "cli/sim.yus"), ("yumiscript", "cli/yumiscript.yus")):
        build(stage, ROOT / "selfhost" / source, tools / name)
    for helper in ("yhp_sqlite", "yhp_tls", "yhp_tlsd"):
        build(stage, ROOT / "selfhost" / "helpers" / (helper + ".yus"), tools / "helpers" / helper.replace("_", "-"))
    shutil.copytree(ROOT / "yumiscript_core" / "templates", tools / "templates")
    return tools
