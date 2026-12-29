# G.3 per-method trace audit

Trace commit 93d1f1a. The remaining list follows the current classifier.
Runtime observations describe the historical run. They do not change coverage or establish equivalence.
Setup outside individual methods is shared. A method can assert results produced during setup.
Executable names and raw trace messages are omitted from this audit.

| Evidence | Methods |
|---|---:|
| no-product-run-observed | 27 |
| product-or-fixture-run | 11 |
| reference-observed | 19 |
| skipped | 1 |

| Method | Source classification | Trace outcome | Observation |
|---|---|---|---|
| test_analyzer_dirs.DirectoryProbeTests.test_the_reference_agrees_except_for_the_documented_gaps | python-reference | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. python-cli × 1, python-other × 1 |
| test_analyzer_names.AnalyzerNames.test_the_member_table_is_the_generated_one | python-reference | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 1 |
| test_build_yumiscript.SumsTests.test_runs_on_the_python_reference_host_with_strict_text_decoding | python-reference | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. python-cli × 1 |
| test_bytecode.BytecodeTests.test_std_import_and_policy | python-internals | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_cli_parity.ParityTableTests.test_the_committed_table_matches_the_tools | python-reference | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 1 |
| test_cli_parity.ParityTableTests.test_the_rows_are_the_python_clis_own_commands_and_options | yumiscript-tool-oracle-is-a-python-library | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. python-cli × 28 |
| test_database_pool.PoolCase.test_state_does_not_leak_between_calls | python-implementation | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_database_pool.PoolCase.test_threads_share_one_handle | python-implementation | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_database_pool.PoolCase.test_a_forked_child_uses_its_own_connections | processes/timing | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_decimal.ParseTests.test_values_are_immutable_and_hashable_by_value | python-implementation | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_decimal.SerializationTests.test_json_still_rejects_other_unsupported_values | python-implementation | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_independent_frontend.IndependentFrontend.test_named_unicode_escapes_are_refused_explicitly | tool-from-temp | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 1 |
| test_independent_frontend.IndependentFrontend.test_no_process_is_started | tool-from-temp | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. system × 1 |
| test_independent_frontend.IndependentFrontend.test_standard_and_package_imports_are_refused_explicitly_by_the_runtime | tool-from-temp | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 2 |
| test_independent_frontend.IndependentFrontend.test_unported_standard_modules_say_so | tool-from-temp | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 5, python-cli × 1 |
| test_independent_frontend.IndependentFrontend.test_build_refuses_what_it_cannot_bundle | tool-from-temp | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 2 |
| test_independent_frontend.IndependentFrontend.test_build_from_bytecode_needs_every_module_linked | tool-from-temp | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 5 |
| test_independent_frontend.IndependentFrontend.test_commands_that_do_not_exist_are_not_pretended | tool-from-temp | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 2 |
| test_interop.InteropTests.test_permission_and_conversion | python-internals | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_interop.InteropTests.test_host_value_not_leaked | python-implementation | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_large_sources.LargeSources.test_older_versions_are_still_read_under_the_same_envelope | tool-from-temp | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_ypm.PackageManagerTests.test_init_existing_entry_and_manifest | python-implementation | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_ypm.PackageManagerTests.test_local_install_run_and_remove | python-internals | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_native.NativeTests.test_reject_unsupported | python-implementation | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_native.NativeTests.test_executables | python-implementation | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 2, system × 2 in-process reference |
| test_native_backend_v2.V2RandomProgramTests.test_generator_is_deterministic | python-test-helper | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_diff_manifest.ManifestShape.test_well_formed | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_diff_manifest.ManifestShape.test_the_program_keys_are_unique_among_the_manifests | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_diff_manifest.ManifestShape.test_nothing_names_this_machine | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_diff_manifest.ManifestShape.test_manifests_hold_no_secret_shaped_text | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_diff_manifest.ManifestShape.test_recorded_methods_are_methods_of_the_tests | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_diff_manifest.ManifestShape.test_excluded_sessions_are_counted_with_a_reason | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_diff_manifest.ManifestShape.test_remaining_table_is_current | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 1 |
| test_native_diff_manifest.ManifestShape.test_classification_table_is_current | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 1 |
| test_native_diff_manifest.NativeCorpus.test_green_on_the_repository | recording-infrastructure | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 1 |
| test_native_g2_ports.UnicodeGenerator.test_the_files_equal_what_the_three_python_scripts_write | python-internals | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 3 |
| test_native_manifest.ManifestShape.test_well_formed | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_manifest.ManifestShape.test_classification_table_is_current | python-reference | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 1 |
| test_native_manifest.ManifestShape.test_manifests_hold_no_secret_shaped_text | recording-infrastructure | fail | Trace outcome fail. No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_manifest.ManifestShape.test_remaining_table_is_current | python-reference | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 1 |
| test_native_manifest_net.Shape.test_manifests_exist | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_manifest_net.Shape.test_well_formed | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_manifest_net.Shape.test_no_secret_like_text | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_manifest_net.Shape.test_the_repository_scanner_finds_nothing | recording-infrastructure | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_native_memory.RandomizedTests.test_the_generator_is_deterministic_and_nontrivial | python-test-helper | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_protocol_recorder.Recorder.test_failing_subtest_is_listed_as_fail_and_sets_the_exit_status | python-reference | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 1 |
| test_release_wheel.WheelValid.test_pip_installs_it_offline_and_the_install_imports | python-internals | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 2 |
| test_release_wheel.WheelAgainstSetuptools.test_same_members_and_bytes_as_pip_wheel | python-reference | skip | setuptools and wheel unavailable |
| test_release_wheel.WheelRefusals.test_a_pre_release_version_is_spelled_as_pep_440_in_the_name_and_the_metadata | python-internals | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 6, python-other × 1, seed × 2 partial equivalent |
| test_source_extension.IndependentRuntime.test_usage_names_the_new_extension | tool-from-temp | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 1 |
| test_stability.InProcess.test_no_heap_growth_and_no_session_residue | network | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_stability.InProcess.test_session_table_stays_bounded | network | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_std_coverage.CoverageTableTests.test_the_universe_has_the_expected_shape | python-implementation | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
| test_std_coverage.CoverageTableTests.test_the_committed_table_matches_the_executors | python-reference | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. python-other × 1 |
| test_std_coverage.CoverageTableTests.test_the_known_facts_of_the_table | python-implementation | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_std_yumiscript.CoverageAndDocs.test_every_ported_name_has_a_differential_case | processes/timing | ok | No direct product or reference execution was observed in the method. Shared setup and Python assertions need review. |
| test_testrun_equivalence.ExistingPythonTests.test_python_unittest_modules_directly_and_through_testrun | python-reference | ok | A built executable or seed ran. Inspect assertions before declaring an equivalent. built × 1, python-other × 5 |
| test_vm_projects.VMProjects.test_import_root_matches_both_backends | python-internals | ok | A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only. in-process reference |
