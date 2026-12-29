# Changes of tests in 0.8.0 that touch expectations

No threshold was changed.

* `tests/apps/test_support_bot.py`, `tests/apps/test_hardening.py`, `tests/apps/test_kdf.py`, `test_ref_webapp.py`, `test_std_web_passwords.py`: the tests about a login that lasts (the loop keeps serving, a killed worker, the drain deadline) gave the password a fixed number of
  iterations. SHA-256 is now computed with the instructions of the processor and 3,000,000 iterations take about 0.35 s instead of 5 s, so there was nothing left to interrupt. The number is now
  measured on the computer and chosen so that the login takes the time that the comments of these tests named (0.23 to 5 s). The checks and their limits in seconds are the same.
* `tests/test_native_web.py`, `test_error_detail_of_a_failing_handler_and_multipart`: the JSON answer 500 had to carry the thrown text; now it must not, and the log must (SEC-23). With `YUMI_DEV_RELOAD=1` the old
  expectation stands. The Python reference (`yumiscript_core/web_ext.py`) was changed in the same way.
* `tests/test_checker.py`: the files of `examples/native/v3` and `examples/independent_runtime/objects.yus` are no longer left out of the search for false alarms, except `annotations.yus`, whose lines are wrong on purpose. A mistake in a `try` is a warning
  (W405) or, in a `try` around one line, nothing.
* `docs/CLI_PARITY.md`, `tests/manifests/cli_oracle.json`: taken again with `devtools/record_cli_oracle.py`; `lint` differs from the reference by the warnings of the checker, with its reason in the table.

## Language

The YumiScript programs of `tests/g2_programs` that still compared with the texts and rules of 0.7.0. A recording was taken again by its own recorder from the present reference (Python);
no check and no case went away.

Faults that these comparisons found; the code was repaired, the expectation stands:

* `test_net3_decimal_ports`: `collections.sorted` and `.sort()` put decimals in the order of their digits (10 before 2). The quick way of sorting texts, new in 0.8.0, took a decimal for a text. New tests:
  `tests/test_native_decimal.py` `test_lists_of_decimals_are_ordered_by_value` and `tests/fixtures/decimal_order.yus` (reference, native, ARM64, WebAssembly, Windows; the two virtual machines do not have
  `std.decimal` and say so before the first line).
* `test_harness_native_full`, `test_big_division_against_python`: the compiler ended with a memory fault. The text of a whole number of more than about 500 digits was written past the end of its working memory
  (`bg_dec_str`, new since 0.7.0 and never published; a number from outside, for example in JSON, was enough). New test: `tests/fixtures/long_numbers.yus`, numbers of 1 to 4300 digits, on every machine.
* `test_oracle_vm`, `print(x=missing)`: the native compiler told "named arguments require a YumiScript function" where `yumiscript check` and the reference tell the unknown name. It now tells the unknown name first
  (`tests/test_native_v3.py` `test_more_rejections`, r9 and r10; `tests/test_short_forms.py` `test_an_unknown_name_is_told_before_the_arguments_it_stands_in`).
* `test_cliruns_s1_native_backend`: a function of the program's own named like a library function that the YumiScript VM lacks (`open`, `std.crypto.open`) sent the program to a native build, whose error comes without
  the source line. Only a member access (`X.open`) counts now (`tests/test_short_forms.py` `test_a_function_named_like_a_library_function_stays_the_programs_own`, `tests/test_cli_yumiscript.py` `test_a_name_of_the_program_is_not_a_library_function_the_machine_lacks`).

* `test_tools_independence_full`: `selfhost/cli/edit.yus` imports `editors/dap/dap_core.yus`, and that directory was missing from the published sources (`selfhost/build/inventory.yus`, `scripts/release.py`).

Recordings taken again:

* `tests/manifests/analyzer_oracle.json`, `analyzer_oracle_more.json`, `analyzer_oracle_codes.json` (`devtools/record_analyzer_oracle.py`, `--more`) and `frontend_oracle.json` (`devtools/record_frontend_oracle.py`):
  the grammar of 0.8.0: `import` without `as` is allowed, so "expected as" became "expected newline or semicolon"; an expression goes on after an operator at the end of a line (YEP-0003), so a missing one is
  found on the next line; the bytecode of 51 of the 500 generated programs and the unknown names of 4 of the 60 changed. The numbers of cases are the same.
* `tests/manifests/oracle_methods/vm.json` (`--methods vm`): `print(x=missing)` is an unknown name in the reference too.
* `tests/manifests/snippets/native_runtime.json` (`devtools/record_native_runtime.py`): `n.x` of an int is "an int has no 'x'" (was "member access requires a module or object").
* `tests/manifests/reference_runs.json`, r0067 and r0261 (`devtools/record_reference.py --again`, new): they print what the compiler's own files say (`elf.yus` has the field `dynamic_at`, `values.yus` and `x86.yus`
  are larger). They depend on the tree and are now in `devtools/tree_recordings.py` with the four other runs of that kind (group `reference`).
* `tests/manifests/reference_runs_g3.json`, r0265, r0357 and r0359 (the same recorder): "this value has no 'name'" (was "member access requires a module or object"), and `testing.equal` says what it got and what it expected.
* `reference_runs.json`, r0182: the note `native_refusal` (the native compiler's own words) is gone, because both sides now say "i is immutable; declare with var to reassign" at the same place. `selfhost/build/replay.yus` accepts
  a refusal before the start only when it is word for word the reference's.
* `tests/manifests/cliruns/s1`, `test_usage_error_without_arguments`: the same answer as before; it holds the line of a `throw` of the tree and is now in `devtools/tree_recordings.py`.

* `tests/manifests/oracle_methods/independent_frontend.json` (`devtools/record_independent_frontend.py`): `extends b.Base` is read now, so "expected {" became the reference's next complaint about the same program;
  the numbers of cases are the same.
* `tests/manifests/oracle_methods/analyzer.json` (`record_analyzer_oracle.py --methods`): the list of the repository's files with their issues, and the order of two issues.
* `tests/manifests/native/*` (`devtools/rerecord_native.py`, new, the counterpart of `rerecord_tools.py`; it refuses a recording that holds less than the old one): ten sessions of `builtins4`, `classes`, `closures`,
  `localtypes`, `named`, `system`, `unicode` and `v3`: a mistake of the program has its place and the reference's words instead of "native: unsupported"; `system_more` s0012: `system.exit("text")` writes the text and ends
  with 1; `v3_more` s0001: prints the header fields of `elf.yus`; `zip_deflate_more` s0002 and s0003: the version in the name of the wheel. The sessions that depend on the
  tree are now in `devtools/tree_recordings.py` (group `native`).
* `tests/manifests/snippets/wheel_oracle.json` (`devtools/record_wheel_oracle.py`): the version and the files of 0.8.0.
* `tests/manifests/progruns/r1`, `test_version` and `test_usage_errors_exit_2`: the version and the usage text of `yumic`; both are now in `devtools/tree_recordings.py`.

Expectations written in the YumiScript programs, changed as their Python originals were:

* `test_bootstrap_probe_ports`: a mistake of the program is told as `FILE:LINE:COL: WHAT` (`tests/test_bootstrap_tools.py`); a limit of the backend keeps "native: unsupported". The text "native_main.yus:61:51: uncaught
  exception" in front of it is the place of the `throw` in the driver, as every uncaught exception has one.
* `test_net2_ports`: a name that a library does not have is "unknown public module member: NAME" (`tests/test_native_web.py`); the program now also asserts the file, the line, the column and the status 1.
* `test_net3_cli_ports`: `yumiscript check` without a file looks at the whole project (YEP-0019, `tests/test_checker.py`); instead of the usage error (2) the mistake of the project and the status 1 are asserted.
* `test_tools_yumic_v3`: `let x = 1 +` is missed at 2:1 (YEP-0003, `tests/test_yumic_v3.py`).
* `test_net3_sim_run_ports`, `test_tools_build_tools`: a function that a library does not have is the program's own mistake (status 1), so the example of what a native build lacks is a contract of five kinds
  (`tests/test_telegram_sim_native.py`, `tests/test_build_tools_yumiscript.py`).
* `test_stdlib_coverage`: `std.cli.options` is explained in `selfhost/build/stdlib_coverage.yus` as in `selfhost/std/coverage.py`; the table in `selfhost/std/README.md` was made again by the tool.
* `test_snippets_workflow`: not a fault. The checker names the argument (`n: expected int`) and goes from the top of the file down (YEP-0020), the reference goes from the inside of an expression outwards. `check_words.yus` (used by
  `snippets_lib.yus` and `test_oracle_analyzer`) compares places, codes and types exactly, takes the better words back to the reference's by the rule of `tests/test_ypm_commands.py` `without_the_checker`, and asserts the order from top to bottom.

## Tools and templates

No check and no case went away. A recording was taken again by `devtools/rerecord_tools.py`, `rerecord_programs.py` or `record_snippets.py` from a test that passes.

Faults that these comparisons found; the code was repaired:

* W401 (`selfhost/checker.yus`): "nobody uses the import" was told of `import "api.yus" as api` in the template `platform`, although the imported file adds the routes. The import of a file that does something when it is
  imported, itself or through its own imports, is needed, and so are the imports of a file that holds nothing else. `tests/test_checker.py` has both. The other names that `lint` named in the templates and in `ecosystem` were
  really unused and are gone.
* `yumiscript-build compiler` (`selfhost/build/build.yus`) dropped the line and column of a mistake in the source that it compiles. It tells them again (`test_build_yumiscript_more` s0005).
* `selfhost/std/html.yus`: a number of a section in a comment looked like an IPv4 address to the scanner of the release. The comment names the section by its title.

Expectations:

* `tests/test_templates.py`, `tests/test_workflow.py` `test_scaffolds`: each is two methods now, the templates of the reference and the ones of the native tools (`website`, `miniapp`, `platform`), because a recording holds one of
  them. Every check stands for every template. The recordings `cliruns/s1` hold 20 runs (were 32) and 13 (were 15); the three templates are checked by the new
  `test_templates_with_a_page_of_std_ui_are_complete_and_clean` in `tests/g2_programs/test_miniapp_template_dynamic.yus`.
* `devtools/snippet_cases.py` (platform), `test_miniapp_template_dynamic`: `src/client.yus` stands where `public/index.html` stood; the templates are only YumiScript.
* `test_zones`: its example of allowed JavaScript is a made-up `a.js` below `benchmarks/cross050`; an application in `examples` may not hold JavaScript any more.
* `examples/exercises`: 01 and 08 are written with `+=` and 10 without its `import` lines, as on their page.
* `tests/test_cli_yumiscript.py` `test_missing_and_misused_files`: `yumiscript run hello.yus extra.yus` is asked again; since 0.8.0 the word is an argument of the program (status 0), before it was a usage error (2).

Recordings of tools (`tests/manifests/tools`), why each differs:

* the text of `testing.equal` ("got 1, expected 2"): `test_build_tools_yumiscript` s0005, `test_build_tools_yumiscript_more` s0022 and s0023 (log files), `test_hygiene_yumiscript` s0002, `test_ypm_commands` s0070 and s0074;
* an expression goes on at the next line (YEP-0003), so the missing end is found there or the file is right: `test_cli_web_g3a` s0002, `test_releases_native` s0024, `test_ypm_commands` s0033, s0038 and s0041;
* the words of the checker (YEP-0020): `test_ypm_commands` s0059 and s0060 (s0061 holds again by itself);
* a name that a library does not have is "unknown public module member": `test_build_tools_yumiscript` s0004;
* `test_telegram_sim_native_g3a` s0001 asks for the status 3 of a bot that the native build refuses.  A missing name is a mistake of the bot now (status 1), so the test has another bot: one with a type that only the reference
  knows. Status 3 and its text are the same;
* new words in a usage text (`release archives`, five templates, the targets of `yumic build`): `test_build_tools_yumiscript` s0012 and s0025, `test_release_artifacts` s0008, `test_native_zip_deflate` s0006,
  `test_ypm_commands` s0057, `progruns/r1` `test_usage_errors_exit_2`;
* words behind the file are the program's: `test_cli_yumiscript` s0009 and s0024;
* the made-up tree of the test holds the library modules of 0.8.0: `test_build_yumiscript_more` s0011 and s0013;
* the version: `test_cli_yumiscript` s0021, `test_toolchain_layout` s0007, `progruns/r1` `test_version`. These three depend on the tree and are now in `devtools/tree_recordings.py`.
* `test_native_zip_deflate` s0007 cannot be taken again (its input is larger than a manifest may be). It carries its own input and its replay is green, so `tree_recordings.py` leaves it out, with this reason (`HELD_TOOLS`).

### Network sessions, the practical templates, programs in the empty root

* `tests/manifests/net/test_native_sse_hub.json`, `test_native_web_tier3.json` (streams): an answer whose length is not known beforehand is sent to an HTTP/1.1 client with `Transfer-Encoding: chunked`, so the client can tell a whole
  body from one that was cut. That is right by RFC 9112, 6.1 and 6.3: an HTTP/1.0 client, an answer with a known length, 204 and 304 do not get it, an answer to HEAD names it without a body, a failed stream has no last chunk.
  New test: `tests/apps/test_std_web_native.py` `TestFraming`.
* `test_native_web.json`, `test_native_web_tier3.json` (`/boom`, templates and limits): the JSON answer 500 has no `message` (SEC-23). `tests/test_native_web.py` asks for the text under `yumiscript dev` in a method of its own now,
  `test_error_detail_is_shown_under_yumiscript_dev`, because the recorder keeps one run of a program for a method well.
* `test_native_ws_client.json`: `wss://` works since 0.8.0, so the client tells that it found no helper instead of "does not use yet", and a name without an address is told as such.
  The attempt with `wss` is a test of its own (`WithoutTheHelper`), because its answer depends on the helper beside the program, which a recording cannot fix.
  Only the 12 sessions that differed were taken again, from tests that pass, with the new `devtools/rerecord_net.py`: it runs the recorder `record_net.py` on the module and puts the named sessions in the place of the old ones. It refuses if the module
  fails, if a session has fewer connections than before, or if a path of the computer is in the bytes. The number of sessions and of connections is the same as before in each of the 12.
  `test_error_detail_is_shown_under_yumiscript_dev` has no recorded session; it runs in Python only.
* `test_net3_practical_ports` `test_site_script_updates_visible_state` ran the script of the page in Node with a hand-made document, which the script of `std.ui` does not fit. The program drives a real Chromium now (`cdp_lib.yus`) and
  makes the checks of `tests/test_practical.py`. The new `test_site_answers_its_script_and_a_form_without_it` needs no browser: the parts of the page by name, the policy that allows exactly this script, the piece of the page that
  the script gets, the whole page for a form without a script, the mistakes. the harness `site_harness.js` of the fixtures is gone. Layout, reload after a change and a lost connection are in `test_browser_dynamic` and `tests/test_browser.py`.
* `test_vmruns_std_yumiscript`: the text of `testing.equal`. Two of the 7 runs of `test_cli_testing_errors_validation_differential` print it; taken again with `devtools/record_vmruns.py`.
* `test_miniapp_template_dynamic`: in the empty root of `test_tools_independence_full` there is no `sqlite3`, and the tests of the template `website` open a database. That part is a case of its own and NOT MEASURED there; files, `check`
  and `lint` are checked in the empty root too.
* `tests/platform/test_ui_desktops.py` `test_a_target_goes_with_desktop_only`: `yumiscript build --web --target=...` is refused as before; the message now says that the option also stands alone (a program for another system, 0.8.0).
* `tests/test_notes.py`: braces without a dollar are W302 in `lint`, `check` and the editor, with the same words at the same place; the note is not said twice. `run` says it as before.
* `tests/test_native_telegram.py`: a name that a library does not have is "unknown public module member: nosuch" (the text of the check before the build).

A fault that `tests/apps/test_tutorial.py` found: the SQL of the counting bot in `docs/TUTORIAL_BOT_RU.md` had been rewritten to `set n += 1`, which is no SQL. It is `set n = n + 1` again.
