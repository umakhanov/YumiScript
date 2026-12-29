# Changes of recorded expectations in 0.6.1, and why

The owner's rule for 0.6.1: *no expected result is changed just to get a PASS; every change of a reference hash is justified.*
This file lists every kind of change of a recorded expectation (`tests/manifests/**`) and of a test assertion in 0.6.1.

## How the recordings were taken again

All of them by the standard procedure, never by hand-editing an expected value:

- `devengine/rerecord_tree.sh` (re-records exactly the recordings whose answer is a function of the source tree or of the
  bootstrap seed; the list comes from `devtools/tree_recordings.py`). The Python tests themselves are not changed, and a recorder
  keeps a recording only when the Python test **passes** (twice, for program runs), so every assertion of the original test
  still holds. Afterwards every replay program of those recordings ran with the new tools: PASS only by exit status, skips are
  not passes, and `devtools/equiv_audit.py` checks every counted case.
- `devtools/rerecord_tools.py` / `devtools/rerecord_programs.py` for single sessions outside the tree list (the version texts below).
  They refuse a re-recording that checks less than the old one (fewer steps or runs).
- `devtools/record_wheel_oracle.py` for the wheel description.
- Two native manifests (`tests/manifests/native/test_native_v3_more.json`, `test_native_zip_deflate_more.json`) by the standard chain
  `devtools/record_native_diff.py` (the same test modules, same key prefix) → `devtools/merge_native.py` → `replay_native` with the new
  compiler (11 / 11 sessions reproduced) → `merge_native.py --replay-log`. Both have the same sessions, steps and replayed methods as before.
- One case of `tests/manifests/reference_runs.json` (`r0067`): the oracle (`python3 yumiscript.py run`) was run again on the
  same program, twice (identical), and the native program gives the same output; only that case's `stdout` was replaced.

## Kinds of change

| Kind | Where | Why it changed |
|---|---|---|
| Hash of a tree file inside a copied tree (`t:644:…`, SHA-256 of sources) | tool sessions that copy `selfhost/` (build, cicheck, ypm, cli tests), `selfhost_oracle.json`, `oracle_methods/frontend.json`, program-run recordings that list project sources | the sources changed: SEC-01 (builders), SEC-02 / SEC-15 (runtime memory checks), SEC-03 (ELF writer), coverage instrumentation, heap-check mode, version 0.6.1, `inventory.yus` (the export tool left out of the source archive) |
| Hash or size of an executable built by the tree's code generator, the seed's hash | build-tool sessions (`built … (3 269 112 → 3 325 160 bytes)`), `progruns` of the back end, optimizer and stack-limit tests | the compiler and runtime changed (same fixes); the new seed is the fixed point s2 == s3 of the new compiler |
| New project files in lists | front-end and analyzer recordings that walk every project source (`tests/load/webnotes.yus` and the new fuzzing / load tools) | new files of 0.6.1 |
| Git object ids, temporary directory names | sessions that create a scratch git repository from the tree copy; random root names | follow from the tree hashes; names are random per recording |
| Version text `0.6.0 → 0.6.1` | the Rust reference VM (`native_runtime/src/bin/yumiscript.rs`, checked by `test_independent_frontend.test_version_matches_the_project`), `yumiscript version`, `yumic version`, the wheel name and dist-info in `snippets/wheel_oracle.json`, the wheel built by `native/test_native_zip_deflate_more.json` | the version is 0.6.1 |
| ELF bytes of `examples/native/v3/selfhost_encoder.yus` (`reference_runs.json`, `r0067`; `native/test_native_v3_more.json`, steps 42 and 44) | 8 bytes of the header and program headers: `e_type` 2 → 3, segment addresses based at 0 instead of `0x400000`; the 122 code bytes are unchanged | SEC-03: static position-independent executables |
| Python profiler text and bytecode-cache names in `cli_oracle.json` | the `profile` and `run-cache` probes of the Python CLI | timing text of the profiler and source-hash cache names; recorded again with the oracle |
| `docs/TOOLCHAIN_BOUNDARY.md`, `docs/CLI_PARITY.md` | generated documents | regenerated from the new tree |
| Zones of foreign-language files (`toolchain_zones.json`) | three rules added | the security tooling written in Python (`fuzzing/native/*.py`, `fuzzing/python/*.py`, `.clusterfuzzlite/**`) needed a zone; no other rule changed |

## Changed test assertions (not recordings)

| Test | Old | New | Why |
|---|---|---|---|
| `tests/test_native_backend.py::check_elf`, `tests/g2_programs/probe_lib.yus::assert_static_elf`, `selfhost/build/replay_native.yus::check_elf` | ELF type 2 (`ET_EXEC`) | ELF type 3 (`ET_DYN`, static PIE) | SEC-03 is exactly this change; every other invariant (64-bit x86-64, no `PT_INTERP`, no `PT_DYNAMIC`, W^X, non-executable stack, entry in one executable segment) is still checked |
| `tests/test_native_backend_v2.py`, `tests/g2_programs/test_tools_backend_v2.yus` (readelf) | `EXEC (Executable file)` | `DYN (` | SEC-03, as above; readelf still must show no `INTERP`, no `DYNAMIC`, no writable and executable segment |
| `tests/test_native_memory.py` (`test_out_of_memory_trap_with_a_small_heap_limit`, `test_one_huge_request_traps`, `test_exit_status_and_message_survive_collections_before_the_trap`), `tests/test_native_v3.py::test_out_of_memory_with_a_small_heap_limit` (and its recording `native/test_native_v3_more.json` s0008) | stderr exactly `YumiScript error: out of memory` | exit status 1 (unchanged) and stderr `YumiScript error: FILE:LINE:COL: out of memory` | SEC-02: gradual growth now ends in the catchable error; uncaught, it is reported with its position like every runtime error. The tests that check the fatal path (profiles v1 / v2, a limit below the first request) keep the bare text and still pass |
| `tests/platform/test_wasm_backend.py::test_the_heap_limit_ends_a_runaway_program_like_the_native_one` | stderr exactly `YumiScript error: out of memory` | stderr `YumiScript error: FILE:LINE:COL: out of memory`; the WebAssembly program must still give exactly what the native one gives (unchanged check) | SEC-02, as the row above |
| `tests/test_cli_yumiscript.py` (HTTPS registry compared with the Python CLI) | no signature policy | the comparison environment sets `YUMI_YPM_ALLOW_UNSIGNED=1` explicitly; new test `test_https_registry_requires_signed_packages` checks the refusal without it | as the row below |
| `tests/g2_programs/test_net3_registry_ports.yus`, replay of the Python CLI over HTTPS | no signature policy | the replay sets `YUMI_YPM_ALLOW_UNSIGNED=1` explicitly | the table was recorded from the Python CLI, which has no signature policy; SEC-06 made signatures mandatory for network registries. A new test checks the default (refused, nothing installed) and the explicit opt-out |

No time limit of a test was changed. No test was removed, skipped or weakened.
