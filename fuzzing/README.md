# Fuzzing YumiScript

| What | How | Where it runs |
|---|---|---|
| Compiler entry points (lexer, parser, analyzer, compile, build) — mutation | `python3 scripts/fuzz_mutate.py run --seeds A:B` and `stress` | locally, weekly CI (`.github/workflows/security.yml`) |
| Generated programs: reference vs native ELF (differential) | `python3 scripts/fuzz_diff.py run --seeds A:B [--ext]` | locally, weekly CI |
| Native runtime pieces vs independent Python oracles | `python3 scripts/fuzz_runtime.py all --seeds A:B` | locally, weekly CI |
| Newer features (values, regex, web, sqlite, process, telegram, ai, game) | `python3 scripts/fuzz_features.py NAME --seeds A:B` | locally |
| Formatter | `tests/fuzz/test_fmt_fuzz.py` | test suite |
| Python reference front end + bytecode loader (libFuzzer/Atheris) | `fuzzing/python/fuzz_frontend.py` (`--selftest N` without Atheris) | ClusterFuzzLite (`.clusterfuzzlite/`), OSS-Fuzz candidate |
| Regression corpus of earlier findings | `tests/fuzz/test_fuzz_regression.py` | every pull request |

**Sanitizers.** The toolchain and the native runtime are written in YumiScript and compiled by the YumiScript compiler: there is
no C or C++ code to build with AddressSanitizer / UndefinedBehaviorSanitizer, and the runtime has its own allocator, so
Valgrind memcheck would not see heap errors inside it. The equivalent protections are language-level checks in the
runtime (bounds, types, sizes, recursion depth), guard pages under every coroutine stack, W^X segments (no executable
memory is ever mapped), and differential fuzzing against independent oracles. The optional Rust reference VM
(`native_runtime/`) can be fuzzed with `cargo fuzz` (ASan) — not set up yet.

**OSS-Fuzz.** OSS-Fuzz supports C/C++, Rust, Go, Python, JVM and Swift targets; the native YumiScript toolchain cannot be
instrumented by it. The Python reference front end can (Atheris harness above). A project application to OSS-Fuzz is
usually accepted for widely used or critical software, so the recommended first step is **ClusterFuzzLite** in GitHub
Actions with the same harness; apply to OSS-Fuzz when YumiScript has a user base.
