# Build tools written in YumiScript (selfhost/build)

Goal (stage G): the main build chain runs with YumiScript tools only. This directory is the first step. The tools are YumiScript programs of profile v3,
built by the native compiler and run as static ELF files; none of them starts a process, and none needs Python, Rust, Cargo, a C compiler or a shell.

| tool | source | replaces |
|---|---|---|
| `gen_rt_bundle` | `selfhost/build/gen_rt_bundle.yus` (+ `rtbundle_lib.yus`) | `scripts/gen_rt_bundle.py` |
| `build` | `selfhost/build/build.yus` (+ `rtbundle_lib.yus`, `sha256.yus`) | the chain `native_bootstrap.py` runs by hand (bundle, build, fixed point), `sha256sum`, the archive step |
| `bootstrap` (round 17) | `selfhost/build/bootstrap.yus` (+ `procs.yus`, `rtbundle_lib.yus`) | `scripts/native_bootstrap.py`: stages 0-5, fixed point s0 == s1 == s2 == s3, independence, cost, the same report format |
| `testrun` (round 17) | `selfhost/build/testrun.yus` (+ `procs.yus`) | a parallel test runner: `.yus` suites as `yumiscript run`, external suites generically, per-job logs, `SUMMARY`, honest SKIP accounting |
| `mtest` (library) | `selfhost/build/mtest.yus` | the Python `unittest` format for native tests: `assert_*`, `skip`, `set_up` / `tear_down`, `Ran N tests in T s` + `OK` / `FAILED (...)`, exit 0 / 1 / 77 (all skipped) / 5 (none ran); examples in `examples/testing/` |
| `measure` (+ `procstat.yus`) | `selfhost/build/measure.yus` | wall, CPU and peak RSS of a child and its descendants from `/proc` (the Python counterpart is `scripts/bench_run.py`); `testrun --measure` prints the same per job |
| `release` (round 17, 18) | `selfhost/build/release.yus` (+ `inventory.yus`, `zipwriter.yus`, `procs.yus`) | `scripts/release.py` (the file inventory, a deterministic tar, from round 18 also a stored ZIP) and `platform/verify_sums.py` (`verify`) |
| `independence` (round 18) | `selfhost/build/independence.yus` (+ `inventory.yus`, `procs.yus`) | nothing: the proof that the chain above runs in an empty root file system (see "Round 18") |
| `cicheck` (round 18) | `selfhost/build/cicheck.yus` (+ `procs.yus`) | `scripts/ci_check.py`: all six checks (`hygiene`, `zones`, `independence`; from round 21 also `build`, `regression`, `selfcompile`, which start `python3` / `cargo` like the original) |

## Commands

```
./bootstrap/yumic-seed build selfhost/build/gen_rt_bundle.yus -o gen_rt_bundle --profile=v3
./bootstrap/yumic-seed build selfhost/build/build.yus         -o build         --profile=v3

./gen_rt_bundle                  # write selfhost/native/rtbundle.yus (same bytes as scripts/gen_rt_bundle.py)
./gen_rt_bundle --check          # exit 0 up to date, exit 1 stale / missing bundle or unreadable runtime, exit 2 usage

./build bundle [--check]         # the same, from the build driver
./build compiler -o yumic      # yumic from selfhost/yumic.yus, in process, through native/driver.yus
./build verify --against=S1      # bundle fresh; two builds equal; embedded runtime == rt/*.yus; image == S1 (fixed point)
./build repro --runs=3           # N builds, all byte-identical
./build sums -o SHA256SUMS FILE...        # "HASH  NAME" lines, byte-identical to `sha256sum FILE...`
./build sums --check SHA256SUMS           # "NAME: OK" / "NAME: FAILED", exit 1 on any failure (what `sha256sum -c` does)
./build tar -o out.tar --prefix=yumiscript/ FILE...   # deterministic ustar archive, uncompressed
```
Options for every command: `--root=DIR` (repository root, default the current directory), `--list=FILE` (more file names, one per line).
Exit codes of `build`: 0 ok, 1 check failed or build error, 2 usage, 3 file could not be read or written.

## Source paths inside a native executable (default, `--absolute-paths`, `--remap-path-prefix`, `--reproducible`)

Every runtime error of a native program (a contract error, `1 / 0`, a missing key, the failure of a library function such as `json.parse`) carries
`FILE:LINE:COL: ` of the innermost call site in user code, like the reference (`main.yus:2:7: x expects int, incompatible value of type str`).
How: the code generator records, for every call made by an instruction of a user module, the return address and the (module, line, column) of the instruction
(a table in the read-only data, ~16 bytes per call site); `rt_fail` walks the frame pointers to the first return address in the table. Nothing is executed on
the normal path (measured: the same benchmark program 0.465 s / 0.472 s user time, old / new seed). Errors that a `try` whose handler never reads the error catches
get no text (nobody can see it), and a handler inside library code (a deeper frame) gets the text without the position (the library may wrap it; its own
`std.NAME.fn: ...` failure then gets the position of the user's call). AArch64 (`codegen_a64.yus`, also `yumic build --target=aarch64-linux`) emits the same table and frame records ([x29][x30]); WebAssembly (`codegen_wasm.yus`) has no walkable stack, so each shadow-stack frame starts with a 16-byte record [caller's record][call-site id] that the callee's prologue fills from the id the caller wrote before the call (rows: id -> position). The AArch64 and wasm drivers (`main_a64.yus`, `main_wasm.yus`) take `--reproducible` (default) / `--absolute-paths` like `yumic build`.

**Decision (2026-12-12): a built executable does not depend on the directory it was built in.** The contract is the reference's: `python3 yumiscript.py build --native`
writes an executable whose bytes are the same in every directory (checked: the same program built in two directories, `cmp` equal, no path inside; its errors
carry no position at all, e.g. `YumiScript error: integer overflow`), and `tests/test_build_yumiscript.py::CompilerCommandTests::test_build_does_not_depend_on_the_directory`
asks the same of the native build (`build compiler` from a copy elsewhere = `yumic build` in the tree). So `yumic build` / `yumiscript build` /
`yumiscript compile --native` write every module path relative to the directory of the main program by default: `main.yus:2:7: `, `lib/api.yus:1:5: `,
`../lexer.yus:3:9: `. A compiled program therefore never reveals the developer's directories. `yumiscript run` keeps the reference's `yumiscript run` text (the real
absolute path): when it builds natively (a program the VM refuses, `--workers`, `yumiscript test`, `testrun`, the simulator) it passes `--absolute-paths`.
The options (they change only that text):

- `--absolute-paths`: the real absolute path of each module (`/home/me/app/main.yus:2:7: `), the text of the reference's `yumiscript run`; the executable then
  contains the build directory and differs between directories.
- `--remap-path-prefix=FROM=TO` (repeatable): the longest FROM that is a text prefix of the path is replaced by TO (as in gcc / rustc; the option is split at the
  last `=`), before the relative rule. Example: `--remap-path-prefix=/home/me/app=app` gives `app/main.yus:2:7: `.
- `--reproducible`: the default, said explicitly (toolchain builds pass it, so an older seed that still had the absolute default gives the same bytes).
  The same program built in two directories gives byte-identical executables (tests/g2_programs/test_native_semantics_g.yus checks the default, `--reproducible`
  and `--absolute-paths`).

The development driver run by the reference (`yumiscript run selfhost/native/native_main.yus -- SRC OUT`) keeps real paths unless `--reproducible`: the differential
tests (test_native_v3, test_native_web_tier3, ...) compare its programs' full texts with the reference's `yumiscript run`.

Every toolchain build passes `--reproducible`: `scripts/native_bootstrap.py`, `selfhost/build/bootstrap.yus`, `selfhost/build/build.yus compiler`,
`devengine/seed_refresh.sh` (s2 and s3), `cicheck`'s native builds, the CLI's internal `dist` step (selfhost/cli/yumiscript.yus), `scripts/cli_parity.py`. What stays path-free whatever the options: the modules of the standard library (`<std>/...`) never get a position, and a check inside a `try` whose handler never reads
the error gets no contract position text either. The seed and the tools are free of the build directory because they are built with `--reproducible`
(`native_bootstrap.py` rebuilds the compiler in a chroot, also with `--reproducible`, and requires identical bytes).

## Round 17: the tools that start processes (`bootstrap`, `testrun`, `release`)

```
./bootstrap/yumic-seed build selfhost/build/bootstrap.yus -o bootstrap-tool --profile=v3     # (a compiler built from the tree: the seed may lack new runtime functions)
./bootstrap-tool [--quick] [--out REPORT.md] [--keep DIR] [--seed FILE] [--root DIR]

./testrun [--jobs N] [--timeout S] [--out DIR] [--yumiscript PATH] [--skip-code N] [--strict] [--fail-fast]
          [--yus FILE|DIR]... [--spec JOBS.json]... [--cmd NAME -- PROGRAM ARGS...]

./release inventory [--root DIR] [-o FILE]       # the files of the release archive, in the order of scripts/release.py
./release package -o OUT.tar [--root DIR] [--build PATH]
./release verify SUMS [DIR]                      # platform/verify_sums.py
```
`procs.yus` is the shared library: `run(argv, options)` (empty environment by default, timeout, merged or separate output, `die_with_parent`), `exists_program`, `rmtree`.

**bootstrap.** Same stages and the same report lines as `native_bootstrap.py`. Differences, each printed in the report: stage 0 is the seed (no Rust VM), so the reference of stages 3 and 5 is the seed (a seed
that is not a fixed point of the tree makes `s0 == s1` fail, as it should); the program corpus is run by the YumiScript VM built from the tree (programs named `native_only*` / `bench_*` are listed as skipped);
`ldd` is replaced by parsing the ELF header and program headers (no `PT_INTERP`, no `PT_DYNAMIC`) and the "no trace of Rust / Python / libc" scan is done on the bytes; strace is used when installed; the chroot step
needs root and is reported as NOT MEASURED otherwise; the cost table has wall time, CPU time (user + system) and peak RSS of one self-compilation for s3 and the seed (median of 3 or 5 runs; read from /proc by `selfhost/build/procstat.yus`: CPU from the zombie's /proc/PID/stat, RSS = VmHWM sampled every 10 ms; the native runtime passes no rusage to wait4 and the compiler was not changed). Measured on this tree (2 vCPU): `--quick` 1 m 55 s, all checks pass, the fixed
point hash is the seed's (`d1565f5e75cf663e`), and the Python harness gives the same verdict and the same hash (`tests/test_build_tools_yumiscript.py`).

**testrun.** `--yus DIR` runs every `test_*.yus` below DIR as `yumiscript run FILE`, `--spec` takes a JSON list (`name`, `argv`, `cwd`, `env`, `timeout`, `skip_code`, `requires`), `--cmd` one external command.
Verdicts PASS / FAIL / TIMEOUT / SKIP (exit 77 or a `requires` program that is missing; such a job is not started) / NOT RUN (after `--fail-fast`). A SKIP is listed and counted apart and is never a pass;
`--strict` turns skips into a failing exit status. Skips inside a job are counted from a Python unittest summary (`OK (skipped=N)`, `Ran M tests`). `OUT/logs/NAME.log` has the command, the merged output and the verdict;
`OUT/SUMMARY` has one line per job, `TOTAL`, `INNER`, `WALL` and `RESULT` lines. Jobs run at most `--jobs` at a time (poll + non-blocking reads, no threads), children die with the runner (`die_with_parent`).
Limits: a timeout kills the job and everything it started (each job is a session leader, `procs.run` starts it with the `new_session` option of `std.process.spawn`, and the kill goes to the whole process group; a program that leaves the group itself by `setsid` is not reached); the machine has no CPU accounting per job.

**release.** `inventory` reproduces the glob of `release.py` (pathlib rules: `*` matches dotfiles, `**` does not follow links, directories are skipped, `__pycache__` is excluded, the order is component by component, so
`x/q` comes before `x-y/z`); the test compares it with the Python result on this tree and on a synthetic tree with such cases. `package` writes the same files with the same bytes as the reference ZIP (compared member by member) as a
ustar archive through `build tar --normalize-modes`; container, member order, time stamps (0) and modes (0644, 0755 when the owner's execute bit is set, as git records them: with the real bits two checkouts of one commit under different umasks gave different tars) differ. `verify` is `verify_sums.py` (same lines, same exit codes, same error text for a bad sums file).
Round 20 added `wheel` (`wheelwriter.yus`), `zip --wheel`, `sums` and `check` (see "Round 20" below). Deflate and gzip were added in round 21 (below). Not ported: the upload in `scripts/github_release.sh` (`gh`).

## Round 18: the independence proof, the ZIP writer, the `ci_check` core

### `independence`: what the main chain needs, measured in an empty root file system

```
./bootstrap/yumic-seed build selfhost/build/independence.yus -o independence --profile=v3
sudo ./independence [--root DIR] [--seed FILE] [--out reports/INDEPENDENCE_<date>.md] [--work DIR] [--full] [--keep] [--strace]
```

It builds a root file system holding only: `/seed` (the seed compiler), `/src` (exactly the files of `release inventory`: no `.git`, no build output), `/independence` (itself, the driver that runs inside),
empty `/w /tmp /out`, and `/dev/null`. No `/bin`, `/usr`, `/lib`, `/etc`, `/proc`: no shell, no libc, no coreutils, no Python, Rust, Cargo, gcc, clang or go. It enters it with `chroot` and an EMPTY environment (needs
root; without root or `chroot` it stops with status 3, and the test skips). Inside, every step is a `PASS` / `FAIL` / `NOT MEASURED` line:

| step | what runs inside |
|---|---|
| (a) | seed -> stage compiler (byte-equal to the seed) -> front `yumiscript` -> the front's `dist` command on `/src`: all six tools; the six tools built again by the dist tools are byte-identical |
| (b) | `bootstrap`, `testrun`, `release`, `build`, `cicheck`, `independence` built by the dist compiler; the `bootstrap` harness (`--quick`, or `--full`): stages 0-5 and `s0 == s1 == s2 == s3` |
| (c) | `testrun` over every `test_*.yus` of the tree |
| (d) | `release inventory` equals the copied file list; `build sums` + `release verify` (and a tampered SUMS must be refused); `release package` (tar) and `release zip`; `cicheck` |
| (e) | the built tools on a project: `init`, `run`, `build` (+ the ELF runs), `check` (good and bad program), `lint`, `fmt --check` / `fmt` / idempotence, `test`, `init --template`, a program with an import |
| (f) | the programs the driver started (by name), and the ELF header (no `PT_INTERP`, no `PT_DYNAMIC`) of every binary in the root file system. One name is excepted, with a line of its own: the optional helper `yhp-sqlite-lib`, which opens the SQLite library of the system; any other dynamic file fails |

Then, from outside, a scan of the whole root file system by name (no `sh`, `python*`, `gcc`, `ld-linux*`, `libc.*`, `cat`, ...) and, with `--strace`, the `execve` and internet-socket lines. The report
`reports/INDEPENDENCE_<date>.md` ends with the table of what the FULL release still needs from outside (the unittest suites, the Python reference, the wheel, deflate, gcc and go for the helpers, the Rust VM,
`ci_check.py`'s other checks, `gh`, the other operating systems), with a probe of whether the tool exists on the host that ran it. It is evidence for the listed steps, not a claim of stage G.

What the first run found (all fixed in this round): the release inventory lacked `selfhost/cli`, `selfhost/ypm`, `editors/lsp` and `ecosystem`, so the `dist` command could not be built from the source ZIP;
and `yumiscript` cannot find its tools without `/proc` (`std.system.executable()` reads `/proc/self/exe`), so inside the root file system every tool is given `YUMI_HOME` / `YUMI_YUMIC` / `YUMI_TEMPLATES`.
Eight of the eleven `.yus` test programs (the project templates) use `std.web`, which the native runtime refuses with a named message: they are listed as NOT MEASURED, not counted as passed.

### `release zip`: a ZIP without Python

`zipwriter.yus` writes the source ZIP of `release.py` with YumiScript only (CRC-32 through 256 x 256 byte tables: the language has no bitwise operators). Same members in the same order (`yumiscript/NAME`), same bytes,
same unix modes (`0o100644`, `0o100755` for the seed), time stamp 2026-01-01, "created by Unix"; names that are not ASCII get the UTF-8 flag. Differences: the members are STORED (no deflate: the file is about 20 MB, the
Python ZIP about 7.7 MB), and there is no ZIP64 (an error beyond 65535 members or 4 GiB). `zipfile.testzip()` accepts it. Since round 20 the header fields (version made by 2.0 / Unix, version needed 2.0, no extra field) are
those of Python's `zipfile` for a stored member, so the file equals, byte for byte, the ZIP that Python writes when it re-stores the members of the `release.py` ZIP (`tests/test_release_repro.py`). The wheel: see round 20.

### Round 20: packaging and release (`release wheel`, `sums`, `check`, reproducibility)

What was already there and was not rewritten: `inventory`, `package` (tar), `zip` (stored), `verify`, `build sums` / `build tar`. What was missing and is now in YumiScript:

- **`release wheel -o yumiscript_language-X.Y.Z-py3-none-any.whl`** (`wheelwriter.yus`): the wheel `pip wheel .` makes. Same members (`yumiscript.py`, `yumiscript_core/*.py`, the package-data globs with Python's glob rules, dist-info with `licenses/LICENSE`), same bytes of every source file,
  METADATA equal to the setuptools one for this `pyproject.toml`; WHEEL differs only in the Generator line, RECORD only in the hash of WHEEL. Differences on purpose: fixed time stamp (2026-01-01) and mode 0644 (setuptools writes build time and the builder's umask, so its wheels are never the same bytes twice), fixed order, STORED.
  `pip install --no-deps --no-index` installs it. It reads a subset of `pyproject.toml` and refuses what it cannot represent (unknown `[project]` keys, multi-line arrays, other tables) instead of dropping it; the version must equal `yumiscript_core/version.py`. Hashes: `std.crypto` only.
- **`release zip --wheel W.whl`**: the wheel as `yumiscript/dist/NAME`, always the last member. (`release.py --wheel` places it by the sort order of the path given: after everything for a relative path, among the files for an absolute one, so the Python archive depends on how it was called.)
- **`release sums DIR VERSION`** writes `SHA256SUMS` for the six artifacts of `scripts/github_release.sh`; **`release check DIR VERSION`** accepts the directory only when the six, `SHA256SUMS` and `RELEASE_NOTES.md` are there, the sums list exactly the six with matching hashes and the notes name the version. `RELEASE_NOTES.md` itself is written by hand (the reference has no generator either).
- **Reproducibility.** Found and fixed: `release package` stored the real permission bits, so the tar of one commit differed between checkouts under umask 022 and 002 (`build tar --normalize-modes`, now used by `release package`; the default of `build tar` is unchanged). Checked (`tests/test_release_repro.py`): perturbed copies of the file set (other directory, creation order, mtimes, permission bits, cwd, TZ, LANG, SOURCE_DATE_EPOCH) and `git archive HEAD` extracted under two umasks give byte-identical ZIP, ZIP with wheel, wheel and tar.
- **YumiScript ZIP against the Python ZIP.** Same members, order, CRCs, sizes, modes, time stamps. Not byte-equal to `release.py` output, only because of deflate (method, compressed sizes); equal byte for byte to the Python ZIP restored without compression. The deflated bytes of the Python ZIP depend on the zlib of the host (same host: same bytes, checked); a byte-equal YumiScript deflate would have to reproduce that zlib's matching strategy exactly and is not attempted (round 21 added exactly that: a valid, smaller, deterministic deflate that is not byte-equal to zlib).

### Round 21: deflate, gzip, deflated ZIP / wheel, a slice of the unittest corpus (`dev/g-packaging`)

**Files.** `selfhost/build/deflate.yus` (compressor and decompressor, RFC 1951), `gzip.yus` (RFC 1952 over it), `dfl.yus` (a command line: `dfl gzip|gunzip|deflate|inflate IN OUT [--chain=N]`, prints the wall time of the work), `zipwriter.yus`
(`write_deflated`), `wheelwriter.yus` (`write_deflated`), `release.yus` (`zip` and `wheel` deflate by default, `--store` writes STORED members as before; new `release gzip IN OUT` and `release gunzip IN OUT`).
No bitwise operator, no runtime primitive and no compiler change were needed (shifts and masks are multiplications, divisions by powers of two and remainders, as in the CRC-32 of `zipwriter.yus`), so the seed and the fixed point are untouched.

**Compressor.** LZ77 (32 KiB window, hash chains over 3-byte hashes, one step of lazy matching, chain limit 48 by default, `--chain=N`, `0` = STORED blocks only); per block of at most 30000 symbols the cheapest of STORED, fixed
Huffman and dynamic Huffman (code lengths from a sorted two-queue Huffman tree, limited to 15 bits by the miniz repair of the Kraft sum, 7 bits for the code-length code, run-length coded header). Deterministic (no clock, no randomness): the same input
gives the same bytes in any directory, umask and environment. NOT byte-equal to zlib and not claimed to be. `gzip` writes the deterministic header (`1f 8b 08 00`, MTIME 0, XFL 0, OS 3 = what `gzip -n` writes on Linux) and the CRC-32 / length trailer.
**Decompressor.** Canonical Huffman decoding bit by bit (the structure of `puff.c`); refuses (exit 1, `inflate: ...` / `gunzip: ...`) an over-subscribed or incomplete code (except one code of length 1, as zlib), block type 3, LEN != ~NLEN, length symbols 286/287,
distance symbols 30/31, a distance beyond the output, a repeat with nothing before it, a missing end-of-block code, truncation anywhere, a wrong CRC-32 or length, a bad magic / method / reserved flags; reads concatenated members, FEXTRA / FNAME / FCOMMENT / FHCRC;
`inflate_at(data, start, limit)` stops at `limit` output bytes (decompression bombs).

**Decision: deflate is the default of `release zip` and `release wheel`** (reproducible, checked against four independent readers); `--store` keeps the old output, which the byte-for-byte comparisons with Python's zipfile still use. A member that does not shrink
stays STORED (empty and incompressible files); there is no ZIP64 and no data descriptor.

**Measured** (2 shared vCPU server, one run each, `dfl` built by the seed; numbers are for this machine and this data):

| input | YumiScript | reference |
|---|---|---|
| 1 053 630 bytes of repetitive text (gzip) | 160 263 bytes, 0.35 s compress, 0.17-0.19 s decompress | zlib 6: 152 822, zlib 9: 140 985 |
| 21 007 702 bytes (the release ZIP of dev.4, mostly ELF files) | 7 454 001 bytes, 6.1 s compress, 3.2 s decompress, peak RSS 564 / 571 MB | `gzip -6`: 7 417 983, `gzip -9`: 7 375 392 |
| the source ZIP of this tree (`release zip`) | 7 840 762 bytes (stored: 20 422 917) | `scripts/release.py` (zlib 9): 7 780 316 (+0.8 %) |
| the wheel | 219 205 bytes (stored: 652 764) | - |

So the compressor is about 1-8 % larger than zlib and, in YumiScript, a few MB per second; memory is about 27 bytes per input byte (the language keeps bytes as list elements).

**Checked** (`tests/test_native_deflate.py` 13 tests, `tests/test_native_zip_deflate.py` 11, `tests/g2_programs/test_deflate.yus` 8; log in `docs/TESTING.md`): Python `gzip`, `zlib` (raw), `zipfile` (`testzip`), `tarfile`, `pip install --no-index`, system `gzip -d` and `unzip -t` read
what YumiScript writes; YumiScript reads what zlib writes at levels 0, 1, 6, 9, all strategies, windows 9-15 and sync-flushed streams, and what `gzip` writes; a flip fuzz (3 x 60 damaged raw streams) gives the same verdict and the same output as zlib every time.
A bug the reference test found at once: the fixed code was built over 286 symbols instead of 288, which shifts the 9-bit codes (the file with all 256 byte values); fixed and covered.

**Language findings (profile v3).** (1) A list that is passed to a function and then changed is copied on that change (copy-on-write): a 32768-entry hash table passed to the match search cost 220 microseconds per call (1.2 s for 5000 bytes, quadratic for more);
the tables are module variables now and the compressor runs at 3 MB/s. (2) Lists have no `push`, no slice syntax and `list_builder` is not subscriptable; a growing array needs `x = x + [0] * cap` doubling. (3) Integer `/` is a float division: `int(a / 2)`.

**Not done.** `elf-examples.tar.gz`: `release gzip` writes it (round 22 switched `run_artifacts.sh`); no zlib-wrapped (RFC 1950) format and no preset dictionaries; no multi-threaded or streaming compression
(the whole file is a list in memory: a 4 GiB limit applies as for the ZIP); the dynamic block search is one pass (no block splitting by entropy).

**Package signatures (`ypm`):** BLOCKED in `std.crypto` (no public-key primitive), solved by a helper in round 22 below.

**The test harness (`unittest` -> YumiScript), a first slice.** `tests/g2_programs/test_stdlib_values.yus` is a port of 13 of the 21 tests of `tests/test_stdlib.py::ValueTests` (+ `HostTests.test_system`) to `mtest.yus`, run on the native std modules; `tests/test_native_stdlib_values.py` runs the Python test and the YumiScript
test of the same name and requires equal verdicts and that the 8 tests that are not ported are exactly the listed ones (`random`, `network`, `statistics`: the native compiler refuses the module; `compression`, `xml`, `datetime`, `cli`, `registry`: see the file). Left: 137 of the 138 `tests/test_*.py` modules are still `unittest` (run by `testrun --cmd`).

### Round 22: package signatures (Ed25519) through the helper `yhp-sign`

`std.crypto` has no public-key primitive and none is written in YumiScript. The decision of the integrator: a Go helper like `yhp-tls`, built once, shipped prebuilt, called through `std.process`.
**Helper.** `experiments/syslib/helpers/sign/yhp_sign.go` (about 200 lines, Go standard library only: `crypto/ed25519`, `crypto/sha256`, `crypto/rand`), `go.mod`, `build.sh`, `EXPECTED`. `sh sign/build.sh [--check|--print-expected] OUTDIR`
writes `OUTDIR/yhp-sign`, `SHA256SUMS` and `MANIFEST` with the rules of `../build.sh` (static, `CGO_ENABLED=0`, `-trimpath`, no build id, `GOPROXY=off`, the Go version pinned by `../SOURCES.lock`); two builds gave the same bytes (go1.24.7, hash in `EXPECTED`, status
"matches-EXPECTED"; another toolchain is "unpinned"). It is a separate script so that the pins of `yhp-sqlite` / `yhp-tls` and `pack.sh` are untouched: **to ship it, copy `yhp-sign` next to `yhp-tls`** (`$YUMI_HELPER_DIR`, next to the executable, `./helpers`); `pack.sh` was
not changed (integrator: add the file there when releasing). **Dependency that remains:** Go, only to REBUILD the helper (as for `yhp-tls`); signing, verifying and every YumiScript program need no Go. Commands: `keygen PRIV PUB` (seed as hex, mode 0600, no overwrite; prints the
fingerprint = sha256 of the public key), `fingerprint PUB`, `sign PRIV ARCHIVE SIG`, `verify PUB ARCHIVE SIG`, `verify-any TRUSTED ARCHIVE SIG`, and `rawsign` / `rawverify` (plain Ed25519, for the RFC 8032 vectors). The signed message is `"yumiscript-ypm-signature-v1\n"` + the 32 raw bytes
of sha256(archive) (domain separation); the `.sig` is four text lines: `yumiscript-sig 1`, `key FINGERPRINT`, `sha256 ARCHIVE_SHA256`, `sig 128 hex`.
**ypm** (`selfhost/ypm/signing.yus`, `sync.yus`, `main.yus`): `yumiscript-ypm keygen|fingerprint|sign|verify` (new commands, not in the Python reference). `YUMI_YPM_SIGN_KEY=KEY yumiscript publish` writes `NAME/VERSION.ypkg.sig` next to the archive (the index is unchanged:
its digest is the same sha256 that the signature names). `YUMI_YPM_TRUSTED_KEYS=FILE` (lines `FINGERPRINT PUBLIC_KEY_HEX [comment]`) makes `add` / `install` / `update` require, for every package that comes from a registry (a directory or http(s)), a valid signature of a listed key:
a missing `.sig`, a malformed or corrupted one, a signature of another key, a key that is not listed, a listed key whose public key does not hash to its fingerprint, an archive that differs from the signed digest are refused with `YPM error: ...` (exit 1, nothing written); no helper: exit 3.
The signer's fingerprint goes into `yumiscript.lock` (`"signer"` per package; the lock is byte-identical to before when the variable is not set). `install` from a lock refuses a package whose `signer` is missing or not listed, and re-verifies the signature when the archive is not in the cache.
The check fails closed: an unsigned newest version stops the resolution (it does not fall back to an older signed one). Path dependencies are not signed. A key is trusted by listing it: there is no revocation, no expiry and no key hierarchy.
**Tests.** `tests/test_native_ypm_signing.py` (17): reproducible static helper; RFC 8032 section 7.1 vectors 1, 2 and 3 (public key from the seed, signature, verification; a changed message, signature or key is refused); keygen / sign / verify; a swapped archive; every line of the `.sig` changed; a foreign key;
malformed and truncated `.sig` files; trusted-file lies; ypm: signed install, install from the lock, update, unsigned, swapped archive with a matching index, foreign and corrupted signatures, untrusted lock signer, missing helper (exit 3), missing trusted file, CLI commands, a registry over http on loopback.
Without `go` the whole module is SKIPPED with the reason (the helper cannot be built); on this server it ran: 13 tests OK; `test_ypm_commands` (78) and `test_ypm_yumiscript` (6) still OK. Not covered: Windows / macOS helper builds, `https` registries (the same code path with `yhp-tls`, not run here), the Python reference ypm (it neither signs nor verifies).

### `cicheck`: the core of `scripts/ci_check.py`

```
./cicheck [--stage g|h|i|kl|integrator|all] [--base REF] [--checks hygiene,zones,build,regression,selfcompile,independence] [--strict] [--root DIR] [--list FILE] [--changed FILE]
```

Same patterns, allowances, zone table, output lines and exit statuses as the Python script, compared on constructed repositories (every secret pattern, line separators, CRLF, invalid UTF-8, size limit, links,
added-lines mode, 40 batches of random lines, every zone pattern for every stage, static and dynamic ELF files). It runs `git` only to list tracked files or changed names; `--list` and `--changed` replace git (a
source archive has no `.git`). Known difference: `\d` is ASCII digits only.

Round 21 ports the other three checks, so the default list is all six, in the order of the original, and the tool no longer prints `NOT PORTED` or ends with status 3. The three start the same programs as the
original: `build` runs `compileall -q` of the Python reference with `python3` (the file `yumiscript.py` and the package `yumiscript_core`) and, when `native_runtime/target/release/yumiscript` is missing, `cargo build --release --offline` in `native_runtime` (no cargo: NOT RUN);
`regression` runs `python3 -W error::ResourceWarning -m unittest MODULES` in `tests/` for the modules of the stage that exist (the same `PROFILE_TESTS` table, a test pins the two tables equal, in both directions), then
`unittest discover` in the sub-directories of the stage (`kl`: fuzz, security, docs, editors; `h`: apps; `i`: platform), with the same `PYTHONPATH`, `YUMI_NATIVE_VM` (only when it is not set already) and
the same note (the last three lines of standard error, a `[SKIPPED n: skips are not passes]` suffix), and for the stages `all` / `integrator` `scripts/test_protocol.py reports/ci_protocol.txt`; `selfcompile` runs
`scripts/native_bootstrap.py --quick --out reports/ci_bootstrap.md` (stages `g`, `all`, `integrator`; NOT RUN without the Rust VM; other stages: PASS, not required) and passes when the status is 0 and the
output has `ALL CHECKS PASSED`. The interpreter is `$YUMI_PYTHON`, else `python3`, else `python`, found in `$PATH`. So these three are orchestration in YumiScript, not Python-free: the test suite and the
reference are Python (the YumiScript harness for the self-compilation proof stays `bootstrap.yus`). Differences: no interpreter in `$PATH` is NOT RUN here (the original is the interpreter); a missing `tests/<sub>`
or `native_runtime` directory is a FAIL with the spawn error where the original stops with a traceback; the children get 6 hours instead of no limit.
`tests/test_cicheck_yumiscript.py` compares the original and the tool on scratch repositories (a wrapper `python3`, a fake `cargo`, a fake `scripts/test_protocol.py` and `scripts/native_bootstrap.py`, so what is
compared is the choice of program, arguments, directory, environment, verdict and last line; only the unittest timing is normalised). On the real tree (server, `33fa0ce` plus this change) the original and the tool gave the same output and status for `hygiene,zones,independence --base 33fa0ce~20`, `build` (with the Rust VM built by cargo, and with it present), `selfcompile --stage g` and `regression --stage kl` (the only text that differed is a random temporary directory name inside a `ResourceWarning` that a `tests/editors` test prints; both PASS). Not run on the real tree: `regression` for the stages `g`, `h`, `i`, `all`, `integrator` (checked on scratch repositories only).

## Round 19: native tests, serialised deploy, no stray files

- **`testrun` and `yumiscript test` measure programs the VM path refuses.** `yumiscript run` answers `not ported to the Rust runtime yet` for programs that use `std.web`, `std.csv`, `std.http`, `std.database` and others. Both now build such a program with `yumic build --profile=v3` and run the ELF; the verdict is the executable's. If the native build refuses it too (`native: unsupported: std.ai.dot`), or a helper program is missing (`yhp-sqlite`, `yhp-tls`: build them with `experiments/syslib/helpers/build.sh`, point `YUMI_HELPER_DIR` at them), `testrun` prints a SKIP with that reason (never a pass; `--strict` fails it) and `yumiscript test` keeps the VM's refusal as the failure and appends the native reason. `testrun --no-native` gives the old behaviour, `--yumic PATH` names the compiler, the SUMMARY has a `NATIVE n jobs` line. Result on the ten project templates plus `tests/test_examples.yus` in this tree: 4 pass (3 as native executables), 7 not measured because the native runtime lacks `std.ai`, `std.game`, parts of `std.telegram`, or because no helper is installed; with `YUMI_HELPER_DIR` set to built helpers 6 pass and 5 are not measured (the native gaps).
- **`deploy` / `rollback` are serialised** (`selfhost/ypm/lock.yus`). The lock is the directory `DEST/write.lock.d`, created with an atomic rename of a directory that already holds `owner` ("pid starttime nonce" and the time). It is released on success and on failure. A lock whose owner no longer exists (no `/proc/PID`, or another start time for that pid) is broken under a second mutex after the owner is read again; without `/proc` only a lock older than 10 minutes is. Waiters poll every 50 ms up to `YUMI_LOCK_WAIT` seconds (default 30) and then fail with `deployment directory is locked by PID ...`. The reference holds an `flock` on `write.lock` instead: native tools exclude each other, not the Python CLI. A deployment that was killed leaves `releases/tmp*` and `.lock-*` scratch directories: the next deployment (holding the lock) removes them (`.lock-*` only when older than a minute).
- **Temporary files** of `yumiscript` are named `yumiscript-PID-RANDOM.ybc|elf|yus`; SIGTERM, SIGINT and every failure remove them; after SIGKILL the next `yumiscript` removes files of dead pids older than a minute (once per process; nothing is swept without `/proc`). The children (VM, compiler, native executables) die with their parent (`die_with_parent`), also on SIGKILL: `tests/test_hygiene_yumiscript.py` looks for processes by session, never by name.
- **`yumiscript check FILE...`** prints the editor diagnostics of the reference (it runs `yumiscript-edit check`); a missing source file gives the reference's `[Errno 2] ...` text (absolute path for `run` and `debug`, the name as given for `compile`, `build`, `disasm`); `yumiscript` alone prints the help on standard output and exits 0. The page `docs/CLI_PARITY.md` was regenerated: 94 identical, 18 documented differences (it was 92 and 20), each with its reason.
- **`independence`**: before building anything it follows every quoted `import` of every `.yus` in `selfhost/`, `editors/lsp/`, `ecosystem/` and the templates inside the shipped tree and fails when one does not resolve (with a negative control on a made-up tree); the work directory must not be on a `nodev` / `noexec` / read-only file system (it picks another candidate, `YUMI_INDEP_WORK` first, or stops with status 3 and one line saying why); (c) counts passes, native runs and named skips. `ZONES["g"]` in `scripts/ci_check.py` and `cicheck.yus` list the new test files and `scripts/release.py` (a test pins that the two tables are equal, in both directions).

## Round 20: `run --workers`, real native test counts

- **`yumiscript run [--workers N] FILE`** (selfhost/cli/yumiscript.yus, `run_workers`): the supervisor of `yumiscript_core/workers.py`, in YumiScript. It builds the program once with `yumic build --profile=v3` and starts N copies of the executable: worker 0 first (`YUMI_WORKERS=N`, `YUMI_WORKER_INDEX=0`, `YUMI_SHARED_DIR`), it binds the port with `SO_REUSEPORT` and prints `http://127.0.0.1:PORT`; workers 1..N-1 get `YUMI_FORCE_PORT`; the address is printed once when all N print it. A worker that dies is restarted (`worker I exited with code C; restarting` on stderr), more than 5 restarts in 30 s stop the group (`workers keep crashing (more than 5 restarts in 30 s); stopping`, status 1). SIGTERM, SIGINT and SIGHUP stop every worker (SIGTERM, SIGKILL after 15 s) and remove the executable and the shared directory; the status is 0. The children have `die_with_parent`. `N` is checked like the reference (`--workers must be a whole number from 1 to 32`, `--workers cannot be nested`, an argparse error for a value that is not an integer); `N == 1` is an ordinary run. Differences, by design: the workers are native executables (the VM path has no `std.web`), so a saved `.ybc` is refused (`--workers needs a source file`), a program the native build refuses prints the compiler's message and the group stops with `worker 0 did not start serving`; `--vm`, `--cache` and `--source-root` have no meaning for the workers. The shared directory is named `yumiscript-PID-RANDOM.workers` (the reference: `yumiscript-workers-RANDOM`) so that the sweep of the next `yumiscript` removes the directory of a supervisor killed with SIGKILL once it is older than a minute (its workers end with it).
- **`testrun` over the test programs with the merged tree** (std.telegram, std.game, std.ai are native now): 11 `test_*.yus` programs. Without helper programs: 7 pass (6 of them as native executables the VM path refused), 4 not measured (2 need `yhp-sqlite`; `miniapp` and `platform` use `std.telegram.sign_init_data` / `verify_init_data`, which the native `std.telegram` does not have), 0 failed. With `YUMI_HELPER_DIR` pointing at `yhp-sqlite` / `yhp-tls`: 9 pass, 2 not measured (the same two), 0 failed. Before round 19: 3 pass, 8 refused.
- **`yumiscript-sim --run`**: the refusal text no longer says that `std.telegram` and `std.sqlite` run only on the Python reference; the probe bot of `scripts/cli_parity.py` is `tests/g2_programs/sim_echo_http.yus` (`std.http` and `std.json` only), which both runtimes run, so `telegram-sim --run|--redeliver|--timeout` are identical now.
- **CLI parity**: 98 identical, 15 differs, 0 exit 3 (113 rows). The 15 left: the version and command list of the top help, `--version`, `version` and no arguments (the native tools have their own version, `0.6.0-dev`, and extra commands `dist`, `ypm`, `help`), `build`, `build file`, `build --output`, `build --native`, `compile --native` (an executable, not `.ybc` / C code), `debug`, `debug file` (the native VM shows the source line, the reference the node kind of a syntax tree that bytecode does not have), `profile`, `profile file` (VM steps against `cProfile`), `doctor` (no Python line), `run --cache` (the version string is part of the cache file name).
- Removed from the tree: the backup file of the CLI front with the suffix orig, a stale 51 KB copy of the front that stage H had committed with the `dist` patch.

## What was measured (2026-12-06, this tree, 2 shared vCPUs)

- `gen_rt_bundle` output is byte-identical to the Python script's (254,498 bytes, 16 files) on the current tree and on synthetic trees with quotes, backslashes, control
  characters, NUL, non-ASCII, CR/CRLF, empty files and a decoy `RUNTIME_FILES` line. `--check` exit codes equal the Python script's for fresh, stale, changed, missing-bundle
  and missing-runtime-file cases. Native run: 0.02 s; compiling the tool: 0.4 s.
- `build compiler` writes a compiler byte-identical to `bootstrap/yumic-seed` (890,897 bytes, sha256 `4b437a65...`) in 1.4 s, with no process started.
- `build verify --against=S1` passes in 4.6 s.
- A chain that uses only YumiScript tools: seed -> `build` (T) -> `T bundle --check` -> `T compiler` (= S2) == S1 (seed build of `yumic.yus`); S1 builds `build.yus` again and gets the same bytes as T.
- `sums`: equal to `sha256sum` and `hashlib` for empty, text, CRLF, NUL, invalid UTF-8, 55/56/64-byte boundaries, a 100 KB random file, a 890 KB ELF, names with spaces, backslash,
  newline and non-ASCII (escaped like `sha256sum`).
- `tar`: byte-identical to `LC_ALL=C tar --format=ustar --mtime=@0 --owner=0 --group=0 --numeric-owner --transform=s,^,PREFIX,` for the tested set (files of 0, 6, 512, 600, 1000 bytes, a name of
  149 bytes that needs the ustar prefix field, executables), and readable by Python `tarfile`.

## What `verify` proves, and what it does not

There is no way to start a process yet, so the tool cannot run the compiler it just built. It uses this fact instead: when `build` was built by compiler S0 from the current sources, the
compiler code inside it is the code of S1 = S0(`yumic.yus`), so `build compiler` produces S1(`yumic.yus`) = S2. `build verify --against=S1` therefore proves S1 == S2 (stage F fixed
point) without exec. Check (3) (`embedded`) fails when the tool was built from an older `rt/` than the tree has: rebuild the tool first. When process support exists, `verify` should run S1 itself
and compare S2 and S3 (the Python `native_bootstrap.py` does that today).

## Limits of profile v3 found while writing these tools (none worked around by editing `selfhost/native`)

1. **No bitwise operators** in the language (`& | ^ << >>`), no integer division (`/` is float, `int(a / b)`), no slicing syntax (`xs[a:b]`): `sha256.yus` does XOR/AND through 256 x 256 byte tables.
2. **(addressed by the G2 runtime: `std.crypto.sha256_file/sha256_bytes`, see the end of this list)** **`std.crypto.sha256` takes text only** (the hash of its UTF-8 bytes). There is no `sha256` of a byte list. Workaround in `build.yus`: `encoding.text(bytes)` then `crypto.sha256(text)`, used only when
   `encoding.utf8(text) == bytes` proves the round trip; otherwise the arithmetic `sha256.yus` (about 160 KB/s: 890 KB in 5.5 s, 100 KB in 0.6 s).
3. **`encoding.text` differs from the reference**: the reference raises `'utf-8' codec can't decode byte ...` on invalid UTF-8; the native runtime accepts it, and the string keeps the original bytes
   (`encoding.utf8(encoding.text(b)) == b` for an ELF; `len` counts fewer code points than bytes). That makes the fast path work for any file on the native host, and is why the tool checks the round trip
   instead of trusting the decoder. On the Python host the arithmetic path is taken (tested).
4. **(addressed: `files.read_chunk`, `files.size`, `crypto.sha256_file`; `sums` and `tar` take files of any size)** **`std.files.read_bytes` stops at 8 MiB (`read_text` at 256 MiB since 2026-12-25)** (`file exceeds 8 MiB`), and there is no partial or streaming read: `sums` and `tar` cannot handle the Rust `yumiscript` binaries or the ZIP release
   assets of today. There is no file size or `stat` call either.
5. **(addressed: `files.list_dir/stat/lstat`; `tar` stores the real permission bits and takes `--tree=DIR`, `--sniff-modes` keeps the old guess)** **No directory listing, no `stat`, no file mode**: an inventory cannot be globbed (`release.py` globs); file lists must come from arguments or `--list=FILE`. `tar` sets mode 0755 for files that begin with
   the ELF magic or `#!`, 0644 otherwise; it cannot read the real permission bits.
6. **(`files.chmod` exists now; `write_*` still creates 0600)** **Written files are mode 0600** (`write_text`/`write_bytes` create a temporary file with 0600 and rename); `make_executable` gives 0755. Archives and SHA256SUMS therefore need a `chmod` by the caller until a
   `files.chmod` exists.
7. **stderr**: the only primitive is `std.logging.write(level, text)`, which prints one JSON line. Error messages of `build` go through it. `std.logging` is not ported to the Rust VM, so `build.yus` does not run on
   `yumiscript run` (Rust); `gen_rt_bundle.yus` does (it uses only files/cli/system/string/encoding), and both run on the Python reference.
8. **String functions available**: `std.string.replace/split/trim/upper/lower/join/slice/starts_with/ends_with` work natively and are fast (the whole 254 KB bundle is generated in 0.02 s). There is no `find`/`index_of`.
   A string literal escapes `\\ \" \n \t \r \xNN` (the generated bundle relies on all of them and round-trips).
9. **Text read through `read_text` has no newline translation**, unlike Python's `Path.read_text`; `rtbundle_lib.read_universal` translates `\r\n` and `\r` to `\n` to keep the bundle byte-identical to the
   Python script's output when a runtime source has CR characters.
10. **Imports are relative paths only** (an absolute path is appended to the importing file's directory), `import` must be at the top level, and module-level code of an imported module runs on import: a
    library and a program therefore need separate files (`rtbundle_lib.yus` / `gen_rt_bundle.yus`).
11. Generated header of `rtbundle.yus` still names `scripts/gen_rt_bundle.py` (the native tool must emit the same bytes). When the Python script is retired, change the header in both at once.

## Round 22: the `artifacts` tool, the composition of the release, the clean-environment check (g)-(j)

- `artifacts` (`selfhost/build/artifacts.yus`): the six release files without Python, shell, tar, gzip or git: tree with the version written in, every `examples/native/*.yus` built by the given compiler, deterministic tar, gzip (`gzip.yus`),
  wheel and ZIP (deflated), the CLI and the VM, `sums`, `check`. Test: `tests/test_artifacts_yumiscript.py` (valid archives, two runs byte-identical, the shipped CLI prints its version and runs a program).
- **Composition of the release (decision of 2026-12-07; it differs from 0.6.0-dev.4, whose `yumiscript` and `yumiscript-rt` were Rust builds).** The six names of `scripts/github_release.sh` stay, their contents are YumiScript builds:
  `yumiscript-linux-x86_64` is the native CLI (`selfhost/cli/yumiscript.yus`), `yumiscript-rt-linux-x86_64` is the YumiScript VM (`selfhost/vm/yumiscript_vm.yus`), `yumic-linux-x86_64` is the compiler; all three are built by `yumic`, static, no Rust.
  The Rust CLI and the Rust VM runtime are an OPTIONAL reference: `artifacts --reference-yumiscript FILE --reference-yumiscript-rt FILE` copies them as `reference-rust-yumiscript-linux-x86_64` and `reference-rust-yumiscript-rt-linux-x86_64`;
  they are not in `SHA256SUMS` and `github_release.sh` does not upload them. A user who relied on the Rust `yumiscript` gets a different program under the same name: the behaviour is the one of `docs/CLI_PARITY.md`.
- `independence` has four new sections and a table of step verdicts: (g) package manager (path dependency, lock with SHA-256, `publish` to a file registry, install from it, a tampered package refused), (h) eleven example programs: native executable
  against `yumiscript run`, (i) the six artifacts made, checked, and the shipped CLI run, (j) the artifacts made again elsewhere are byte-identical. The seventh tool `artifacts` is built in (b).
  `testrun` treats "VM instruction limit exceeded" like a VM refusal: the program is built natively and the ELF runs (never a skip).
- Remaining dependencies and the proposal for `yhp-tls` / `yhp-sqlite`: `reports/DEPENDENCIES_G_INDEPENDENCE.md`.

## Round 23: `cicheck --native` (G.2: the last three checks of `ci_check.py` without Python)

`cicheck --native [--seed FILE] [--work DIR] [--tests DIR] [--jobs N]` runs `build`, `regression` and `selfcompile` with YumiScript programs only. The seed (`bootstrap/yumic-seed`, `$YUMI_SEED` or `--seed`)
builds the stage compiler; the stage compiler builds the six tools of the toolchain and the eight build tools into one work directory (kept with `--work`, else removed at the end) that the three checks share.
The output lines, the verdict words (PASS / FAIL / NOT RUN), the exit status and `--strict` are the original's.

| check | original | `--native` | NOT RUN |
|---|---|---|---|
| `build` | `compileall` of the Python reference; `cargo build` of the Rust VM when it is missing | the 15 YumiScript programs build (stage compiler by the seed, the rest by the stage compiler) and `build bundle --check` says the runtime bundle is current; `FAIL release: <compiler text>` names the program | no seed |
| `selfcompile` (g, all, integrator) | `scripts/native_bootstrap.py --quick` | `bootstrap --quick --out reports/ci_bootstrap.md` (s0 == s1 == s2 == s3, stages 0-5); same rule (status 0 and `ALL CHECKS PASSED`), same note (last output line); other stages `PASS not required for this stage` | no seed |
| `regression` | `unittest` of the stage's modules and sub-directories, `scripts/test_protocol.py` for all / integrator | `testrun --yus tests` (every `test_*.yus` below the tests directory, by the YumiScript front; VM-refused programs run as native executables) plus, when `python3` is in `$PATH`, the same Python jobs as the original (same arguments, `PYTHONPATH`, `YUMI_NATIVE_VM`); without an interpreter the note says the Python modules were not run | no seed; no test at all |

What is judged differs on purpose: the original judges the Python reference and the Rust VM, `--native` judges the YumiScript chain, so the two give the same words where both are healthy (PASS, exit 0), both fail on a broken tree
(FAIL, exit 1) and both say NOT RUN when their prerequisite is missing (no VM and no cargo / no seed), but a syntax error in a `.yus` file is seen only by `--native` and one in `yumiscript_core/*.py` only by the original.
`tests/test_cicheck_yumiscript.py` (`NativeBuildTests`, `NativeSelfcompileTests`, `NativeRegressionTests`) pins this: the programs are built from this checkout; a program that does not compile, a missing source, a stale bundle,
a seed that cannot build the compiler, a harness that fails or says nothing, a failing `.yus` test, a failing Python module or sub-directory, skips, no interpreter, no tests; the real chain on this tree
(`test_the_real_chain_agrees_with_the_python_harness_on_this_tree`: the original on the Rust VM and the native one both PASS with the same last line; a skip with its reason when the Rust VM is not built).
Measured on the development server (2 shared vCPUs, other jobs running): `--checks build` 24 s, `--checks selfcompile --stage g` 110 s, `scripts/native_bootstrap.py --quick` on the Rust VM about 800 s under load.
`testrun --protocol FILE` (the test protocol, `scripts/test_protocol.py` in YumiScript): `STATUS id seconds [reason]` lines sorted by id after a `Totals:` line; native test programs (`mtest`) give one line per test (`JOB.test`, seconds `-`: mtest does not time single tests), any other job one line with its verdict (TIMEOUT and not run are ERROR); a failed job always has a FAIL / ERROR line.
Also: `selfhost/ypm/main.yus` prints the whole command list in its usage text (it listed three of the sixteen commands).

`cicheck --native --yumiscript-only` (2026-12-11) is the G.2 release gate: the regression runs only the YumiScript test programs (`testrun --yus tests`); the Python reference suite is an optional reference check (MASTER_PLAN.md 2.2) and is named in the note instead of being run.

## Python scripts that are still mandatory in the main chain

Main chain here = seed -> bundle -> compiler -> fixed point -> checksums -> archive. Replaced by YumiScript tools: bundle generation, the in-process compiler build, the fixed-point comparison, SHA256SUMS,
the uncompressed archive. Still Python (or other non-YumiScript tools):

- `scripts/native_bootstrap.py`: (round 17) ported as `bootstrap.yus`; the Python script stays as the oracle and the only one that measures CPU time / RSS and runs the full corpus on the Python reference.
- `scripts/ci_check.py`: (round 18, 21, 23) all six checks are ported (`cicheck.yus`); without `--native` `build`, `regression` and `selfcompile` start `python3` / `cargo` / the Python protocol like the original; with `--native` (round 23) they need no Python, cargo or Rust VM (section `Round 23`).
- `scripts/release.py`: (round 17, 18) the file inventory, a tar package and a stored ZIP are ported (`release.yus`, `zipwriter.yus`); the wheel and the artifact checks (round 20), the deflated ZIP and wheel and `release gzip` (round 21) are ported: Python's `zipfile` and `pip wheel` stay the oracle (`tests/test_release_repro.py`, `tests/test_release_wheel.py`).
- `scripts/github_release.sh`: `sha256sum`, `gh`.
- `scripts/test_protocol.py`: (round 23) `testrun --protocol FILE` writes the same lines (`STATUS id seconds [reason]`, `Totals:`, a SKIP is not a pass) for native test programs and for external jobs; `tests/test_testrun_equivalence.py` compares the status of every single test with the Python protocol on twin programs. The Python protocol stays the oracle and the only one that lists the single tests of a Python unittest module. `tests/*.py`: the test suites (unittest, subprocess).
- Table generators: `scripts/gen_unicode.py`, `selfhost/native/tools/gen_uni.py`, `selfhost/std/tools/gen_tables.py` (read Python's `unicodedata`; outputs are committed, needed only to regenerate them).
- `scripts/compile_matrix.py`, `scripts/bootstrap_probe.py` (reports, Rust VM host), `scripts/install_user.py`, `scripts/verify_installed.py` (one-time migration).
- Not scripts but still required to get a compiler without the seed: the Rust VM `yumiscript` (stage 0).

## Not done

- (done in round 21: deflate for the ZIP and the wheel, `release gzip` for `elf-examples.tar.gz`; `run_artifacts.sh` uses it since round 22; `scripts/github_release.sh` never compressed anything.)
- (done in round 22: Ed25519 package signatures through the helper `yhp-sign`; `run_artifacts.sh` on the development server uses `release gzip` now.)
- (done in round 17: `bootstrap.yus` runs the built compilers for the S1 -> S2 -> S3 comparison and the stages 2-5.)
- `.gitignore` has a `build/` rule that also matches `selfhost/build/`: the files were added with `git add -f`; add `!selfhost/build/` to `.gitignore` (outside this zone). `scripts/release.py` listed neither
  `selfhost/build/*.yus` nor (found in round 18) `selfhost/cli`, `selfhost/ypm`, `editors/lsp`, `ecosystem`: round 18 added the last four to the tuple of `release.py` and to `inventory.yus` (outside this zone; the owner
  of `scripts/` should confirm), and `selfhost/build/*.yus` is already listed (the earlier note about it is out of date).

## Tests

`cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_build_yumiscript` (31 tests, about 2 min; `gen_rt_bundle` is built by the seed, `build` by a compiler built from the tree, because the seed does not know the new runtime functions; the fixed point `s1 == s2` starts one generation after the seed: seed -> yumic_tree -> s1 -> s2 identical).

### Round 23: reference recordings instead of porting every test module (G.3)

Idea: the Python tests of the native build run the reference (`python3 yumiscript.py run`) on a program and compare. The reference run is recorded once, and replayed with YumiScript tools only.

- `devtools/classify_tests.py` classifies the test methods (heuristic over source text) into `oracle-run`, `environment`, `internals`, `other`; the table is `docs/TEST_CLASSIFICATION.md` (`--check` fails when it is stale).
- `devtools/record_reference.py` hooks `subprocess.run` while the existing unittest modules run and records every reference run (program or its temporary directory, arguments, stdin, status, standard output, first stderr line); a run that differs on a second take is left out. `devtools/merge_reference.py` merges recordings, makes them independent of the checkout path (`{ROOT}`, `{RELROOT}`) and moves unusable runs to `excluded` with a reason. Python is needed only for these two.
- `selfhost/build/replay.yus` (`mtest` format): `--mode native --compiler YUMIC` builds every program with the native compiler and runs it in a clean environment (`PATH=/nonexistent`, cwd `/`, stdin, timeout); `--mode vm --runner YUMISCRIPT` runs `yumiscript run`. The position prefix `FILE:L:C: ` and the division text are normalized as in the Python tests. A compile refusal "unsupported" is a skip, any other compile error is red.
- `tests/test_native_manifest.py`: the manifest is well formed and the table is current; every recorded run replays natively with the reference verdict; mutations (output, status, stderr line, changed or missing program) are red and only the changed run turns red; a slice replays on the VM; usage errors.
- Honest figures and what remains: `docs/TESTING.md` (section "Что остаётся без Python").

## Reading ZIP and wheel files back (G.2 / G.3)

`selfhost/build/zipreader.yus` reads ZIP and wheel files without Python: `release zipcheck FILE [--root DIR] [--wheel W.whl] [--names LIST] [--list]` inflates every member (stored or deflated, `deflate.yus`), checks CRC-32 and sizes, the local header against the directory, names (`..`, absolute, backslash, drive letter, control characters, duplicates, invalid UTF-8) and, for `.whl`, the RECORD hashes; with `--root` it compares names, order, modes and bytes with what `release zip` / `release wheel` write for that tree. `release unzip FILE DIR` extracts with the unix modes after checking everything (nothing is written if one member is unsafe or damaged; symbolic links are refused). `release check DIR VERSION --read` (used by `artifacts`) reads the ZIP and the wheel of an artifact folder back, and the wheel inside the ZIP must be the wheel file. Not supported, reported as errors: ZIP64, encryption, methods other than stored and deflate, multi-disk archives. Speed: 1306 members / 20.8 MB read back and compared in about 7 s. `tests/test_zipreader_yumiscript.py` compares with Python zipfile (both directions, damaged CRC, truncation at 8 places, `..` names, unicode names).
### Round 23 (continued): recordings of tool runs, `devtools/`

The recording tools are temporary and not shipped: `devtools/` (Python) is outside every pattern of the release inventory (`tests/test_native_manifest.py::test_devtools_are_not_in_the_release`), while `tests/manifests/**` and `selfhost/build/replay*.yus` are part of it. Python is needed to TAKE a recording only; replaying needs the YumiScript tools only.

- `devtools/record_tools.py` hooks `subprocess.run` while an existing unittest module passes. A binary is a YumiScript tool when the same run built it from a repository source (recognised by the hash, so copies count). The runs of one test form a session: argument list, working directory, environment, standard input, what the test itself changed in its temporary directories between two runs (files with permission bits, removals, symlinks), the result and the tree after every run (kind, permission bits, content hash). Paths are normalised (`{ROOT}`, `{T<i>}`, `{TOOL:src}`); copies of repository files are stored as references. A test that did not pass records nothing.
- `selfhost/build/replay_tools.yus`: builds the needed tools from the repository, gives every session its own directories and its own copies of the tools under the recorded names, repeats the steps with a clean environment (`PATH=/usr/bin:/bin`), compares status, output (elapsed times masked) and every file. It reads several manifests; a step has a 120 s limit in the replay of the full manifest.
- `devtools/merge_tools.py`: masks times, moves the sessions that depend on the repository's own sources to `excluded`, and, given the log of a replay, the sessions that do not reproduce in a clean directory. The shipped manifests were replayed twice without a red session.
- `tests/test_native_manifest_tools.py`: shape, whole-manifest replay, nine mutations (output, error text, status, file hash, extra and missing file, permission bit, fixture file) and usage errors.

