#!/usr/bin/env python3
"""Build the kit of the services: one zip with a program for a Mac with an Apple processor that tries std.telegram, std.ai and web.login_with against the real services, with keys that only
its user types (platform/services_kit/).

    YUMIC=<compiler of this tree> python3 platform/make_services_kit.py OUTPUT_DIRECTORY --archive yumiscript-VERSION-macos-arm64.tar.gz

Everything for https:// comes out of the archive (of `release archives`): yhp-tls, the openssl of kits/openssl and the roots.  Each file must be the one of the archive's own list, and
openssl and the roots those of kits/openssl/SHA256SUMS.  Development tool (not shipped).  Needs ffmpeg with libopus (a film of four seconds, a voice of two)."""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "platform" / "services_kit"
HELPERS = ["yhp-tls", "yhp-sqlite", "yhp-sqlite-lib", "openssl", "openssl-LICENSE.txt", "cacert.pem"]


def sh(argv, **more):
    done = subprocess.run([str(a) for a in argv], capture_output=True, **more)
    if done.returncode != 0:
        sys.exit("failed: %s\n%s" % (" ".join(map(str, argv)), (done.stdout + done.stderr).decode("utf-8", "replace")[-2000:]))
    return done.stdout


def helpers(archive):
    """name -> bytes, each one looked at"""
    with tarfile.open(archive) as t:
        found = {Path(m.name).name: t.extractfile(m).read() for m in t if m.isfile() and re.fullmatch(r"yumiscript-[^/]+/helpers/[^/]+", m.name)}
    lists = {"the list of the archive": found.get("SHA256SUMS", b"").decode(), "kits/openssl/SHA256SUMS": (ROOT / "kits/openssl/SHA256SUMS").read_text()}
    sums = {k: {name: value for value, name in re.findall(r"^([0-9a-f]{64})  (\S+)$", text, re.M)} for k, text in lists.items()}
    # the names of kits/openssl have versions and systems in them
    ours = {"openssl": "-aarch64-macos", "openssl-LICENSE.txt": "-LICENSE.txt", "cacert.pem": ".pem"}
    for name in HELPERS:
        if name not in found:
            sys.exit("the archive has no helpers/%s: it must be one of 1.0.0 with an openssl of its own (`release archives --openssl DIR`)" % name)
        value = hashlib.sha256(found[name]).hexdigest()
        if sums["the list of the archive"].get(name) != value:
            sys.exit("helpers/%s is another file than the one in the list of the archive" % name)
        if name in ours and [v for n, v in sums["kits/openssl/SHA256SUMS"].items() if n.endswith(ours[name])] != [value]:
            sys.exit("helpers/%s is another file than the one in kits/openssl/SHA256SUMS" % name)
    return {name: found[name] for name in HELPERS}


def film(place):
    sh(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "gradients=size=640x360:rate=25:duration=4:speed=0.02:c0=0x14213d:c1=0xfca311:seed=7", "-pix_fmt", "yuv420p", "-c:v", "libx264",
        "-crf", "26", "-movflags", "+faststart", "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact", place])


def voice(place):
    """two quiet tones; a voice message is Opus in Ogg"""
    sh(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-f", "lavfi", "-i", "sine=frequency=660:duration=1", "-filter_complex", "[0][1]concat=n=2:v=0:a=1,volume=0.4", "-ac", "1",
        "-c:a", "libopus", "-b:a", "24k", "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:a", "+bitexact", place])


def make(out, archive, target="aarch64-macos"):
    """the folder of the kit; a test makes one for Linux without an archive"""
    kit = Path(out) / "yumiscript-services-kit"
    shutil.rmtree(kit, ignore_errors=True)
    for name in ("bin", "helpers"):
        (kit / name).mkdir(parents=True)
    sh([os.environ["YUMIC"], "build", HERE / "services.yus", "-o", kit / "bin" / "services", "--profile=v3", "--target=" + target])
    version = "test"
    if archive is not None:
        for name, data in helpers(archive).items():
            (kit / "helpers" / name).write_bytes(data)
        version = re.search(r"yumiscript-(.+)-macos-arm64", Path(archive).name)[1]
    film(kit / "film.mp4")
    voice(kit / "voice.ogg")
    for name in ("run.sh", "services.yus", "OWNER_RU.md"):
        shutil.copy(HERE / name, kit / name)
    digest = hashlib.sha256()
    for f in sorted(kit.rglob("*")):
        if f.is_file():
            digest.update(str(f.relative_to(kit)).encode() + b"\0" + f.read_bytes())
    (kit / "KIT_ID").write_text("%s, набор %s\n" % (version, digest.hexdigest()[:12]))
    return kit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--archive", required=True)
    a = ap.parse_args()
    kit = make(a.out, a.archive)
    archive = Path(a.out) / "yumiscript-services-kit.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(kit.rglob("*")):
            if f.is_file():
                info = zipfile.ZipInfo(str(f.relative_to(a.out)), (2026, 1, 1, 0, 0, 0))
                info.external_attr = (0o100755 if f.parent.name in ("bin", "helpers") and f.suffix == "" or f.suffix == ".sh" else 0o100644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, f.read_bytes())
    print("%s  %d bytes  sha256 %s" % (archive, archive.stat().st_size, hashlib.sha256(archive.read_bytes()).hexdigest()))


if __name__ == "__main__":
    main()
