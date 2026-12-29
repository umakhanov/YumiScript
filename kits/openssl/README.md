# The openssl of the archives for macOS and Windows

macOS has only LibreSSL, Windows has no `openssl` at all, so without one every `https://` address and every bot would end with an error on a new computer. The two archives bring the program of the OpenSSL project, for macOS unchanged, for Windows with [one small change](windows-stdin.patch). The archive for Linux does not: there it comes with the system and gets its repairs from it.

| File here | In the archive | From |
|---|---|---|
| `openssl-3.5.10-aarch64-macos` | `helpers/openssl` | the source of OpenSSL |
| `openssl-3.5.10-x86_64-windows.exe` | `helpers/openssl.exe` | the source of OpenSSL |
| `openssl-3.5.10-LICENSE.txt` | `helpers/openssl-LICENSE.txt` | the same source, Apache-2.0 |
| `cacert-2026-12-03.pem` | `helpers/cacert.pem` | the roots of Mozilla, as <https://curl.se/docs/caextract.html> gives them, MPL-2.0 |

The files are not in the repository. [SHA256SUMS](SHA256SUMS) names each with its sum, [SOURCES](SOURCES) says where the sources came from. `release archives ... --openssl FOLDER` takes the files from a folder; a missing or another file stops the release.

How they were built: on machines of GitHub, one program without shared libraries, `no-shared no-module no-tests no-docs`.

* **macOS:** `darwin64-arm64-cc no-legacy --openssldir=/private/etc/ssl`, for macOS 11 and newer. It reads the roots of the system (`/etc/ssl/cert.pem`) and `cacert.pem`: the list of the system is old, on macOS 15.8 it lacks the root of <https://example.com>.
* **Windows:** `VC-WIN64A`, the C runtime inside, `--prefix "C:\Program Files\YumiScriptOpenSSL"`: a folder that only an administrator can make. It reads the roots from the store of Windows (`org.openssl.winstore://`) and from `cacert.pem`, because a new Windows fetches most roots only for its own programs.

**The change for Windows** ([windows-stdin.patch](windows-stdin.patch), `patch -p1` before the build) touches only how `s_client` and `s_server` wait for their input, nothing of the cryptography. The original looks at a pipe once a second and then stands in it: every request took a second, and an answer that came later than that was never read. A bot waits up to 50 seconds for a message, so on Windows no bot would have worked. With the change the input is asked every 10 ms whether there is something.

`helpers/yhp-tls` asks `cacert.pem` first and the roots of the system only when that does not know the authority, because the store of Windows takes time.

A certificate that you add yourself: on Windows into the store "Trusted Root Certification Authorities"; everywhere a file named in `SSL_CERT_FILE`, or `ca` where a function takes it. `YUMI_OPENSSL` names another program.

**When OpenSSL repairs a hole** that `s_client`, `s_server`, `pkey` or `x509` has: build the new version, change `SHA256SUMS`, `SOURCES`, this page, `THIRD_PARTY_NOTICES.md`, and publish a new release. Take new roots at the same time. Look at <https://openssl-library.org/news/vulnerabilities/> before every release.
