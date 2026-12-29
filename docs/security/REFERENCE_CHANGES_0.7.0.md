# Changes of recorded expectations in 0.7.0, and why

Same rule and procedure as in 0.6.1 and 0.6.2 (`docs/security/REFERENCE_CHANGES_0.6.2.md`): recordings are taken again only by the standard
recorders (`devengine/rerecord_tree.sh`, `devtools/rerecord_programs.py`, `devtools/rerecord_tools.py`, `devtools/record_wheel_oracle.py`,
`devtools/record_native_diff.py` → `merge_native.py` → `replay_native`, `devtools/record_cli_oracle.py`), never by editing an expected value. No
test was removed, skipped or weakened and no time limit changed.

| Kind | Where | Why it changed |
|---|---|---|
| Hash of a tree file, hash or size of an executable built by the tree's code generator, the seed's hash | the tree recordings of `devengine/rerecord_tree.sh` (tool sessions, program runs, front-end and self-host oracles) | stage H changed the runtime (handle table of 8192 entries, file limit raised at start), `ecosystem/http`, `std.web`, `std.database`, `ecosystem/postgres`, `ecosystem/sqlite`, the helpers (`yhp-tlsd` is new), the CLI (hints) and added the reference applications and tests, so the seed was rebuilt (fixed point s2 == s3) and the sources and binaries have other hashes |
| Version text `0.6.2 → 0.7.0` | `yumiscript version`, `yumic version` (`devtools/rerecord_tools.py`, `rerecord_programs.py --rust-native`), the Rust reference VM, the wheel (`devtools/record_wheel_oracle.py`, `native/test_native_zip_deflate_more.json` by `record_native_diff.py` → `merge_native.py` → `replay_native`) | the version of the release |
| README hashes of the ten templates, the CLI oracle | `tests/manifests/cli_oracle.json` (`devtools/record_cli_oracle.py`) | H9 added five lines "how to run" to the README of every template (ten hashes, recorded in the H9 commit); at the release cut the same oracle took the version text `0.7.0` (`yumiscript`, `doctor`, `help`), the key of the run cache (it holds the hash of the compiled sources) and the timing line of the `profile` probe (the probe's output holds a run time) |
| The line number in the error text of `LspTests.test_framing_edge_cases` | `tests/manifests/tools/test_ypm_commands.json` s0066 | `selfhost/cli/edit.yus` got three lines above the failing call (H9); the Python test matches the line by a pattern. The recording is now in the FIXED list of `devtools/tree_recordings.py`, so the standard procedure takes it again |
| Recorder limit for one method | `devtools/record_programs.py` `MAX_METHOD_BYTES` 12 MB → 24 MB | the recording of the analysis of every project source (`test_selfhost_analyzer`, 811 runs against 453) outgrew the old limit with the new applications; it is stored in two files. A limit of the recording tool, not an expectation of a test |

Changed test assertions: none. Two comments of tests were reworded (`tests/apps/test_ws_compat.py`, `tests/test_native_ws_deflate.py`: RFC section
numbers of four dotted groups were found by the release scanner as IPv4 addresses; the scanner was not changed).

New tests (none removed or weakened): see the reports `docs/stages/H1_REPORT.md` … `H9_REPORT.md`; the tests of the reference applications are
`tests/apps/test_ref_*.py`.

## Changed expectations found by the targeted runs of stage H (before this release cut)

* `tests/test_native_process.py`, `experiments/syslib/probes/proc_probe.yus`, `tests/g2_programs/test_syslib_dynamic.yus`: the handle table has 8192
  entries (it had 1024), so the program that opens handles until the limit stops at 8192 and needs `limit_files` 16640; the loop bound of the probe is
  8300 (`docs/stages/H4_REPORT.md`).
* `selfhost/build/stdlib_coverage.yus`, `tests/test_std_yumiscript.py`: the list of names that only native programs have is extended by seven `std.database`
  names (the precedent is `logging.format`); any other extra name is still an error (`docs/stages/H2_REPORT.md`).
* `tests/security/test_security.py`, `tests/security/test_security_poll_kdf.py`: the same handle table of 8192 records (8300 handles are tried; a poll of 8193 is refused). Found by the
  Python reference regression of 91ae4cc.
* `tests/manifests/reference_only.json`: the reason of three entries says that the missing pool is the one of SQLite (PostgreSQL has a pool since H2); the decisions are the same.
* `tests/test_native_system.py`: one new test (SEC-20); the runtime and the two references changed together, so no comparison changed.
* `tests/test_native_coroutines.py`: one new test (SEC-21).
* Tests that depended on the speed of the machine now wait for the event itself, the checks are the same or stricter: `tests/docs/test_tutorial_webapp.py` (the answer of the
  server instead of 400 ms), `tests/apps/test_hardening.py` (SIGTERM is sent after more than 20 answered payments), `tests/apps/test_ref_chat.py` (a burst of 40 instead of 6
  messages), `tests/apps/test_ws_many.py` (`poll` instead of `select`, which cannot take a descriptor above 1023). `tests/test_cli_yumiscript.py`: `Retry-After` is the rest of a
  60 s window, so each side is checked against its own elapsed time instead of being equal to the other side's.
* Recordings made again after SEC-21 by the standard recorders (`devengine/rerecord_tree.sh`): only hashes and sizes of executables, of the seed and of tree files (the first kind of the table above) changed.
* `tests/apps/test_support_bot.py`, `tests/apps/test_hardening.py`: the log of a program that has ended is checked after its reader thread has read it to the end (same checks; a loaded machine made
  the last two lines arrive later than the check).
* `tests/apps/test_ref_chat.py`: the pause begins when all 40 messages of the burst are answered. `tests/test_native_tasks.py`: the program waits up to 5 s by the clock instead of counting
  sleeps, because after `tasks.shutdown` a sleep of the main program ends at once (the Python reference, not the native program, printed the other answer on a loaded machine). Same checks.
* `tests/test_native_web_tier2.py`, `_tier3.py`, `_workers.py`: `Retry-After` may differ between the two programs by the time the two scripts took (it is the rest of a window); every other header stays exact.
