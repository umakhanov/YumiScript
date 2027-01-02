# Why a Python test method is not replayed without Python (generated, do not edit)

`python3 devtools/classify_remaining.py --write` regenerates this file; `--check` fails when it is stale. First matching reason only; a heuristic over source text, not a measurement.

| | methods |
|---|---|
| in a manifest (replayed without Python) | 919 |
| executed by an equivalent YumiScript test (tests/manifests/equiv.json; the Python method is not replayed) | 945 |
| not replayed: python-internals | 13 |
| not replayed: network | 42 |
| not replayed: browser/emulator | 21 |
| not replayed: processes/timing | 48 |
| not replayed: python-reference | 105 |
| not replayed: tool-from-temp | 150 |
| not replayed: python-implementation (a: the test is of the Python reference, not of a YumiScript product) | 14 |
| not replayed: recording-infrastructure (a: mutates the manifests with Python; its YumiScript side is tests/g2_programs/test_replay_all.yus) | 16 |
| not replayed: yumiscript-tool-oracle-is-a-python-library (b: a tool run compared with zipfile/gzip/hashlib/openssl; what is recorded or has an equivalent YumiScript test is counted above, the rest is explained in the table `why`) | 5 |
| not replayed: native-differential (b: a program compiled by the native backend compared with the Python oracle; the programs are inline in the test; TODO record_reference of the helper) | 28 |
| not replayed: python-test-helper (a: the test of the Python generator of random programs; the programs it generates are run by other methods) | 2 |
| not replayed: unclassified | 83 |
| **all** | **2391** |

## G.3 metrics: total historical and mandatory

MASTER_PLAN.md 2.2: modules that check the internals of the Python reference stay as optional reference tests.  The total metric keeps every method; the mandatory
metric leaves out only the methods that tests/manifests/reference_only.json marks REFERENCE_ONLY after a method-by-method audit, each with a reason and native
evidence that `--check` verifies (rule: docs/TEST_CLASSIFICATION.md, section `REFERENCE_ONLY and MANDATORY`).  A method counts as covered only through a manifest or
an `equivalent` entry of equiv.json, in both metrics.

| metric | covered | denominator | not covered |
|---|---|---|---|
| (1) total historical | 1864 | 2391 | 527 |
| (2) mandatory G.3 requirements (2391 - 58 REFERENCE_ONLY) | 1864 | 2333 | 469 |

Audited (reference_only.json): 349 methods, 58 REFERENCE_ONLY, 0 MANDATORY (not covered natively yet).  The other 469 not-covered methods were not part of this audit and count as mandatory.

| MANDATORY family (how the audited methods would be covered) | methods |
|---|---|

Of the rows above, 1 methods have an `equiv.json` entry with status `partial` (the YumiScript test checks only part of the method): they stay in their reason row.

## Split of processes/timing, python-reference and tool-from-temp (G.3)

A class says what the method tests.  `reference-internals` and `speed-of-this-machine` stay Python tests (reason in the list below); `product` needs independent coverage:
`equivalent YumiScript test` = executed by a YumiScript program of tests/g2_programs listed in equiv.json; the remaining `product` methods are TODO (a YumiScript test or a recording is not there yet).

| group | reference-internals | speed-of-this-machine | product, equivalent YumiScript test | product, TODO | all (not in a manifest) |
|---|---|---|---|---|---|
| processes/timing | 1 | 0 | 45 | 47 | 93 |
| python-reference | 4 | 0 | 95 | 101 | 200 |
| tool-from-temp | 0 | 0 | 164 | 150 | 314 |
| yumiscript-tool-oracle-is-a-python-library (b: a tool run compared with zipfile/gzip/hashlib/openssl; what is recorded or has an equivalent YumiScript test is counted above, the rest is explained in the table `why`) | 1 | 0 | 45 | 4 | 50 |

- **reference-internals** (stays Python): the test is of the Python implementation (a module of the Python reference: parser, VM, std in Python, Python services): there is no YumiScript product to test, it stays Python
- **speed-of-this-machine** (stays Python): wall-clock speed against the reference (perf_counter, linear-time or `not worse` checks): a number of THIS machine, not a property of the product; the YumiScript tests check only lower bounds and large ceilings
- **product** (needs YumiScript coverage): a YumiScript product or tool (native binary, std.* of the runtime, selfhost tool): needs coverage that does not use Python

### Why the `product` methods of tool-from-temp and of the oracle group have no manifest session and no equivalent YumiScript test

Measured, not guessed: `devtools/record_tools.py` ran the modules (a method that ran a tool built by the tree is recorded; `merge_tools.py` + `replay_tools` decide what reproduces).

| why | methods |
|---|---|
| not recorded (TODO): a YumiScript test or a recording is not there yet | 127 |
| not recorded: the same helper as test_native_backend (NativeCase.build_v3 -> compile_program: the compiler is run by the Python host); not run separately, NOT MEASURED | 18 |
| measured: SKIPPED here (23 of 23): needs cargo and the Rust VM; NOT MEASURED | 7 |
| measured: record_tools saw 0 tool runs in 20 tests (6 skipped): the runs are `python3 yumiscript.py` and the Rust VM | 1 |
| not recorded: needs the Rust toolchain built by cargo (`nativebuild.binaries()`): the runs are the Rust VM / yumiscript-rt binaries, not tools built by the tree; the measured modules of this kind ran 0 tool runs (or were skipped); NOT MEASURED here | 1 |

- not recorded (TODO): a YumiScript test or a recording is not there yet: test_fix 12, test_checker 10, test_native_aead 9, test_native_clib 8, test_native_debugger 8, test_native_p256 8, test_test_command 8, test_long_programs 7, test_parts 6, test_std_hooks 5, test_notes 4, test_regex_machine 4, test_check_elided 3, test_native_ypm_signing 3, test_store 3, test_who_called 3, test_beginner_errors 2, test_check_places 2, test_internal_failure 2, test_list_growth 2, test_native_number_sets 2, test_native_parallel 2, test_short_forms 2, test_beside_calls 1, test_broken_promises 1, test_build_tools_yumiscript 1, test_check_forms 1, test_clock 1, test_database_words 1, test_exit_text 1, test_native_kdf 1, test_run_builds 1, test_std_more 1, test_tables_like_python 1, test_testrun_native 1

- not recorded: the same helper as test_native_backend (NativeCase.build_v3 -> compile_program: the compiler is run by the Python host); not run separately, NOT MEASURED: test_function_literals 4, test_native_database_pool 4, test_native_datetime 3, test_native_coroutines 2, test_short_forms 2, test_native_compression 1, test_native_database_sqlite_h2 1, test_std_hooks 1

- measured: SKIPPED here (23 of 23): needs cargo and the Rust VM; NOT MEASURED: test_independent_frontend 7

- measured: record_tools saw 0 tool runs in 20 tests (6 skipped): the runs are `python3 yumiscript.py` and the Rust VM: test_source_extension 1

- not recorded: needs the Rust toolchain built by cargo (`nativebuild.binaries()`): the runs are the Rust VM / yumiscript-rt binaries, not tools built by the tree; the measured modules of this kind ran 0 tool runs (or were skipped); NOT MEASURED here: test_large_sources 1

## Split of python-internals, network, browser/emulator and recording-infrastructure (G.3, rest)

The same idea for four more groups; a class says what the method tests (module table EXT_REFERENCE in devtools/classify_remaining.py; AMBIGUOUS is `product`).
`product, equivalent YumiScript test` = executed by a YumiScript program of tests/g2_programs listed in equiv.json; `product, TODO` = no YumiScript test or recording yet (for `browser`: the YumiScript DevTools client tests/g2_programs/cdp_lib.yus drives a headless Chromium; without a browser NOT MEASURED).

| group | reference-internals | harness | browser (NOT MEASURED) | product, equivalent YumiScript test | product, TODO | all (not in a manifest) |
|---|---|---|---|---|---|---|
| python-internals | 5 | 0 | 0 | 170 | 8 | 183 |
| network | 3 | 0 | 0 | 169 | 39 | 211 |
| browser/emulator | 0 | 0 | 21 | 7 | 0 | 28 |
| recording-infrastructure | 0 | 10 | 0 | 46 | 6 | 62 |
| **all four** | **8** | **10** | **21** | **392** | **53** | **484** |

- **reference-internals** (stays Python): the subject is the Python implementation (a module of yumiscript_core, the Python development server and Uvicorn, tracemalloc of the reference, the Python package manager, the Python simulator): there is no YumiScript product in the test, it stays Python
- **harness** (stays Python): the test is of this repository's recorder / manifests (shape, secret scanner) or only starts a YumiScript test program (the YumiScript side is that program: tests/g2_programs/test_*_dynamic.yus, test_replay_all.yus)
- **browser** (needs YumiScript coverage): a YumiScript product seen through a real browser (Chromium driven by Playwright in the Python test); the YumiScript side drives Chromium with its own DevTools client (tests/g2_programs/cdp_lib.yus): without a browser it is NOT MEASURED, not a pass
- **product** (needs YumiScript coverage): a YumiScript product or tool (native binary, std.*, selfhost tool, template, helper, a differential test whose oracle is Python); ambiguous is product

## python-internals (13)

test_release_wheel 2, test_templates_native 2, test_bytecode 1, test_cli_help 1, test_interop 1, test_native_g2_ports 1, test_only_yumiscript 1, test_std_more 1, test_vm_projects 1, test_workers 1, test_ypm 1

## network (42)

test_native_web_streams 6, test_native_workers 6, test_cli_yumiscript 5, test_templates_native 4, test_hints_yumiscript 2, test_parts 2, test_stability 2, test_broken_promises 1, test_cli_help 1, test_dev_native 1, test_exit_text 1, test_native_database_pg 1, test_native_database_pool 1, test_native_debugger 1, test_native_parallel 1, test_native_web 1, test_native_web_workers 1, test_native_ws_client 1, test_native_ypm_signing 1, test_notes 1, test_platform 1, test_recipes 1

## browser/emulator (21)

test_database_models 5, test_native_stack_use 3, test_native_aead 2, test_native_database_pool 2, test_who_called 2, test_database_words 1, test_files_append 1, test_for_objects 1, test_function_literals 1, test_native_p256 1, test_native_parallel 1, test_short_forms 1

## processes/timing (48)

test_run_builds 9, test_native_database_pool 7, test_built_errors 6, test_run_as_long_as_needed 5, test_clock 3, test_files_append 3, test_native_database_sqlite_h2 3, test_native_parallel 3, test_hints_yumiscript 2, test_cli_help 1, test_database_pool 1, test_database_words 1, test_exit_text 1, test_native_layouts 1, test_native_quick_texts 1, test_std_yumiscript 1

## python-reference (105)

test_std_more 19, test_native_ws_deflate 16, test_short_forms 6, test_function_literals 5, test_import_tools 5, test_native_node_names 5, test_native_registers 4, test_native_float_forms 3, test_native_memory 3, test_native_manifest 2, test_native_quick_checks 2, test_types_of_other_files 2, test_who_called 2, test_analyzer_dirs 1, test_analyzer_names 1, test_beginner_errors 1, test_build_yumiscript 1, test_check_forms 1, test_checker 1, test_cli_parity 1, test_clock 1, test_database_words 1, test_every_list_way 1, test_exit_text 1, test_for_objects 1, test_large_files 1, test_long_programs 1, test_native_database_full 1, test_native_database_pool 1, test_native_datetime 1, test_native_float_lists 1, test_native_system 1, test_parts 1, test_protocol_recorder 1, test_release_wheel 1, test_releases_native 1, test_run_as_long_as_needed 1, test_secrets_module 1, test_std_coverage 1, test_std_hooks 1, test_store 1, test_test_command 1, test_testrun_equivalence 1, test_ypm_commands 1

## tool-from-temp (150)

test_fix 12, test_checker 10, test_native_aead 9, test_native_clib 8, test_native_debugger 8, test_native_p256 8, test_test_command 8, test_independent_frontend 7, test_long_programs 7, test_parts 6, test_std_hooks 6, test_function_literals 4, test_native_database_pool 4, test_notes 4, test_regex_machine 4, test_short_forms 4, test_check_elided 3, test_native_datetime 3, test_store 3, test_who_called 3, test_beginner_errors 2, test_check_places 2, test_internal_failure 2, test_list_growth 2, test_native_coroutines 2, test_native_number_sets 2, test_native_parallel 2, test_beside_calls 1, test_broken_promises 1, test_build_tools_yumiscript 1, test_check_forms 1, test_clock 1, test_database_words 1, test_exit_text 1, test_large_sources 1, test_native_compression 1, test_native_database_sqlite_h2 1, test_native_kdf 1, test_run_builds 1, test_source_extension 1, test_std_more 1, test_tables_like_python 1

## python-implementation (a: the test is of the Python reference, not of a YumiScript product) (14)

test_database_pool 2, test_decimal 2, test_native 2, test_recipes 2, test_std_coverage 2, test_interop 1, test_release 1, test_release_wheel 1, test_ypm 1

## recording-infrastructure (a: mutates the manifests with Python; its YumiScript side is tests/g2_programs/test_replay_all.yus) (16)

test_native_diff_manifest 9, test_native_manifest_net 5, test_native_manifest 2

## yumiscript-tool-oracle-is-a-python-library (b: a tool run compared with zipfile/gzip/hashlib/openssl; what is recorded or has an equivalent YumiScript test is counted above, the rest is explained in the table `why`) (5)

test_native_ypm_signing 3, test_cli_parity 1, test_testrun_native 1

## native-differential (b: a program compiled by the native backend compared with the Python oracle; the programs are inline in the test; TODO record_reference of the helper) (28)

test_native_packed_bytes 5, test_native_old_processor 3, test_native_params 3, test_native_quick_texts 3, test_native_registers 3, test_native_text_places 3, test_native_layouts 2, test_native_datetime 1, test_native_decimal 1, test_native_float_lists 1, test_native_regex_groups 1, test_native_stack_use 1, test_native_tasks 1

## python-test-helper (a: the test of the Python generator of random programs; the programs it generates are run by other methods) (2)

test_native_backend_v2 1, test_native_memory 1

## unclassified (83)

test_run_builds 18, test_cli_help 12, test_tables_like_python 7, test_hints_yumiscript 6, test_large_files 6, test_public_names 5, test_releases_native 5, test_only_yumiscript 4, test_function_literals 3, test_old_name 3, test_beside_calls 2, test_built_errors 2, test_for_objects 2, test_run_as_long_as_needed 2, test_short_forms 2, test_templates_native 2, test_beginner_errors 1, test_long_programs 1
