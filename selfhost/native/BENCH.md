# Native backend benchmark

Measured on 2026-12-05 by `python3 selfhost/native/bench.py --vm /tmp/native_agent_yumiscript --repeats 5`
(the table below is that script's output, unedited).

## Environment

| item | value |
|---|---|
| machine | cloud sandbox VM (virtualized), 2 vCPU, 7.8 GB RAM, `Intel(R) Xeon(R) Processor @ 2.30GHz`, 4 MiB L2 per core |
| kernel | Linux 6.18.44-fc-v1252, x86-64 |
| Python | 3.13.18 (used for CPython rows and for `python3 yumiscript.py run`) |
| Rust VM | `YumiScript 0.4.7 (independent: Rust frontend and runtime)`, release build, md5 prefix `654a1f793282` (the copy of the VM given to the worker, `/tmp/native_agent_yumiscript`) |
| native | ELF produced by `selfhost/native/native_main.yus` (optimizer on), run with `PATH=/nonexistent` |
| repeats | 5 runs per row, wall clock (`time.perf_counter` around the whole process, including process start) |

The machine was shared with nothing else I started, but it is a virtual machine: expect a few percent of noise
(see the min/max columns). No CPU pinning, no frequency control.

## Results

### fib(32)

| runner | repeats | min s | median s | max s | output |
|---|---|---|---|---|---|
| native ELF (YumiScript-written backend) | 5 | 0.017 | 0.018 | 0.023 | 2178309 |
| Rust VM (`yumiscript run`) | 5 | 2.112 | 2.256 | 2.389 | 2178309 |
| CPython 3.13.18 (equivalent .py) | 5 | 0.199 | 0.202 | 0.233 | 2178309 |
| Python-hosted `yumiscript.py run` (size 18) (scaled x843) | 5 | 100.731 | 103.628 | 153.621 | 2584 |

Speed-up of native over: Rust VM x128, CPython x11, `yumiscript.py run` x5862 (scaled).

### loop, 100,000,000 iterations

| runner | repeats | min s | median s | max s | output |
|---|---|---|---|---|---|
| native ELF (YumiScript-written backend) | 5 | 0.262 | 0.263 | 0.266 | 99999999 |
| Rust VM (`yumiscript run`) | 5 | 29.006 | 29.829 | 33.043 | 99999999 |
| CPython 3.13.18 (equivalent .py) | 5 | 6.554 | 6.811 | 7.998 | 99999999 |
| Python-hosted `yumiscript.py run` (size 1,000,000) (scaled x100) | 5 | 284.925 | 302.465 | 349.353 | 999999 |

Speed-up of native over: Rust VM x113, CPython x26, `yumiscript.py run` x1148 (scaled).


## How to read this

- **native vs Rust VM** is the honest comparison the backend exists for: the same YumiScript source, executed by the
  bytecode VM versus compiled to machine code. 113x-128x on these two micro-benchmarks.
- **CPython** rows run an equivalent hand-written `.py` file at full size. They are context, not a YumiScript result.
- **`yumiscript.py run` rows are scaled estimates**, not measurements at full size: that interpreter would need minutes per
  run at full size (the scaled figure is 100 s for fib(32) and 300 s for the 100M loop). It was timed at fib(18) and
  a 1,000,000-iteration loop and multiplied by the work ratio (call count of fib(32) over fib(18), and 100x). Linear
  scaling is a good model for these programs but it is still an extrapolation.
- Native time includes process start-up (a fraction of a millisecond) and excludes compilation. Compilation of
  these programs takes about 0.2 s on the Python host.
- These are two micro-benchmarks (call/recursion, tight arithmetic loop with `%`). They say nothing about programs
  with strings, lists or allocation, which the native profile does not support.
- Why the native loop is not faster still: the lowering keeps `var`s in frame/data slots, so each iteration does loads
  and stores of `i` and `total` (see "TODO" in README.md); the `%` also costs an `idiv`.


# Profile v2 benchmark (heap, strings, lists)

Measured on 2026-12-05 by `python3 selfhost/native/bench_v2.py --vm native_runtime/target/release/yumiscript --repeats 5`
(the tables below are that script's output, unedited). The v1 numbers above are from an earlier run with another copy of
the Rust VM and are not repeated here.

## Environment

| item | value |
|---|---|
| machine | cloud sandbox VM (virtualized), 2 vCPU, 7.8 GB RAM, `Intel(R) Xeon(R) Processor @ 2.30GHz` |
| kernel | Linux 6.18.44-fc-v1252, x86-64 |
| Python | 3.13.18 (CPython rows and compile step) |
| Rust VM | `YumiScript 0.4.8 (independent: Rust frontend and runtime)`, `native_runtime/target/release/yumiscript`, md5 prefix `9975fd4715f1` |
| native | ELF from `selfhost/native/native_main.yus --profile=v2` (optimizer on), run with `PATH=/nonexistent` |
| repeats | 5 per row, wall clock around the whole process (`time.perf_counter`, includes process start); peak RSS is `ru_maxrss` of the native child from `wait4`, median of 5 |

Virtual machine, no CPU pinning, no frequency control: expect a few percent of noise (see min/max).

## Results

### 5,000,000 bounds-checked list reads (list of 1000 ints)

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v2 | 5 | 0.015 | 0.015 | 0.016 | 2497500000 | 15 |
| Rust VM (`yumiscript run`) | 5 | 1.126 | 1.193 | 1.363 | 2497500000 | - |
| CPython 3.13.18 (in-place equivalent .py) | 5 | 0.507 | 0.524 | 0.542 | 2497500000 | - |

Median ratio native / Rust VM = 0.01, native / CPython = 0.03 (a value below 1 means native is faster).

### 6000 string concatenations (the string is copied each time)

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v2 | 5 | 0.083 | 0.090 | 0.101 | 28890 | 160 |
| Rust VM (`yumiscript run`) | 5 | 0.013 | 0.015 | 0.016 | 28890 | - |
| CPython 3.13.18 (in-place equivalent .py) | 5 | 0.023 | 0.024 | 0.024 | 28890 | - |

Median ratio native / Rust VM = 6.00, native / CPython = 3.81 (a value below 1 means native is faster).

### sieve of Eratosthenes on list[bool] of 3001 (every element write copies the list)

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v2 | 5 | 0.080 | 0.081 | 0.082 | 430 | 141 |
| Rust VM (`yumiscript run`) | 5 | 0.111 | 0.126 | 0.133 | 430 | - |
| CPython 3.13.18 (in-place equivalent .py) | 5 | 0.016 | 0.017 | 0.018 | 430 | - |

Median ratio native / Rust VM = 0.64, native / CPython = 4.88 (a value below 1 means native is faster).

## How to read this

- **Bounds-checked reads** (first table) are where native code wins: about 3 ns per iteration including the `% 1000`,
  the `lget` bounds check and the checked add, against about 0.24 us per iteration in the Rust VM (medians above divided by 5,000,000).
- **Copy semantics are not free** (second and third tables). Strings and lists are values; every concatenation and every
  `xs[i] = v` allocates and copies, and nothing is freed. The native binary spends its time in page faults of fresh heap
  (peak RSS 160 MiB for 6000 concatenations of a string that ends at 28,890 bytes; 141 MiB for a sieve of 3001
  booleans). The Rust VM and CPython are faster on these two programs (why the Rust VM is faster was not
  investigated), and the CPython rows mutate in place, so they do **not** have YumiScript semantics. A growth strategy
  (amortised append, in-place update of a uniquely owned list) and freeing are TODO and would change these rows.
- The `yumiscript.py run` (Python-hosted) interpreter was not timed for v2 (it was already too slow for the v1
  benchmarks, see above).
- Compile time of the v2 programs was not measured separately.


# Profile v3 benchmark (dynamic values, maps, builders)

Measured on 2026-12-05 by `python3 selfhost/native/bench_v3.py --vm /tmp/w/yumiscript_vm_snapshot --repeats 5` (the seven tables
below are that script's output, unedited; `/tmp/w/yumiscript_vm_snapshot` is a copy of `native_runtime/target/release/yumiscript`
taken before the run, because another job rebuilds that file).

## Environment

| item | value |
|---|---|
| machine | cloud sandbox VM (virtualized), 2 vCPU shared with two other jobs, 7.8 GB RAM, `Intel(R) Xeon(R) Processor @ 2.30GHz` |
| kernel | Linux 6.18.44-fc-v1252, x86-64 |
| Python | 3.13.18 (CPython rows) |
| Rust VM | `YumiScript 0.4.8 (independent: Rust frontend and runtime)`, release build, md5 prefix `11112f43972f` |
| native | ELF from `selfhost/native/native_main.yus --profile=v3` (optimizer on), run with `PATH=/nonexistent` |
| repeats | 5 per row, wall clock around the whole process (includes start-up), min / median / max; peak RSS is `ru_maxrss` of the native child (median) |

The machine was not idle: other jobs ran builds and tests on the same two vCPUs. An earlier run of the same script (while the
VM binary was being rebuilt by another job) gave 0.026 s for native fib(30) and 0.093 s for the loop; this run gave 0.045 s and
0.095 s. Treat differences of that size as noise; the ratios to the Rust VM (native 2.4x to 20x faster, depending on the row) are of the same order in both runs.

## Results

### fib(30), recursive calls

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v3 | 5 | 0.045 | 0.045 | 0.045 | 832040 | 16 |
| Rust VM (`yumiscript run`) | 5 | 0.793 | 0.893 | 1.184 | 832040 | - |
| CPython 3.13.18 (equivalent .py) | 5 | 0.082 | 0.082 | 0.087 | 832040 | - |

Median ratio native / Rust VM = 0.050, native / CPython = 0.542 (below 1 means native is faster).

### 5,000,000 loop iterations with `%`

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v3 | 5 | 0.094 | 0.095 | 0.096 | 14999995 | 16 |
| Rust VM (`yumiscript run`) | 5 | 1.386 | 1.479 | 1.575 | 14999995 | - |
| CPython 3.13.18 (equivalent .py) | 5 | 0.338 | 0.372 | 0.399 | 14999995 | - |

Median ratio native / Rust VM = 0.064, native / CPython = 0.256 (below 1 means native is faster).

### 1,000,000 list_builder pushes, then a sum with get()

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v3 | 5 | 0.044 | 0.046 | 0.049 | 499999500000 | 16 |
| Rust VM (`yumiscript run`) | 5 | 0.657 | 0.702 | 0.723 | 499999500000 | - |
| CPython 3.13.18 (equivalent .py) | 5 | 0.150 | 0.151 | 0.166 | 499999500000 | - |

Median ratio native / Rust VM = 0.066, native / CPython = 0.307 (below 1 means native is faster).

### maps of 10 string keys, built 20000 times (200,000 insertions + iteration)

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v3 | 5 | 0.040 | 0.040 | 0.040 | 900000 | 23 |
| Rust VM (`yumiscript run`) | 5 | 0.155 | 0.155 | 0.156 | 900000 | - |
| CPython 3.13.18 (equivalent .py) | 5 | 0.047 | 0.047 | 0.050 | 900000 | - |

Median ratio native / Rust VM = 0.255, native / CPython = 0.839 (below 1 means native is faster).

### maps of 1000 string keys, built 200 times (200,000 insertions + iteration)

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v3 | 5 | 0.039 | 0.039 | 0.039 | 99900000 | 16 |
| Rust VM (`yumiscript run`) | 5 | 0.139 | 0.141 | 0.143 | 99900000 | - |
| CPython 3.13.18 (equivalent .py) | 5 | 0.048 | 0.048 | 0.051 | 99900000 | - |

Median ratio native / Rust VM = 0.277, native / CPython = 0.806 (below 1 means native is faster).

### maps of 20000 string keys, built 10 times (200,000 insertions + iteration)

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v3 | 5 | 0.047 | 0.047 | 0.048 | 1999900000 | 18 |
| Rust VM (`yumiscript run`) | 5 | 0.151 | 0.152 | 0.154 | 1999900000 | - |
| CPython 3.13.18 (equivalent .py) | 5 | 0.058 | 0.060 | 0.060 | 1999900000 | - |

Median ratio native / Rust VM = 0.311, native / CPython = 0.789 (below 1 means native is faster).

### maps of 100000 string keys, built 2 times (200,000 insertions + iteration)

| runner | repeats | min s | median s | max s | output | peak RSS MiB |
|---|---|---|---|---|---|---|
| native ELF, profile v3 | 5 | 0.070 | 0.071 | 0.073 | 9999900000 | 21 |
| Rust VM (`yumiscript run`) | 5 | 0.171 | 0.172 | 0.174 | 9999900000 | - |
| CPython 3.13.18 (equivalent .py) | 5 | 0.085 | 0.087 | 0.090 | 9999900000 | - |

Median ratio native / Rust VM = 0.411, native / CPython = 0.811 (below 1 means native is faster).

## How to read this

- The same YumiScript source runs on the Rust VM and natively; the CPython rows are hand-written equivalents with Python's own
  `dict` and `list` (mutable, no value semantics), so they are context only.
- **Maps.** 200,000 insertions plus an iteration, with 10, 1,000, 20,000 and 100,000 keys per map: the native time grows from
  0.040 s to 0.071 s (10 -> 100,000 keys), i.e. the hash table is not quadratic; the string building `"k" + str(i)` (two
  allocations per key) is a large part of every row. Peak RSS stays at 16-23 MiB because the interleaved garbage is small; there is
  no collector, so a long run that makes garbage at this rate would keep growing (see README, "Memory").
- **Calls and arithmetic** run through `rt_add`/`rt_lt`... (a function call per dynamic operation, no inline small-int fast path
  yet): fib(30) is about 20x faster than the Rust VM (median ratio 0.050) and takes about half of CPython's time (0.54 in this run); the
  5M-iteration loop is about 15x faster than the Rust VM and 4x faster than CPython.
- v1/v2 native code is faster than v3 for the programs both can compile (v1 fib(32) in 0.018 s above): dynamic values cost
  a tag check and a call per operation.

## Compile time (Rust VM host, optimizer on, 5 runs, wall clock of `yumiscript run native_main.yus`)

| program | repeats | min s | median s | max s |
|---|---|---|---|---|
| hello world, v3 (includes parsing and lowering the whole runtime, ~1,800 lines) | 5 | 0.387 | 0.396 | 0.431 |
| `examples/native/v3/maps.yus` | 5 | 0.533 | 0.540 | 0.617 |
| `examples/native/v3/selfhost_encoder.yus` (imports `x86.yus` and `elf.yus`) | 5 | 0.670 | 0.693 | 0.761 |

On the Python host the v3 test file (36 tests, about 45 compiles and as many reference runs) took 312 s; on the Rust VM 42 s.
