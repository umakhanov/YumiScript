"""YumiScript package manager. Projects and registry archives contain data only."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
from urllib import parse, request
from . import fsprobe

NAME = re.compile(r"[a-z][a-z0-9_]{0,62}\Z")
VERSION = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}\Z")
RESERVED = {"aux", "con", "prn", "nul", *(f"com{i}" for i in range(1, 10)),
            *(f"lpt{i}" for i in range(1, 10))}
MAX_BYTES = 256 * 1024 * 1024   # the sources of a project, a package on this computer
MAX_FETCHED = 8 * 1024 * 1024    # a package that a registry sends
MAX_FILES = 256
MAX_PACKAGES = 100
MAX_MANIFEST = 64 * 1024


class PackageError(ValueError):
    """Expected package input, integrity or dependency resolution failure."""


def require(condition, message):
    if not condition:
        raise PackageError(message)


def safe_name(name):
    require(isinstance(name, str) and NAME.fullmatch(name) and name not in RESERVED,
            f"invalid package name: {name!r}")
    return name


def version(value):
    match = VERSION.fullmatch(value) if isinstance(value, str) else None
    require(match, f"expected MAJOR.MINOR.PATCH, got {value!r}")
    return tuple(map(int, match.groups()))


def matches(spec, actual):
    actual = version(actual)
    if spec == "*":
        return True
    if spec.startswith("^"):
        lower = version(spec[1:])
        major, minor, patch = lower
        upper = ((major + 1, 0, 0) if major else
                 (0, minor + 1, 0) if minor else (0, 0, patch + 1))
        return lower <= actual < upper
    return actual == version(spec)


def source_name(name):
    require(isinstance(name, str) and len(name) <= 480, "invalid source filename")
    parts = name.split("/")
    require(2 <= len(parts) <= 16 and parts[0] == "src" and name.endswith(".yus")
            and all(PART.fullmatch(p) and not p.endswith(".")
                    and p.split(".")[0].lower() not in RESERVED for p in parts),
            f"invalid package source path: {name!r}")
    return name


def spec_ok(value):
    require(isinstance(value, str) and 0 < len(value) < 4096, "invalid dependency spec")
    if value.startswith("path:"):
        require(len(value) > 5 and not any(ord(ch) < 32 for ch in value), "invalid local path")
    else:
        matches(value, "0.0.0")


def normalize(package, deps):
    require(isinstance(package, dict) and set(package) == {"name", "entry", "version"},
            "expected package name, version and entry")
    safe_name(package["name"])
    version(package["version"])
    source_name(package["entry"])
    require(isinstance(deps, dict) and len(deps) <= MAX_PACKAGES, "invalid dependencies")
    for name, spec in deps.items():
        safe_name(name)
        spec_ok(spec)
    return {"package": package, "dependencies": deps}


def read_bytes(path, limit=MAX_BYTES):
    require(not fsprobe.is_symlink(path) and fsprobe.is_file(path), f"expected regular file: {path}")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, f"file too large: {path}")
    return data


# The manifest deliberately uses only two TOML string tables. Parsing this
# subset identically on 3.10+ avoids a bootstrap dependency on a TOML module.
ASSIGN = re.compile(r'''([A-Za-z_][A-Za-z_0-9]*)\s*=\s*("(?:[^"\\]|\\.)*"|'[^']*')\s*(?:#.*)?\Z''')


def parse_manifest(data):
    section = None
    result = {}
    for number, line in enumerate(data.decode("utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        header = re.fullmatch(r"\[(package|dependencies|deploy)\]\s*(?:#.*)?", line)
        if header:
            section = header[1]
            require(section not in result, f"duplicate section on line {number}")
            result[section] = {}
            continue
        assign = ASSIGN.fullmatch(line)
        require(section and assign, f"unsupported manifest syntax on line {number}")
        key, raw = assign.groups()
        require(key not in result[section], f"duplicate key on line {number}")
        result[section][key] = json.loads(raw) if raw.startswith('"') else raw[1:-1]
    info = normalize(result.get("package"), result.get("dependencies", {}))
    if "deploy" in result:
        require(set(result["deploy"]) == {"take"}, 'expected take = "NAME, NAME" under [deploy]')
        info["deploy"] = result["deploy"]
    return info


def core(info):
    """what a package is: without [deploy], which only `yumiscript deploy` reads"""
    return {"package": info["package"], "dependencies": info["dependencies"]}


def manifest_text(info):
    lines = []
    for section in ("package", "dependencies", "deploy"):
        if section not in info:
            continue
        lines.append(f"[{section}]")
        lines.extend(f"{k} = {json.dumps(v, ensure_ascii=False)}"
                     for k, v in sorted(info[section].items()))
        lines.append("")
    return "\n".join(lines)


def packed(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def root_of(directory):
    directory = Path(directory).absolute()
    for path in (directory, *directory.parents):
        if fsprobe.is_file(path / "yumiscript.toml"):
            return path
    raise PackageError("yumiscript.toml not found")


def manifest(root):
    return parse_manifest(read_bytes(root / "yumiscript.toml", MAX_MANIFEST))


def project_entry(directory):
    project = root_of(directory)
    name = manifest(project)["package"]["entry"]
    return checked_source(project, name)


def checked_source(root, name):
    path = root
    for part in PurePosixPath(source_name(name)).parts:
        path = path / part
        require(not fsprobe.is_symlink(path), f"symlink prohibited: {path}")
    require(fsprobe.is_file(path), f"entry missing: {path}")
    return path


def project_archive(root):
    info = manifest(root)
    files = {}
    folded = set()
    size = 0
    base = root / "src"
    require(fsprobe.is_dir(base) and not fsprobe.is_symlink(base), "invalid src directory")
    for folder, dirs, names in os.walk(base):
        require(not any(fsprobe.is_symlink(Path(folder) / d) for d in dirs), "source directory symlink")
        for filename in names:
            if not filename.endswith(".yus"):
                continue
            path = Path(folder) / filename
            key = source_name(path.relative_to(root).as_posix())
            require(key.casefold() not in folded, "case-insensitive filename collision")
            folded.add(key.casefold())
            data = read_bytes(path, MAX_BYTES - size)
            size += len(data)
            require(len(files) < MAX_FILES, "too many package files")
            files[key] = data.decode("utf-8")
    require(info["package"]["entry"] in files, "package entry missing")
    raw = packed({"format": 1, **core(info), "files": files})
    require(len(raw) <= MAX_BYTES, "package exceeds size limit")
    return raw


def decode(raw):
    obj = json.loads(raw)
    require(isinstance(obj, dict) and obj.get("format") == 1, "unsupported package format")
    normalize(obj.get("package"), obj.get("dependencies"))
    files = obj.get("files")
    require(isinstance(files, dict) and 1 <= len(files) <= MAX_FILES, "invalid source files")
    folded = set()
    for key, value in files.items():
        source_name(key)
        require(isinstance(value, str) and key.casefold() not in folded,
                "invalid or overlapping source files")
        folded.add(key.casefold())
    require(obj["package"]["entry"] in files, "package entry missing")
    return obj


def atomic(path, data):
    require(not fsprobe.is_symlink(path), f"symlink prohibited: {path}")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def directory(parent, name):
    path = parent / name
    require(not fsprobe.is_symlink(path), f"symlink prohibited: {path}")
    path.mkdir(exist_ok=True)
    require(fsprobe.is_dir(path), f"directory required: {path}")
    return path


@contextlib.contextmanager
def locked(state):
    guard = state / "write.lock"
    require(not fsprobe.is_symlink(guard), "invalid write lock")
    with guard.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise PackageError("registry redirects prohibited")


class RemoteRegistry:
    def __init__(self, value):
        url = parse.urlsplit(value)
        loopback = url.hostname in ("127.0.0.1", "::1", "localhost")
        require(url.hostname and (url.scheme == "https" or (url.scheme == "http" and loopback))
                and not (url.username or url.password or url.query or url.fragment),
                "registry requires an HTTPS URL (loopback HTTP allowed)")
        self.url = value.rstrip("/")
        self.client = request.build_opener(NoRedirect)
        self.indexes = {}

    def fetch(self, suffix, limit):
        with self.client.open(self.url + "/" + suffix, timeout=10) as response:
            data = response.read(limit + 1)
        require(len(data) <= limit, "registry response exceeds size limit")
        return data

    def index(self, name):
        if name not in self.indexes:
            raw = self.fetch(safe_name(name) + "/index.json", MAX_MANIFEST)
            versions = json.loads(raw)
            require(isinstance(versions, dict) and len(versions) <= 512,
                    "invalid registry index")
            for number, digest in versions.items():
                version(number)
                require(isinstance(digest, str) and DIGEST.fullmatch(digest),
                        "invalid index digest")
            self.indexes[name] = versions
        return self.indexes[name]

    def archive(self, name, number):
        safe_name(name)
        version(number)
        return self.fetch(f"{name}/{number}.ypkg", MAX_FETCHED)


def registry_path(value=None):
    value = str(value or os.environ.get("YUMI_REGISTRY") or Path.home() / ".yumiscript-registry")
    if "://" in value:
        return RemoteRegistry(value)
    return Path(value).absolute()


def registry_archive(registry, name, number):
    if isinstance(registry, RemoteRegistry):
        return registry.archive(name, number)
    folder = registry / name
    require(not fsprobe.is_symlink(folder), "invalid registry package directory")
    return read_bytes(folder / (number + ".ypkg"))


def candidates(registry, name, requests):
    paths = {str((base / spec[5:]).resolve()) for spec, base in requests if spec.startswith("path:")}
    versions = [spec for spec, _ in requests if not spec.startswith("path:")]
    if len(paths) > 1:
        return
    if paths:
        base = Path(paths.pop())
        raw = project_archive(base)
        obj = decode(raw)
        if obj["package"]["name"] == name and all(matches(v, obj["package"]["version"]) for v in versions):
            yield raw, obj, base
        return
    if isinstance(registry, RemoteRegistry):
        available = registry.index(name)
    else:
        folder = registry / name
        if not fsprobe.exists(folder):
            return
        require(not fsprobe.is_symlink(folder), "invalid registry package directory")
        available = {p.stem: None for p in folder.glob("*.ypkg") if VERSION.fullmatch(p.stem)}
    require(len(available) <= 512, "too many versions")
    for number in sorted(available, key=version, reverse=True):
        if not all(matches(v, number) for v in versions):
            continue
        raw = registry_archive(registry, name, number)
        if available[number]:
            require(sha(raw) == available[number], "registry digest mismatch")
        obj = decode(raw)
        require((name, number) == (obj["package"]["name"], obj["package"]["version"]),
                "registry metadata mismatch")
        require(not any(s.startswith("path:") for s in obj["dependencies"].values()),
                "registry package contains local dependency")
        yield raw, obj, None


def resolve(project, info, registry):
    # Backtrack across transitive constraints. One version and source per name.
    pending = [(name, spec, project) for name, spec in info["dependencies"].items()]
    attempts = 0

    def search(queue, chosen, constraints):
        nonlocal attempts
        require(len(chosen) <= MAX_PACKAGES, "too many resolved packages")
        if not queue:
            return chosen
        name, spec, base = queue[0]
        if name == info["package"]["name"]:
            return None
        requests = [*constraints.get(name, []), (spec, base)]
        constraints = {**constraints, name: requests}
        if name in chosen:
            _, current, location = chosen[name]
            if spec.startswith("path:"):
                ok = location == (base / spec[5:]).resolve()
            else:
                ok = matches(spec, current["package"]["version"])
            return search(queue[1:], chosen, constraints) if ok else None
        for raw, obj, location in candidates(registry, name, requests):
            attempts += 1
            require(attempts <= 1000, "resolution limit exceeded")
            extra = [(n, v, location) for n, v in obj["dependencies"].items()]
            result = search(queue[1:] + extra, {**chosen, name: (raw, obj, location)}, constraints)
            if result is not None:
                return result
        return None

    result = search(pending, {}, {})
    require(result is not None, "unable to resolve dependency versions or sources")
    return result


def checked_lock(data):
    require(isinstance(data, dict) and data.get("format") == 1 and
            isinstance(data.get("manifest"), str) and DIGEST.fullmatch(data["manifest"]),
            "invalid lock file")
    entries = data.get("packages")
    require(isinstance(entries, dict) and len(entries) <= MAX_PACKAGES, "invalid package list")
    for name, row in entries.items():
        safe_name(name)
        require(isinstance(row, dict) and isinstance(row.get("sha256"), str) and
                DIGEST.fullmatch(row["sha256"]), "invalid package digest")
        version(row.get("version"))
        source_name(row.get("entry"))
        require(isinstance(row.get("deps"), list) and all(isinstance(d, str) and d in entries
                                                          for d in row["deps"]), "invalid dependencies")
    return data


def load_lock(project):
    return checked_lock(json.loads(read_bytes(project / "yumiscript.lock", 256 * 1024)))


def record(obj, digest):
    return {"version": obj["package"]["version"], "entry": obj["package"]["entry"],
            "sha256": digest, "deps": sorted(obj["dependencies"])}


def check_tree(folder, files):
    require(not fsprobe.is_symlink(folder) and fsprobe.is_dir(folder), "invalid installed snapshot")
    actual = set()
    for current, dirs, names in os.walk(folder):
        current = Path(current)
        require(not any(fsprobe.is_symlink(current / d) for d in dirs), "snapshot directory symlink")
        for filename in names:
            path = current / filename
            key = path.relative_to(folder).as_posix()
            require(key in files and read_bytes(path) == files[key].encode("utf-8"),
                    f"installed package modified: {key}")
            actual.add(key)
    require(actual == files.keys(), "installed package files missing")


def install_snapshot(state, raw, obj, digest):
    cache = directory(state, "cache")
    path = cache / (digest + ".ypkg")
    if fsprobe.exists(path):
        require(sha(read_bytes(path)) == digest, "cached package was modified")
    else:
        atomic(path, raw)
    store = directory(state, "packages")
    final = store / digest
    if fsprobe.exists(final):
        check_tree(final, obj["files"])
        return
    require(not fsprobe.is_symlink(final), "invalid package snapshot")
    with tempfile.TemporaryDirectory(dir=state) as temp:
        staging = Path(temp) / "snapshot"
        staging.mkdir()
        for key, text in obj["files"].items():
            dst = staging / key
            dst.parent.mkdir(parents=True, exist_ok=True)
            with dst.open("xb") as out:
                out.write(text.encode("utf-8"))
        staging.rename(final)


def recover(project, state):
    journal = state / "pending.json"
    if not fsprobe.exists(journal):
        return
    tx = json.loads(read_bytes(journal, 512 * 1024))
    require(isinstance(tx, dict) and isinstance(tx.get("manifest"), str), "invalid transaction")
    info = parse_manifest(tx["manifest"].encode("utf-8"))
    lock = checked_lock(tx.get("lock"))
    require(lock["manifest"] == sha(packed(core(info))), "invalid transaction fingerprint")
    atomic(project / "yumiscript.lock", packed(lock) + b"\n")
    atomic(project / "yumiscript.toml", tx["manifest"].encode("utf-8"))
    journal.unlink()


def locked_packages(project, state, registry, info, lock):
    """Traverse edges in the trusted manifest/archive, even for cached installs."""
    todo = [(n, v, project, True) for n, v in info["dependencies"].items()]
    selected = {}
    local_roots = {}
    entries = lock["packages"]
    while todo:
        name, spec, base, local_allowed = todo.pop()
        require(name in entries and name != info["package"]["name"], "dependency missing from lock")
        row = entries[name]
        local = None
        if spec.startswith("path:"):
            require(local_allowed and base is not None, "registry package contains local dependency")
            local = (base / spec[5:]).resolve()
            require(name not in local_roots or local_roots[name] == local, "local source conflict")
            local_roots[name] = local
        else:
            require(matches(spec, row["version"]), "locked version violates constraint")
        if name in selected:
            continue
        cache = directory(state, "cache") / (row["sha256"] + ".ypkg")
        if fsprobe.exists(cache):
            raw = read_bytes(cache)
        elif local is not None:
            raw = project_archive(local)
        else:
            raw = registry_archive(registry, name, row["version"])
        require(sha(raw) == row["sha256"], f"integrity mismatch: {name}")
        obj = decode(raw)
        require(obj["package"]["name"] == name and row == record(obj, sha(raw)), "invalid lock metadata")
        todo.extend((n, v, local, local is not None) for n, v in obj["dependencies"].items())
        selected[name] = raw, obj, local
    require(selected.keys() == entries.keys(), "unused entries in lock")
    return selected


def sync(project, state, info, registry, mode):
    fingerprint = sha(packed(core(info)))
    lockfile = project / "yumiscript.lock"
    if mode == "install" and fsprobe.exists(lockfile):
        lock = load_lock(project)
        require(lock["manifest"] == fingerprint, "manifest changed; run update")
        chosen = locked_packages(project, state, registry, info, lock)
    else:
        chosen = resolve(project, info, registry)
        lock = {"format": 1, "manifest": fingerprint, "packages": {}}
        for name, (raw, obj, _) in chosen.items():
            lock["packages"][name] = record(obj, sha(raw))
    for raw, obj, _ in chosen.values():
        install_snapshot(state, raw, obj, sha(raw))
    if mode in {"add", "remove"}:
        journal = {"manifest": manifest_text(info), "lock": lock}
        atomic(state / "pending.json", packed(journal))
        recover(project, state)
    else:
        atomic(lockfile, packed(lock) + b"\n")
    return lock


def package_entry(directory_, name):
    """Resolve a declared package import for a project or installed dependency."""
    safe_name(name)
    project = root_of(directory_)
    state = project / ".yumiscript"
    require(fsprobe.is_dir(state) and not fsprobe.is_symlink(state), "packages not installed")
    lock = load_lock(project)
    info = manifest(project)
    require(sha(packed(core(info))) == lock["manifest"], "manifest changed; run update")
    packages = lock["packages"]
    store = state / "packages"
    require(fsprobe.is_dir(store) and not fsprobe.is_symlink(store), "packages not installed")
    caller = Path(directory_).resolve()
    allowed = info["dependencies"]
    if caller.is_relative_to(store.resolve()):
        relative = caller.relative_to(store.resolve())
        require(relative.parts, "invalid package caller")
        owner = next((p for p in packages.values() if p["sha256"] == relative.parts[0]), None)
        require(owner is not None, "unknown package caller")
        allowed = owner["deps"]
    require(name in allowed and name in packages, f"undeclared dependency: {name}")
    row = packages[name]
    folder = store / row["sha256"]
    require(not fsprobe.is_symlink(folder), "invalid package directory")
    return checked_source(folder, row["entry"])


TEMPLATES = ('notes', 'api', 'website', 'automation', 'game', 'ai', 'telegram', 'fullstack', 'miniapp', 'platform', 'ui', 'desktop', 'mobile', 'game2d', 'game3d', 'landing')


def initialize(path, name, template=None):
    project = Path(path).absolute()
    name = safe_name(name or project.name.lower().replace("-", "_"))
    project.mkdir(parents=True, exist_ok=True)
    state = directory(project, ".yumiscript")
    with locked(state):
        require(not fsprobe.exists(project / "yumiscript.toml"), "project already initialized")
        src = directory(project, "src")
        entry = src / "main.yus"
        require(not fsprobe.is_symlink(entry), "invalid entry")
        info = normalize({"name": name, "version": "0.1.0", "entry": "src/main.yus"}, {})
        if template is not None:
            require(template in TEMPLATES, "unknown template")
            base = Path(__file__).with_name("templates") / template
            files = sorted(p for p in base.rglob("*") if fsprobe.is_file(p))
            require(bool(files), "template files are missing")
            targets = []
            for item in files:
                relative = item.relative_to(base)
                parent = project
                for part in relative.parts[:-1]:
                    parent = directory(parent, part)
                target = parent / item.name
                require(not fsprobe.exists(target) and not fsprobe.is_symlink(target),
                        f"template would overwrite {target}")
                targets.append((item, target))
            for item, target in targets:
                atomic(target, item.read_bytes())
        elif not fsprobe.exists(entry):
            test = directory(project, "tests") / "test_main.yus"
            if not fsprobe.exists(test) and not fsprobe.is_symlink(test):
                atomic(test, b'import std.testing as test\ntest.equal(2 + 2, 4)\n')
            atomic(entry, b'print("Hello, YumiScript!")\n')
        atomic(project / "yumiscript.toml", manifest_text(info).encode("utf-8"))
    return project


def publish(project, registry):
    raw = project_archive(project)
    obj = decode(raw)
    require(not any(v.startswith("path:") for v in obj["dependencies"].values()),
            "publish requires versioned dependencies")
    pkg = obj["package"]
    require(not isinstance(registry, RemoteRegistry), "publishing requires a local registry directory")
    registry.mkdir(parents=True, exist_ok=True)
    require(not fsprobe.is_symlink(registry), "registry symlink prohibited")
    folder = directory(registry, pkg["name"])
    with locked(folder):
        dest = folder / (pkg["version"] + ".ypkg")
        require(not fsprobe.exists(dest), "package version already published")
        index = folder / "index.json"
        existing = json.loads(read_bytes(index, MAX_MANIFEST)) if fsprobe.exists(index) else {}
        require(isinstance(existing, dict) and len(existing) < 512, "invalid or full registry index")
        existing[pkg["version"]] = sha(raw)
        atomic(dest, raw)
        try:
            atomic(index, packed(existing))
        except BaseException:
            dest.unlink()
            raise
    return dest


def dispatch(argv):
    parser = argparse.ArgumentParser(prog="yumiscript")
    commands = parser.add_subparsers(dest="cmd", required=True)
    init = commands.add_parser("init")
    init.add_argument("directory", nargs="?", default=".")
    init.add_argument("--name")
    init.add_argument("--template", choices=TEMPLATES)
    for cmd in ("add", "remove", "install", "update", "publish", "clean"):
        sub = commands.add_parser(cmd)
        if cmd in ("add", "remove"):
            sub.add_argument("name")
        if cmd == "add":
            sub.add_argument("version", nargs="?", default="*")
            sub.add_argument("--path")
        sub.add_argument("--registry", help="registry directory or HTTPS URL")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "init":
            print(initialize(args.directory, args.name, args.template))
            return 0
        project = root_of(Path.cwd())
        registry = registry_path(args.registry)
        state = directory(project, ".yumiscript")
        with locked(state):
            recover(project, state)
            info = manifest(project)
            deps = info["dependencies"]
            if args.cmd == "clean":
                # Keep the lock and installed modules. Remove only YPM's download cache.
                cache = state / "cache"
                require(not fsprobe.is_symlink(cache), "invalid cache")
                if fsprobe.is_dir(cache):
                    shutil.rmtree(cache)
                print("YPM cache cleared")
                return 0
            if args.cmd == "publish":
                print(publish(project, registry))
                return 0
            if args.cmd == "add":
                name = safe_name(args.name)
                spec = args.version
                if args.path:
                    require(spec == "*", "choose a version or --path")
                    spec = "path:" + Path(os.path.relpath(Path(args.path).absolute(), project)).as_posix()
                spec_ok(spec)
                deps[name] = spec
            if args.cmd == "remove":
                require(args.name in deps, "dependency not declared")
                del deps[args.name]
            result = sync(project, state, info, registry, args.cmd)
            print(f"{len(result['packages'])} packages locked")
            return 0
    except (OSError, ValueError, UnicodeError, RecursionError) as exc:
        print(f"YPM error: {exc}", file=sys.stderr)
        return 1
