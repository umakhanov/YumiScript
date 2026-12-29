# The YumiScript VM written in YumiScript (`yumiscript-vm`)

`selfhost/vm/yumiscript_vm.yus` (about 3,000 lines) plus `selfhost/vm/loader.yus` (622 lines) is an interpreter for YBC v1-v3 written in
YumiScript. The native v3 backend turns it into one static ELF that runs ordinary `.ybc` programs without Python and without Rust:

    ./bootstrap/yumic-seed build selfhost/vm/yumiscript_vm.yus -o build/yumiscript-vm --profile=v3     # about 1.4 s
    build/yumiscript-vm [--max-steps N] PROGRAM.ybc [-- ARGS...]

The `.ybc` file comes from any compiler (`yumiscript compile`, `yumic compile`). The reference for fidelity is the Rust VM
(`native_runtime/src/vm.rs`): same instruction semantics, same limits (16 MiB, 500,000 instructions, 16,384 chunks, 5000 frames,
1,000,000 steps by default), same error texts and positions, exit status 1 for errors, 3 for "not supported yet", 2 for usage.
No new format was invented.

## Design

* Values are native v3 values (null, bool, int with bigint promotion, float, str, list, tuple, map). Everything else (closure,
  builtin, bound method, iterator, object, record, enum type/item, module, range, wrapped buffer) is a non-empty `list_builder`
  tagged in element 0; a probe `v.get(0)` inside `try` tells it from a plain value. Sets are maps with a reserved key.
* Scopes are builders `[parent, owner, index map, name id, value, meta, ...]`; names are interned in the loader.
* Failures are thrown lists `[mark, kind, payload, line, col, source]` (kinds Error, Thrown, Limit, Unsupported); `try` regions,
  field defaults and imports run as nested `exec_chunk` calls; the operand and frame stacks are truncated when a failure passes.
* The VM source uses no closures, no classes, no default parameters, no tuple annotations (the native v3 profile has none of them).
* Source-file imports (`FILE`) read the file, compile it with the self-hosted compiler (`selfhost/lexer|parser|compiler.yus`
  are imported by the VM), load the payload and run it, with the reference's cache, cycle check (`circular import: a -> b`) and
  error texts. Standard modules (`STANDARD`) are a dispatch table generated from the Rust runtime's module/function lists.

## Slices

| Slice | State | Evidence |
|---|---|---|
| S1 loader and validator | green | `tests/test_vm_yumiscript.py` `Loader` (same refusals and texts as the Rust VM) |
| S2 stack, frames, arithmetic, scopes, calls, depth rule | green | corpus `s2_*`, step limit test |
| S3 strings, f-strings, lists, maps, tuples, sets, iteration, builtins | green | corpus `s3_*`, harvested tests |
| S4 exceptions, signals, error texts with positions | green | corpus `s4_*`, `s7_errors_pos`, `s7_uncaught_obj` |
| S5 closures, records, classes, enums, match, contracts | green | corpus `s5_*`, `s7_*` |
| S6 imports and `std.*` | green except the gaps below | corpus `s6_*`, `examples/modules` |

Run: `python3 -W error::ResourceWarning -m unittest tests.test_vm_yumiscript` (about 40 s). Ad-hoc: `python3 selfhost/vm/difftool.py -v FILE.yus...`.

## Standard library: what is there and what is missing

Present (checked against the Rust runtime by the corpus, or against the Python reference where Rust lacks the feature): math (sqrt floor
ceil gcd is_finite pi e, sin cos log), string, collections (all, builders included), path, json (parse natively, encode in the VM), errors
(`fail` with any printable value, `repr` text like Python), validation, testing, io (`write_line`, `write`), system, encoding (base64 in the
VM), crypto (sha256, equal, hmac_sha256, token_hex), files, cli, `time` (unix, monotonic, sleep), `input()`, float `**` with a non-integral
exponent, `PACKAGE` imports (`selfhost/ypm/package.yus` is a port of `yumiscript_core.ypm.package_entry`: yumiscript.toml subset parser, lock and
digest checks, the same refusal texts) and relative imports resolved with `files.realpath` (independent of `$PWD`, symbolic links followed
like the Rust VM). `KNOWN_GAPS` in `tests/test_vm_yumiscript.py` is empty.

Needs the runtime of this tree: `files.list_dir/stat/realpath`, `crypto.hmac_sha256/token_hex`, `io.write/read_line`, `time.*` live in new
`selfhost/native/rt/{fs,hash,stdio}.yus`. The committed seed does not know them: build the VM (and the tests do) with a compiler built from
the tree first: `seed build selfhost/yumic.yus -o mc --profile=v3 && mc build selfhost/vm/yumiscript_vm.yus -o build/yumiscript-vm --profile=v3`.
Differences that remain, by design: modules the Rust runtime itself does not port are refused at import exactly like the Rust runtime does;
the negative-base fractional power is the same error in all of them.

## Native v3 limitations hit (minimal repros)

Stage G update (2026-12-06, `docs/stages/g.md`): items 1-3 below are lifted in the compiler, the VM source does not use the new features yet.
1. the pop / write / push round trip is O(1) now (`rt_m_pop` hands the element over and a variable that is dead after the statement moves its container
   unflagged); `get` + `set` still copies on the first write after the read (builder and variable hold the value at the same time), so a VM that wants
   O(1) writes must keep the container in the builder only (`pop`, write, `push`); 2. lambdas, nested functions, function values and closures work;
   3. default parameters work (`tuple[int]` annotations do not). The original text follows, as it was measured before the change.

1. Copy-on-write cost: a container that is read out of a builder with `get` (a scope slot) is flagged shared, so the next index write copies it. A
   value that leaves a builder with `pop` keeps its unshared state. The VM uses this (KL-20, fixed): `do_update` takes the container out of the
   scope with `take_slot` (pops the entries after it, then the container), writes in place and puts everything back, for the single-key form
   `m[k] = v` / `xs[i] = v` of a mutable untyped variable that an earlier update classified as plain dict or list (scope entry meta 2 / 3,
   reset by `assign`). A read of the variable in between (any `LOAD`) flags the container again and the next write copies once: correct for
   aliases, but a loop that reads the whole container and writes it every time is still quadratic; nested keys (`a[i][j] = v`) and typed
   variables (`var m: dict`) still copy. A list is never extended in a loop with `xs = xs + [x]` inside the VM any more (builders).
2. No function values: `let g = fn(x) => x` -> `native: unsupported: lambda expression`; calls through a variable are rejected, so the
   VM dispatches by `if` chains on integers.
3. `fn f(a, b = 1) {}` -> `unsupported: default parameter values`; `x: tuple[int]` -> `unsupported: type annotation tuple`. This is why
   the `selfhost/std` ports (json, collections, errors, ...) do not compile with v3 and could not be used as guest-module fallbacks.
4. `round(x)` / `round(x, n)` unsupported (the VM has its own exact implementation), `str * int` / `list * int` unsupported (own `repeat`),
   `int("1_000")` and `int(" 7 ")` with underscores fail (own parser), `sum` of floats is not compensated like Python's (ported).
5. Native std functions have fixed arities (`path.join` up to 8 arguments, `math.gcd` 2): the VM folds or branches itself.

## Speed (CPU time, best of 5, 2 vCPU shared machine, same compiler for both VMs, `--max-steps` raised)

Measured with `/tmp`-style scripts: `.ybc` programs run by the VM built from the base commit (`vm_old`) and from this branch (`vm_new`), and
by the Rust VM; `getrusage` user+system time. Wall time was too noisy (load 3-9 from other jobs).

| Program | Rust VM | before | after | after / Rust |
|---|---|---|---|---|
| `fib(22)` | 0.018 s | 0.144-0.156 s | 0.136-0.140 s | 7.5-7.9 x |
| 300,000-iteration loop (`s = s + i % 7`) | 0.079 s | 0.570 s | 0.510-0.528 s | 6.6 x |
| mixed program (lists, maps, strings, calls) | 0.47 s | 1.51-1.66 s | 1.54-1.60 s | 3.3 x |

Honest result: 7-11 % on the call and loop benchmarks, nothing on the mixed one. Valgrind (callgrind, a private compiler that dumps
function addresses) shows where time goes: a container operation costs about 200 instructions, a user call about 100, a global scalar access
about 25, so one VM instruction is about 2,000 machine instructions, spread over the dispatch, the scope walk and `rt_share` (the native
compiler emits a share/copy-on-write step for every escaping name or index expression). What was done: fused instruction sequences (ids
60..68; the originals stay in `G_ops0/G_args0` and run when fewer than 4 steps of the limit remain, so error positions and the
`VM instruction limit` point are identical, tested by `FusedInstructions`), an empty-scope marker, small scopes without an index map (the map
is built past 9 entries), cheaper argument lists. What would give a multiple, and is outside this zone (compiler core): inline fast paths for
scalar globals and arithmetic, no `rt_share` on reads that do not escape, function values (a dispatch table instead of `if` chains).
Rejected as too risky for the gain: inline caches by name, eliding ENTER, keeping the top of stack in a register.

## KL-20: dictionaries and sorting (docs/FINDINGS_KL.md), CPU seconds, same machine, same compiler

Cause found with callgrind (3000 inserts): 21.7 % `rt_map_copy`, 36 % GC sweeping and marking the garbage of those copies, 7.5 % `rt_share`: every
`m[k] = v` copied the whole map because `sc.get` flagged it shared. Sorting: `collections.sorted/unique/reversed` and `std_items` built their
argument list with `xs = xs + [x]` (a copy per item).

| Program | before | after | Rust VM |
|---|---|---|---|
| `m["k" + str(i)] = i`, N = 2,500 / 5,000 / 10,000 / 20,000 / 40,000 | 0.19 / 0.63 / 3.6 / 35.8 (lead's figure) / - | 0.046 / 0.069 / 0.127 / 0.247 / 0.51 | 0.01-0.035 |
| `collections.sorted` + `unique` + `reversed` of N ints, N = 10,000 / 20,000 / 40,000 / 80,000 | 2.5 / 9.3 / 41 / 111 | 0.10 / 0.16 / 0.31 / 0.63 | 0.02 / 0.03 / 0.06 / 0.06 |
| `collections.sorted` of the keys of a map of N entries, N = 10,000 / 20,000 / 40,000 | 3.0 / 10.4 / 36.9 | 0.16 / 0.30 / 0.46 | 0.03 / 0.04 / 0.03 |

Tests: corpus program `selfhost/vm/corpus/s8_update_inplace.yus` (aliases before and after updates, errors that must leave the variable usable,
a variable changing kind, nested updates, other scopes) against the Rust VM, and `Scaling` in `tests/test_vm_yumiscript.py` (output equal to Rust,
4 times the items take less than 10 times as long).

