# Changes of recorded expectations in 0.6.2, and why

Same rule and procedure as in 0.6.1 (`docs/security/REFERENCE_CHANGES_0.6.1.md`): recordings are taken again only by the standard recorders
(`devengine/rerecord_tree.sh`, `devtools/record_std_names.py`), never by editing an expected value; no test was removed, skipped or weakened and
no time limit changed.

| Kind | Where | Why it changed |
|---|---|---|
| Hash of a tree file, hash or size of an executable built by the tree's code generator, the seed's hash | the tree recordings of `devengine/rerecord_tree.sh` (tool sessions, program runs, front-end and self-host oracles) | the runtime (CPU limits, kernel memory limits), the code generator (tick handler, in-place loop check), `std.web`, version 0.6.2, new documents |
| Version text `0.6.1 → 0.6.2` | `yumiscript version`, `yumic version` (`devtools/rerecord_tools.py`, `rerecord_programs.py`), the Rust reference VM, the wheel (`devtools/record_wheel_oracle.py`, `native/test_native_zip_deflate_more.json` by `record_native_diff.py` → `merge_native.py` → `replay_native`: 1 / 1 sessions reproduced, same sessions and steps) | the version is 0.6.2 |
| `docs/RUST_VM_COVERAGE.md` | generated page (`std_coverage --write`) | the new members below |
| Rust reference answers for the standard library's member names | `tests/manifests/std_reference.json` (`devtools/record_std_names.py`) | new members `std.coro.budget`, `std.coro.interrupt`, `std.web.cpu_limit` (the Rust reference VM has none of them; recorded as such) |

Changed test assertions: none beyond new tests (`tests/security/test_hardening.py`: kernel address-space limit, CPU limit 503, interrupting
timeout 504).

## Found by the full run of 10fe2fc (Python reference regression, `tests/platform`), fixed before release

The first full run passed every check of the YumiScript toolchain (249 / 249 jobs, `cicheck --native` all passed, artifacts byte-identical, independence)
and 170 of 171 Python reference results; `tests/platform` failed with 12 failures. They were real defects of the new runtime code on the
other targets, not changes of expectations:

* AArch64 backend: system call 38 (`setitimer`) had no translation (now 103) and the pseudo calls `sys(-8)` / `sys(-9)` (addresses of the tick
  handler) were unknown, so every program importing `std.web` failed to compile there. They now answer 0: green threads do not run on this
  backend, so no CPU budget can be set.
* WebAssembly backend: the in-place operand `["g", k]` of the loop check (a runtime global) was unknown (internal error at compile time) and
  `sys(-8)` / `sys(-9)` likewise; both added. A large-allocation check mapped memory ahead even without a kernel limit; the reservation that
  the next allocation did not take was unmapped again, which fragments a WebAssembly host's memory (it cannot shrink) until it is exhausted
  (`a64_gc.yus` ended with "out of memory"). Mapping ahead now happens only once a kernel limit is known; on Linux without a limit this also
  removes one map/unmap pair per container growth.
* Darwin layer: `getrlimit` and `setitimer` are now classified (generated tables, from the same two public sources), as refused calls like the
  other signal calls. **Expectation changed:** `test_darwin_layer.Tables.test_every_runtime_system_call_is_classified` lists the refused
  runtime calls by name; the two new names are added there with the reason, and `docs/PLATFORMS.md` counts 51 numbers, 21 refused.
* `std.coro`: when the CPU-time timer cannot be started, a budget is refused with an error instead of being silently ignored.

These changes touch the runtime and the compiler, so the seed was rebuilt (fixed point s2 == s3) and the whole run is repeated on the new
commit; no result of 10fe2fc is carried over.


## SEC-19 (request bodies), commits `b7fdba6` and `e8518a6`

No expected result was changed to make a test pass. The fix changes `ecosystem/http` and `std.web` (both are compiled into every native
program that serves HTTP), so the seed was rebuilt (`b6fbb6fcf5b1e612`, fixed point s2 == s3) and the recordings were taken again
(`e8518a6`, 24 files):

* hashes of sources and binaries only: the lexer / analyser oracle entries of the changed sources (`selfhost_oracle.json`,
  `oracle_methods/frontend.json`, the project-analysis recordings), the build hashes of the web programs that key the reference outputs
  (`test_native_web*` api / production / uncaught-failure recordings: the recorded *behaviour* is checked by those tests against the
  reference on every run and passed), and the tree / seed hashes of the tool recordings;
* nothing else.

New tests (none removed or weakened): `tests/security/test_hardening.py` `RequestBodies` — ten parallel 8 MB bodies over the limit are
answered 413 and the next request on each connection 201 with the server below 64 MB (the old build peaks at 1 GB and fails), `Expect:
100-continue` with an oversized body gives `100 Continue` then 413 as before, a 200 KB JSON body and a 4 MiB upload with every byte value
arrive whole.

The soak script and its criteria are unchanged; the analysis of the first reading and the repeat are in `docs/security/SOAK_MEMORY_0.6.2.md`.
