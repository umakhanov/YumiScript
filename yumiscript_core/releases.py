"""Local application snapshots with an atomic selection and separate data."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from .frontend import Parser
from .ypm import (atomic, checked_source, core, decode, directory, locked, manifest,
                  manifest_text, project_archive, read_bytes, require, root_of, sha, DIGEST,
                  check_tree, install_snapshot, load_lock, locked_packages, MAX_BYTES, packed)
from . import fsprobe


def selection(base):
    path = base / "selection.json"
    if not fsprobe.exists(path) and not fsprobe.is_symlink(path):
        return None
    status = json.loads(read_bytes(path, 4096))
    require(isinstance(status, dict) and set(status) == {"current", "previous"},
            "invalid deployment selection")
    require(all(v is None or isinstance(v, str) and DIGEST.fullmatch(v)
                for v in status.values()) and status["current"] is not None,
            "invalid deployment release ID")
    return status


def locate(base, revision):
    require(revision and DIGEST.fullmatch(revision), "no previous release")
    root = base / "releases" / revision
    require(not fsprobe.is_symlink(root.parent) and not fsprobe.is_symlink(root) and fsprobe.is_dir(root),
            "release directory missing or invalid")
    return root


def dependency_bundle(project, info):
    if not info["dependencies"]:
        return None, {}
    lock = load_lock(project)
    require(lock["manifest"] == sha(packed(core(info))), "manifest changed; run update")
    state = project / ".yumiscript"
    cache = state / "cache"
    require(fsprobe.is_dir(state) and fsprobe.is_dir(cache) and not fsprobe.is_symlink(state) and not fsprobe.is_symlink(cache),
            "run yumiscript install before deployment")
    # Use only already pinned and locally cached artifacts. The sentinel
    # registry path is unreachable when all validated cache entries exist.
    for row in lock["packages"].values():
        file = cache / (row["sha256"] + ".ypkg")
        require(fsprobe.is_file(file) and not fsprobe.is_symlink(file), "run yumiscript install to restore the package cache")
    cached = locked_packages(project, state, state / "no-registry", info, lock)
    return lock, cached


TAKEN = ("locales", "migrations", "public", "static", "templates")
BIG = 20 * 1024 * 1024
SECRET = re.compile(r"\.(sqlite|sqlite3|db)(-wal|-shm|-journal)?$|\.(key|pem)$")


def asked_for(info):
    """[deploy] take = "fonts, public/film.mp4" of yumiscript.toml"""
    asked = []
    for one in info.get("deploy", {}).get("take", "").split(","):
        one = one.strip().rstrip("/")
        if one:
            require("\\" not in one and all(p and not p.startswith(".") for p in one.split("/")),
                    f"[deploy] take in yumiscript.toml: expected a folder or a file of the project, not {json.dumps(one, ensure_ascii=False)}")
            asked.append(one)
    return asked


def beside(project, info):
    """what goes with the program besides src: ([(path, sha256)], the names of what was taken, the names of what was not)"""
    asked, found, taken, left = asked_for(info), {}, [], []

    def visit(short, named):
        path = project / short
        named = named or short in asked
        if fsprobe.is_dir(path) and not fsprobe.is_symlink(path):
            if path.name in ("data", "node_modules", "uploads") and short not in asked:
                left.append(short + "/")
                return
            for name in sorted(p.name for p in path.iterdir()):
                if not name.startswith("."):
                    visit(short + "/" + name, named)
            return
        require(fsprobe.is_file(path) and not fsprobe.is_symlink(path), "not an ordinary file: " + short)
        size = path.stat().st_size
        if SECRET.search(path.name):
            require(short not in asked, "a database or a key does not go into a release: " + short)
            left.append(short)
        elif size > BIG and not named:
            left.append(f"{short} ({size // 1048576} MB)")
        else:
            found[short] = hashlib.sha256(path.read_bytes()).hexdigest()

    for one in asked:
        folder = project
        for part in one.split("/"):
            folder = folder / part
            require(not fsprobe.is_symlink(folder), "not an ordinary file: " + one)
        require(fsprobe.exists(folder), "[deploy] take in yumiscript.toml: there is no " + one)
    for name in sorted(p.name for p in project.iterdir() if fsprobe.is_dir(p) and not fsprobe.is_symlink(p)):
        if name in TAKEN:
            taken.append(name)
            visit(name, False)
        elif name not in ("src", "tests", "build") and not name.startswith(".") and not any(a == name or a.startswith(name + "/") for a in asked):
            left.append(name + "/")
    for one in asked:
        if one not in taken:
            taken.append(one)
            visit(one, True)
    left = [one for one in left if one.rstrip("/") not in asked]
    require(len(found) <= 5000, "more than 5000 files beside src")
    return sorted(found.items()), taken, left


def report(count, taken, left):
    """what `yumiscript deploy` says about it"""
    lines = []
    if count:
        lines.append(f"Goes with the program: {', '.join(taken)} ({count} {'file' if count == 1 else 'files'})")
    if left:
        more = f" and {len(left) - 8} more" if len(left) > 8 else ""
        lines.append(f"Not taken: {', '.join(left[:8])}{more}")
        lines.append('If the program needs one of them, write in yumiscript.toml:  [deploy]  and on the next line  take = "NAME, NAME"')
    return "".join(line + "\n" for line in lines)


def held_beside(root):
    """every file of a snapshot that is not the package itself: [(path, sha256)]"""
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in names + [d for d in dirs if fsprobe.is_symlink(Path(folder) / d)]:
            path = Path(folder) / name
            short = path.relative_to(root).as_posix()
            if name.startswith(".") or short in ("yumiscript.toml", "yumiscript.lock") or short.startswith("src/") and short.endswith(".yus"):
                continue
            require(fsprobe.is_file(path) and not fsprobe.is_symlink(path), "release snapshot was modified")
            found.append((short, hashlib.sha256(path.read_bytes()).hexdigest()))
    return sorted(found)


def digest_of(raw, lock, more=()):
    whole = raw if lock is None else raw + b"\0" + packed(lock)
    if more:
        whole += b"\0files" + "".join(f"\n{digest} {name}" for name, digest in more).encode()
    return sha(whole)


def verify_snapshot(root, revision):
    raw = project_archive(root)
    info = decode(raw)
    lock, packages = dependency_bundle(root, manifest(root))
    require(digest_of(raw, lock, held_beside(root)) == revision, "release snapshot was modified")
    if packages:
        store = root / ".yumiscript" / "packages"
        require(not fsprobe.is_symlink(store), "invalid package store")
        for payload, package, _ in packages.values():
            check_tree(store / sha(payload), package["files"])
    return checked_source(root, info["package"]["entry"])


def release_entry(base):
    base = Path(base).resolve()
    selected = selection(base)
    require(selected, "no application deployed")
    root = locate(base, selected["current"])
    return verify_snapshot(root, selected["current"])


def deploy(base, cwd):
    base = Path(base).resolve()
    project = root_of(cwd).resolve()
    require(not base.is_relative_to(project) and not project.is_relative_to(base),
            "deployment directory and working project must be separate")
    raw = project_archive(project)
    info = decode(raw)
    lock, packages = dependency_bundle(project, manifest(project))
    require(lock is None or lock["manifest"] == sha(packed({
        "package": info["package"], "dependencies": info["dependencies"]
    })), "manifest changed during deployment")
    require(sum(len(payload) for payload, _, _ in packages.values()) <= 8 * MAX_BYTES,
            "deployment package bundle too large")
    for name, content in info["files"].items():
        Parser(content, str(project / name)).program()
    more, taken, left = beside(project, manifest(project))
    revision = digest_of(raw, lock, more)
    base.mkdir(parents=True, exist_ok=True)
    with locked(base):
        store = directory(base, "releases")
        selected = selection(base)
        target = store / revision
        if fsprobe.exists(target) or fsprobe.is_symlink(target):
            verify_snapshot(locate(base, revision), revision)
        else:
            with tempfile.TemporaryDirectory(dir=store) as tmp:
                stage = Path(tmp) / "snapshot"
                stage.mkdir()
                for name, content in info["files"].items():
                    path = stage / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content.encode("utf-8"))
                (stage / "yumiscript.toml").write_bytes(manifest_text(info).encode("utf-8"))
                for name, _ in more:
                    (stage / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(project / name, stage / name)
                if lock is not None:
                    (stage / "yumiscript.lock").write_bytes(packed(lock) + b"\n")
                    state = directory(stage, ".yumiscript")
                    for payload, package, _ in packages.values():
                        install_snapshot(state, payload, package, sha(payload))
                stage.rename(target)
        current = selected["current"] if selected else None
        if current != revision:
            atomic(base / "selection.json", json.dumps({"current": revision, "previous": current}).encode())
    return revision, report(len(more), taken, left)


def rollback(base):
    base = Path(base).resolve()
    require(fsprobe.is_dir(base), "deployment directory missing")
    with locked(base):
        selected = selection(base)
        previous = selected["previous"] if selected else None
        root = locate(base, previous)
        verify_snapshot(root, previous)
        atomic(base / "selection.json", json.dumps({
            "current": previous, "previous": selected["current"]
        }).encode())
    return previous
