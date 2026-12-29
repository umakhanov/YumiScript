# G.2: Python scripts of the repository (inventory, 2026-12-09)

Question: which `scripts/*.py` does a release, a build or a check of YumiScript still need, and what has a YumiScript program in its place?
Statuses: VERIFIED (the YumiScript program exists and gives the same bytes/verdict, with a test), PARTIAL, TODO (not ported), NOT MEASURED; reference-only (compares with the
Python reference by design; not part of the shipped toolchain, needs Python only because the thing compared against is the Python reference).

| script | what it does | YumiScript program | status |
|---|---|---|---|
| `native_bootstrap.py` | seed stages 0-5, fixed point | `selfhost/build/bootstrap.yus` | VERIFIED (the seed `5726afe8fa4dee42` was rebuilt with the Python script; the YumiScript tool is run by the independence check) |
| `release.py`, release checksums | source ZIP, `SHA256SUMS` | `selfhost/build/release.yus`, `artifacts.yus` | VERIFIED (artifacts are byte-identical twice, see the final report) |
| `gen_rt_bundle.py` | runtime bundle `rtbundle.yus` | `selfhost/build/gen_rt_bundle.yus`, `rtbundle_lib.yus` | VERIFIED |
| `gen_std_names.py` | `selfhost/analyzer_std.yus` | `selfhost/build/gen_std_names.yus` (+ `stdnames_lib.yus`) | VERIFIED: same bytes; `tests/test_native_g2_ports.py` |
| `std_coverage.py` | `docs/RUST_VM_COVERAGE.md` | `selfhost/build/std_coverage.yus` | VERIFIED: same bytes; the Rust tool is not needed (snapshot `tests/manifests/std_reference.json`, recorded by `devtools/record_std_names.py`) |
| `ci_check.py` | hygiene, zones, independence, native build / self-compile / regression | `selfhost/build/cicheck.yus` (hygiene, zones, independence, native stages) | PARTIAL: the mandatory Python-free gate uses the YumiScript CI tool in native mode. The Python and Rust reference checks remain available in reference mode. The native gate on the final candidate is NOT MEASURED. |
| `cli_parity.py` | `docs/CLI_PARITY.md`: Python CLI (oracle) against native tools | `selfhost/build/cli_parity.yus` | VERIFIED: same bytes; the oracle's answers are the recording `tests/manifests/cli_oracle.json` (taken once by `devtools/record_cli_oracle.py`, which imports the script); `tests/g2_programs/test_g2_ports.yus`, `tests/test_native_cli_parity.py` |
| `gen_unicode.py` (+ `selfhost/std/tools/gen_tables.py`, `selfhost/native/tools/gen_uni.py`) | the four Unicode table files | `selfhost/build/gen_unicode.yus` | VERIFIED: same bytes; input is the CPython snapshot `tests/manifests/unicode_cpython.json` (`devtools/record_unicode.py`); `tests/g2_programs/test_g2_ports.yus` |
| `install_user.py`, `verify_installed.py` | install the Python wheel in a virtual environment and check it | none | reference-only: the install path of the 0.6.0 candidate is the archives (static YumiScript programs); these two serve the Python wheel only |
| `fuzz_diff.py`, `fuzz_features.py`, `fuzz_fmt.py`, `fuzz_mutate.py`, `fuzz_runtime.py`, `kl_editor_checks.py`, `compile_matrix.py` | differential fuzzers / scenario checks against the Python reference | none | reference-only (their other side is the Python reference) |
| `bench_run.py`, `bootstrap_probe.py`, `test_protocol.py` | benchmark harness, bootstrap probe report, a test protocol writer for the Python suite, a one-time rename | none | reference-only / history (not used to build or check a release) |

The complete classification of every non-YumiScript source file of the repository (not only `scripts/`) is `docs/TOOLCHAIN_BOUNDARY.md`, generated and enforced by `selfhost/build/zones.yus` from `tests/manifests/toolchain_zones.json`; `tests/g2_programs/test_zones.yus` tests it.

Building, self-compiling, packaging and regenerating the checked-in tables use YumiScript tools. The recorders need Python to refresh the oracle data.
The legacy C/Go helpers belong to the legacy-helper zone. Their binary pins depend on the exact toolchain and distribution patch level (including glibc and binutils).
The default helpers are built by YumiScript and use the documented system programs. The legacy sources and their checks are retained.

The G.2 release gate is `cicheck --native --yumiscript-only --checks hygiene,zones,build,selfcompile,regression,independence`: YumiScript programs only (the seed builds every tool; `bootstrap --quick` proves s0 == s1 == s2 == s3; `testrun` runs every `test_*.yus`). The Python reference suite and the scripts marked reference-only above are optional reference checks (MASTER_PLAN.md 2.2); they are not dependencies of building, checking or shipping YumiScript. G.2 is judged by that gate on the final candidate (the project notes).
