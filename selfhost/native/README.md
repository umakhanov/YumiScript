# YumiScript native backend (profile v1, and the opt-in profiles v2 and v3)

A YumiScript program, written in YumiScript, that turns a small subset of YumiScript into a **static Linux x86-64 ELF
executable**. The executable needs no Python, Rust, GCC, Clang, libc or dynamic loader at run time: it is machine code
plus a few system calls (`write`, `exit`; programs that allocate also use `mmap`).

The compiler itself is compiled by it: `yumic` is a native ELF that rebuilds itself (see "Self-compilation (stage F, 0.5.0)" below), and so are all the tools.
This page grew with the profiles and is oldest at the top; the profile of today is v3. The command below runs the development driver on a YumiScript host; the
native `yumic` (`./bootstrap/yumic-seed build FILE -o OUT --profile=v3`) needs no host.

```
python3 yumiscript.py run selfhost/native/native_main.yus -- SOURCE.yus OUTPUT [--no-opt] [--dump-ir] [--profile=v1|v2|v3] [--heap-limit=BYTES]
./OUTPUT
```

`--no-opt` skips the optimizer, `--dump-ir` prints the (optimized) IR of every function before emitting code,
`--profile=v2` switches on the profile v2 described below, `--profile=v3` the dynamic profile v3 (the default is v1, whose behaviour and tests are unchanged),
`--heap-limit` sets the total heap a compiled program may map (default 2 GiB; mostly useful for testing the
out-of-memory trap).

## Pipeline

| stage | file | what it does |
|---|---|---|
| lexer, parser | `selfhost/lexer.yus`, `selfhost/parser.yus` (read-only, imported) | source text -> syntax tree |
| lowering | `ir.yus` | tree -> IR in basic blocks (control-flow graph); rejects everything outside the profile |
| optimizer | `opt.yus` | constant folding, constant branches, jump threading, dead code, block merging |
| register allocation, code generation | `codegen.yus` | linear-scan allocation, instruction selection, prologue/epilogue, runtime routines, traps |
| encoder | `x86.yus` | hand-written x86-64 encoder (REX, ModRM, rel32, RIP-relative), labels and fixups |
| ELF writer | `elf.yus` | ELF64 header, 4 program headers, page-aligned segments |
| driver | `native_main.yus` | arguments, error reporting, writing and `chmod 755` of the output |

## The profile ("native: v1")

Supported:

- 64-bit signed integers with **checked** `+ - * %` and unary `-`; `%` has Python semantics (the result has the sign of
  the divisor).
- `bool` values; comparisons `== != < <= > >=`; `and`, `or`, `not` (short-circuit).
- `let` / `var` (top level: globals in a zero-initialised data area; inside functions: frame slots), assignment,
  block scopes.
- `if` / `else if` / `else`, `while`, `break`, `continue`.
- Functions with up to 6 parameters, `return`, recursion, mutual recursion. Parameters are `int` unless annotated
  (`n: bool`); a function whose return type cannot be inferred before its first use needs `-> bool`.
- `print(...)` of integers, booleans and string literals (several arguments are separated by a space).

Everything else is rejected at compile time with one line on standard error:

```
native: unsupported: WHAT at LINE:COL
```

for example strings in variables, floats, lists, maps, `for`, imports, `/` (float division in YumiScript), more than 6
parameters, calling an unknown function, type mixing.

## Profile v2 (`--profile=v2`): heap, strings, lists, `for`

Everything of v1 plus the smallest set of features that moves toward compiling the compiler (it uses strings, lists
and `for` everywhere). Every v2 construct is checked against the reference by differential tests; anything else is
still rejected with `native: unsupported: WHAT at LINE:COL`. Without `--profile=v2` the old v1 rejections apply, so
`let s = "x"` is still `string value outside print`.

**Heap.** A bump allocator emitted into the binary (only when the program allocates). It maps chunks of at least 4 MiB
with `mmap(NULL, n, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0)` (never PROT_EXEC; the ELF still has no
segment that is both writable and executable). There is no garbage collector in v2: strings are never freed, lists are released by the ownership
analysis below (`own.yus`), everything else only grows. The sum of the
mapped chunks may not pass the limit (2 GiB by default, `--heap-limit` changes it); a request that cannot be satisfied
(over the limit, or `mmap` fails, for example under `RLIMIT_AS`) ends the program with
`YumiScript error: out of memory` on standard error and status 1.

**Values.** Every value is one 64-bit word. A string is a pointer to an immutable object `[byte length][UTF-8 bytes]`
(literals live in the read-only segment with the same layout); a list is a pointer to `[length][one word per element]`
(elements: ints, bools, or string pointers).

**Strings.** Variables, parameters (`s: str`), results (`-> str`), `+` concatenation, `==` / `!=`, `len(s)`,
`str(int)`, `print` of a string value. `len` counts **code points**, like the reference (`len("日本語")` is 3), not bytes.
Not supported: indexing or slicing, `<` on strings, `str(bool)`, f-strings, methods.

**Lists.** `list[int]`, `list[bool]`, `list[str]` (annotations `xs: list[int]`; an empty literal `[]` needs an
annotation or a typed context such as a parameter or declared result): literals, `len`, `xs[i]` (negative indexes count
from the end), `xs[i] = v` on a `var`, `xs + ys`, `append(xs, x)`, `for x in xs`, passing and returning lists. Not
supported: nested lists, lists of mixed types, `print` of a list, list comparison, slicing, `xs[i][j] = v`.

**Value semantics (the documented choice).** Strings and lists are immutable heap objects that may be shared freely;
binding, passing and returning copy only the pointer. A write `xs[i] = v` is **copy on write, always**: it builds a
modified copy of the whole list and stores the new pointer into the variable, so every other binding keeps the old
contents (exactly what the reference does: "the affected path is copied"). Consequently `xs[i] = v` costs O(length)
and `xs + [x]` / `append` cost O(length) too: growing a list of n elements by appends is O(n²) time **and memory**
(nothing is freed). `for x in xs` iterates over the list as it was when the loop started, because the loop holds the
old object. There is no in-place mutation and no aliasing bug class, at the price above (see BENCH.md).

**`for`.** `for x in xs`, `for i in range(n)`, `for i in range(a, b)`. The bounds (and the list) are evaluated once;
the loop variable is a fresh immutable binding per iteration, invisible after the loop; `break` and `continue` work.
`range(a, b, step)`, `range` as a value, and `for c in "text"` are rejected.

**Builtins** (names reserved in v2): `len`, `str`, `range` (only in `for`), `append`.

**Evaluation order.** Arguments of calls and `print` are evaluated left to right and `print` writes only after all of
its arguments were evaluated, like the reference (this also fixes v1, which used to print each argument before
evaluating the next). Operands that contain `and` / `or` (which open new basic blocks) are parked in hidden locals so
that earlier operands survive.


## Profile v3 (`--profile=v3`): dynamic values, a runtime written in YumiScript

v1 and v2 are statically typed (one machine type per value, one element type per list). The compiler that this backend
should one day compile is not: its values are strings, ints, `null`, lists of lists, maps of lists, and it relies on
`try`/`catch`, imports and the `std.collections` buffers. Profile v3 is the architecture for that. It is opt-in and
independent: `ir3.yus` is a second lowering that produces the same IR (plus a few operations), so v1/v2 code paths and
their tests are untouched.

**Values.** Every value is ONE tagged 64-bit word:

| value | word |
|---|---|
| int | `(n << 1) \| 1`, 63-bit range (`-2^62 .. 2^62-1`); an operation whose exact result leaves the range is boxed as a big integer and demoted again when it fits (0.5.0, see "Numbers" below; profiles v1 and v2 still trap) |
| big int, float | heap objects, tags 8 and 7: `[header][limbs...]` (31-bit limbs, sign in the header) and `[header][8 bytes of IEEE-754]` |
| null / false / true | `0` / `2` / `4` (never a valid heap address) |
| string, list, map, `list_builder`, `string_builder`, `byte_buffer` | an 8-aligned pointer to `[header][...]`; header = tag (low byte) \| flags (shared = bit 8, ascii = bit 9) \| count << 16 |

**The runtime is YumiScript source** (`rt/core.yus`, `str`, `list`, `buf`, `map`, `disp`, about 1,800 lines) written in a *raw*
subset and compiled by the same backend in the same run: in raw mode an int is a plain machine word, `+ - *` wrap, and
the intrinsics `ld st ldb stb alloc sys memcpy shl shr sar band bor bxor wdiv wrem unwind` lower to machine instructions
(new IR operations `bin ldw ldb stw stb sys alloc memcpy unwind tryend` and the terminator `try`). The user program's dynamic
operations become calls into these functions (`rt_add`, `rt_index`, `rt_map_put`, ...). Only the functions reachable from
`main` are emitted; a hello-world compile, including the runtime, took 0.37 s on the Rust VM (one measurement). A user function is compiled to
`u<module>_<name>`, so it cannot collide with the runtime.

**What is supported** (everything else is rejected with `native: unsupported: WHAT at LINE:COL` and no output file):

- null, bool, 63-bit ints, strings; `+ - * %` (Python `%`), `== != < <= > >=` (deep for lists/maps, `1 == true` like the
  reference, strings by code point), `and or not` (as values: bools), truthiness like the reference (`0`, `""`, `[]`, `{}`, `null`
  are false), f-strings (`$name`), `/` (float division, always a float), `**`, `float(x)`, `int(a / b)` (the reference's float division then truncation; exact below 2^53); big integers and Float64 (section "Numbers").
- Strings: `len` and `s[i]` in code points (negative indexes), `string.slice/chars/join/starts_with/ends_with`,
  `encoding.utf8/text`, `ord`, `chr`, `int("12")`, `str(x)`. `string.is_letter/is_digit/is_alnum/is_space/is_identifier`
  are exact for ASCII text and fail loudly (`non-ASCII ... not supported`) for any other character: the Unicode class
  tables are not in the runtime.
- Lists (nested, mixed, with `null`), `xs[i]`, `xs[i] = v`, `xs[i][j] = v`, `+`, `append`, `len`, `for`, `sorted`, `unique`,
  `reversed`, `contains`, `min/max/sum`; `for x in range(n)`, `range(a, b)`, over a list, a map (keys, in insertion order) or a string.
- Maps: literals, `m[k]`, `m[k] = v`, nested writes `m[a][b][c] = v`, `for k in m`, `collections.contains/items/get`, `==`.
  A real hash table: open addressing (linear probing, at most half full) over a compact entry array, so iteration is in
  insertion order like the reference; grows by doubling; string, int, bool (equal to 1 / 0 like the reference) and null keys;
  an unhashable key fails like the reference. The reference cannot delete a key, so there is no deletion.
- `collections.list_builder / string_builder / byte_buffer` with the methods `push extend pop last get set len clear reserve
  to_list take to_string put_u8 put_i8 put_u16_le put_u32_le put_i32_le put_u64_le put_i64_le set_i32_le pad_to`; `push`
  is amortised O(1) (geometric growth).
- Functions: any number of parameters (arguments 7.. on the stack, pushed right to left, `rsp` 16-byte aligned at every call;
  the frame size is rounded to 16 for all profiles), recursion, mutual recursion, user functions may shadow builtins
  (in imported modules). Type annotations on `let`/`var`, parameters and results are checked at run time with the reference's
  message (`x expects int, incompatible value of type str`); one level of `list[T]` / `map[K, V]` is checked.
- `try { } catch e { }`, `throw v` (any value), rethrow, nested handlers, errors raised by the runtime itself (index, key,
  type, `%` by zero, overflow) are catchable; `return`/`break`/`continue` inside `try`/`catch`; `try { } [catch e { }] finally { }`
  (the finally block runs after a normal end and after an uncaught error, which is then thrown again;
  `return`/`break`/`continue` that leave a try body *with a finally block* are rejected). An uncaught error prints
  `YumiScript error: MESSAGE` (user throws: `YumiScript error: uncaught exception: VALUE`) to standard error and exits with status 1.
- Modules: `import "path.yus" as m` (relative to the importing file, `..` resolved, loaded once, cycles rejected),
  `m.f(args)`, `m.NAME` (a module-level variable), module-level state, top-level code of each module runs once, imported
  modules first. `import std.X as x` for the functions listed above.

**Value semantics without copying everything.** Lists and maps are values in the reference (`let b = a` then `a[0] = 1`
leaves `b` alone). v3 does not copy on every write: a container carries a *shared* flag. A container loaded from a variable
or an element to be stored somewhere else (an assignment, an argument, a return value, a list or map element, a `for`
snapshot) is flagged (`rt_share`); a write first calls `rt_unshare`, which copies a flagged container (and flags the
containers inside the copy) and otherwise writes in place. The flag is sticky and an unflagged container has exactly one
holder, so `m[k] = v` in a loop is O(1) per write (100,000 keys: see BENCH.md) and aliasing is impossible by construction.
Nested writes unshare level by level (`rt_child_w`). Cost model: the first write after a container was shared copies it
once (O(size)); `xs = xs + [x]` and `append` always copy (use `list_builder`, which is a mutable object with identity like
in the reference).

**Last-use moves (stage G).** Reading a local variable into a place that keeps it (an argument, an element, another variable, `return`) normally sets the shared
flag, so `var c = h.pop(); c[k] = v; h.push(c)` used to copy `c` on every iteration. When the variable is dead after the statement (it occurs once in
it, no later statement of the enclosing blocks up to its declaration mentions it, no loop, `try` or `finally` lies in between; `return` needs no active `try`;
not for globals, cells or captured variables) the flag is not set (`name_is_dead` in `ir3.yus`), and `list_builder.pop` no longer flags the element it hands
over, so the round trip performs no copy (`tests/test_native_builder.py`, counter `collection_copies`). `get`, `last` and `for` still flag.

**Function values and closures (stage G, design in `docs/stages/g.md` "G-2").** `fn(x) => e` lambdas, nested `fn` statements, module functions used as values, calls
through variables / elements / results (`f(x)`, `ops["add"](1, 2)`, `make()(3)`), default parameter values (`fn f(a, b = a + 1)`, evaluated at each call; a call
may leave out trailing arguments, also through a function value). A function value is a tag-9 object `[hdr][np][nreq][meta][entry per argument count][cells]`;
variables that nested functions mention live in cells (capture by variable, not by value: `x = 2` after `let f = fn() => x` is seen by `f`; each loop
iteration has its own variable). Calls go through `rt_clos_entry` and the new IR operation `icall` (target in `r11`), `faddr` takes a function's address.
Errors: `NAME expects at most N arguments`, `NAME: missing argument P`, `value is not callable`. Differences: printing a function gives `<function>` (the
Python reference prints a dataclass repr, the Rust VM `<function>`); named arguments (`f(a = 1)`) are rejected at compile time (`named_call expression`); a closure
that mentions a local of an enclosing function declared *after* the closure was created is rejected (`unknown name`). Tests: `tests/test_native_closures.py`.

### Memory (profile v3, `rt/mem.yus`)

Since 0.5.0 a v3 program has a **non-moving mark-sweep garbage collector** (the evaluation of reference counting, phase arenas,
copy-on-write ownership / escape analysis and moving collectors against this design is the header comment of `rt/mem.yus`).
Strings, lists, maps, builders and every temporary are reclaimed; nothing in the value operations changed.

- **Heap.** 64 KiB aligned pages; a page holds objects of one size class (38 classes up to 12288 bytes) and one kind (`OBJ`:
  first word is a value header, traced by tag; `RAW`: bytes, never scanned; `WORDS`: every word scanned). Larger objects get their own
  mapping and are `munmap`-ed when they die. A radix table over `address >> 16` validates candidate pointers (interior pointers are
  fine). Memory handed out is always zeroed.
- **Roots.** The machine stack, the five callee-saved registers and every global slot are scanned conservatively; heap objects
  are traced precisely through their headers (str/float/bigint/bytes: raw; list, map, builders: their data blocks; unknown tags:
  conservatively). A stale integer that looks like a pointer can keep a dead object alive; it can never free a live one.
- **Trigger.** When a free list is empty and more than `max(1 MiB, live bytes)` (at most `heap-limit / 4`) were allocated since the
  last collection, and before the heap limit would be crossed. `--heap-limit=BYTES` counts the bytes of mapped heap pages and large
  objects (the collector's own tables are not counted); when a collection cannot make room the program stops with
  `YumiScript error: out of memory`, status 1, as before. Programs that only create garbage therefore no longer reach the limit.
- **Counters.** `native_mem_stats()` (a v3-only builtin; the reference has none) returns a map of integers: `allocated_bytes`,
  `freed_bytes`, `live_bytes` (= allocated - freed, includes garbage that was not swept yet; call `native_gc()` first for the exact
  live size), `peak_live_bytes`, `mapped_bytes`, `peak_heap_bytes` (peak mapped), `alloc_count`, `collection_copies` (copy-on-write
  copies of lists / maps), `gc_cycles`. `native_gc()` collects now.
- **Debug knob.** The environment variable `YUMI_GC_STRESS=N` makes the binary collect at every N-th allocation (the only variable a
  compiled program reads); `tests/test_native_memory.py` runs all the v3 differential programs under it.
- **Rules for runtime (RAW) code:** `alloc(n)` is an `OBJ` (the first word must hold a header, or stay 0, before the next allocation);
  `rt_blk_alloc` returns a scanned block, `rt_blk_alloc_raw` an unscanned byte block; objects with a raw tag (7, 8, 10) must be
  self-contained; a pointer held only as an offset or in XOR-ed form is invisible to the collector.

**Known differences from the reference (all documented, none silent):** since 0.6.0 `std.json.encode`, `std.time`, `round`, `str * int`, `math.sin/cos/log` and `**` with a
float exponent exist (see "Numbers"); a negative base with a non-integral exponent is an error; the text of a caught runtime
error has no `FILE:LINE:COL: ` prefix (the binary has no source; tests strip the prefix from the reference); byte-buffer range
errors and a few type-error texts are the reference's wording but cover fewer cases; only one level of `list[T]` / `map[K, V]`
annotations is checked; an implicit `return` of a function with a result annotation is not checked; Unicode character classes;
the system interface is described in the next section (`rt/sys.yus`).

## System interface (profile v3, `rt/sys.yus`, tests `tests/test_native_system.py`)

`std.files` (`read_text`, `write_text`, `read_bytes`, `write_bytes`, `make_executable`, `exists`), `std.cli` (`args`, `program`, `parse`),
`std.system` (`getenv` with an optional default, `exit()` / `exit(code)` with the reference's 0..255 check, `platform`, `architecture`) and
`std.logging.write` run on raw Linux system calls (`read write open close stat rename unlink chmod getcwd getrandom exit`, plus the
allocator's `mmap`/`munmap`); no other process or file descriptor is ever created. The process entry stub keeps the initial stack
pointer in the second runtime global `entry_sp` (argc, argv, envp). Behaviour and error texts follow the Python reference: paths are
normalised like `str(Path(p))`, writes go through a temporary file `tmpXXXXXXXX` (mode 0600) in the target's directory and a `rename`,
`read_text` / `read_bytes` stop at 8 MiB (`file exceeds 8 MiB`), `read_text` reports CPython's `UnicodeDecodeError` text, OS errors read
`[Errno N] strerror: 'path'`, `EINTR` is retried, short reads and writes are looped, every descriptor is closed on every path.
Differences: arguments and environment values that are not valid UTF-8 arrive with U+FFFD for each invalid sequence (the reference
carries lone surrogates); `repr` of a path in an error text escapes only ASCII controls and U+0080..U+00A0, U+00AD; `std.logging.write`
takes text, int, bool and null messages; a wrong number of arguments is a compile error (`native: unsupported: files.read_text with 2
arguments`). The stderr primitive for a driver is `std.logging.write(level, text)` (one JSON line, exactly the reference's); an uncaught
error prints `YumiScript error: ...` to stderr and exits with 1.

## Numbers: big integers and Float64 (profile v3, 0.5.0)

Runtime files `rt/big.yus` (big integers) and `rt/num.yus` (numeric tower, Float64, `std.math`), written in the raw subset.

- **Big integers.** An int is the tagged word `(n << 1) | 1` while it fits 63 bits (fast path unchanged) and a `T_BIGINT` object
  otherwise: `[header][limb 0][limb 1]...`, header = 8 | (negative: bit 10) | (limb count << 16), magnitude in **31-bit limbs**
  (one per 64-bit word; every `limb * limb + limb + carry` stays below 2^63, so the signed `wmul` / `wdiv` of the raw subset suffice:
  no 128-bit instruction, no new multiply/divide intrinsic). A result that fits 63 bits is always demoted, so an int has exactly one
  representation (small ints compare as words). Schoolbook multiply and Knuth algorithm D (O(n^2)): fine for the sizes of the compiler
  (`2^128`, factorials, 100,000-bit powers). `+ - * % unary-minus abs`, the six comparisons, `str` / f-string / `print`, `int("long text")`,
  literals of any size (built once through `rt_int_lit`), map keys (hash and equality: a big int never equals a small one; `2.0 ** 70`
  equals `2 ** 70` like the reference), `byte_buffer.put_u64_le/put_i64_le` and `std.encoding.int_to_bytes / bytes_to_int` follow the reference.
- **Float64.** A `T_FLOAT` object `[header][8 raw bytes]`: no tagging, one 16-byte box per result (reclaimed by the collector). Float
  literals and `math.pi` / `math.e` are boxed once per literal. SSE2 through nine raw intrinsics (`fadd fsub fmul fdiv fsqrt i2f f2i
  feq flt`: `addsd subsd mulsd divsd sqrtsd cvtsi2sd cvttsd2si cmpsd`; `cmpsd` replaces `ucomisd` because it yields NaN-correct 0/1
  results without flag juggling). Encodings are in `x86.yus` and verified byte for byte against the GNU assembler.
- **Reference semantics reproduced.** `/` is always a float (int / int is correctly rounded even beyond 2^53, `10 ** 400 / 10 ** 399 == 10.0`;
  `float division by zero`, `division by zero`, `integer division result too large for a float`), int and float compare exactly (like
  CPython), NaN compares false and is the only value not equal to itself, `-0.0`, `inf`, `float % ` (Python sign rule, exact fmod),
  `: float` annotations accept only floats (an int is rejected, as in the reference), `int(float)` truncates exactly (errors for
  NaN / infinity), `float(int | str | float | bool)` with the reference's error texts (`could not convert string to float: 'x'`,
  `int too large to convert to float`), truthiness (`0.0`, `-0.0` false), `abs`, `min`, `max`, `sum`, sorting, map keys (`1 == 1.0 == true`).
  `int(a / b)` is the reference's float division followed by truncation: exact for `|a| < 2^53`, correctly rounded above (so it can
  differ from exact integer division for huge operands, exactly as the reference does).
- **Text.** `str(float)` / `print` / f-strings give CPython's repr (shortest round-trip digits: Burger-Dybvig free-format with big-integer
  arithmetic on fixed scratch buffers, `1e+16`, `1e-05`, `0.0001`, `-0.0`, `inf`, `nan`); `float("text")` is correctly rounded (exact
  ratio of big integers; subnormals, overflow to `inf`, underscores, `inf` / `infinity` / `nan`, surrounding whitespace). The lexer's
  float literals (`digits.digits`; the language has no exponent literal) therefore round-trip exactly.
- **`std.math`**: `sqrt floor ceil is_finite gcd pi e sin cos log` (reference error texts `std.math.sqrt: math domain error` ...). 0.6.0: `sin`, `cos`,
  `log` (also `log(x, base)` and big ints) are CORRECTLY ROUNDED: double-double arithmetic (Dekker / Knuth transformations, no FMA), `log` by the
  atanh series after a reduction to `[sqrt(1/2), sqrt(2)]`, `sin` / `cos` by Taylor series after a Payne-Hanan reduction with 1280 bits of 2/pi (the runtime's
  big integers), so huge arguments are reduced exactly (checked against the oracle up to 2^40 and against the host libm, within one ulp, up to 2^1023). The reference's libm (glibc 2.39) is not correctly rounded: on a corpus of 4,000 logs and 8,000 sin / cos values
  5 differ by one ulp, and in all 5 an independent 80-digit oracle sides with the native result (`tests/test_native_math.py` checks the corpora against the
  oracle with zero differences and against the host libm with at most 0.3 % differences of at most one ulp). The result is wrong only when the true value is
  within ~2^-100 of a rounding boundary.
- **`**` with a float.** Every case of CPython's `float_pow` (nan, inf, zero, signs, +-1, odd integers) is reproduced; an integral exponent up to 2048 in magnitude is the
  exactly rounded power, any other finite case is `exp(y * log|x|)` in double-double, `x ** 0.5` is `sqrt`. Overflow is the reference's
  `(34, 'Numerical result out of range')`. A
  result in the subnormal range is rounded twice. `int ** negative int` is computed from the exact power.
- **`round(x)`, `round(x, n)`.** CPython's semantics exactly: half to even; `round(float, n)` is the exact decimal rounding of the binary value (`round(2.675, 2) == 2.67`)
  followed by the correctly rounded conversion back (big-integer arithmetic), the clipping rules for huge `n`, `round(int, -n)` half to even, the reference's error texts.
- **`seq * int`**: text, lists and tuples times an int (or bool) in either order; a count below 1 gives the empty sequence; the error texts of the reference.
- **`std.time`**: `unix()`, `monotonic()` (`clock_gettime`, converted like CPython's `_PyTime_AsSecondsDouble`), `sleep(seconds)` (`nanosleep`).
- **`std.json.encode`**: byte for byte `json.dumps(v, ensure_ascii=False, separators=(",", ":"))` after the reference's validation: key order, escapes, `repr` floats, big
  ints, the 128 nesting limit, the 4300-digit limit, the error texts and their priority.
- **Not covered (documented).** bigint `range` bounds (the loop counts tagged words in place: a bound beyond 63 bits is "expected an integer"), `range` with a
  step, bigint list indexes, closures and classes.
- **Tests.** `tests/test_native_numeric.py`: boundary values (+-2^62, 2^63, 2^64, 2^127, 2^128 and neighbours) for every operation against the
  reference, 500 random sign combinations, 2,644 float text cases and 1,500 random arithmetic pairs against the reference, native-only
  scale tests (factorial 300 / 2000, fibonacci 1000, `2 ** 100000`, 3,000 random doubles, 300 big divisions) against Python, SSE2 encodings
  against `as`, an `objdump` pass over a float binary, and `.ybc` payloads of the self-hosted compiler (float constants, three of the
  project's own sources) compared with the interpreted compiler.

## Run-time errors

| situation | stderr | exit status |
|---|---|---|
| integer overflow in `+ - * -x` (profiles v1 and v2 only; v3 promotes to a big integer) | `YumiScript error: integer overflow` | 1 |
| `%` by zero | `YumiScript error: integer modulo by zero` | 1 |
| stack deeper than 4 MiB (runaway recursion) | `YumiScript error: maximum nesting or recursion depth exceeded` | 1 |
| v2: `xs[i]` outside `[-len, len)` | `YumiScript error: list index out of range` | 1 |
| v2: `xs[i] = v` outside `[-len, len)` | `YumiScript error: list assignment index out of range` | 1 |
| v2: heap exhausted | `YumiScript error: out of memory` | 1 |

The two list messages are the reference's own texts. The reference prefixes them with `FILE:LINE:COL: ` and prints the
source line and a caret below; the binary knows no source, so it prints the bare message (the tests compare the reference's
first line with the position removed).

The reference interpreter has arbitrary-precision integers, so **overflow is a deliberate difference**: native
programs stop where Python would print a bignum. The messages above carry no `file:line:col` (the binary does not
know its source); the differential tests compare only the first words for the two errors the reference also reports.

## Calling convention and frame

System V AMD64 register use with our own runtime: arguments in `rdi rsi rdx rcx r8 r9`, result in `rax`, `rbx` and
`r12-r15` are callee-saved (saved only when used), `rbp` frame pointer. A frame is
`[saved callee-saved registers][local slots][spill slots]`. Every function entry compares `rsp` with a limit kept in the
data area (initial `rsp` minus 4 MiB) and jumps to the recursion trap if it is crossed.

Profile v3 adds: arguments 7.. are pushed on the stack right to left (one padding word when their number is odd, so `rsp` is
16-byte aligned at the call) and copied into locals by the callee's prologue (`[rbp + 16 + 8 * (i - 6)]`); the caller pops
them after the call. Frames are rounded up to a multiple of 16 bytes in every profile. A `try` makes a 9-word handler
record in the frame (previous handler, `rsp`, `rbp`, `rbx`, `r12-r15`, catch address) and links it as the head of the
handler chain, which lives in the first global (`handler_top` of `rt/core.yus`); `unwind` restores the registers of the
innermost record, pops it and jumps to the catch block, so a throw crosses any number of frames, including frames with
stack-passed arguments.

Registers `rax rcx rdx r10 r11` are scratch; the allocator hands out `rsi rdi r8 r9` to values that do not live across
a call and `rbx r12-r15` to values that do; anything else is spilled.

## Memory layout of the data segment (bss, zero-initialised)

`0` stack limit, `8` heap pointer, `16` end of the current heap chunk, `24` bytes mapped so far, `32..63` scratch buffer
for `str(int)`, then 8 bytes per global from `64`.

## ELF layout

`ET_DYN` (static position-independent executable since 0.6.1; `ET_EXEC` at `0x400000` before), no section headers, 4 program headers:

1. `PT_LOAD` R+X: ELF header, program headers, code (including `_start` and the runtime).
2. `PT_LOAD` R: constants (string literals, `true`, `false`, error messages), page aligned.
3. `PT_LOAD` R+W: zero-initialised data (`filesz = 0`): stack limit and globals.
4. `PT_GNU_STACK` RW (non-executable stack).

No `PT_INTERP`, no `PT_DYNAMIC`, no segment that is both writable and executable.

## Status

Each line names the test that backs it. Profile v1 lines: `tests/test_native_backend.py` (36 tests, unchanged by the v2
work and still passing). Profile v2 lines: `tests/test_native_backend_v2.py`. Run everything with
`python3 -m unittest discover -s tests -p "test_native_backend*.py"`: 81 tests (36 v1 + 45 v2), all passing on the
Python host (about 117 s) and with `YUMI_NATIVE_VM=native_runtime/target/release/yumiscript` (the Rust VM runs the
compiler; about 29 s), last run 2026-12-05. Profile v3 has its own file, `tests/test_native_v3.py` (36 tests; see "Profile v3 status" below). A few tests skip themselves when `strace`, `objdump`, `readelf` or
`ndisasm` are missing; none skipped in that run.

| claim | status | evidence |
|---|---|---|
| 29 example programs print exactly what `python3 yumiscript.py run` prints, same exit status, run with an empty environment | VERIFIED | `DifferentialTests.test_each_program_matches_the_reference` |
| the binary runs with `env={}` and no interpreter | VERIFIED | `DifferentialTests.test_runs_without_any_environment_or_interpreter` |
| output files are byte-identical across compiles | VERIFIED | `DifferentialTests.test_output_is_deterministic` |
| ELF: static `ET_DYN` (PIE, 0.6.1), no `PT_INTERP`/`PT_DYNAMIC`, W^X, entry inside the executable segment, non-executable stack | VERIFIED (own Python ELF reader; not checked with `readelf`/`objdump`) | `check_elf` on every binary, `ElfStructureTests.*` (including two tamper tests proving the checker rejects bad files) |
| overflow in `+ - *` and negation traps with status 1 | VERIFIED | `TrapTests.test_addition_overflow`, `test_multiplication_overflow`, `test_negation_overflow` |
| constant overflow / constant `% 0` are not folded away | VERIFIED | `TrapTests.test_overflow_is_not_folded_away_by_the_optimizer`, `test_modulo_by_constant_zero_is_not_folded_away` |
| `%` by zero and runaway recursion behave like the reference (same stdout, status, first error line modulo position) | VERIFIED | `TrapTests.test_modulo_by_zero_matches_the_reference`, `test_runaway_recursion_matches_the_reference` |
| `%` with negative operands and `INT_MIN % -1` follow Python | VERIFIED | `mod_python.yus` differential, `TrapTests.test_minimum_int_modulo_minus_one` |
| each unsupported construct is rejected with `native: unsupported: WHAT at LINE:COL` and leaves no output file | VERIFIED | `CompileErrorTests.*` |
| optimizer never changes output (all programs, with and without it, including traps) | VERIFIED | `OptimizerTests.test_optimized_and_unoptimized_binaries_behave_the_same`, `test_traps_are_identical_with_and_without_the_optimizer` |
| optimizer visibly shrinks the IR (folding, constant branches, dead code) | VERIFIED | `OptimizerTests.test_constants_are_folded`, `test_constant_branches_and_dead_blocks_are_removed`, `test_dead_pure_code_is_removed_but_trapping_code_stays`, `test_every_program_shrinks_or_stays_the_same` |
| x86-64 encoder emits the documented bytes for 11 instruction forms | PARTIAL: 11 forms checked against the Intel SDM by hand; the other forms are exercised only through the differential programs | `EncoderTests.test_known_encodings` |
| register allocator is correct under pressure (12-14 live values, calls, 6 arguments) | PARTIAL: four generated programs, not a randomized campaign | `RegisterPressureTests.*` |
| recursion deeper than the reference interpreter allows (100000 frames) | VERIFIED | `DifferentialTests.test_deep_recursion_beyond_the_reference_limit` |
| speed | MEASURED once on one machine | `BENCH.md`, `bench.py` |
| compiler runs on the Rust VM as well as on the Python host | PARTIAL: developed and run on the Rust VM; the final test run uses the Python host (`YUMI_NATIVE_VM` switches it) | see "Limits" |
| the compiler compiles itself | TODO (not possible with v2 either: see "What is missing before the compiler could compile its own source") | - |
| linear-scan allocator keeps loop variables in registers across the whole loop | TODO: intervals are straight-line (first definition to last use); a value live around a back edge is kept in a frame slot by the lowering, so loops pay one load/store per variable per iteration | - |
| other targets (ARM64, macOS, Windows) | TODO | - |

### Profile v2 status

| claim | status | evidence |
|---|---|---|
| 6 example programs in `examples/native/v2/` (strings, lists, `for`/`range`, `and`/`or` inside operands, growth, algorithms) print exactly what the reference prints (stdout, status; empty environment; stderr empty) | VERIFIED | `V2DifferentialTests.test_each_v2_program_matches_the_reference` |
| strings: variables, parameters, results, `+`, `==`, `!=`, `len`, `str(int)`, print; value semantics; UTF-8 `len` counts code points | VERIFIED (12 snippets plus the example programs) | `V2StringTests.test_string_snippets_match_the_reference`, `test_length_counts_code_points_not_bytes` |
| lists of int/bool/str: literals, `len`, read (also negative), `xs[i] = v`, copy-on-write value semantics, `for x in xs` over a snapshot, `+`, `append`, pass/return | VERIFIED (13 snippets plus examples) | `V2ListTests.test_list_snippets_match_the_reference` |
| `for` over `range(n)`, `range(a, b)`, lists; bounds evaluated once; `break`/`continue`; loop variable immutable and scoped | VERIFIED | `V2ForTests.*` |
| index errors: same message text as the reference (position prefix removed), status 1, earlier output identical | VERIFIED | `V2ListTests.test_index_errors_match_the_reference_modulo_position`, `test_error_messages_text` |
| evaluation order of call and `print` arguments, and of `xs[i] = v`, equals the reference | VERIFIED | `V2EvaluationOrderTests.*` |
| heap: `mmap` with PROT_READ\|PROT_WRITE only, MAP_PRIVATE\|MAP_ANONYMOUS; ELF still W^X | VERIFIED (own ELF reader, `readelf -lW`, and `strace` of a run showing only `mmap`, `write`, `exit`) | `V2HeapTests.test_heap_is_a_read_write_anonymous_mmap_and_elf_stays_w_xor_x`, `test_readelf_agrees_that_no_segment_is_writable_and_executable`, `test_strace_shows_only_write_exit_and_a_plain_rw_mmap` (the strace test skips itself where strace cannot trace) |
| a program that never allocates never calls `mmap` | VERIFIED (strace) | `V2HeapTests.test_a_program_that_does_not_allocate_never_calls_mmap` |
| out-of-memory trap: stderr text, status 1, at the configured limit, at the first request, and when the kernel refuses `mmap` (`RLIMIT_AS`) | VERIFIED | `V2HeapTests.test_out_of_memory_trap_with_a_small_heap_limit`, `test_a_limit_smaller_than_the_first_request_traps_at_once`, `test_out_of_memory_when_the_kernel_refuses_mmap`, `test_allocation_counts_against_the_limit_across_chunks`, `test_memory_is_never_reused_so_the_limit_is_a_hard_ceiling` |
| every unsupported v2 construct is rejected with `native: unsupported: WHAT at LINE:COL`, no output file; type mix-ups are rejected, not miscompiled; the default profile still rejects v2 programs | VERIFIED | `V2CompileErrorTests.*`, `V2DifferentialTests.test_v2_programs_are_rejected_by_the_default_profile` |
| optimizer: same behaviour with and without it on every v2 program; checked list operations are never removed; dead pure string/list code is; operands of v2 instructions are forwarded | VERIFIED | `V2DifferentialTests.test_optimized_and_unoptimized_v2_binaries_behave_the_same`, `V2OptimizerTests.*` |
| new encoder forms emit the documented bytes; the whole code segment of a v2 binary disassembles without a bad opcode | VERIFIED for 13 hand-checked forms (also read back by `ndisasm`) and by `objdump` over one whole binary; other forms only through the programs | `V2EncoderTests.*` |
| register allocation with strings/lists live across allocating calls, 6 string/list arguments | PARTIAL: 4 generated programs plus 20 seeded random programs in the suite (and 300 more seeds, size 40, run once by hand with 0 mismatches; that run is not a test) | `V2RegisterPressureTests.*`, `V2RandomProgramTests.test_seeded_random_programs_match_the_reference` |
| Python host and Rust VM emit byte-identical binaries | VERIFIED for 4 programs | `HostAgreementTests.test_python_host_and_rust_vm_emit_identical_binaries` |
| recursion deeper than the reference allows, with strings | VERIFIED (native only) | `V2RegisterPressureTests.test_deep_recursion_with_strings_beyond_the_reference_limit` |
| amortised list growth (`list_builder`-like push) | TODO: `append` and `+` copy; 3000 appends complete (`V2PerformanceSanityTests`) but cost O(n²) memory | `BENCH.md` shows the cost of the copy semantics |
| garbage collection / freeing | TODO: nothing is freed | `V2HeapTests.test_memory_is_never_reused_so_the_limit_is_a_hard_ceiling` documents the behaviour |
| `print` of a list, string indexing/slicing, nested lists, `str(bool)`, more than 6 parameters | TODO (rejected) | `V2CompileErrorTests.*` |

### Profile v3 status

Evidence: `tests/test_native_v3.py` (36 tests; all pass on the Rust VM host in 42 s and on the Python host in 312 s; with the
81 tests of v1/v2 the three files make 117 tests, all passing on the Rust VM, 2026-12-05). Every program in
`examples/native/v3/` runs natively with an empty environment and is compared with `python3 yumiscript.py run` on stdout and
exit status (the position prefix of caught error texts is stripped from the reference).

| claim | status | evidence |
|---|---|---|
| dynamic values (null, bool, 63-bit int, str), arithmetic, comparisons, truthiness, `str()`, f-strings, `int()`, `ord`/`chr`, `min`/`max`/`sum`/`abs` | VERIFIED differential | `V3DifferentialTests` on `scalars.yus`, `strings.yus`, `int_division.yus` |
| string indexing (code points, negative), `string.slice/chars/join/starts_with/ends_with`, `encoding.utf8/text`, string order | VERIFIED differential | `strings.yus` |
| nested and mixed lists, `xs[i][j] = v`, aliasing and copy-on-write semantics of lists and maps | VERIFIED differential (the sticky shared flag; about 25 aliasing scenarios in `cow_values.yus` and the corner-case test) | `cow_values.yus`, `V3FeatureTests.test_value_semantics_corner_cases` |
| `list_builder`, `string_builder`, `byte_buffer` (amortised push, `take`, numeric `put_*`/`set_i32_le`, `pad_to`, errors) | VERIFIED differential | `builders.yus` |
| maps: literals, `m[k]`, `m[k] = v`, nested writes, `for k in m` in insertion order, `contains/items/get`, `==`, bool keys equal to 1/0, up to 100,000 keys | VERIFIED differential up to 5,000 keys; 100,000 keys checked by a native-only test | `maps.yus`, `V3NativeOnlyTests.test_scale`, `V3FeatureTests.test_bool_int_equivalence_in_keys_and_comparisons` |
| functions with more than 6 parameters (stack arguments), long call chains, mutual recursion, 20,000 nested frames with 8 arguments | VERIFIED (differential up to the reference's recursion limit; deeper native only) | `calls.yus`, `V3NativeOnlyTests.test_deep_recursion_with_stack_arguments` |
| `try`/`catch`/`throw` (any value), rethrow, runtime errors catchable, `return`/`break`/`continue` inside `try`, uncaught errors (stderr text, status 1), `finally` | VERIFIED differential | `trycatch.yus`, `V3ErrorTests.*`, `V3FeatureTests.test_try_finally`, `test_finally_with_uncaught_error_runs_finally_first` |
| error texts of runtime errors equal the reference's (modulo position) for 16 cases | VERIFIED | `V3ErrorTests.test_runtime_error_text_matches_reference` |
| annotations on `let`/`var`, parameters and results checked at run time with the reference's message | VERIFIED differential (one level of `list`/`map`) | `annotations.yus` |
| modules: `import "x.yus" as x`, once-only initialisation in dependency order, module-level state, `x.f()`, `x.NAME`, cycles rejected | VERIFIED | `modules_basic.yus`, `V3ModuleTests.*` |
| the project's own encoder (`x86.yus`) and ELF writer (`elf.yus`) compile with v3 and emit exactly the reference's bytes | VERIFIED | `selfhost_encoder.yus` |
| integer overflow at 63 bits promotes to a big integer (equal to the reference) | VERIFIED | `V3ErrorTests.test_integer_overflow_at_63_bits_promotes_to_a_big_integer`, `tests/test_native_numeric.py` |
| unsupported constructs rejected with `native: unsupported: WHAT at L:C`, no output file | VERIFIED | `V3CompileErrorTests.*` |
| optimizer does not change behaviour; output deterministic; Python host and Rust VM emit identical binaries | VERIFIED | `test_optimized_and_unoptimized_binaries_behave_the_same`, `test_output_is_deterministic`, `V3SystemTests.test_python_host_and_rust_vm_emit_identical_binaries` (one program) |
| W^X, plain RW anonymous `mmap`, only `write`/`exit`/`mmap` system calls, whole code segment decodes with `objdump` (no `(bad)`) | VERIFIED | `check_elf` on every binary, `V3SystemTests.*` |
| freeing: non-moving mark-sweep collector, conservative roots, precise heap (see Memory above) | see `tests/test_native_memory.py` and the report of 0.5.0 | `V3LibraryTests.test_free_lists_never_corrupt_data`, `test_repeated_growth_reuses_memory`, `tests/test_native_memory.py` |
| speed | MEASURED (5 repeats, medians, shared machine) | `BENCH.md`, `bench_v3.py` |
| inline small-int fast paths, peephole of compare-and-branch, inlining of tiny runtime functions | TODO: every dynamic operation is a call | - |
| closures, classes | TODO (rejected at compile time) | `V3CompileErrorTests.*` |
| `std.json.encode`, `std.time`, `round`, `str * int`, `sin/cos/log`, float `**`, lone surrogates in `json.parse` (0.6.0) | VERIFIED | `test_native_json.py`, `test_native_time.py`, `test_native_math.py` |

## Limits

- **Not self-hosting.** The native compiler is a YumiScript program that needs a YumiScript host to run. The binaries it
  emits are independent of any host. Even profile v2 cannot compile the compiler: see "What is missing before the
  compiler could compile its own source". On the Rust VM the compiler needs a raised step limit
  (`yumiscript run --max-steps 4000000000 ...`, as the tests pass it).
- **Exit status 1, not 2, for compile errors.** The bootstrap host reports an uncaught `throw "message"` on standard
  error and exits with status 1; a YumiScript program cannot choose another status or write to standard error itself. The
  message text is exactly `native: unsupported: ...` as specified.
- **Integer overflow traps in profiles v1 and v2** where the reference interpreter uses big integers; profile v3 has big integers.
- **Strings** exist only as literals inside `print` in profile v1; v2 has string values (see above).
- **Profile v2 copies on write and frees only what it can prove dead.** `own.yus` (run on the optimised IR before code
  generation) finds the list variables that have exactly one holder and turns `xs[i] = v` into an in-place write
  (`lsetx`) and releases (`lfree`) the old list of `xs = xs + [x]`, `append` and the temporaries of a concatenation into
  power-of-two size-class free lists (heads in bss). The sieve of `benchmarks/cross/sieve.yus` went from 141.5 MiB to
  0.13 MiB peak. The analysis is conservative and flow-insensitive: a list that is a parameter, is passed to a call, is
  copied into another variable, or is iterated with `for` anywhere in the program (the loop snapshot is a second holder)
  keeps the old behaviour: every write copies the list and the copy is never freed (200000 writes to a 300-element list
  that is also iterated cost about 780 MiB). Strings are never freed in v2. Building a list or string of n elements one
  step at a time is still O(n) time per step; for owned lists the memory stays flat. Profile v3 has the collector.
- **Error messages carry no source position** (the binary has no source); the texts match the reference.
- Division, bitwise operators and shifts are not in the profile (`/` is float division in YumiScript; there is no
  integer division operator).
- **The bootstrap lexer needs a current runtime.** `selfhost/lexer.yus` uses `string.chars`, which the binary the
  worker was given at the start (`/tmp/native_agent_yumiscript`, built before that change) does not have. During
  development the worker therefore ran the compiler on that binary against a private copy of the lexer in which
  `string.chars` was replaced by a loop; the shipped tests run the compiler with `python3 yumiscript.py run`, which has it.
- x86-64 Linux only; the binaries use the `write` and `exit` system calls and, when they allocate, `mmap`; nothing
  else. They were only run inside the build sandbox (Linux 6.x, Intel Xeon), not on other kernels or CPUs.
- Source files are `.yus`.

## Self-compilation (stage F, 0.5.0)

`yumic` (lexer, parser, compiler to YBC, analyzer, this backend, the driver) compiles with `--profile=v3` into a static ELF that
rebuilds itself without a VM, Python, Rust, Cargo, GCC or libc. Measured by `python3 scripts/native_bootstrap.py`
and `tests/test_native_bootstrap.py`:

- stage 0: the Rust VM runs `yumic.yus` and builds s0; stages 1-4: s1 = s0(yumic), s2 = s1(yumic), s3 = s2(yumic);
  s0 == s1 == s2 == s3 byte for byte; `native_main.yus` likewise;
- `check --lint` (diagnostics and exit codes), `compile` (YBC bytes) and `build` (ELF bytes for profiles v1/v2/v3 and `--no-opt`) of the
  self-built compiler equal those of the VM-hosted one; the only difference is the `file:line:col:` prefix that the Rust VM adds to internal
  runtime errors;
- the compiler runs in a `chroot` holding just the binary and the `.yus` sources, empty environment: `ldd` says not dynamic, `strace` shows one
  `execve` (itself), no fork/clone/socket;
- the runtime sources are embedded (`rtbundle.yus`, generated by `scripts/gen_rt_bundle.py`; `--runtime-dir=` and `$YUMI_RT` override), so `rt/` is not needed;
- `bootstrap/yumic-seed` is s0 itself: `./bootstrap/yumic-seed build selfhost/yumic.yus -o yumic --profile=v3`.

Probe and matrix (`scripts/bootstrap_probe.py`, `scripts/compile_matrix.py`): 0 unsupported constructs in the 16 compiler files; each file
compiles, runs under a test driver, gives the right result and equals the reference (16/16).

The six development entry points `analyze_main`, `bench_main`, `compile_main`, `lex_main`, `parse_main`, `probe_main` were rejected by the 0.5.0 seed
(they need `std.json.encode` and `std.time.monotonic`); the 0.6.0 runtime provides both, all six build with `--profile=v3` and print what the reference prints
(`tests/test_native_helpers.py`, built by the VM-hosted compiler; the 0.5.0 seed binary still rejects them until it is rebuilt). Stage G (everything built by YumiScript alone) is not reached.

None of the open items is hidden behind a flag: each is rejected at compile time with `native: unsupported: ...`, so a program that needs
one does not run with a different meaning.

## Files

```
selfhost/native/ir.yus  opt.yus  codegen.yus  x86.yus  elf.yus  native_main.yus
selfhost/native/ir3.yus        (profile v3 lowering)
selfhost/native/driver.yus     (shared compilation module of yumic and native_main)
selfhost/native/rtbundle.yus   (GENERATED: the runtime sources as strings; scripts/gen_rt_bundle.py)
selfhost/native/rt/*.yus       (profile v3 runtime, written in YumiScript: core str list buf map disp big num ...)
selfhost/native/README.md  BENCH.md  bench.py  bench_v2.py  bench_v3.py
examples/native/v3/*.yus       (profile v3: differential programs, native_only_*, trap_*, unsupported_*; modules/ holds imported files)
tests/test_native_v3.py
examples/native/v2/*.yus       (profile v2: differential programs, trap_*, unsupported_*, bench_*)
tests/test_native_backend_v2.py
examples/native/*.yus          (programs: differential ones, trap_*, unsupported_*, bench_*, native_only_*)
tests/test_native_backend.py
```
