# Programs not measured in the isolated root (and what a second root measures)

## The second root file system without Python (run of 2026-12-12 afternoon)

How it runs: `independence --system-only ROOT SEED WORK` (test program `tests/g2_programs/test_tools_independence_system.yus`, `testrun-timeout: 7200`), a chroot with
the static YumiScript tools, sh, git, tar, unzip (when the host has it: this host has none), sqlite3, openssl and their libraries, /proc mounted; no Python, no Rust, no compiler,
no coreutils.  The whole test tree (tests/ and the project templates) runs there with testrun; the job logs stay in WORK/sysroot-logs.  This whole-tree run is NOT part of
the full isolated run any more (`independence` without `--system-only` keeps only the helper, template and ypm checks of the second root): with it the G.1/G.2 proof took
more than 80 minutes.  Measured after the split: test_tools_independence_full, the first root's run, took 3123 s (52 min, with the second-root run in parallel on the same
machine), inside its limit.

Counts (same tree size, 221/222 programs):

| run | passed | failed | skipped (not measured) |
|---|---|---|---|
| before (302788f) | 157 | 41 | 23 |
| after (9dc44c5) | 181 | 26 | 15 |

Causes found and what was done:

| cause | class | fix |
|---|---|---|
| the tree copy in the root lost permission bits: bootstrap/yumic-seed not executable (net6_nopython, tools_bootstrap_quick) | test harness | independence copy_file keeps the mode |
| `yumiscript-sim` without a scenario crashed on the missing key `strict` (cli_parity row telegram-sim, test_g2_ports) | product defect | default scenario carries strict |
| `fs_probe stat /dev/null` recorded the host's size, mode and mtime (native s0004, progruns p1) | recording | only the kind (first word) is recorded and compared, as the Python method asserts |
| printed size of a built executable recorded as a number (native_system_more s0007) | recording | {SIZE:i}: the size of the file the replay built |
| cp / rm / mv / ln / grep / sleep / wc / cat / tail / head / sha256sum / true / kill / ls in test fixtures (net5_web, net6_web_schema, net6_ypm_remote, net5_ypm_resolution, keepalive, stdlib test_process, http https servers, build_tools hex ranges, g7 probe, poll probe, resources sockets, hygiene sleepers, kill(1) in tools_lib) | tests that needed the host | std.files / shell built-ins / a YumiScript program instead (no skip) |
| `/src` masked inside longer paths (".../HEX/src/main.yus", "{T0}/src") | replay harness | masking leaves the tail of a longer name (cliruns_lib, replay_tools) |
| replay_tools fixtures: rm/ln for setup, python3 shims, `/bin/true`/`sleep` job specs, cicheck build/regression/selfcompile verdicts | tests that need the host | std removal; named skip when the started program is absent; test_replay_all: skipped replays are not a pass |
| tool sessions stale against the seed / tree (25) | stale recording | rerecord_tree.sh ONLY=tools + rerecord_tools.py of the red sessions; test_build_yumiscript s1 built --reproducible like `build compiler`; replay accepts a --reproducible tool build; host replay 338 of 346 green |
| build_tools table: Python bootstrap hash fffcb18d... | stale recording | re-recorded with `record_build_tools.py --python-report` (9042aee38c0ba983) |
| chroot line of the bootstrap report, git ls-files in a tree without .git, HUP ignored by a nohup runner | environment of the root/runner | named skips |
| SQLite-backed ports in the FIRST root (no sqlite3) | environment | pl.need_sqlite3() named skip |

What remains in the second root (run on 9dc44c5; later commits fix the replay_all rows marked *):

| program | reason | class |
|---|---|---|
| 22 test_progruns_* (p1 bootstrap_tools, native_json, native_kl; p2 bootstrap_tools, cli_yumiscript, ypm_commands; p3 native_kl; pr build_yumiscript, exercises, native_http, native_threading, native_web, web_tier2, web_tier3; r1 yumic; r2 yumic_v3, native_bootstrap, selfhost_analyzer; r3 bootstrap_tools; y1 native_system, native_web, secrets_module) | recorded built-executable bytes / tree outputs of an older seed; fail the same way on the host | stale recording: lead, `rerecord_tree.sh` at the final commit |
| test_oracle_frontend_cli, test_oracle_frontend_sources, test_selfhost_oracle | STALE oracle of the tree | stale recording: lead |
| test_replay_all | 15 red: g3c x6 * (tree copy masked /src: fixed by the {ROOT}-less comparison), zipreader s0005 (not diagnosed), and the 8 also red on the host: kdf x3 and ypm lsp (the Python tests expect errors without FILE:LINE:COL, the product now prints it), cli_web s0002 (Python test fails), cli_web s0005-s0007 (native executables embed build paths: not reproducible) | product/test decision for the lead |

Skips that remain (NOT MEASURED, environment of the root): Chrome (browser_dynamic, net5_web_headless), PostgreSQL (net3_pg_ports), readelf/objdump/strace (tools_backend_v2,
tools_native_v3), sha256sum and cat/head/tail as an independent oracle (tools_build_yumiscript, fsx_binary_dynamic), ln/cp for a linked copy of the tree (harness_mutants,
harness_replay_all, y1_releases_native), .git (release_repro_ports), chroot inside the root (tools_independence*), 12 native sessions needing a facility the root lacks
(harness_native_full).

## The first isolated root (earlier analysis)

Source: the full isolated independence run of 2026-12-12 (`selfhost/build/independence.yus`, step (c): `testrun` over `tests/` and the project templates in an empty root file system: no /proc, no system programs).
Every program that exits 77 there is listed with the reason its job log gives, the class of that reason, and its verdict in the SECOND variant (the "second root file system": the shell, git, tar, unzip, sqlite3 and openssl with their libraries, the YumiScript helpers yhp-sqlite and yhp-tls in `YUMI_HELPER_DIR`, /proc mounted; no Python, no Rust, no compiler, no coreutils).

Classes of the 97 programs: missing /proc 68, missing YumiScript helper 2, missing system program 27.
- missing /proc: the recorded-run replays (progruns, cliruns, tools sessions) and the harnesses read /proc; the second root mounts it.
- missing system program: sh, git, sqlite3, openssl are in the second root; kill, ln, cp, sha256sum, objdump, readelf, strace, node, a browser and PostgreSQL are not (they are not on the allowed list) and stay NOT MEASURED there with that reason.
- missing YumiScript helper: the project templates (api, website) need yhp-sqlite; the first root has no helper directory (a gap of the first variant: the second root has it and passes).
- needs Python: no program of this run skipped for Python (a method that needs the Python reference is not in `tests/*.yus`; those stay Python tests or REFERENCE_ONLY).

Second variant, same programs: 47 PASS, 28 FAIL, 22 SKIP (see the last column).  Most FAILs are recordings of the tree that the lead re-records at the final commit (`devengine/rerecord_tree.sh`: progruns, tools sessions, oracles, tables) and fail in the same way outside any root; they are not independence findings.

| program | class | reason in the first root | second root (morning run, before the fixes above) |
|---|---|---|---|
| test_cliruns_s1_auth_store | missing /proc | OK (skipped=1) | PASS |
| test_cliruns_s1_native_backend | missing /proc | OK (skipped=1) | PASS |
| test_cliruns_s1_native_backend_v2 | missing /proc | OK (skipped=1) | PASS |
| test_cliruns_s1_source_extension | missing /proc | OK (skipped=4) | PASS |
| test_cliruns_s1_telegram_sim | missing /proc | OK (skipped=1) | PASS |
| test_cliruns_s1_templates | missing /proc | OK (skipped=1) | PASS |
| test_cliruns_s1_vm_projects | missing /proc | OK (skipped=4) | PASS |
| test_cliruns_s1_workers | missing /proc | OK (skipped=1) | PASS |
| test_cliruns_s1_workflow | missing /proc | OK (skipped=1) | PASS |
| test_net3_frontend_ports | missing /proc | OK (skipped=1) | SKIP: test_no_simulator_is_left_behind ... skipped 'needs kill(1) (/bin/kill), which this root file system does not have: NOT MEASURED' |
| test_net3_sim_ports | missing /proc | OK (skipped=7) | SKIP: test_webhook_updates_are_forwarded_with_the_secret_header ... skipped 'needs kill(1) (/bin/kill), which this root file system does not have: |
| test_net3_stability_ports | missing /proc | OK (skipped=2) | SKIP: test_two_workers ... skipped 'needs kill(1) (/bin/kill), which this root file system does not have: NOT MEASURED' |
| test_net3_workers_ports | missing /proc | OK (skipped=2) | SKIP: test_rate_limit_counts_parallel_requests_from_both_workers_exactly ... skipped 'needs kill(1) (/bin/kill), which this root file system does  |
| test_net4_resources_ports | missing /proc | OK (skipped=6) | SKIP: test_the_telegram_client_and_the_simulator_close_every_socket_and_file ... skipped 'needs kill(1) (/bin/kill), which this root file system d |
| test_net4_shared_state_ports | missing /proc | OK (skipped=4) | SKIP: test_login_guard_matches_single_process_behaviour ... skipped 'needs kill(1) (/bin/kill), which this root file system does not have: NOT MEA |
| test_progruns_p1_bootstrap_tools | missing /proc | OK (skipped=1) | FAIL: FAIL: test_tuple_keys_scale |
| test_progruns_p1_native_backend | missing /proc | OK (skipped=4) | PASS |
| test_progruns_p1_native_backend_v2 | missing /proc | OK (skipped=2) | PASS |
| test_progruns_p1_native_fsx | missing /proc | OK (skipped=1) | FAIL: FAIL: test_special_file_kind |
| test_progruns_p1_native_json | missing /proc | OK (skipped=1) | FAIL: FAIL: test_printing_a_surrogate_text_writes_its_generalised_utf8 |
| test_progruns_p1_native_kl | missing /proc | OK (skipped=2) | FAIL: FAIL: test_deep_recursion_ends_with_the_error_at_every_stack_size |
| test_progruns_p1_native_manifest | missing /proc | OK (skipped=1) | PASS |
| test_progruns_p1_native_poll | missing /proc | OK (skipped=1) | FAIL: FAIL: test_no_descriptor_leak |
| test_progruns_p2_bootstrap_tools | missing /proc | OK (skipped=1) | FAIL: FAIL: test_tuples_match_the_reference |
| test_progruns_p2_cli_yumiscript | missing /proc | OK (skipped=3) | FAIL: FAIL: test_build_makes_a_static_executable_with_every_import_inside |
| test_progruns_p2_ypm_commands | missing /proc | OK (skipped=3) | FAIL: FAIL: test_repository_sources |
| test_progruns_p2_ypm_yumiscript | missing /proc | OK (skipped=2) | FAIL: FAIL: test_manifest_syntax_variants |
| test_progruns_p2_telegram_sim_native | missing /proc | OK (skipped=2) | PASS |
| test_progruns_p3_build_tools_yumiscript | missing /proc | OK (skipped=1) | PASS |
| test_progruns_p3_native_backend | missing /proc | OK (skipped=4) | PASS |
| test_progruns_p3_native_backend_v2 | missing /proc | OK (skipped=2) | PASS |
| test_progruns_p3_native_kl | missing /proc | OK (skipped=1) | FAIL: FAIL: test_legal_depth_works_with_a_normal_stack |
| test_progruns_p3_native_manifest_tools | missing /proc | OK (skipped=1) | PASS |
| test_progruns_p4_cli_yumiscript | missing /proc | OK (skipped=1) | PASS |
| test_progruns_p4_native_backend_v2 | missing /proc | OK (skipped=1) | PASS |
| test_progruns_pr_build_yumiscript | missing /proc | OK (skipped=2) | FAIL: FAIL: test_list_option_and_a_big_binary |
| test_progruns_pr_exercises | missing /proc | OK (skipped=1) | FAIL: FAIL: test_the_native_programs_print_the_same |
| test_progruns_pr_native_http | missing /proc | OK (skipped=1) | FAIL: FAIL: test_https_without_the_helper_is_an_explicit_refusal |
| test_progruns_pr_native_threading | missing /proc | OK (skipped=1) | FAIL: FAIL: test_map_matches_the_reference |
| test_progruns_pr_native_web | missing /proc | OK (skipped=1) | FAIL: FAIL: test_api_calls_match_the_reference |
| test_progruns_pr_native_web_tier2 | missing /proc | OK (skipped=2) | FAIL: FAIL: test_production_is_a_named_error |
| test_progruns_pr_native_web_tier3 | missing /proc | OK (skipped=1) | FAIL: FAIL: test_api_checks_match_the_reference |
| test_progruns_r1_yumic | missing /proc | OK (skipped=10) | FAIL: FAIL: test_usage_errors_exit_2 |
| test_progruns_r1_native_runtime | missing /proc | OK (skipped=14) | PASS |
| test_progruns_r1_source_extension | missing /proc | OK (skipped=3) | PASS |
| test_progruns_r2_independent_frontend | missing /proc | OK (skipped=1) | PASS |
| test_progruns_r2_language_gaps | missing /proc | OK (skipped=2) | PASS |
| test_progruns_r2_large_sources | missing /proc | OK (skipped=1) | PASS |
| test_progruns_r2_yumic_v3 | missing /proc | OK (skipped=5) | FAIL: FAIL: test_several_modules_match_the_reference |
| test_progruns_r2_native_backend | missing /proc | OK (skipped=1) | PASS |
| test_progruns_r2_native_bootstrap | missing /proc | OK (skipped=6) | FAIL: FAIL: test_the_self_built_compiler_agrees_with_the_vm_hosted_one |
| test_progruns_r2_selfhost_analyzer | missing /proc | OK (skipped=4) | FAIL: FAIL: test_project_sources_are_analysed_identically |
| test_progruns_r2_source_extension | missing /proc | OK (skipped=1) | PASS |
| test_progruns_r3_bootstrap_tools | missing /proc | OK (skipped=7) | FAIL: FAIL: test_a_long_else_if_chain_compiles_and_runs |
| test_progruns_r3_independent_frontend | missing /proc | OK (skipped=1) | PASS |
| test_progruns_r3_language_gaps | missing /proc | OK (skipped=2) | PASS |
| test_progruns_r4_cli_yumiscript | missing /proc | OK (skipped=5) | PASS |
| test_progruns_y1_bootstrap_tools | missing /proc | OK (skipped=1) | PASS |
| test_progruns_y1_ypm_yumiscript | missing /proc | OK (skipped=1) | PASS |
| test_progruns_y1_native_system | missing /proc | OK (skipped=3) | FAIL: FAIL: test_file_cli_and_environment_results_do_not_change_under_gc_stress |
| test_progruns_y1_native_web | missing /proc | OK (skipped=1) | FAIL: FAIL: test_uncaught_library_failure_is_reported_like_the_reference |
| test_progruns_y1_releases_native | missing /proc | OK (skipped=3) | FAIL: FAIL: test_the_snapshot_is_verified |
| test_progruns_y1_secrets_module | missing /proc | OK (skipped=5) | FAIL: FAIL: SecretsTests_test_same_output |
| test_tools_bootstrap_quick | missing /proc | OK (skipped=3) | FAIL: "Skipped or not measured (not counted as passed):" is not in "# Native bootstrap of the YumiScript compiler (stages 0-5) |
| test_tools_dev_native | missing /proc | OK (skipped=1) | SKIP: test_restarts_on_a_saved_source_or_test_file_and_stops_on_sigterm ... skipped 'needs kill(1) (/bin/kill), which this root file system does n |
| test_tools_front_children | missing /proc | OK (skipped=3) | SKIP: test_the_compiler_dies_with_the_front ... skipped 'needs kill(1) (/bin/kill), which this root file system does not have: NOT MEASURED' |
| test_tools_independence | missing /proc | OK (skipped=4) | SKIP: test_missing_seed_is_status_3_and_bad_usage_status_2 ... skipped 'no chroot program on this host (NOT MEASURED)' |
| test_tools_independence_full | missing /proc | OK (skipped=6) | SKIP: test_the_date_in_the_report_is_today ... skipped 'no chroot program on this host (NOT MEASURED)' |
| templates.api.tests.test_routes | missing YumiScript helper | YumiScript error: /src/yumiscript_core/templates/api/src/routes.yus:15:1: std.sqlite.execute: helper yhp-sqlite not found; looked in: /out/testrun/native/yhp-sqlite, /out/testrun/native/helpers/yhp-sqlite, ./helpers/yhp-sqlite (set MANTO | PASS |
| templates.website.tests.test_routes | missing YumiScript helper | YumiScript error: /src/yumiscript_core/templates/website/src/routes.yus:7:1: std.sqlite.execute: helper yhp-sqlite not found; looked in: /out/testrun/native/yhp-sqlite, /out/testrun/native/helpers/yhp-sqlite, ./helpers/yhp-sqlite (set MA | PASS |
| test_apiruns_auth_store | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | PASS |
| test_apiruns_database | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | PASS |
| test_apiruns_database_pool | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | PASS |
| test_apiruns_decimal | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | PASS |
| test_apiruns_resources | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | PASS |
| test_apiruns_stdlib | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | PASS |
| test_browser_dynamic | missing system program | OK (skipped=6) | SKIP: test_admin_panel_on_mobile_viewport ... skipped 'no Chrome/Chromium executable (YUMI_TEST_CHROME): NOT MEASURED' |
| test_fsx_binary_dynamic | missing system program | OK (skipped=1) | SKIP: test_read_chunk_and_files_over_8_mib ... skipped 'no sh / cat / sha256sum / head / tail (NOT MEASURED)' |
| test_harness_mutants | missing system program | OK (skipped=9) | SKIP: test_a_signature_check_that_ignores_the_digest_is_red ... skipped 'no /bin/ln or /bin/cp to build the copied tree (NOT MEASURED)' |
| test_harness_replay_all | missing system program | OK (skipped=4) | SKIP: test_a_missing_seed_is_a_skip_and_not_a_pass ... skipped 'no /bin/ln or /bin/cp to build the copied tree (NOT MEASURED)' |
| test_limits_dynamic | missing system program | OK (skipped=2) | PASS |
| test_ypm_dynamic | missing system program | OK (skipped=13) | PASS |
| test_net3_database_ports | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | PASS |
| test_net3_decimal_storage_ports | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | PASS |
| test_net3_pg_ports | missing system program | OK (skipped=3) | SKIP: test_a_value_beyond_the_column_precision_is_an_error_not_a_silent_change ... skipped 'PostgreSQL server binaries (initdb, pg_ctl) are not in |
| test_net3_pool_ports | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | PASS |
| test_net3_practical_ports | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | SKIP: test_site_script_updates_visible_state ... skipped 'Node.js is unavailable (set YUMI_TEST_NODE): NOT MEASURED' |
| test_net3_stdlib_ports | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | FAIL: FAIL: test_process |
| test_net3_telegram_ports | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | SKIP: test_sigterm_lets_the_running_handler_finish ... skipped 'needs kill(1) (/bin/kill), which this root file system does not have: NOT MEASURED |
| test_net3_workers_group_ports | missing system program | the system program sqlite3 is not installed: yhp-sqlite needs it (NOT MEASURED) | SKIP: test_when_the_supervisor_is_killed_no_worker_survives ... skipped 'needs kill(1) (/bin/kill), which this root file system does not have: NOT |
| test_release_repro_ports | missing system program | OK (skipped=3) | SKIP: test_the_zip_is_the_python_zip_restored_without_compression_byte_for_byte ... skipped 'needs a git checkout of the tree (.git), which the sh |
| test_same_outputs_dynamic | missing system program | OK (skipped=6) | PASS |
| test_tools_backend_v2 | missing system program | OK (skipped=5) | SKIP: test_the_whole_code_segment_of_a_v2_binary_disassembles_without_bad_opcodes ... skipped 'objdump is not installed (NOT MEASURED)' |
| test_tools_build_yumiscript | missing system program | OK (skipped=2) | SKIP: test_tree_option_and_a_file_over_8_mib ... skipped 'sha256sum is not installed (NOT MEASURED)' |
| test_tools_native_sqlite_numeric | missing system program | OK (skipped=2) | PASS |
| test_tools_native_v3 | missing system program | OK (skipped=3) | SKIP: test_strace_shows_only_write_exit_and_a_plain_rw_mmap ... skipped 'strace is not installed (NOT MEASURED)' |
| test_zip_repro_dynamic | missing system program | OK (skipped=1) | PASS |
