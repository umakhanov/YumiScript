# G.3: methods that stay reference-only because their assertion is about the Rust binary

The Rust runtime and CLI (`native_runtime/`, zone `reference-rust` in [TOOLCHAIN_BOUNDARY.md](TOOLCHAIN_BOUNDARY.md)) are an optional historical reference, not
part of the product.  Many Python test methods run them next to the Python reference only as a second, independent implementation of the same contract; those are
recorded with `devtools/record_programs.py --rust-native` and replayed on the native tools (`yumiscript-vm`, the native `yumiscript`, the native build of a tool), see the
header of the recorder for the mapping rule.  The methods below are NOT registered that way: their essential assertion is about the Rust binary itself (its speed,
its subset, its own usage text, how it is built), so a native replay would not check the same thing.  They stay reference tests (MASTER_PLAN.md §2.2), are
still counted in the total metric (1), and since 2026-12-11 (lead decision under the owner's protocol, docs/TEST_CLASSIFICATION.md section `REFERENCE_ONLY and
MANDATORY`) they are REFERENCE_ONLY in tests/manifests/reference_only.json, each with the covered YumiScript test of the same behaviour where a YumiScript tool has it
(`test_language_gaps.LanguageGaps.test_large_list_builder_is_not_quadratic` is covered by a direct YumiScript port and is therefore not one of them).

| method | why it stays reference-only |
|---|---|
| `test_native_runtime.Differential.test_performance_is_not_worse_than_the_reference` | the assertion is that `yumiscript-rt` is faster than the Python reference on one program; the answer replays on `yumiscript-vm`, but speed of the Rust binary is not a product check |
| `test_native_runtime.Differential.test_unsupported_programs_stop_with_status_3` | the assertion is the subset of `yumiscript-rt` (status 3 for what it does not support); the native `yumiscript-vm` supports those programs and answers (exit 0) |
| `test_source_extension.IndependentRuntime.test_usage_names_the_new_extension` | the usage text and status 2 of the Rust `yumiscript` without arguments; the native `yumiscript` prints its own help with status 0 |
| `test_independent_frontend.IndependentFrontend.test_build_from_bytecode_needs_every_module_linked` | the Rust `yumiscript build FILE.ybc` links bytecode into a copy of the Rust VM; the native build compiles source files and refuses `.ybc` by design (exit 3) |
| `test_language_gaps.LanguageGaps.test_large_list_builder_is_not_quadratic` | the essential assertion is the speed of the Rust runtime (200 000 pushes under 5 s); the answer replays natively, the speed of the Rust binary is not a product check |
| `test_independent_frontend.IndependentFrontend.test_build_refuses_what_it_cannot_bundle` | the limits of the Rust `yumiscript build` bundler (std.regex, packages); the native build compiles those programs |
| `test_independent_frontend.IndependentFrontend.test_commands_that_do_not_exist_are_not_pretended` | the Rust command line has no `deploy` (exit 2); the native `yumiscript` has the command |
| `test_independent_frontend.IndependentFrontend.test_named_unicode_escapes_are_refused_explicitly` | a known limitation of the Rust lexer (no Unicode name table for `\N{...}`); the assertion is that the Rust lexer refuses the escape |
| `test_independent_frontend.IndependentFrontend.test_standard_and_package_imports_are_refused_explicitly_by_the_runtime` | the subset of the Rust runtime (exit 3 "not supported yet" for std.regex and packages); the native `yumiscript` runs those programs |
| `test_independent_frontend.IndependentFrontend.test_unported_standard_modules_say_so` | the subset of the Rust runtime (exit 3 for std.regex, std.decimal, std.database, std.web); the native toolchain supports these modules |
| `test_independent_frontend.IndependentFrontend.test_no_process_is_started` | exactly one execve under strace: the Rust command line is one self-contained binary; the product `yumiscript run` starts yumic and yumiscript-vm of its own tool chain by design | tests/g2_programs/test_independent_frontend_ports.yus test_run_starts_only_the_tools_of_the_toolchain: every program started is a tool of the tool-chain directory, no Python, no shell |

Methods whose mapped replay FAILED (a real difference between the native tool and the recorded answer) are not listed here: they are in the `_native_gaps.json` of
their recording directory (`tests/manifests/progruns/r*/`) with the difference, and stay in the remaining list as TODO (the methods of the table are in that file
too, their reason starting with `reference-only:`).
