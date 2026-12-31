# YumiScript — Security Audit Report (audit of 0.6.0, fixes in 0.6.1 and 0.6.2)

Date: 2026-12-16 (final). Audited code: release tag `v0.6.0` (commit `64c7b1d`). Fixes: branch `security/fixes-0.6.1` of the private
repository (version 0.6.1); nothing merged into `main`, tag `v0.6.0` unchanged, nothing published. Platform: Linux x86-64
(16 cores, shared machine). Auditor: the project's own engineering (internal audit, not an independent third party).

**This report does not claim that YumiScript is free of vulnerabilities.** It lists what was checked, how, with which
result, and what remains unverified.

No version before 1.0.0 was published in the official repository; where this report calls 0.6.0 to 0.6.2 released, it means the versions that were prepared for it.

## 1. Summary

| | |
|---|---|
| Components reviewed | 14 (section 2) |
| Findings of the audit | 13: 0 Critical, 0 High, 1 Medium (servers), 6 Low, 6 Informational (section 3), plus 2 defects found while fixing them (section 3, SEC-14, SEC-15) |
| Crashes by signal or memory-safety failures | **0** in every run of the audit and of the fixes |
| Fixed in 0.6.1 | SEC-01, SEC-02, SEC-03, SEC-04, SEC-05, SEC-06, SEC-11, SEC-12 (SQLite part), SEC-14, SEC-15; SEC-09 resolved on the server; SEC-10 closed as not a defect |
| Mitigated, not closed | SEC-07 (big-integer multiplication fast; no per-request CPU limit) |
| New permanent checks | runtime sanitizer mode `YUMI_HEAP_CHECK=1`, coverage-guided fuzzing of the compiler, soak test of servers, weekly CI campaign (section 6) |
| Full regression of 0.6.1 | PASS (section 5.3) |
| 0.6.2 | SEC-07 and the rest of SEC-02 closed (per-request CPU limit, kernel memory limits); SEC-19 (memory cost of request bodies) found and fixed; 3 more defects found during the work fixed; full regression PASS (section 10) |

## 2. Components and what was checked (audit of v0.6.0)

| Component | Checks (method) | Result |
|---|---|---|
| Lexer, parser, analyzer, compiler (`selfhost/`) | mutation fuzzing of `check` / `compile` / `build` (2 000 mutants + 30 structured stress inputs), differential fuzzing of generated programs vs the reference (1 600 programs), deep-nesting and huge-literal inputs | no crash, no silent failure; compile time grows quadratically with very large literals (SEC-01) |
| Bytecode loader of the reference / VM | Atheris-style harness on `bytecode.loads` with mutated images (≈ 27 000 runs) + existing tests for forged bytecode | all rejected with the documented error |
| Native runtime: memory | review of `rt/` (allocation by `mmap` RW only, guard pages under coroutine stacks, no executable mappings), ELF segments (W^X, NX stack), tests of bounds, huge allocations, integer overflow (promotes to big integers), recursion guard at stack limits 256 KiB…unlimited, invalid UTF-8; 400 000-iteration allocation loop stays at 12 MB RSS | OK; OOM is fatal, not catchable (SEC-02); executables are not PIE (SEC-03) |
| Concurrency | green threads on one OS thread (no data races between them by construction); multi-process workers; existing tests of shared SQLite sessions and limiters under `BEGIN IMMEDIATE`; poll / descriptor-exhaustion tests | OK in the tests; no thread-sanitizer equivalent (residual risk R3) |
| `std.files` | NUL in paths, 8 MiB read bound on endless devices, writes through a private temporary file, symlink not followed on write, 0755 only for regular files | OK |
| `std.process` | argv without a shell, option-like arguments, environment injection, descriptor inheritance (only 0/1/2), forged handles, zombies, timeouts killing grandchildren | OK |
| `std.net`, `std.http` client, `ecosystem/http` server | timeouts, address/port validation, line length limit, connection storms, slow / vanishing peers, head 16 KiB / 100 headers / body limits, `Transfer-Encoding` + `Content-Length` together refused, CR/LF/NUL in header values refused, `file:` URLs and CR/LF in URLs refused, no secret from the URL in error texts | OK |
| TLS (`yhp-tls` → `openssl s_client`) | review: chain and host name always verified (`-verify_return_error`, `-verify_hostname` / `-verify_ip`), TLS ≥ 1.2, no switch to disable verification; `openssl` looked up in fixed system paths first | OK (depends on the system OpenSSL — R4) |
| `std.web` | static files (`..`, dot-files, NUL, backslash refused; `realpath` must stay inside the root), session cookie `HttpOnly; SameSite=Strict` (+`Secure` option), body limits, styled 413/431 | OK |
| Telegram (`std.telegram`, `ecosystem/telegram`) | initData: HMAC-SHA256 compared in constant time, duplicate fields, hash format, `auth_date` freshness, optional one-time use; webhook secret compared in constant time; bot token never in error texts | OK |
| `std.crypto` | randomness from `getrandom(2)`; `crypto.equal` constant-time (reads the whole longer text); SHA vectors and block boundaries vs hashlib; PBKDF2 argument limits | OK; PBKDF2 iteration ceiling 10⁸ (KL-27, accepted) |
| Parsers of untrusted data | JSON nesting > 9 998 refused (200 000 tested); XML `DOCTYPE` refused (no entity expansion, no external entities — billion laughs and XXE tested); regex backtracking step limit (catastrophic `(a+)+$` tested); gzip output ≤ 8 MiB (64 MiB bomb tested); integer text ≤ 4 300 digits like CPython | OK |
| Package manager `yumiscript-ypm` | review: package and source-file names validated (`src/…`, no `..`, reserved names, length), no symlinks, archive size and file-count limits, snapshots verified by SHA256 digest, remote registries HTTPS-only (HTTP only on loopback), redirects refused, optional Ed25519 signatures | OK; signatures not required by default (SEC-06) |
| Confidential data | export scanner (`scripts/export_public.py`) and secret scan of the public tree, the source archive, the wheel, the examples and the three executables: no server paths, hosts, accounts, keys or tokens (only test fixtures) | OK; one throwaway test TLS key remains in the *private* history (SEC-08) |
| Build and release | compiler rebuilt from `v0.6.0` with the release compiler: byte-identical (SHA256 `d7beafbd…`); two independent release builds were identical (release evidence); `SHA256SUMS` + Ed25519 signature (`RELEASE_VERIFICATION.md`); SBOM `sbom/yumiscript-0.6.0.spdx.json` | OK |
| GitHub / CI | workflow permissions (`contents: read` everywhere), action references, credential persistence, dependency updates | SEC-04 fixed for review |

## 3. Findings and their status in 0.6.1

| ID | Severity | Component | Finding | Status in 0.6.1 | Evidence of the fix | Residual risk |
|---|---|---|---|---|---|---|
| SEC-01 | Low | compiler | Build time was quadratic in the size of one literal / one block (map literal of 50 000 keys: 35 s; 200 000 statements > 30 s; CWE-407). | **fixed**: five places that built lists by repeated concatenation now use builders (code generator string table and value-use table, module statement list, block list, block labels, the driver's import list) | 50 000-key map 35 s → 2.3 s; 200 000 statements ≈ 12 s (linear); `fuzz_mutate.py stress` 0 findings; coverage fuzzing 0 timeouts | a service that compiles untrusted code still needs its own time and memory limits (any compiler does) |
| SEC-02 | **Medium** for servers | native runtime | Running out of memory ended the process instead of raising a catchable error (CWE-400). | **fixed** for the cases a program can cause: (1) sizes from program data (`text * n`, `list * n`) are checked before allocation; (2) growth of a list, map, byte buffer or string is checked before it changes anything; (3) gradual growth: a soft limit (heap limit − max(1/8, 8 MiB)); above it every loop round of the program's own code collects and throws `out of memory`; with green threads the error goes to the thread that allocated most since the pressure began | `test_hardening`: repetition, gradual growth (list builder, map, string — each caught twice, the program goes on), four growing `std.tasks` tasks (each gets the error, the main program goes on) | out of memory inside the runtime itself or an OS limit below `--heap-limit` still ends the process; the loop check costs up to ≈ 20 % in an empty loop, 0–5 % in ordinary code; loops of the standard library are not interrupted (their large allocations still are) |
| SEC-03 | Low | back end | Executables were `ET_EXEC` at a fixed address (no PIE). | **fixed**: static position-independent executables (`ET_DYN`, every reference RIP-relative, no relocations, no loader); the kernel randomises the load address | code address differs on every start; compiler fixed point s2 == s3; byte-identical builds; ELF checks of the test suite now require `ET_DYN` | AArch64 output (emulator only) stays `ET_EXEC` |
| SEC-04 | Low | CI | Actions referenced by movable tags; token kept in `.git/config`; no dependency updates. | **fixed** | SHA-pinned actions, `persist-credentials: false`, `dependabot.yml` | GitHub account settings (2FA, rules) not yet applied |
| SEC-05 | Info | licensing | `native_runtime/Cargo.toml` declared MIT. | **fixed** (GPL-3.0-only) | file | — |
| SEC-06 | Low | package manager | Signatures were verified only when trusted keys were set. | **fixed**: a package from an `https://` registry must be signed unless `YUMI_YPM_ALLOW_UNSIGNED=1` | `test_net3_registry_ports.yus::test_https_registry_requires_signed_packages_by_default` over a local HTTPS registry: refused, nothing installed; with the explicit opt-out installed; 97 ypm tests | no public registry exists yet; key distribution is the user's task |
| SEC-07 | Low | numbers / std.crypto | CPU exhaustion if clients choose huge big-integer operations or PBKDF2 iterations. | **mitigated**: Karatsuba multiplication | `10 ** 1000000 % 7`: 31 s → 1.4 s; 250 random products identical to Python | no per-request CPU deadline in servers; PBKDF2 ceiling 10⁸ unchanged (documented) |
| SEC-08 | Info | private repository | A throwaway test TLS key in old private commits. | no action | not in the tree or any package | the key must never be reused |
| SEC-09 | Info | development server | Processes left by old test runs. | **resolved**: all stopped after checks; the test PostgreSQL (`/tmp/bd-pg`, no client connections, owned by the test toolchain) stopped cleanly with `pg_ctl stop -m fast`, **data kept** (40 MB) | `server stopped`; data directory present | — |
| SEC-10 | — | harness | "Program does not end on SIGINT": the harness started programs with SIGINT ignored. | **closed — not a defect** | test pins both behaviours | — |
| SEC-11 | Low | test suite | `test_net4_http_ports` left `openssl s_server` orphans. | **fixed** | re-run: 0 processes left | — |
| SEC-12 | Info | SQLite helper / regex | Functional differences found by fuzzing. | SQLite part **fixed** (38 → 1, by design); regex texts → backlog | `fuzz_features.py sqlite` | regex error texts differ in 1 case |
| SEC-13 | Info | fuzzing harness | Python's `re` (oracle) hung on one seed. | harness uses a per-seed time limit | — | — |
| SEC-14 | Info | runtime sanitizer (new in 0.6.1) | While bringing up `YUMI_HEAP_CHECK`, an un-zeroed raw block freed by `process.run` was reported as a double free (a false positive of the new mode, not a runtime defect). | **fixed**: un-zeroed raw allocations get a distinct fill pattern | the compiler builds itself under the mode; 143 examples identical with and without it; injected use-after-free and double-free are still found | — |
| SEC-15 | Low | runtime + std.tasks (found in 0.6.1 work) | With several green threads growing at once, the out-of-memory error could be thrown inside the scheduler's own loops, outside any `try`: the whole program ended. | **fixed** (see SEC-02: error to the heaviest green thread; library loops do not poll) | `test_growth_inside_green_threads_fails_those_threads_and_the_program_goes_on`; 2 × `test_native_tasks` + `test_native_threading` OK | — |

## 4. The fixes (branch `security/fixes-0.6.1`)

| Commit | Content |
|---|---|
| `e44bfe2` | SEC-02 repetition reserve, SEC-06, SEC-10 harness, SEC-11, SEC-12 SQLite |
| `b940a8f` | SEC-02 soft limit and loop check; SEC-01 builders |
| `a34dfed` | SEC-03 static PIE; SEC-07 Karatsuba |
| `9998324` | runtime sanitizer mode `YUMI_HEAP_CHECK=1` with injected-bug tests |
| `79414e7` | coverage-guided fuzzing (`yumic --coverage`, `fuzzing/native/covfuzz.py`); version 0.6.1 |
| `ac15578` | SEC-14; SEC-06 test over HTTPS; soak test tools |
| `909a5fe` | permanent security workflow (section 6) |
| `190bc30` | SEC-15; ELF checks expect `ET_DYN`; release notes 0.6.1 |
| `a2a890f` … `d41008b` | recorded expectations taken again for the new tree and seed, test expectations that followed SEC-02 / SEC-03 / SEC-06 and the version, all justified in `docs/security/REFERENCE_CHANGES_0.6.1.md`; the export tool left out of the source archive; zones of the Python security tools |

Every change of the runtime or compiler was followed by regenerating the runtime bundle and re-seeding the compiler
(fixed point s2 == s3).

## 5. Tests after the fixes

### 5.1 Targeted runs

| Run | Result |
|---|---|
| `tests/security` (75 tests incl. 12 of `test_hardening`) | OK |
| `test_native_tasks` + `test_native_threading` (11 tests, twice) | OK both times (one earlier run under heavy parallel load had a failure that did not repeat; it is re-checked by the full regression run alone) |
| concurrency stress: 300 tasks, 50 cancelled (every `finally` ran), 40 deadlines, a queue of 800 items with 8 workers, 64 nested `gather` | output identical with and without `YUMI_HEAP_CHECK=1 YUMI_GC_STRESS=97` |
| 1 100 tasks under a 2 GiB address-space limit | catchable `cannot allocate a stack for a green thread` after ≈ 900; the program goes on |
| all examples under `YUMI_HEAP_CHECK=1 YUMI_GC_STRESS=97` (`fuzzing/native/heapcheck_examples.py`) | 151 built, 143 run: 143 identical output, **0 heap-check findings**; not run: 8 servers / interactive programs, 3 examples that are deliberately unsupported natively |
| coverage-guided fuzzing, `check` mode, 60 min | 122 559 executions, 0 findings, 1 297 → 1 535 basic blocks reached |
| coverage-guided fuzzing, `compile` mode, 60 min | 120 324 executions, 0 findings, 1 088 → 1 304 basic blocks reached |
| `fuzz_mutate.py stress` (huge literals, deep nesting, many statements) | 0 findings |

### 5.2 Long load tests (isolated, localhost only; `tests/load/soak.py`)

Each run: 60 minutes, well-behaved clients (create / list / read / delete notes), hostile connections every few seconds
(garbage, 20 KB header, `Transfer-Encoding` + `Content-Length`, negative length, 2 MB body, path traversal, `%`-paths,
500 headers, deeply nested JSON, TLS bytes on a plain port) and slow-loris clients.

| Server | Requests OK | Failed | Hostile connections | Bad answers to hostile input | RSS growth, 2nd half | fd growth, 2nd half | Verdict |
|---|---|---|---|---|---|---|---|
| `examples/apps/notes_api` | 1 312 525 | 0 | 8 368 | 0 | −1.6 % (≈ 20 MB) | +5 | PASS |
| `tests/load/webnotes.yus` (std.web) | 3 258 757 | 0 | 8 201 | 0 | +6.5 % (≈ 31 MB) | −5 | PASS |
| `notes_api` under `YUMI_HEAP_CHECK=1` | 1 137 960 | 0 | 8 291 | 0 | +1.7 % (≈ 19 MB) | +10 | PASS, 0 heap-check findings |

The servers were built with the compiler of commit `ac15578`; the later change (SEC-15) only concerns programs with
several green threads under memory pressure.

### 5.3 Full regression of 0.6.1

The full verification of Stage G (`final_g`) ran on the frozen commit `b2e10ad`, alone on the machine, then the checks that the last
change could affect ran on the release commit `d41008b`.

| Check | `b2e10ad` (full run) | `d41008b` (release commit) |
|---|---|---|
| stage compiler from the seed; seed fixed point (s0 == s1 == s2 == s3) | PASS (`cicheck --native`: ALL CHECKS PASSED: hygiene, build, self-compile, regression, independence) | toolchain files unchanged (14 changed files: two tests, the Rust reference VM's version text, recordings, one document) |
| regression: every `test_*.yus` of the tree with the tools built from the commit | 249 / 249 passed, 1 118 tests inside, 0 skipped, 0 failed; `equiv_audit`: 0 counted cases not ok | 9 programs that read the tree or replay recordings (zones, release hygiene, layout, release snippets, replay of every reference run and tool session, every native manifest, release zip and wheel, artifacts): 9 / 9 passed |
| independence (empty chroot, no Python / Rust / C tools) | PASS | toolchain unchanged |
| second root (system programs only) | 222 passed, 0 failed, 27 skipped for absent facilities (the same as for 0.6.0) | toolchain unchanged |
| release artifacts built twice (different umask, different directory) | 8 / 8 byte-identical | 8 / 8 byte-identical; the three executables, the wheel and `elf-examples.tar.gz` are byte-identical to those of `b2e10ad`; only the source archive differs (it contains the changed files) |
| Python reference regression (171 modules and directories, incl. `native_bootstrap.py --quick`) | 169 passed, 2 failed (the Rust reference VM still said 0.6.0; the WebAssembly out-of-memory test expected the old fatal text) — both fixed in `d41008b` | **171 / 171 passed** (incl. `native_bootstrap.py --quick` and the Rust reference VM rebuilt from this commit) |

Expected results that changed, and why: `docs/security/REFERENCE_CHANGES_0.6.1.md`. No time limit of a test was changed, no test was removed or
weakened.

## 6. Permanent security control (for every future version)

- `.github/workflows/security.yml`: on every pull request the security tests, the fuzz-regression corpus and the compile-time
  stress inputs; every week coverage-guided fuzzing (2 × 60 min), mutation and differential fuzzing, runtime fuzzing against
  independent oracles, all examples under `YUMI_HEAP_CHECK=1`, and a 15-minute soak of the notes API server; results kept
  30 days. Heavy jobs run only in the public repository (free runners) or when started by hand.
- `YUMI_HEAP_CHECK=1` (sanitizer mode of the runtime) and `yumic --coverage` ship with the toolchain.
- Release rule: no release unless the full regression run (section 5.3) is PASS on the release commit and the weekly campaign
  of that commit has 0 findings.

## 7. Not checked yet, and remaining risks

Not done:
- an **independent third-party audit**, penetration test or certification;
- OSS-Fuzz / ClusterFuzzLite integration (the native toolchain has its own coverage fuzzer; its volume, ≈ 240 000 executions,
  is far below mature projects);
- a race detector: green threads run on one OS thread, so data races between them are impossible by construction, but
  logical races (order of ready tasks) are not checked automatically;
- platforms other than **Linux x86-64** (AArch64 under an emulator only; macOS, Windows, WebAssembly not verified);
- soak tests longer than one hour and with real networks; external services (Telegram, AI providers, PostgreSQL over the network)
  were tested against local simulators only;
- the system `openssl` / `sqlite3` on users' machines (YumiScript calls them);
- formal review of cryptographic code;
- GitHub account and build-server hardening (2FA, branch rules): instructions given, settings not yet applied.

Remaining risks: R1 the sanitizer mode covers the heap, not every runtime invariant; R2 fuzzing volume; R3 no per-request CPU
limit (SEC-07); R4 dependence on system TLS and SQLite; R5 internal audit only; R6 single audited platform; R7 out of memory
inside the runtime itself is still fatal.

## 8. Comparison with Python, Rust and Go (where YumiScript stands)

| Practice | CPython / Rust / Go | YumiScript 0.6.1 |
|---|---|---|
| Vulnerability policy, private reporting, advisories | yes | yes (`SECURITY.md`, GitHub PVR, GHSA) |
| Signed releases, checksums | yes | yes (Ed25519 SSH signatures, SHA256) |
| Reproducible builds | Go, Rust: yes; CPython: partly | yes (byte-identical) |
| SBOM | CPython: yes; Go/Rust: tooling | yes (SPDX 2.3) |
| Continuous fuzzing | OSS-Fuzz | weekly CI campaign incl. coverage-guided fuzzing (own tool) |
| Sanitizers / race detector | ASan builds, Go `-race` | heap sanitizer mode; no race detector (single OS thread) |
| PIE / ASLR of code | yes | yes (static PIE) |
| Catchable out-of-memory | Python: yes; Go/Rust: abort | yes for program-caused growth; fatal inside the runtime |
| Independent security audits | yes | not yet |

## 9. How to reproduce

```sh
export YUMIC=$PWD/bootstrap/yumic-seed
(cd tests/security && python3 -m unittest test_security test_security_poll_kdf test_fsprobe test_hardening -v)
(cd tests/fuzz && python3 -m unittest test_fuzz_regression test_runtime_fuzz test_int_text -v)
python3 scripts/fuzz_mutate.py stress
python3 fuzzing/native/covfuzz.py --seconds 3600 --jobs 3 --mode check --out fuzz-out/cov-check
python3 fuzzing/native/covfuzz.py --seconds 3600 --jobs 3 --mode compile --out fuzz-out/cov-compile
python3 fuzzing/native/heapcheck_examples.py --out fuzz-out/heapcheck
yumic build examples/apps/notes_api/notes_api.yus -o notes_api --profile=v3
python3 tests/load/soak.py --exe ./notes_api --args="--port 0" --minutes 60 --public "$PWD/tests/fixtures/static_site" --out fuzz-out/soak
python3 scripts/fuzz_diff.py run --seeds 90000:90400 --jobs 4
python3 scripts/fuzz_runtime.py all --seeds 2000:2050
```

## 10. 0.6.2: the open items of 0.6.1

Version 0.6.2 (branch `dev/0.6.2`) closes the two items 0.6.1 left open (SEC-07 CPU time, SEC-02 rest) and changes nothing else in the
language. Fully verified commit: `8292fb5` (section 10.3); the release commit differs from it only in documents.

### 10.1 Changes

| Item of 0.6.1 | Status in 0.6.2 | Evidence | Residual risk |
|---|---|---|---|
| SEC-07: no per-request CPU limit | **closed**: `web.cpu_limit(app, s)` answers 503 when a handler has used `s` seconds of CPU; `web.timeout` now also interrupts a computing handler (504, as the reference). A CPU-time interval timer (SIGPROF every 10 ms of CPU) is armed only while a limit is set; its handler, emitted by the code generator, only stores 1 into the runtime's attention flag; the next loop round of the program's code ends the handler with the deadline unwinding (`catch` does not take it, `finally` runs) | `test_hardening.CpuLimits` (503 within 0.9 s for a 0.3 s budget, twice, the server goes on; 504 for a computing and for a sleeping handler); soak with both limits set (10.3) | a single long runtime operation (one huge multiplication) is ended only after it returns; SIGPROF can interrupt a system call (SA_RESTART restarts reads and writes) |
| SEC-02 rest: a kernel limit below the heap limit was fatal | **closed**: once the heap passes 32 MiB the heap limit follows 3/4 of RLIMIT_AS and of the cgroup v2 memory limit; under a known kernel limit large allocations map before anything changes; a 16 MiB emergency reserve keeps the collector's tables possible | `test_hardening`: `ulimit -v` 200 MB and 400 MB give three catchable errors and the program goes on (0.6.1 ended); 120 MB checked by hand | out of memory for the collector's own tables after the reserve is used is still fatal |
| Loop-check cost | measured, not improved: the check now compares in place (no register); no measurable change against 0.6.1 | best of 5 user-CPU runs: empty counting loop 0.6.0 1.03 s, 0.6.1 1.14 s, 0.6.2 1.23 s (busy machine, ± 10 %); map / call / list code equal within noise | an empty loop costs 10–20 % more than without the check |
| Platforms other than Linux x86-64 | the new runtime calls are translated or refused honestly: ARM64 has no green threads (as before), the Darwin layer refuses `getrlimit` / `setitimer` at compile time, WebAssembly has no signals; a CPU budget is refused there with an error instead of being ignored | `tests/platform` 149 tests, 0 failures (7 Windows tests skipped: Wine not prepared, as in 0.6.1) | the CPU limit protects only Linux x86-64 servers |

### 10.2 Defects found during the work (all fixed before release)

* SEC-16 — a scratch buffer of the coroutine runtime was allocated with 32 bytes instead of 256; the timer's structures overwrote a
  neighbouring object (the server crashed on the request after an interrupted one). Found by the first web test, fixed before any commit.
* SEC-17 — found by the first full run (`10fe2fc`): the new runtime code did not build for ARM64 (`setitimer` not translated, the
  handler-address pseudo calls unknown) nor for WebAssembly (the in-place operand of the loop check unknown), and the Darwin tables did
  not classify the two new calls. Programs using `std.web` failed to compile on those targets; Linux x86-64 was not affected.
* SEC-18 — found by the same run: large-allocation checks mapped memory ahead even without a kernel limit; a reservation not taken by
  the next allocation was unmapped again, which fragments a WebAssembly host's memory until it is exhausted. Mapping ahead now happens only
  under a known kernel limit (on Linux this also removes one map / unmap pair per container growth).
* SEC-19 (Medium, availability; present since 0.6.0) — found while explaining the memory reading of the first soak with limits: the HTTP
  server kept received bytes as a list of integers (8 bytes of heap per byte) and read every body up to 9 MiB before `std.web` refused it.
  One 9 MB body raised the server to 170 MB, ten parallel ones to 1.06 GB. Fixed: byte buffers, bodies over the limit of their route dropped
  as they arrive (same 413, connection usable), JSON and form bodies as text without a list, exact-capacity multipart parts. Before/after
  and the leak check: `docs/security/SOAK_MEMORY_0.6.2.md`; tests: `tests/security/test_hardening.py` `RequestBodies` (fails on the old
  build with a 1 GB peak).

Every expected result changed in 0.6.2 is listed with its reason in `docs/security/REFERENCE_CHANGES_0.6.2.md`.

### 10.3 Tests of 0.6.2

All results below are for one commit, `e8518a6` (seed `b6fbb6fcf5b1e612`), which contains the SEC-19 fix (`docs/security/SOAK_MEMORY_0.6.2.md`).

| Check | Result |
|---|---|
| Full run of `e8518a6` | YumiScript tests 249 / 249 jobs, 1118 inner tests, 0 failed, 0 skipped; `cicheck --native` all checks passed (fixed point s0 == s1 == s2 == s3); independence in an empty root PASS; equivalence audit ok |
| Python reference regression of the same commit | 171 / 171 (incl. `tests/platform` and `native_bootstrap --quick`) |
| Reproducible release | two builds byte-identical, 8 / 8 files |
| Independence, second root (information only) | 222 passed / 0 failed / 27 skipped, as in 0.6.1 |
| Sanitizer mode (`YUMI_HEAP_CHECK=1`, GC stress) on `e8518a6` | 144 examples run twice (normally and with the heap check plus GC stress): outputs identical, 0 findings (151 built, 3 do not build natively, 7 servers or interactive programs are not part of the campaign; the earlier run of 8292fb5 had 143 and 8) |
| New tests | `tests/security/test_hardening.py::RequestBodies` (3 tests): a 9 MB hostile body, ten parallel ones, and a keep-alive connection after a 413. They pass with the new compiler and fail with the old one (peak 1 GB) |
| Memory of request bodies, before and after the fix | 10 parallel 9 MB hostile bodies: 1058 MB before, 6.1 MB after; one 9 MB body: 170 MB before, 5.1 MB after (`docs/security/SOAK_MEMORY_0.6.2.md`) |
| Soak, 60 min, `std.web` notes server with `cpu_limit(2)` and `timeout(10)`, candidate before the fix | first run: memory criterion **FAIL** (+30 % against 20 %); repeat: PASS (+19.6 %). Diagnosis: not a leak (after a full collection the heap stays near 3.4 MB); the cause was the bodies of hostile requests (list of integers, up to 9 MB read before the 413) |
| Soak, 60 min, with the SEC-19 fix | 3 268 475 requests, 0 failed, 8 258 hostile connections, 0 bad answers, RSS 9–15 MB, growth +9.8 % PASS |
| Leak check, 60 min, with the fix and a full collection every 5 s | 3 252 460 requests, −0.03 % PASS; heap after collection: median 3.41 MB / 3.47 MB (two halves), maximum 5.9 MB |
| Throughput, before and after, three 1-minute soaks each | 53 954 / 55 230 / 55 188 before; 60 689 / 56 270 / 56 901 after: no loss |

The memory criterion of the soak script was not changed. The first run failed it; the cause was found and fixed, and the same script with the same limit passes.

### 10.4 Still open after 0.6.2

The items of section 7 stay open except those closed above; in particular the audit is internal, no external review was made, and only
Linux x86-64 is built, tested and protected by the CPU limit. The soak script's memory criterion compares two single samples and is
sensitive to short peaks (`docs/security/SOAK_MEMORY_0.6.2.md`); a criterion over the whole trend is planned, the current one stays as it
is until then. Bytes are lists of integers in YumiScript (8 bytes per byte): an accepted 8 MB upload still costs about 130 MB while it is
handled (two such lists: the body and the file); a compact representation of byte lists is proposed for stage H.

## SEC-20 (0.7.0): an atomic write replaced a device

* **Where:** the runtime's atomic write (`rt_write_atomic`, `std.files.write_text` / `write_bytes`, the output of `yumic build`), the Python and the Rust references.
* **Effect:** a new file is renamed over the target. With the right to write into the directory (root for `/dev`), a target `/dev/null` became an ordinary file:
  other programs then read what the last writer left there and fill the device file system. Found on the project's own test machine, where a build with
  such an output did this; `sqlite3 -init /dev/null` then failed with syntax errors.
* **Severity:** high for programs that run as root with a path from outside, none for an ordinary user (no right to rename in `/dev`).
* **Fix:** an existing target that is neither an ordinary file nor a directory is opened and written to, never replaced or created.
* **Test:** `tests/test_native_system.py` `test_a_device_or_a_pipe_is_written_to_and_never_replaced` (a link to the device and a pipe; fails with the old runtime).
* **Affected:** every version before 0.7.0. Until the update: do not give a path below `/dev` as an output, do not run builds as root.

## SEC-21 (0.7.0): a waiting green thread wrote into a freed table

* **Where:** `selfhost/native/rt/coro.yus` (`co_block`, `co_poll`, `co_sleep`, `rt_coro_park`). The table of the green threads doubles when it is full (at 8, 16, 32 … threads).
  A thread that was waiting at that moment kept the address of its old record and, when it woke, cleared the record there: in memory the collector had
  freed. Its real record kept the finished wait, among other things the address of a freed list of descriptors.
* **Effect:** a program that serves or starts more than eight things at once could: end a wait at once (`std.process.read_line: timed out`), take one database answer for
  the next one's (`sqlite: out of step`), or damage its heap and stop with a memory fault. In a server the number of threads follows the number of clients, so remote clients can cause it.
* **Severity:** high (remote stop of a server; wrong answers inside the program are detected by the sequence number of the SQLite client and become errors).
* **Found by:** the full check of a 0.7.0 candidate on a loaded machine: the reference REST API stopped during eight parallel registrations.
  Under the same load it stopped in 13 fresh servers before the fix (the last of them were numbers 42, 43, 106 and 121 of four series) and in 0 of 420 after it, with and without `YUMI_HEAP_CHECK=1`.
* **Fix:** the record is looked up again after every wait; a cancelled or timed out wait clears its descriptor list before the unwinding.
* **Fixed with it:** `read*`, `accept` and `send` of a handle that another green thread closes during the wait: an error (`EBADF`) instead of a read into a freed buffer
  or a write to a descriptor number that may already belong to another connection. Found by reading the code; no failure was observed.
* **Test:** `tests/test_native_coroutines.py` `test_waiting_threads_survive_a_growing_table` (needs no load; its first program fails with the old runtime every time).
* **Affected:** 0.6.0, 0.6.1 and 0.6.2 (the code is the same there; earlier versions were not checked). There is no setting that avoids it except fewer than eight threads at a time.

# 0.8.0: what is new since 0.7.0 (2026-12-23)

Internal review by the project itself, on Linux x86-64, loopback only, with made-up secrets. Every line of the first table is a test in `tests/security/test_new_in_080.py`
(`cd tests/security && python3 -m unittest -v test_new_in_080`). All findings below were repaired before the release. **SEC-23 and SEC-27 are in 0.7.0 and earlier versions too: update servers.**

| Part | Attacks | Result |
|---|---|---|
| `std.archive` | names that lead outside (`../`, `/`, `C:`, backslash, NUL, escape codes), links, devices, one name twice, links that lie in the folder already, sizes that lie, 300 MB in one and in ten entries, set-uid modes, 150 damaged archives | refused before anything is written, or unpacked without the special right; SEC-26 found and fixed |
| `std.html` | 200 000 unclosed tags, list items, wrong closing tags, attributes, 1 000 000 `&`, a selector with many ways up, 200 random pages | SEC-24 found and fixed |
| Parameters of `web.get` … `web.delete` | other notations of numbers, `nan`, `inf`, 4000 and 250 000 digits, a value twice, wrong types in JSON, broken UTF-8 | 404, 422 or 400; deep nesting: SEC-22 found and fixed |
| `web.page`, `ui.html` | `</title></style></script>` and quotes from a visitor in the title, a text and a link | stays text |
| Origin | a POST and a WebSocket from another site, from `null`, `Sec-Fetch-Site: cross-site`, a body as `text/plain` | 403, 415 |
| `ui.account` | addresses of other servers for a request with the token | SEC-25 found and fixed. A repeated sign-in is refused by `tg.verify_init_data(..., store)`; the templates do so unless `MINIAPP_REPLAY_GUARD=0` |
| `std.clib` | wrong signatures, unknown functions, borders of a buffer, sizes | refused. A signature that is well formed but wrong cannot be noticed (YEP-0019) |
| `parallel.map` | a killed program with workers of workers, random numbers of the workers | the workers end; every worker has its own numbers |
| `files.append_text` | mask of a new file, a pipe as the target | kept |
| Errors | a map, an object, an address of a database or a request with a secret in it | the secret is not printed. What is printed is the value that was asked for: `int(token)`, `m[token]`, `testing.equal(token, ...)`, a file name |
| `yumiscript debug --dap` | who may connect | nobody: standard input and output, no socket |
| VS Code extension | a folder that is not trusted | the extension does not start there; it runs `yumiscript` without a shell |
| Phone kit | other files of the folder, `..`, endless lines, 300 silent connections, HTML in the name of the browser | only its pages. Everybody in the same network can see them while the window is open: they hold nothing personal |

The files `_more_*.yus` of `selfhost/std` add functions to the library **while the compiler is built**; a program or a project cannot bring one along. Read, not attacked.

## SEC-22 (after 0.7.0, never released): a deeply nested JSON body ended the server

* **Where:** `rt_json_value` and `rt_json_array` in `selfhost/native/rt/json.yus`, together with the 2 MiB stack of a green thread.
* **Effect:** one request of 20 KB, `{"a":[[[…]]]}` with 10 000 levels, ended the process: running out of the stack cannot be caught. Any route that takes JSON, no sign-in needed; the same for `json.parse` in a WebSocket handler or a task.
* **Cause:** the parser allowed 9998 levels, and faster code had made each level larger: a green thread came to about 9400. 0.7.0 got through all of them and answered 400.
* **Severity:** high (remote stop of a server).
* **Fix:** the parser asks before each level how much of the stack is left and keeps 16 KB. The text of the error is the old one, and `catch` gets it.
* **Test:** `Site.test_a_deeply_nested_body_does_not_end_the_server`, `tests/test_native_stack_use.py` (also inside deep calls, and under qemu for ARM64).

## SEC-23 (all versions): the answer 500 told the visitor what was thrown

* **Where:** `_error_body` in `selfhost/std/web.yus`, `error_body` in `yumiscript_core/web_ext.py`. HTML and plain text hid the text, a JSON answer carried it: `"message": "Thrown: app.yus:9:42: invalid literal for int() with base 10: 'sk-…'"`.
* **Severity:** medium: values, file names and lines of the program for everyone who can cause an error.
* **Fix:** the text stands in the log under the `request_id`; the answer has it only under `yumiscript dev`. **Test:** `Site.test_a_visitor_does_not_read_the_error`, `tests/test_native_web.py`.

## SEC-24 (`std.html`, never released): a hostile page took far more time than its length

* 200 000 unclosed `<div>` (1 MB) took 18 s, the same number of `<li>` below 499 elements 13 s; the selector `p div div div a` on 120 nested elements took 5.9 s, and every further word multiplies that. Now 0.6 s, 0.5 s and less than 0.01 s (one run each, busy machine).
* **Fix:** the parser remembers where the open elements of a name stand; `find` looks at every element once for every step of the selector. **Test:** `Pages`.

## SEC-25 (`ui.account`, never released): the token could go to another server

* `me.ask(method, address, ...)` took any https address and sent the token of the user along. **Fix:** only addresses of the own server, `/...`. **Test:** `Tokens`.

## SEC-26 (`std.archive`, never released): names of an archive

* An error printed the name of an entry with its control characters: commands for the terminal. `a//b` and `./a/b` stood beside `a/b` without being noticed as the same file. **Fix:** control characters are shown as `?`; both are refused. **Test:** `Archives`.

## SEC-27 (0.6.0 to 0.7.0): the memory of ended green threads was not always given back

* **Where:** `co_reap` in `selfhost/native/rt/coro.yus`. The record of an ended green thread kept addresses of its freed stack. When the system gave the same place to the heap, the collector took them for references and kept what lay there.
* **Effect:** up to 200 MB stayed in use in the experiment. A program near its limit then got `out of memory` at a line that needs almost nothing, and ended. It costs memory only: the code neither reads nor writes memory that is not its own.
* **Severity:** medium (a server that is close to its memory limit can stop; whether a visitor can bring that about was not measured).
* **Found by:** `tests/security/test_hardening.py`, `test_growth_inside_green_threads_fails_those_threads_and_the_program_goes_on`. It failed on the way to 0.8.0 and passes with the compiler of 0.7.0, although the fault is there too: it depends on the addresses that the system gives out.
* **Fix:** the addresses are cleared together with the stack.
* **Affected:** 0.6.0 to 0.7.0. No setting avoids it: rebuild the program with this compiler.

## Known and left

* On macOS and Windows `A` and `a` are one file: the later entry of an archive replaces the earlier one. Not tested there.
* `std.archive` checks for links before every file. Another program that changes the folder at the same moment can get in between: unpack into a folder of your own.
* A handler parameter with a default value can be set by every visitor: `fn(id: int, admin = false)` is a mistake of the program. The guide should say so.
* `web.app()` sends no content policy until the program asks for one.

# 1.0: what is new since 0.8.0 (2026-12-24)

Internal review by the project itself, on Linux x86-64, loopback only, with made-up secrets and an imitator of a mail server. Every line of the table is a test in `tests/security/test_new_in_100.py`,
`tests/apps/test_std_web_class_body.py` or `tests/apps/test_std_email.py`. **All are repaired. SEC-28 is in the released versions: update servers; the older halves of SEC-29 and SEC-32 are in 0.8.0; SEC-30 and SEC-31 were never released.**

| Part | Attacks | Result |
|---|---|---|
| `json.parse(text, Class)`, `json.load(path, Class)` | a class that holds itself with 100 to 9000 levels, in the main program and in a green thread; 200 000 objects; a name of 4 000 000 letters; 500 000 numbers with a text at the end; wrong types; keys of private fields | JSON deeper than 128 levels is refused; SEC-30 found and fixed |
| `json.encode`, `json.save` of objects | circles, private fields, objects with only private fields | an error, nothing is written |
| A class as the body of a request | `"admin": true` in JSON and forms, at every depth, escaped (`\u0061dmin`), twice, for functions and methods; a body as `text/plain`; other sites; `<script>` as the name of a field; no body; 3 MB | 422, 415, 403, 413; the value is in no answer and in no log |
| `std.email` | line breaks, NUL and commands in address, name, subject, reply address, name and kind of a file; two addresses in one; a text that looks like the end of the letter, a boundary or a command; answers before the TLS (the class of CVE-2011-0411); STARTTLS taken out of the offers; a wrong certificate, a wrong name, TLS 1.1; endless answers | refused or stays text, no password is sent; SEC-31 found and fixed |
| `std.secrets` | print, texts, lists, `struct`, 13 ways to an error, JSON, a Basic header, an address | SEC-29 found and fixed |
| `files.lines` | one line of 30 MB, `/dev/zero` under a limit of 1 GB, bytes that are no text | works, or an error that can be caught |
| `json.save` | a link in the place of the file, a folder that is not there, a value that cannot be written | the link is replaced and its target stays; a new file has the rights 0600; nothing half written is left |
| `yumiscript fix`, `yumiscript check` | links to folders and files outside, two links in a circle, control characters in names and lines, a file that is no text | links are not followed; SEC-32 found and fixed |
| The calls that lead to an error (YEP-0024) | a secret as an argument, as a default value and in a field | the path names functions and places, never a value |
| `struct` compared, printed, as a key | 128 levels, 1 000 000 levels made by the program | the first works, the second ends the program with an error and without a crash |

## SEC-28 (at least 0.6.0 to 0.8.0): keys of a map chosen by a visitor could make a server slow

* **Where:** `rt_hash` in `selfhost/native/rt/map.yus` for texts and numbers, `hash_int` in `native_runtime/src/collections.rs` for whole numbers in the Rust VM; the code is the same since 0.4.9, measured in 0.6.0, 0.6.2, 0.7.0 and 0.8.0.
* **Effect:** the place of a key in the table could be computed beforehand. A visitor who sends keys that all fall into one place makes the time grow with the square of their number: twice the keys take four times as long. 48 000 numbers in a body
  of 1 MB, the usual limit, kept the processor busy for about 2 seconds for each map (measured on a busy test server); a server works on nothing else meanwhile. Every route that takes JSON is affected; for numbers, a handler that uses them as keys. Forms are not: they take at most 128 fields.
* **Severity:** high for a public server (no sign-in needed; it costs time only, nothing is read or written).
* **Who stays on an older version:** a small limit for bodies (`web.limits(app, 65536)`) makes it 200 times less; `web.cpu_limit` ends such a request.
* **Fix:** two random words, drawn from the system for each process, go into the hash of every key, in native programs and in the Rust VM. Without a source of randomness there is an error, never a fixed value. The first form of the repair left numbers with a power of two between them slow in about one process of a hundred; the review found it, and one more mixing step ended it. Maps keep the order of their keys, so programs print the same.
* **Test:** `Bodies.test_numbers_that_fall_into_one_place`, `Bodies.test_texts_that_fall_into_one_place`, and for the Rust VM, whose map is another one, `NativeVM.test_numbers_that_fall_into_one_place`; `Bodies.test_no_distance_of_numbers_is_slow` (4200 maps in 150 processes, none may take twice the usual time): the time for 2n keys against n. Before the repair 4.2, 4.0 and 4.8 times, with the repair less than 3 (2 is ideal).

## SEC-29 (`std.secrets`, in 0.8.0 as `ecosystem/secrets`): forms of a key that `redact` did not know

* A key inside JSON, where `"` and `\` have a backslash in front, and a key in a Basic header (Base64 of `user:key`) were left in the text, although the documentation promised the second. `guard` and `assert_clean` missed them too.
* **Severity:** medium: a program that relies on `redact` for its log writes a key there. **Fix:** both are looked for, the Base64 at each of its three places. **Test:** `Secrets`.

## SEC-30 (`json.parse(text, Class)`, never released): a foreign name in an error

* The name of an unknown key stood in the error in full and with its control characters, and was compared with every field: megabytes in a log, commands for a terminal. **Fix:** at most 100 letters, control characters as `?`, no comparison above 40 letters. **Test:** `Objects.test_size`.

## SEC-31 (`std.email`, never released): words of the mail server

* What a server answered stood in the error with its control characters. **Fix:** they are shown as `?`. **Test:** `Letters.test_the_words_of_the_server_are_no_commands`.

## SEC-32 (`yumiscript check`, `yumiscript fix`): names and lines of a foreign project

* Names of files and lines of a program reached the terminal with their control characters. `check` and `lint` of 0.8.0 do that too; severity low, and `cat` does the same. **Fix:** shown as `?`. **Test:** `Tools.test_no_commands_for_the_terminal`.
* No attack, but found on the way: `yumiscript fmt` and `yumiscript fix --write` left a file with the rights 0600, so others could not read it any more. The rights stay now.

## SEC-33 (`std.web`, all versions from 0.6.0 to 0.8.0): a form that keeps a server busy

* **What:** the lines in front of a part of a `multipart/form-data` body were read in a time that grew with the square of their length. One specially made form, without a sign-in, kept the whole server busy for a
  long time, and every other visitor waited. Every site with a `POST`, `PUT` or `PATCH` route is concerned, also when it takes no files. Severity high. Checked by running 0.6.0, 0.6.1, 0.6.2, 0.7.0 and 0.8.0.
* **Fix:** these lines are read once from left to right and are at most 16 KiB for a part (400 otherwise). Files and fields are as large as before.
* **Until the update:** limit the size of a request at the proxy, or with `web.limits`. Servers must be built again with 1.0.
* **Test:** `tests/security/test_long_input.py`. It is not in the public copy: it holds the forms.

## SEC-34 (numbers in text, all versions from 0.6.0 to 0.8.0): a very long number with a point

* **What:** `float(text)` and a number with a point in JSON cost a time that grew with the square of the number of digits: up to 1.8 s for one JSON body of the usual size limit. Severity medium.
* **Fix:** digits behind the first 800 only say whether there is anything; the result is the same float, bit for bit (1500 middles between two floats against Python). **Test:** the same file.

## SEC-35 (all versions from 0.6.0 to 0.8.0): more work that grew with the square of a foreign text

* **What:** the search for the same mistake in every reader found these places where a visitor's text of a few hundred kilobytes kept a server busy for seconds or minutes. Severity high where a program uses them on foreign text.
  * A sign or a piece of a text with letters beyond ASCII (`text[i]`, `text[a:b]`): the place was counted from the first byte every time, so a walk through the text took the square of its length. This concerns every
    program that reads such a text sign by sign, not only servers.
  * `web.event` and the events of a hub (`web.sse`) with a text of many lines; the template filter `title`.
  * A text looked for in a text (`in`, `find`, `replace`, `split`) when both are long and come from outside.
  * The words of an error of `std.network`, `std.datetime` and `std.config` that show the wrong text; `std.telegram.sign_init_data` with long names; `compression.gunzip` of thousands of tiny members.
* **Fix:** each of them goes through the text once. The runtime remembers where the last sign stood for the last four long texts, and forgets it when it collects unused memory. A wanted text above 32 bytes is searched with the
  two-way method, which needs a few steps for a byte whatever the two texts are. An error shows at most 200 characters of a wrong text, then "…". The results are the same.
* **Test:** `tests/security/test_long_input.py` gives n and 2n to the readers of the library, `tests/test_native_text_places.py` compares places and search with the plain way, also with frequent collections. Clean in the
  same measurement: forms, JSON, classes as bodies, headers, cookies, WebSocket with tiny or packed pieces, HTML, XML, CSV, patterns (they stop after a fixed number of steps), base64.

## SEC-36 (`std.grpc`, never published): a message in many parts

* **What:** a field that holds a message may come in several parts on the wire, and joining each part copied what the parts before it gave; an entry of a map copied the map. 240 KB took 6 s. Severity high for a gRPC server.
* **Fix:** the parts are read one after the other into one message, entries go into the map in place. **Test:** `Parts` in the same file.

## SEC-37 (`yumiscript debug`): text of a visitor as an answer of the debugger

* **What:** the editor told the answers of the debugger from the output of the program by one byte (0x1e). A site that prints what a visitor sent could so be made to show a stop in a file that has none, or other values,
  or to end the debugger. In the terminal `locals` and `print` showed the control characters of such a text raw, so a value could hold commands for the terminal. Only while a developer debugs; the debugger itself speaks over
  standard input and output only, a site under it listens on 127.0.0.1, and a program built without `--debug` has nothing of it. The terminal part is in 0.8.0 and earlier too. Severity low.
* **Fix:** every session has a random word in front of its answers; control characters of values are shown as `?`; output that is no text no longer ends the debugger.
* **Test:** `test_what_a_stranger_sent_is_no_answer` (tests/editors/test_project_and_debugger.py), `test_values_are_no_commands_for_the_terminal` (tests/test_native_debugger.py).

## SEC-38 (`std.api`): a server that never comes to an end

* **What:** early answers (1xx) without an end, header lines behind the last chunk without an end, and one server-sent event of any size: the program waited for ever or filled the memory. Severity low, the program chose the server.
* **Fix:** at most 20 early answers, 200 lines behind the body, 8 MiB for one event. **Test:** `Peers.test_servers_without_an_end`.
* No attack, found on the way: gRPC over TLS sometimes failed at the connect, because the first bytes of the server overtook the greeting of `yhp-tls`. The greeting has its own stream now.

## SEC-39 (examples/apps/login): the time told whether a name exists

* **What:** an unknown name was checked against a record with one round, a known one with all of them. **Fix:** as many rounds as the most expensive record. **Test:** `test_wrong_credentials_are_indistinguishable` measures it.

## SEC-40 (`std.web` with several workers, all versions from 0.6.0 to 0.8.0): one login guard forgot the failures of another

* **What:** a site in several processes keeps the failed logins of all its guards in one table, and every failure removed the old rows by the time of ITS guard, also those of the others. A site with two guards, one that
  counts over a second and one that counts over ten minutes, forgot the failures of the second one with every failure of the first: somebody who guesses passwords got more attempts than allowed. A site in one process, and
  a site with one guard, are not concerned. Severity medium for the sites that are.
* **Found beside it, no attack:** on a busy machine a request with a session or a failed login could end with an answer 500 (`database is locked`), because the lock of the file was held while two programs talked.
* **Fix:** a guard removes its own rows only; sessions, limits and guards change the file by single statements. The first form of this repair (1.0.0-rc.1, never published) let one attempt too many pass when more came at once
  than the limit; the lock is read again after the count now.
* **Test:** `tests/test_native_web_workers.py` (four processes, 8 and 16 attempts at once beside a limit of 4, two guards with different times), `tests/test_native_workers.py`, `tests/test_workers.py`.

## SEC-41 (SQLite, all versions up to 0.6.2 and the internal ones after it): one long value and nobody gets an answer

* **What:** the program and its SQLite helper talk in lines, and both read a line of at most 65,536 bytes. A row that is longer on the way (a text of 64 KB, a BLOB of 32 KB) could be written and not read. When the
  row had ends of lines or backslashes in it, the answer was read halfway, and every later query of the connection got the rest of it: errors for everybody until the program starts again, with a piece of
  the value in the text of the error. The sessions of a site in several processes stand in such a database, too: a site that puts long texts of its visitors into a session could be stopped by one of them.
  Severity medium for programs that keep long texts of strangers.
* **Fix:** a row can have 64 MB. A longer one is read to its end and dropped, and is an error of its query alone; the connection and an open transaction go on. A value that could not be read back whole is not written.
  An answer out of its place ends the helper, and the next statement gets a new one.
* **Found beside it:** a Telegram bot whose waiting updates are more than 4 MB together (a hundred long messages with long answers) asked for the same ones for ever. It takes five at a time then.
* **Test:** `tests/apps/test_long_values.py` (around 32 KB, 64 KB, 1 MB, 20 MB and the limit; transactions, two tasks, a bot), `LongSessions` in `tests/test_native_workers.py`, `test_long_values` in `tests/test_native_database_pg.py`.

## SEC-42 (`yumiscript run` and `yumiscript test`, all versions up to 0.6.2 and the internal ones after it): another user of the machine reads the program

* **What:** a program that the virtual machine does not have everything for (a site, a program with a database) is built into the directory for temporary files, with the rights 0755, and lies there while it
  runs. Any other user could read it, with the passwords and keys that stand in its source. In a directory where everybody may write and that has no sticky bit another user could also put a program of his own in
  its place. The bytecode for the virtual machine lay there too, readable for its owner only. Severity medium on a machine with several users, none on a machine of one person.
* **Fix:** on Linux the program is in memory, without a name in any directory, and only its user can open it. Elsewhere (and where memory is not to be had) it is in a directory of this start alone, 0700,
  that must not exist before, and in a shared directory without the sticky bit `yumiscript run` stops and says why.
* **Test:** `test_nobody_else_reads_or_replaces_the_program` and `test_a_site_is_kept_as_well` in `tests/test_run_builds.py`: another user looks through the directory and through `/proc` while programs start, in both ways
  and with the umask 022 and 0. Not measured: a real Mac, a real Windows (there the directory for temporary files belongs to the user).

## SEC-43 (programs for Windows, every internal version with that target up to `1.0.0-rc.3`; never published): a stranger's program runs in the place of the one in `PATH`

* **What:** a program for Windows gets `PATH` as `/C:/a:/D:/b`. The search for a program by its name cut it at every colon, so `D:\bin` became `\D` and `\bin` of the current drive. Every user of a Windows computer
  can make folders in the root of `C:`; `C:\C\openssl.exe` of one of them ran for everybody whose YumiScript program starts `openssl` by its name, with that person's rights. Folders on other drives than the current one were
  not found at all. Severity high on a Windows computer with several users.
* **Not affected:** 0.6.0, 0.6.1 and 0.6.2. Their `yumic` builds for `x86_64-linux` and `aarch64-linux` only; on Linux and macOS a colon always separates.
  Something else holds for `py -3 yumiscript.py` of these versions on Windows, by the code and not measured: `process.run(["name"])` leaves the search to Windows, which looks into the current folder before `PATH`.
  Give the whole name of the program there.
* **Fix:** the colon of a drive separates nothing. A name is looked for only in folders that `PATH` names whole (`C:\bin`, `\\server\share\bin`). Empty parts, `.`, `bin`, `\bin` and `C:bin` depend on the current folder or drive
  and are passed over; the current folder is never searched, and without a `PATH` nothing is. Quotes and a `;` in the name of a folder are understood, `Path` is `PATH`, and a child may be given `C:\a;D:\b` as well.
  Windows itself searches nothing: it always gets the whole name of the file. Only `.exe` and `.com` files start, never `.cmd` or `.bat`, so `PATHEXT` is not read.
* **Found beside it, the same kind:** the helpers (`yhp-sqlite`, `yhp-tls`) were also taken from `helpers` in the current folder, now not on Windows. `yhp-tlsd` gave `openssl` the folders `\usr\bin` and `\bin` as `PATH`,
  where a stranger could put a DLL; `getent` was looked for there too. A program started from `\\server\share` thought it was in `\server\share` of the current drive and looked for its helpers there.
  Without `TEMP` and `TMP` the root of the drive was the directory for temporary files, now it is the folder of the user. `pg_dump` and `pg_restore` were never found on Windows.
* **Test:** `test_a_name_starts_only_what_lies_in_a_folder_of_path`, `test_the_tools_look_in_the_same_places` and `test_real_paths_of_what_people_write` in `tests/platform/test_win_target.py`: a Windows with three drives and a share, planted
  programs in every folder that the wrong cuts name and in the current one. Run under Wine. Not measured: a real Windows.

## SEC-44 (`ui.markdown`, internal versions of 1.0 only): a small text makes a huge table

* **What:** short rows of a table were filled up to the width of its head. 24 KB of text (4000 columns, 4000 empty rows) made 16 million cells: 20 seconds and then no page. Whoever writes a comment, or brings a model to answer so, stops the site.
* **Fix:** a table has at most 100 columns, a wider one is text; after 5000 cells that were filled up it ends. The same text takes 0.1 s.
* **Test:** `test_a_small_text_does_not_make_a_huge_table` in `tests/apps/test_markdown.py`.

## SEC-45 (`web.static`, 0.6.0 and later): a file behind a login may be kept for everybody

* **What:** a file of `web.static` came with `Cache-Control: public, max-age=3600`, also when `web.before` gives it to one person only. A cache between the site and its visitors (a CDN, nginx with `proxy_cache`) may keep such an answer and give it to the next one, who has no right to it. Without a shared cache nothing happens.
* **Fix:** who asks with a session gets `private`.
* **Who stays on an older version:** `web.static(app, "/files", folder, 0)` for files that are not for everybody.
* **Test:** `test_what_somebody_with_a_session_gets_is_kept_by_no_cache_on_the_way` in `tests/apps/test_uploads.py`.

## SEC-46 (`std.api`, internal versions of 1.0 only): `inner = false` had three gaps

* **What:** a client that may not ask addresses of its own network did it all the same with `api.websocket` and `api.subscribe`. For `https://` the helper asked for the address of the name a second time, so a name that changes its answer passed the check and led inside (only as far as the certificate, which has to be right for the name). `012.0.0.1` was judged as 12.0.0.1; some programs read 10.0.0.1.
* **Fix:** both are checked too; the connection goes to the address that was judged; an address with zeros in front is refused.
* **Test:** `test_the_address_that_was_judged_is_the_one_that_is_called` in `tests/apps/test_api_redirects.py`.

## SEC-47 (`std.image`, internal versions of 1.0 only): small files, huge pictures

* **What:** 144 KB can be 49 million pixels, 400 MB while the picture is open. A site that opened the photographs of visitors with `parallel.map`, as our own example did, had as many open at a time as there were requests: 12 requests took 4 GB.
* **Fix:** a file of a visitor may have 25 million pixels (`most` says another number), which its first bytes tell before anything is unpacked.
  An ordinary JPEG with half of the color, what telephones write, may have 50 million when it is only made smaller (to a third of its sides or less): 48 million pixels take 265 MB and 1 second then, and are refused when they would have to be unpacked whole. `image.beside(photo, work)` opens it in a process of its own, two at most at a time: the same 12 requests take 0.75 GB with 49 million pixels each. All calls of `parallel.map` in a program together have no more processes than cores. A call takes the cores that are free, and who came first is served first.
  In a handler without `beside` pictures are opened one after another by themselves (0.5 GB), and the others wait.
  Twelve photographs of 14 MB and 48 million pixels at once with `image.beside`: 0.53 GB with `web.limits(app, on_disk = true)`. Without it the site also holds every waiting file in memory, eight bytes for each of its own: 1.8 GB.
* **Not covered:** a program that calls `parallel.map` for pictures itself still has one for every core.
* **Test:** `test_pictures_that_are_small_files_and_huge_pictures` in `tests/apps/test_uploads.py`, `tests/apps/test_beside.py`.

## SEC-48 (`std.web`, `std.image`, internal versions of 1.0 with `on_disk`; never published): a map in JSON names a file of the server

* **What:** an uploaded file that waits on the disk is a map with `"path"`. A handler that gave the body instead of `req["files"]` to `web.save_upload`, `web.upload_text` or `image.open` took `{"path": "/any/file", "data": null}` from a
  visitor for one: the file was read, or moved into the folder of the uploads. It needs that mistake in the program. Severity high where it is made.
* **Fix:** such a map counts only when its file is called `yumiscript-upload-` and 32 hexadecimal digits, which `std.web` draws at random for every file. In `std.image` a text under `"data"` is no name of a file any more.
* **Test:** `test_a_map_that_a_visitor_wrote_names_no_file` in `tests/apps/test_uploads.py`.

## SEC-49 (Telegram Stars, internal versions of 1.0; never published): a refund that came before its payment was forgotten

* **What:** over a webhook Telegram promises no order. A refund of a payment that was not in the table yet did nothing, and the payment behind it gave the goods: the person had them and the stars. Severity medium.
* **Fix:** the refund is written down with the number of the payment; the payment behind it finds it there and buys nothing. `on_refund` is not called, for nothing had been given.
* **Test:** `test_updates_in_any_order` in `tests/apps/test_stars.py`: 30 payments and 15 refunds, all of them twice, mixed, eight at once, and six wrong secrets.

## SEC-50 (`std.video`, internal versions of 1.0; never published): a small film takes 800 MB

* **What:** the size of the picture was judged after `ffprobe`, and `ffprobe` unpacks the first picture itself. A file of 750 KB with 16000 x 16000 points took 783 MB and 2 seconds before it was refused. Severity medium.
* **Fix:** `ffprobe` gets the limit of 40 million pixels too: 54 MB and 0.1 s for the same file.
* **Test:** `test_a_small_file_with_an_enormous_picture` in `tests/apps/test_video.py`. Beside it, not a hole: a poster in a folder with `%d` in its name could not be written.

## SEC-51 (`web.notices`, `web.count_visits`, internal versions of 1.0; never published): a stranger fills the table

* **What:** whoever was not logged in could sign up any number of browsers that are none, and every notice for everybody would have gone to all of them; every invented address or `Referer` made a row of the counter of visits.
  Severity medium.
* **Fix:** 300 new browsers of guests an hour from one address (behind a proxy: `web.trust_proxy`), then 429; known browsers and known people are not counted. A day of the counter has room for 10,000 pairs of a page and a site, what is new after them is counted together as `(other)`.
* **Test:** `test_guests_do_not_fill_the_table` in `tests/apps/test_notices.py`, `test_visits_are_counted_without_anything_about_the_visitor` in `tests/apps/test_without_javascript.py`. Left: somebody with many addresses.

## SEC-52 (`web.save_upload` with `on_disk`, internal versions of 1.0; never published): half a file keeps the disk full

* **What:** from the temporary folder to another disk a file goes in pieces. When that disk was full the half stayed there for good, one more with every try. What a killed program had left in the temporary folder stayed too. Severity low.
* **Fix:** the half is removed; at the start `web.limits(app, on_disk = true)` removes files of this kind that are older than a day.
* **Test:** `test_half_a_file_does_not_stay_on_a_full_disk`, `test_what_a_killed_program_left` in `tests/apps/test_uploads.py`.

## SEC-53 (`telegram.media`, also 0.6.2 by its code; `telegram.album`, internal versions of 1.0): a text of a visitor names a file for one's own Bot API server

* **What:** a Bot API server that somebody runs himself reads `file:///...` from its own disk. A bot that sent on a text of a visitor as a file ID would have sent him a file of that machine. With `api.telegram.org` nothing happens. Severity low.
* **Fix:** `file:` and `attach:` are refused. A file of the computer goes by `telegram.upload` and `telegram.disk_file`.
* **Test:** `test_albums` in `tests/apps/test_stars.py`.

## SEC-54 (`std.database`, 0.6.0 and later): a value out of JSON is an operator

* **What:** a condition was a list of a sign and a value, `{"price": [">", 100]}`. A handler that gave a value of the body on as it came, `database.get(db, "users", {"code": req["body"]["code"]})`, took `["!=", ""]` from a visitor and found the first
  user: a code, a key or a token compared that way was no protection. Severity high where a program does it. Values with a type (`fn(code: str)`) and values of a form or an address were never lists.
* **Fix:** a condition is an object that JSON cannot bring: `database.more(100)`, `database.is_not("")`, `database.any_of([1, 2])`. A list or a map as a value is an error that says so. `yumiscript fix --write` rewrites the lists that stand in a call.
* **Who stays on an older version:** take such values with a type, or `str(value)`.
* **Left:** `null` means "is empty", and JSON has it: `{"code": null}` finds a user without a code. Take the value with a type.
* **Test:** `tests/apps/test_kind_of_value.py`.

## SEC-55 (`std.web`, 0.6.0 and later; `std.ui`): a map out of JSON is an answer or a part of the page

* **What:** an answer of `std.web` was a map with the key `web_response`. A handler that gives back what a visitor sent, or what was kept of it (`return note`), gave him the headers, the kind and the text of the answer: HTML with a script on the page of
  another visitor, a cookie. In `std.ui` a map with `k`, `p`, `c` and `on` in a cell of a table was a part of the page. Severity high where a program gives such data back.
* **Fix:** both carry a mark that is an object of the module; a map without it is data.
* **Who stays on an older version:** `return web.json(note)` and `str(value)` in a cell.
* **Test:** `tests/apps/test_kind_of_value.py`.

## Attacked before the freeze and held

Login with Google, Telegram and Apple (`tests/apps/test_login.py`: tokens without a signature, with HS256, of another issuer, program or key, answers of another login), names and order from outside in `std.database`, styles and addresses in `std.ui`, the sitemap, the languages, 1500 damaged fonts, JPEG with 20 000 passes.
One thing to know. A style value may hold `url(...)`: a colour that a visitor chooses is checked by the program, or the page asks a strange server for a picture if `web.csp` lets it.

## The ways by which foreign code comes in (attacked by running, `tests/security/test_packages.py`)

| Way | Attacks | Result |
|---|---|---|
| `yumiscript add`, `install`, `update` | 26 names of files that lead out, belong to Windows or hold control characters; a file that is also a folder; the same name in other letters; another name, version, entry or a local dependency inside; a sum that does not fit; a locked version that the registry changed; files, folders and the cache changed or replaced by links; links in the place of `.yumiscript` and its folders | refused, nothing outside is written, no half package is left |
| An old version for a new one | the old archive under the new number; a registry that hides the new version | the first is refused, `install` keeps to the lock; `update` went back without a word, now it says so |
| `yumiscript deploy`, `rollback`, `run --release` | 40 deployments killed with SIGKILL at random moments; four at once; a release, its manifest, its folder or the store changed or replaced by links; a selection that points elsewhere; a way back to a release that is gone | the site that ran goes on or the new one runs whole; a changed release does not start; the way back stays open |
| `platform/install.sh` | another sum, no sum, names that lead out, a link and a file behind it, a version that is a path | refused. The last two were stopped by luck before, now by a check |

Known: `yumiscript run` reads an installed package without comparing its sum, `yumiscript install` compares. Who can write into `.yumiscript` of a project can change the program itself as well. The list of versions of a registry has no
signature: whoever controls the registry can hold back a new version. A signature of a package covers its name, version and content.

## The SQLite library of the system (new in 1.0, attacked by running, `tests/apps/test_sqlite_library.py`)

`yhp-sqlite-lib` calls the library in a process of its own: what goes wrong in C ends that process, not the program, and the next statement gets a new one.

| Attack | Result |
|---|---|
| Windows: `winsqlite3.dll` and `sqlite3.dll` of a stranger beside the program and in the current folder | not taken: only the one in the system folder, by its full path. `clib.open("name")` looks in the system folder, then beside the program, never in the current folder or `PATH`. Before this change (never published) it did |
| A file that is no library, a library without SQLite, no library | the program `sqlite3` is used |
| A helper that says nonsense, stops in the middle or answers another question | an error of the call, never a wrong value |
| The helper killed between statements, in a transaction, in the middle of 200 MB of answer | a new one; the transaction is lost and says so; the file is whole |
| The helper changed, with `YUMI_HELPER_VERIFY=1` | refused |
| Not enough memory for a value | an error of that statement; the next one is answered |
| Lengths: a BLOB of 1 and of 2 GB, a row over 64 MB, the character 0 in SQL and in values, bytes that are no UTF-8 | measured before they are read; the same errors as Python |
| SQL that reaches for files or libraries (`readfile`, `writefile`, `load_extension`) | not there. The shell `sqlite3` has the first two, so with it an SQL injection in a program could read and write files |
| A file name `file:x?mode=ro` | the name of a file, not an address with settings |

Who sets `$YUMI_SQLITE_LIBRARY`, `$YUMI_SQLITE` or `$YUMI_HELPER_DIR` chooses the code that runs, as with `PATH`. Not measured: a real Windows, a real Mac.

## Our own P-256 and AES-GCM (new in 1.0, `tests/test_native_p256.py`)

Web Push and the signatures ES256 (sign in with Apple) need the curve P-256 and AES-GCM. YumiScript has no C library, so both are written in YumiScript: `selfhost/native/rt/ec.yus`, `selfhost/native/rt/aes.yus`. **Nobody outside has examined this code.** What was done and what not:

* **Right results.** The vectors of RFC 6979, of NIST for ECDH and of SP 800-38D; 60 random keys with their secrets and signatures and 44 random messages beside OpenSSL, in both directions; the same on ARM64 (QEMU) and in WebAssembly.
* **A stranger's values.** Refused: points off the curve, at infinity, with a number of p or more, in another form; `r` and `s` of 0, of n and above. Checked right: a sum of two equal points, of two opposite ones, an `x` between n and p.
* **A second reader** who had not written it: 39,000 questions beside OpenSSL with secrets at the borders and with long rows of zeros and ones, signatures made so that both halves of the check are equal or opposite, changed points, tags cut
  short or changed, another nonce or extra text. No difference. Values that are no bytes end in an error.
* **Time.** No branch and no address in memory depends on a secret. Measured with 1500 common secrets each: the secret 1, the secret of all ones and random ones take the same time (medians within 0.5 %). This is a measurement on one processor, not a proof.
* **Not covered:** a machine whose attacker measures its current or its caches from the next virtual machine; faults brought in on purpose; the swap file. Copies of secrets in the lists of the program itself are not cleared.
* The older `selfhost/cli/p256.yus` signs Android packages on the developer's own machine. It is not constant in time, says so, and no server uses it.

## SEC-56 (`std.accounts`, internal builds between the first and the present files of 1.0.0; never published): the first who registers is the owner

* **What:** the first account of a site got the role `admin`. Between the start of a new site and the registration of its owner a stranger could be quicker and had the tables of the site. Severity high for a site that is open to all from its first minute.
* **Fix:** being the first gives nothing. While nobody has the role, the terminal shows a link with 128 random bits, `/register?owner=...`; who registers with it gets the role, and the link is taken away in the same step of the database. All processes of a site know the same link. It is gone as soon as somebody has the role, also by `accounts.set_role`.
* **Left:** the link stands in the terminal, so also in the journal of a service: whoever reads the journal before the owner has registered can use it.
* **Test:** `tests/apps/test_accounts.py`: a quicker stranger, a guessed link, a used one, a new start, eight at once.

## SEC-57 (`std.database`, `web.run(workers = ...)`, the state of `std.telegram`): the time of a request ends inside of a transaction

* **What:** `catch` does not see the end of `web.timeout` (30 seconds by default) or a cancelled task, and only `catch` gave the connection back. The transaction stayed open: later requests got 200 and their changes were lost at the next stop, others waited until their own time ran out. After a slow query the next request got an error. Severity high.
* **Fix:** `finally` gives the connection back. One whose answer nobody has read, or with an open transaction, ends; the database takes back what was open and the next statement gets a new one.
* **Published:** 1.0.0 has it. Until it is built anew: `web.timeout(app, 0)`, or no waiting (`time.sleep`, a request to another service) inside of `database.atomic`.
* **Test:** `tests/apps/test_accounts.py`, `OutOfTime` (a file) and `OutOfTimePostgres` (a server of PostgreSQL 18).

## SEC-58 (`std.database`): one request keeps the database for itself

* **What:** a request with question after question took the connection again before the woken ones came to it. Severity medium.
* **Fix:** the connection is given to the first in the row. 1.0.0 has it. **Test:** `OutOfTime`, `OutOfTimePostgres`.

## SEC-59 to SEC-61 (`std.accounts`, `web.api`, internal builds between the first and the present files of 1.0.0; never published)

* **SEC-59:** passwords sent at the same moment all passed the guard before the first was counted (30 of 30 instead of 5). One visitor's passwords are now compared one after the other.
* **SEC-60:** behind a proxy without `web.trust_proxy(app)` forty wrong passwords of a stranger closed the sign-in and the registration for everybody; with it, one visitor with IPv6 had 2^64 addresses to guess from. The first case is now seen, told in the log, and only names are counted; a /64 is one visitor.
* **SEC-61:** a key of one `web.api` opened every other one with the same database. **Test:** `tests/apps/test_accounts.py`.

## SEC-62 (`std.telegram`, `markdown = true`, internal builds between the first and the present files of 1.0.0; never published): a picture that looks like code

* **What:** `!![x](https://...)`, an escaped backtick or a fence closed by another one brought a picture past the filter, so an AI that was talked into it could send words of the chat to a stranger's address. Severity medium.
* **Fix:** code only by the strict rules of CommonMark, in doubt none. How Telegram itself reads such text was not tried. **Test:** `tests/apps/test_telegram_more.py`.

## One request and the other visitors (measured with 1.0, limits as they are by default)

A request is read without a pause, so the others wait that long. The longest that we could make: 8 MB of a form with one file 0.07 s, 100 parts with 16 KiB of lines each 0.43 s, 250 KB of JSON for a class 0.04 s, on a busy
machine. The rounds of a password let the others go on in between. What a handler computes itself holds up the others until it ends or until `web.timeout` (30 s); `web.cpu_limit(app, seconds)` ends it earlier and is off by default.

## Known and left

* A program that writes a file again (`files.write_text`, `json.save`) makes it readable for its owner only, also when it was readable for others before.
* Values that nest deeper than the stack end the program when they are compared, printed or used as keys. JSON cannot bring them: it stops at 128 levels.
* `files.lines` keeps a line whole, however long it is.
* A public field of a class goes into JSON and into the answer of a handler. What others must not see begins with `_`.
