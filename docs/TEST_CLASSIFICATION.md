# Classification of the Python unittest corpus (generated, do not edit)

`python3 devtools/classify_tests.py --write` regenerates this file; `--check` fails when it is stale. A heuristic over source text (see the script): it counts
test methods (`def test_*` in a class; subTests and generated cases are not expanded), no test is run.

| class | tests | meaning |
|---|---|---|
| oracle-run | 357 | the test (or a helper it calls) runs the oracle `python3 yumiscript.py run` on a program: a recorded reference run can replay the run part (`devtools/record_reference.py`, `selfhost/build/replay.yus`) |
| environment | 41 | needs a network peer, browser, database server, emulator or Wine: stays a test of its own |
| internals | 106 | calls the Python implementation directly (`yumiscript_core`, `get_module`, parser, VM): checks the oracle's inside; stays an optional oracle test |
| other | 1887 | tests of the YumiScript tools themselves (build tools, ypm, release, native-to-native); not oracle runs |
| **all** | **2391** | in 229 modules |

| module | tests | oracle-run | environment | internals | other |
|---|---|---|---|---|---|
| test_ypm_commands.py | 79 | 4 | 0 | 5 | 70 |
| test_cli_yumiscript.py | 62 | 2 | 0 | 1 | 59 |
| test_cicheck_yumiscript.py | 48 | 0 | 0 | 4 | 44 |
| test_native_backend_v2.py | 45 | 19 | 0 | 0 | 26 |
| test_native_memory.py | 45 | 22 | 0 | 0 | 23 |
| test_build_tools_yumiscript.py | 40 | 0 | 0 | 3 | 37 |
| test_decimal.py | 39 | 0 | 0 | 1 | 38 |
| test_releases_native.py | 38 | 0 | 0 | 0 | 38 |
| test_native_process.py | 37 | 1 | 3 | 0 | 33 |
| test_native_v3.py | 37 | 18 | 0 | 0 | 19 |
| test_native_backend.py | 36 | 35 | 0 | 0 | 1 |
| test_native_system.py | 32 | 16 | 0 | 0 | 16 |
| test_stdlib.py | 32 | 0 | 1 | 31 | 0 |
| test_build_yumiscript.py | 31 | 1 | 0 | 0 | 30 |
| test_native_numeric.py | 29 | 2 | 0 | 0 | 27 |
| test_zipreader_yumiscript.py | 29 | 0 | 0 | 1 | 28 |
| test_run_builds.py | 28 | 0 | 0 | 0 | 28 |
| test_selfhost_analyzer.py | 27 | 0 | 0 | 0 | 27 |
| test_std_yumiscript.py | 25 | 0 | 0 | 9 | 16 |
| test_native_diff_manifest.py | 24 | 0 | 0 | 0 | 24 |
| test_platform.py | 24 | 0 | 1 | 0 | 23 |
| test_independent_frontend.py | 23 | 0 | 0 | 1 | 22 |
| test_native_nopython.py | 23 | 0 | 0 | 0 | 23 |
| test_selfhost.py | 23 | 0 | 0 | 0 | 23 |
| test_release.py | 22 | 0 | 0 | 0 | 22 |
| test_native_runtime.py | 21 | 0 | 0 | 0 | 21 |
| test_std_more.py | 21 | 19 | 0 | 0 | 2 |
| test_miniapp.py | 20 | 0 | 0 | 0 | 20 |
| test_source_extension.py | 20 | 0 | 0 | 3 | 17 |
| test_native_fsx.py | 18 | 0 | 0 | 0 | 18 |
| test_native_http.py | 18 | 15 | 0 | 0 | 3 |
| test_sessions.py | 18 | 0 | 0 | 4 | 14 |
| test_workers.py | 18 | 0 | 0 | 5 | 13 |
| test_bytecode.py | 17 | 0 | 0 | 6 | 11 |
| test_native_web_ws.py | 17 | 1 | 4 | 0 | 12 |
| test_native_ypm_signing.py | 17 | 0 | 1 | 0 | 16 |
| test_web.py | 17 | 0 | 3 | 0 | 14 |
| test_native_ws_deflate.py | 16 | 16 | 0 | 0 | 0 |
| test_telegram_sim.py | 16 | 0 | 1 | 0 | 15 |
| test_testrun_native.py | 16 | 0 | 0 | 0 | 16 |
| test_cli_help.py | 15 | 0 | 0 | 1 | 14 |
| test_database.py | 15 | 0 | 0 | 0 | 15 |
| test_hygiene_yumiscript.py | 15 | 0 | 0 | 0 | 15 |
| test_native_closures.py | 15 | 12 | 0 | 0 | 3 |
| test_native_database_pool.py | 15 | 0 | 0 | 0 | 15 |
| test_telegram.py | 15 | 0 | 0 | 0 | 15 |
| test_yumiscript.py | 15 | 0 | 0 | 0 | 15 |
| test_auth_store.py | 14 | 0 | 0 | 1 | 13 |
| test_native_manifest.py | 14 | 0 | 0 | 0 | 14 |
| test_native_manifest_net.py | 14 | 0 | 0 | 0 | 14 |
| test_native_manifest_tools.py | 14 | 0 | 0 | 0 | 14 |
| test_native_unicode.py | 14 | 0 | 0 | 0 | 14 |
| test_toolchain_layout.py | 14 | 0 | 0 | 1 | 13 |
| test_function_literals.py | 13 | 4 | 1 | 0 | 8 |
| test_native_database_pg.py | 13 | 8 | 0 | 0 | 5 |
| test_native_deflate.py | 13 | 0 | 0 | 0 | 13 |
| test_native_digest.py | 13 | 13 | 0 | 0 | 0 |
| test_short_forms.py | 13 | 6 | 1 | 0 | 6 |
| test_ypm.py | 13 | 0 | 1 | 1 | 11 |
| test_yumic.py | 13 | 0 | 0 | 1 | 12 |
| test_fix.py | 12 | 0 | 0 | 0 | 12 |
| test_native_body_stream.py | 12 | 0 | 0 | 0 | 12 |
| test_native_classes.py | 12 | 0 | 0 | 0 | 12 |
| test_native_json.py | 12 | 9 | 0 | 0 | 3 |
| test_native_kdf.py | 12 | 1 | 0 | 0 | 11 |
| test_native_math.py | 12 | 5 | 0 | 0 | 7 |
| test_native_web_tier3.py | 12 | 0 | 2 | 0 | 10 |
| test_release_wheel.py | 12 | 0 | 0 | 5 | 7 |
| test_std_regex.py | 12 | 0 | 0 | 0 | 12 |
| test_telegram_sim_native.py | 12 | 0 | 0 | 0 | 12 |
| test_bootstrap_tools.py | 11 | 1 | 0 | 0 | 10 |
| test_checker.py | 11 | 0 | 0 | 0 | 11 |
| test_cli_playground.py | 11 | 0 | 2 | 0 | 9 |
| test_native_aead.py | 11 | 0 | 2 | 0 | 9 |
| test_native_events.py | 11 | 0 | 1 | 0 | 10 |
| test_native_kl.py | 11 | 0 | 0 | 0 | 11 |
| test_native_tasks.py | 11 | 2 | 0 | 0 | 9 |
| test_native_telegram.py | 11 | 10 | 0 | 0 | 1 |
| test_native_zip_deflate.py | 11 | 0 | 0 | 1 | 10 |
| test_database_pool.py | 10 | 0 | 0 | 1 | 9 |
| test_hints_yumiscript.py | 10 | 0 | 0 | 0 | 10 |
| test_independence_yumiscript.py | 10 | 0 | 0 | 0 | 10 |
| test_language_gaps.py | 10 | 8 | 0 | 0 | 2 |
| test_native_g2_ports.py | 10 | 0 | 0 | 1 | 9 |
| test_native_regex.py | 10 | 0 | 0 | 0 | 10 |
| test_native_web.py | 10 | 4 | 1 | 0 | 5 |
| test_native_ws_codec.py | 10 | 9 | 0 | 0 | 1 |
| test_large_sources.py | 9 | 1 | 0 | 1 | 7 |
| test_long_programs.py | 9 | 0 | 0 | 0 | 9 |
| test_native_bootstrap.py | 9 | 0 | 0 | 0 | 9 |
| test_native_builder.py | 9 | 5 | 0 | 0 | 4 |
| test_native_debugger.py | 9 | 0 | 0 | 0 | 9 |
| test_native_p256.py | 9 | 0 | 1 | 0 | 8 |
| test_parts.py | 9 | 0 | 0 | 0 | 9 |
| test_test_command.py | 9 | 1 | 0 | 0 | 8 |
| test_vm_yumiscript.py | 9 | 4 | 0 | 0 | 5 |
| test_vm_yumiscript_imports.py | 9 | 9 | 0 | 0 | 0 |
| test_analyzer_names.py | 8 | 0 | 0 | 1 | 7 |
| test_built_errors.py | 8 | 0 | 0 | 0 | 8 |
| test_cli_web.py | 8 | 0 | 0 | 0 | 8 |
| test_delivery.py | 8 | 0 | 0 | 1 | 7 |
| test_native_clib.py | 8 | 0 | 0 | 0 | 8 |
| test_native_datetime.py | 8 | 0 | 0 | 0 | 8 |
| test_native_g7.py | 8 | 1 | 0 | 0 | 7 |
| test_native_limits.py | 8 | 0 | 0 | 0 | 8 |
| test_native_poll.py | 8 | 0 | 1 | 0 | 7 |
| test_native_sse_hub.py | 8 | 1 | 1 | 0 | 6 |
| test_native_stdio.py | 8 | 8 | 0 | 0 | 0 |
| test_native_web_tier2.py | 8 | 6 | 0 | 0 | 2 |
| test_practical.py | 8 | 0 | 1 | 2 | 5 |
| test_release_artifacts.py | 8 | 0 | 0 | 0 | 8 |
| test_run_as_long_as_needed.py | 8 | 0 | 0 | 0 | 8 |
| test_tables_like_python.py | 8 | 0 | 0 | 0 | 8 |
| test_templates_native.py | 8 | 0 | 0 | 2 | 6 |
| test_web_schema.py | 8 | 0 | 0 | 0 | 8 |
| test_browser.py | 7 | 0 | 0 | 0 | 7 |
| test_large_files.py | 7 | 0 | 0 | 0 | 7 |
| test_native_parallel.py | 7 | 0 | 1 | 0 | 6 |
| test_native_registers.py | 7 | 4 | 0 | 0 | 3 |
| test_native_time.py | 7 | 3 | 0 | 0 | 4 |
| test_resources.py | 7 | 0 | 1 | 1 | 5 |
| test_std_hooks.py | 7 | 1 | 0 | 0 | 6 |
| test_vm_objects.py | 7 | 0 | 0 | 3 | 4 |
| test_vm_projects.py | 7 | 0 | 0 | 3 | 4 |
| test_who_called.py | 7 | 2 | 2 | 0 | 3 |
| test_workflow.py | 7 | 0 | 0 | 0 | 7 |
| test_yumic_v3.py | 7 | 0 | 0 | 0 | 7 |
| test_cli_parity.py | 6 | 0 | 0 | 0 | 6 |
| test_native_builtins4.py | 6 | 3 | 0 | 0 | 3 |
| test_native_cli_parity.py | 6 | 0 | 0 | 1 | 5 |
| test_native_coroutines.py | 6 | 0 | 0 | 0 | 6 |
| test_native_database_full.py | 6 | 0 | 0 | 0 | 6 |
| test_native_named.py | 6 | 0 | 0 | 0 | 6 |
| test_native_sqlite.py | 6 | 0 | 0 | 0 | 6 |
| test_native_web_streams.py | 6 | 0 | 0 | 0 | 6 |
| test_native_workers.py | 6 | 0 | 0 | 0 | 6 |
| test_secrets_module.py | 6 | 0 | 0 | 0 | 6 |
| test_ypm_yumiscript.py | 6 | 0 | 0 | 0 | 6 |
| test_clock.py | 5 | 1 | 0 | 0 | 4 |
| test_database_models.py | 5 | 0 | 0 | 0 | 5 |
| test_import_tools.py | 5 | 0 | 0 | 0 | 5 |
| test_native_database.py | 5 | 2 | 0 | 0 | 3 |
| test_native_decimal.py | 5 | 0 | 0 | 0 | 5 |
| test_native_helpers.py | 5 | 5 | 0 | 0 | 0 |
| test_native_node_names.py | 5 | 5 | 0 | 0 | 0 |
| test_native_packed_bytes.py | 5 | 0 | 0 | 0 | 5 |
| test_native_tuples.py | 5 | 0 | 0 | 0 | 5 |
| test_notes.py | 5 | 0 | 0 | 0 | 5 |
| test_only_yumiscript.py | 5 | 0 | 0 | 1 | 4 |
| test_public_names.py | 5 | 0 | 0 | 0 | 5 |
| test_templates.py | 5 | 0 | 0 | 0 | 5 |
| test_testrun_equivalence.py | 5 | 0 | 0 | 1 | 4 |
| test_vm_index_marks.py | 5 | 1 | 0 | 0 | 4 |
| test_beginner_errors.py | 4 | 1 | 0 | 0 | 3 |
| test_database_words.py | 4 | 1 | 1 | 0 | 2 |
| test_dev_native.py | 4 | 0 | 1 | 0 | 3 |
| test_exercises.py | 4 | 0 | 0 | 0 | 4 |
| test_exit_text.py | 4 | 1 | 0 | 0 | 3 |
| test_files_append.py | 4 | 1 | 1 | 0 | 2 |
| test_for_objects.py | 4 | 1 | 1 | 0 | 2 |
| test_front_children.py | 4 | 0 | 0 | 0 | 4 |
| test_native_compression.py | 4 | 1 | 0 | 0 | 3 |
| test_native_database_sqlite_h2.py | 4 | 0 | 0 | 0 | 4 |
| test_native_nb.py | 4 | 4 | 0 | 0 | 0 |
| test_native_pdeathsig.py | 4 | 0 | 0 | 0 | 4 |
| test_native_quick_texts.py | 4 | 0 | 0 | 0 | 4 |
| test_native_range.py | 4 | 0 | 0 | 0 | 4 |
| test_native_sets.py | 4 | 0 | 0 | 0 | 4 |
| test_native_stack_use.py | 4 | 0 | 3 | 0 | 1 |
| test_native_telegram_miniapp.py | 4 | 4 | 0 | 0 | 0 |
| test_native_xml.py | 4 | 0 | 0 | 0 | 4 |
| test_recipes.py | 4 | 0 | 0 | 0 | 4 |
| test_regex_machine.py | 4 | 0 | 0 | 0 | 4 |
| test_release_repro.py | 4 | 0 | 0 | 0 | 4 |
| test_stability.py | 4 | 0 | 0 | 0 | 4 |
| test_store.py | 4 | 0 | 0 | 0 | 4 |
| test_api_client.py | 3 | 0 | 0 | 0 | 3 |
| test_beside_calls.py | 3 | 0 | 0 | 0 | 3 |
| test_check_elided.py | 3 | 0 | 0 | 0 | 3 |
| test_native_config.py | 3 | 0 | 0 | 0 | 3 |
| test_native_fastpaths.py | 3 | 0 | 0 | 0 | 3 |
| test_native_finally.py | 3 | 0 | 0 | 0 | 3 |
| test_native_float_forms.py | 3 | 3 | 0 | 0 | 0 |
| test_native_layouts.py | 3 | 1 | 0 | 0 | 2 |
| test_native_old_processor.py | 3 | 0 | 0 | 0 | 3 |
| test_native_params.py | 3 | 0 | 0 | 0 | 3 |
| test_native_stdmodules.py | 3 | 0 | 0 | 0 | 3 |
| test_native_text_places.py | 3 | 0 | 0 | 0 | 3 |
| test_native_web_workers.py | 3 | 0 | 0 | 0 | 3 |
| test_native_ws_client.py | 3 | 0 | 1 | 0 | 2 |
| test_old_name.py | 3 | 0 | 0 | 0 | 3 |
| test_std_coverage.py | 3 | 0 | 0 | 0 | 3 |
| test_vm_scopes.py | 3 | 2 | 0 | 0 | 1 |
| test_web_headless.py | 3 | 1 | 0 | 0 | 2 |
| test_analyzer_dirs.py | 2 | 1 | 0 | 0 | 1 |
| test_artifacts_yumiscript.py | 2 | 0 | 0 | 1 | 1 |
| test_broken_promises.py | 2 | 0 | 0 | 0 | 2 |
| test_check_forms.py | 2 | 1 | 0 | 0 | 1 |
| test_check_places.py | 2 | 0 | 0 | 0 | 2 |
| test_internal_failure.py | 2 | 0 | 0 | 0 | 2 |
| test_interop.py | 2 | 0 | 0 | 1 | 1 |
| test_list_growth.py | 2 | 0 | 0 | 0 | 2 |
| test_native.py | 2 | 0 | 0 | 0 | 2 |
| test_native_csv.py | 2 | 0 | 0 | 0 | 2 |
| test_native_files_list.py | 2 | 1 | 0 | 0 | 1 |
| test_native_float_lists.py | 2 | 1 | 0 | 0 | 1 |
| test_native_localtypes.py | 2 | 0 | 0 | 0 | 2 |
| test_native_network.py | 2 | 0 | 0 | 0 | 2 |
| test_native_number_sets.py | 2 | 0 | 0 | 0 | 2 |
| test_native_quick_checks.py | 2 | 2 | 0 | 0 | 0 |
| test_native_random.py | 2 | 0 | 0 | 0 | 2 |
| test_native_readonly_params.py | 2 | 0 | 0 | 0 | 2 |
| test_native_sse_client.py | 2 | 0 | 0 | 0 | 2 |
| test_native_statistics.py | 2 | 0 | 0 | 0 | 2 |
| test_native_unions.py | 2 | 0 | 0 | 0 | 2 |
| test_release_splitlines.py | 2 | 0 | 0 | 0 | 2 |
| test_types_of_other_files.py | 2 | 2 | 0 | 0 | 0 |
| test_vm_container_text.py | 2 | 0 | 0 | 0 | 2 |
| test_ai_local.py | 1 | 0 | 0 | 0 | 1 |
| test_every_list_way.py | 1 | 0 | 0 | 0 | 1 |
| test_native_async.py | 1 | 0 | 0 | 0 | 1 |
| test_native_errtexts.py | 1 | 0 | 0 | 0 | 1 |
| test_native_files_mkdir.py | 1 | 1 | 0 | 0 | 0 |
| test_native_print_value.py | 1 | 0 | 0 | 0 | 1 |
| test_native_regex_groups.py | 1 | 0 | 0 | 0 | 1 |
| test_native_rename.py | 1 | 1 | 0 | 0 | 0 |
| test_native_stdlib_values.py | 1 | 0 | 0 | 0 | 1 |
| test_native_threading.py | 1 | 0 | 0 | 0 | 1 |
| test_protocol_recorder.py | 1 | 0 | 0 | 0 | 1 |

## REFERENCE_ONLY and MANDATORY (the two G.3 metrics)

MASTER_PLAN.md 2.2 (authorised by the owner): modules that check the internals of the Python reference stay as optional reference tests; product functionality must
be covered without Python.  G.3 is therefore reported twice in docs/TEST_REMAINING.md:

1. **total historical coverage**: covered methods / all 1919 methods.  The denominator never changes;
2. **mandatory coverage**: covered methods / (1919 - REFERENCE_ONLY methods).

A method is covered only through a manifest (tests/manifests/reference_runs*.json, tools/, net/, native/) or an `equivalent` entry of tests/manifests/equiv.json, in
both metrics; a skip is never a pass.  tests/manifests/reference_only.json holds the decision for each audited method, written after reading the test code, never
from the module name alone:

* **REFERENCE_ONLY**: the method tests only the Python reference implementation or Python packaging (the wheel of the Python reference, yumiscript.py / yumiscript_core
  internals, the Python bytecode compiler and VM, the Python parser, the retired Python C emitter, std.python) or Python-side recording tooling (manifest shape,
  devtools tables, a Python launcher of a YumiScript test program), AND the product behaviour it touches is either covered natively or is not part of the native
  product.  The entry gives a one-line technical reason, the evidence, and a `native` list that `devtools/classify_remaining.py --check` verifies: a covered or
  `equivalent` method id, `FILE::case` (a YumiScript test program and its `mt.test` case), `absent:PATH:TEXT` (no file under PATH has the text), `nofile:PATH`, or
  `doc:FILE:TEXT` (a documented difference of the native module).  A REFERENCE_ONLY method that becomes covered is an error (the metrics stay disjoint);
* **REFERENCE_ONLY, Rust reference** (extension approved by the lead on 2026-12-11 under the owner's protocol of 2026-12-11: historical Python / Rust / Cargo checks
  may remain optional reference tests; MASTER_PLAN.md treats the Python reference and the Rust VM alike as references a YumiScript product must not need, and the
  independence proof excludes Rust): the method measures only the Rust reference itself (native_runtime/: the Rust VM `yumiscript-rt` and the Rust CLI `yumiscript`), such
  as its speed, the limits of its subset or its own usage text.  The same `native` list applies; where the same behaviour exists in a YumiScript tool, the list names
  the covered YumiScript test of that behaviour (for example the native `yumiscript` help, the native refusal of `build FILE.ybc`, std.regex running natively).  A method
  whose assertion is about behaviour a YumiScript tool shows stays MANDATORY.  The methods: docs/G3_RUST_REFERENCE_ONLY.md;
* **MANDATORY**: the method checks behaviour the native product must have (std.decimal, std.database, the auth store, the telegram framework, the YumiScript tools such
  as cicheck, the replay tools' mutation sensitivity, language semantics) and that behaviour is not covered natively yet.  `evidence` names the native test that
  is needed and `family` how it would be written: apiruns (devtools/record_api.py), progruns, cliruns, vmruns, frontend_oracle, analyzer_oracle, harness.
  A product gap (a feature the native module refuses, such as auth_store or telegram upload) is MANDATORY, not reference-only.

Methods outside the audit (the other remaining groups) count as mandatory until they are audited.
