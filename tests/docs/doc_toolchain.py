"""The three files that the installation page tells the reader to download, made from this tree (for test_tutorial_webapp.py):

    yumic-linux-x86_64   the compiler, built by the bootstrap seed (or $YUMIC when given: then it only builds the command line)
    yumiscript-linux-x86_64    the command line, built by that compiler
    YumiScript-<version>.zip   the sources: the folders that `dist` reads (selfhost, ecosystem, editors, yumiscript_core/templates), under `yumiscript/` like the release archive

and a folder with a stand-in `unzip` (made with Python's zipfile) when the machine has none: the page says `unzip`, the test runs the same line.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
VERSION = None
_CACHE = {}

SOURCE_DIRS = ("selfhost", "ecosystem", "editors", "yumiscript_core/templates")
SKIP_NAMES = {"__pycache__", ".git"}


def version():
    for line in (ROOT / "yumiscript_core" / "version.py").read_text().splitlines():
        if line.startswith("VERSION"):
            return line.split('"')[1]
    raise RuntimeError("no VERSION in yumiscript_core/version.py")


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT, timeout=900)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout[-1500:], r.stderr[-1500:]))


def downloads():
    """(folder with the three files, folder with the stand-in unzip or None); built once per process"""
    if "d" in _CACHE:
        return _CACHE["d"]
    base = Path(os.environ.get("YUMI_DOCS_DOWNLOADS") or tempfile.mkdtemp(prefix="docs-downloads-"))
    base.mkdir(parents=True, exist_ok=True)
    out = base / "files"
    if not (out / "yumiscript-linux-x86_64").exists():
        out.mkdir(parents=True, exist_ok=True)
        seed = ROOT / "bootstrap" / "yumic-seed"
        given = os.environ.get("YUMIC")
        stage = Path(given) if given else base / "stage-yumic"
        if not given:
            build(seed, ROOT / "selfhost" / "yumic.yus", stage)
        shutil.copy2(stage, out / "yumic-linux-x86_64")
        build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", out / "yumiscript-linux-x86_64")
    if not list(out.glob("YumiScript-*.zip")):
        with zipfile.ZipFile(out / ("YumiScript-%s.zip" % version()), "w", zipfile.ZIP_DEFLATED) as z:
            for d in SOURCE_DIRS:
                for p in sorted((ROOT / d).rglob("*")):
                    if p.is_file() and not (set(p.relative_to(ROOT).parts) & SKIP_NAMES):
                        z.write(p, "yumiscript/" + str(p.relative_to(ROOT)))
    shim = None
    if shutil.which("unzip", path="/usr/bin:/bin") is None:
        shim = base / "shim"
        shim.mkdir(exist_ok=True)
        (shim / "unzip").write_text(
            "#!/usr/bin/env python3\n"
            "# stand-in for unzip (this machine has none): unzip [-q] ARCHIVE [-d DIRECTORY]\n"
            "import sys, zipfile\n"
            "args = [a for a in sys.argv[1:] if a != '-q']\n"
            "target = '.'\n"
            "if '-d' in args:\n"
            "    k = args.index('-d'); target = args[k + 1]; del args[k:k + 2]\n"
            "zipfile.ZipFile(args[0]).extractall(target)\n")
        (shim / "unzip").chmod(0o755)
    _CACHE["d"] = (out, shim)
    return _CACHE["d"]


def archive():
    """a folder with the archive for Linux, the one download of the pages for beginners, made from this tree ($YUMI_RELEASE: the files of a release instead); built once per process"""
    if os.environ.get("YUMI_RELEASE"):
        return Path(os.environ["YUMI_RELEASE"])
    if "archive" not in _CACHE:
        files, _ = downloads()
        out = files.parent / "archive"
        out.mkdir(exist_ok=True)
        name = out / ("yumiscript-%s-linux-x86_64.tar.gz" % version())
        if not name.exists():
            tools = files.parent / "release-tools"
            tools.mkdir(exist_ok=True)
            compiler = files / "yumic-linux-x86_64"
            for tool in ("release", "build"):
                build(compiler, ROOT / "selfhost" / "build" / (tool + ".yus"), tools / tool)
            for command in ([files / "yumiscript-linux-x86_64", "dist", ROOT, "-o", tools / "dist"],
                            [tools / "release", "archive", version(), "--dist", tools / "dist", "--root", ROOT, "--build", tools / "build", "-o", name]):
                r = subprocess.run([str(c) for c in command], capture_output=True, text=True, env={**os.environ, "YUMI_YUMIC": str(compiler)}, timeout=900)
                if r.returncode:
                    raise RuntimeError("the archive was not made:\n%s%s" % (r.stdout[-1500:], r.stderr[-1500:]))
        _CACHE["archive"] = out
    return _CACHE["archive"]
