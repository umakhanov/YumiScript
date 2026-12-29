"""Software bill of materials (SPDX 2.3, JSON) of a YumiScript release.

    python3 scripts/gen_sbom.py RELEASE_DIR VERSION [-o yumiscript-VERSION.spdx.json]

RELEASE_DIR holds the release files (the source archive, the executables, the wheel, the examples).  Every file becomes a
package with its SHA256; the third-party components carried in the source tree and the system programs used at run time
are listed with their licenses.  The document is deterministic for the same inputs (fixed creation time per version).
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUPPLIER = "Person: Alzhanbek Umakhanov"
REPO = "https://github.com/umakhanov/YumiScript"


def sha256(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def cargo_lock():
    text = (ROOT / "native_runtime/Cargo.lock").read_text()
    return [(m.group(1), m.group(2)) for m in re.finditer(r'name = "([^"]+)"\nversion = "([^"]+)"', text) if m.group(1) != "yumiscript-rt"]


def sqlite_pin():
    lock = (ROOT / "experiments/syslib/helpers/SOURCES.lock").read_text()
    v = re.search(r"^sqlite\.version (\S+)", lock, re.M).group(1)
    h = re.search(r"^sqlite\.zip\.sha256 (\S+)", lock, re.M).group(1)
    return v, h


def sqlite_file():
    lock = (ROOT / "experiments/syslib/helpers/SOURCES.lock").read_text()
    return Path(re.search(r"^sqlite\.zip (\S+)", lock, re.M).group(1)).name


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("release_dir", type=Path); ap.add_argument("version"); ap.add_argument("-o", "--output", type=Path)
    a = ap.parse_args()
    v = a.version
    files = sorted(p for p in a.release_dir.iterdir() if p.is_file() and p.name not in ("SHA256SUMS", "SHA256SUMS.sig") and not p.name.endswith(".spdx.json"))
    pkgs, rels = [], []
    main_id = "SPDXRef-Package-YumiScript"
    pkgs.append({"SPDXID": main_id, "name": "YumiScript", "versionInfo": v, "supplier": SUPPLIER, "downloadLocation": REPO + "/releases/tag/v" + v,
                 "homepage": REPO, "licenseConcluded": "GPL-3.0-only AND Apache-2.0", "licenseDeclared": "GPL-3.0-only AND Apache-2.0",
                 "copyrightText": "Copyright (C) 2026 Alzhanbek Umakhanov and the YumiScript contributors", "filesAnalyzed": False,
                 "comment": "Compiler and tools GPL-3.0-only with section 7 additional terms; runtime, standard library, templates and examples Apache-2.0 (LICENSING.md)."})
    rels.append({"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES", "relatedSpdxElement": main_id})
    licenses = {"yumiscript-linux-x86_64": "GPL-3.0-only AND Apache-2.0", "yumic-linux-x86_64": "GPL-3.0-only AND Apache-2.0",
                "yumiscript-rt-linux-x86_64": "GPL-3.0-only AND Apache-2.0", "elf-examples.tar.gz": "Apache-2.0"}
    for i, f in enumerate(files):
        sid = "SPDXRef-File-%d" % i
        pkgs.append({"SPDXID": sid, "name": f.name, "versionInfo": v, "supplier": SUPPLIER, "downloadLocation": REPO + "/releases/download/v" + v + "/" + f.name,
                     "filesAnalyzed": False, "checksums": [{"algorithm": "SHA256", "checksumValue": sha256(f)}],
                     "licenseConcluded": licenses.get(f.name, "GPL-3.0-only AND Apache-2.0"), "licenseDeclared": licenses.get(f.name, "GPL-3.0-only AND Apache-2.0"),
                     "copyrightText": "Copyright (C) 2026 Alzhanbek Umakhanov and the YumiScript contributors",
                     "primaryPackagePurpose": "SOURCE" if f.suffix in (".zip",) else ("ARCHIVE" if f.name.endswith(".tar.gz") else ("LIBRARY" if f.suffix == ".whl" else "APPLICATION"))})
        rels.append({"spdxElementId": main_id, "relationshipType": "CONTAINS", "relatedSpdxElement": sid})
    src = next((i for i, f in enumerate(files) if f.name.startswith("YumiScript-") and f.suffix == ".zip"), None)
    holder = "SPDXRef-File-%d" % src if src is not None else main_id
    third = []
    for name, ver in cargo_lock():
        third.append({"name": name, "versionInfo": ver, "license": "MIT OR Apache-2.0", "dl": "https://crates.io/crates/%s/%s" % (name, ver),
                      "purl": "pkg:cargo/%s@%s" % (name, ver), "comment": "vendored in native_runtime/vendor; used only by the optional Rust reference VM, not by the release executables"})
    sv, sh = sqlite_pin()
    third.append({"name": "sqlite-amalgamation", "versionInfo": sv, "license": "blessing", "dl": "https://www.sqlite.org/2026/" + sqlite_file(),
                  "checksum": sh, "comment": "vendored unchanged in experiments/syslib/vendor for the historical helper build; not part of the release executables"})
    third.append({"name": "Unicode Character Database (derived tables)", "versionInfo": "15.1.0", "license": "Unicode-3.0", "dl": "https://www.unicode.org/Public/15.1.0/ucd/",
                  "comment": "tables generated into selfhost/std/_unicode_tables.yus and embedded in programs that use them"})
    third.append({"name": "CPython algorithms and messages (reimplemented)", "versionInfo": "3.13", "license": "PSF-2.0", "dl": "https://github.com/python/cpython",
                  "comment": "algorithms reimplemented in YumiScript in the standard library (list sort, fsum, configparser reading, ISO dates, UTF-8 decoder texts); see NOTICE"})
    # what only the archives for macOS and Windows bring (kits/openssl)
    for line in (ROOT / "kits/openssl/SOURCES").read_text().splitlines():
        if line and not line.startswith("#"):
            name, ver, licence, digest, address = line.split()
            third.append({"name": name, "versionInfo": ver, "license": licence, "dl": address, "checksum": digest,
                          "comment": ("built for macOS from the unchanged source, for Windows with kits/openssl/windows-stdin.patch" if name == "openssl" else "unchanged") + "; in helpers/ of the archives for macOS and Windows, see kits/openssl/README.md"})
    for i, t in enumerate(third):
        sid = "SPDXRef-ThirdParty-%d" % i
        p = {"SPDXID": sid, "name": t["name"], "versionInfo": t["versionInfo"], "downloadLocation": t["dl"], "filesAnalyzed": False,
             "licenseConcluded": t["license"], "licenseDeclared": t["license"], "copyrightText": "NOASSERTION", "supplier": "NOASSERTION", "comment": t["comment"]}
        if "purl" in t:
            p["externalRefs"] = [{"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl", "referenceLocator": t["purl"]}]
        if "checksum" in t:
            p["checksums"] = [{"algorithm": "SHA256", "checksumValue": t["checksum"]}]
        pkgs.append(p)
        rels.append({"spdxElementId": holder, "relationshipType": "CONTAINS", "relatedSpdxElement": sid})
    for i, (name, need) in enumerate((("sqlite3", ">= 3.35"), ("openssl", ">= 3.0"))):
        sid = "SPDXRef-System-%d" % i
        pkgs.append({"SPDXID": sid, "name": name, "versionInfo": need, "downloadLocation": "NOASSERTION", "filesAnalyzed": False, "supplier": "NOASSERTION",
                     "licenseConcluded": "NOASSERTION", "licenseDeclared": "NOASSERTION", "copyrightText": "NOASSERTION",
                     "comment": "system program called at run time by the helpers (SQLite databases / https); " + ("not shipped" if name == "sqlite3" else "on Linux, where it is not shipped")})
        rels.append({"spdxElementId": sid, "relationshipType": "OPTIONAL_DEPENDENCY_OF", "relatedSpdxElement": main_id})
    doc = {"spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT", "name": "YumiScript-%s" % v,
           "documentNamespace": REPO + "/spdx/yumiscript-%s" % v,
           "creationInfo": {"created": "2026-12-15T00:00:00Z", "creators": ["Tool: yumiscript-gen_sbom", "Organization: YumiScript project"]},
           "packages": pkgs, "relationships": rels}
    out = a.output or Path("yumiscript-%s.spdx.json" % v)
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("SBOM: %s (%d packages)" % (out, len(pkgs)))


if __name__ == "__main__":
    sys.exit(main())
