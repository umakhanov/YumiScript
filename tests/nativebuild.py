"""Build the Rust toolchain once per source state and share the binaries between test modules.

The build goes to a directory named after a hash of the sources (in the system temp folder), so repeated runs and the
several test modules of one run compile only once. Dependencies are vendored: no network is needed."""
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARGO = shutil.which("cargo")
RUNTIME = ROOT / "native_runtime"


def _fingerprint():
    digest = hashlib.sha256()
    for path in sorted([*RUNTIME.joinpath("src").rglob("*.rs"), RUNTIME / "Cargo.toml", RUNTIME / "Cargo.lock"]):
        digest.update(str(path.relative_to(RUNTIME)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def binaries():
    """Return (yumiscript-rt, yumiscript) paths, building them if this source state has no build yet."""
    target = Path(tempfile.gettempdir()) / f"yumiscript-native-{_fingerprint()}"
    release = target / "release"
    if not (release / "yumiscript").exists() or not (release / "yumiscript-rt").exists():
        vendor = RUNTIME / "vendor"
        build = subprocess.run([CARGO, "build", "--release", "--offline", "--manifest-path", str(RUNTIME / "Cargo.toml"),
                                "--config", 'source.crates-io.replace-with="vendored-sources"',
                                "--config", f'source.vendored-sources.directory="{vendor}"',
                                "--target-dir", str(target)], capture_output=True, text=True, timeout=900)
        if build.returncode:
            raise AssertionError("cargo build failed:\n" + build.stderr[-3000:])
    return release / "yumiscript-rt", release / "yumiscript"
