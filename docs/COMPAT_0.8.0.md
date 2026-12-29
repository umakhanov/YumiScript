# Do programs of 0.7.0 work with 0.8.0?

Measured on 2026-12-23, Linux x86-64. Old: the tree `1695fc8` of 0.7.0 with its own `bootstrap/yumic-seed`. New: this tree. The programs are the ones of the **old** tree, unchanged.

```sh
git archive 1695fc8 | tar x -C OLD
python3 devtools/compat/tools.py OLD OLDTOOLS ; python3 devtools/compat/tools.py . NEWTOOLS
python3 devtools/compat/compare.py --tree OLD --old OLDTOOLS --new NEWTOOLS --work DIR       # as root; repeat until "left: 0", then --report
python3 devtools/compat/changes.py OLDTOOLS NEWTOOLS
python3 devtools/compat/speed.py OLDTOOLS NEWTOOLS
```

Every program was built by both compilers and run in a box of its own: 2 GB of memory, 60 s, no input, a copy of the tree and a `/tmp` of its own, no network but loopback, no root. Compared: output, errors, exit status.
A server was asked for five addresses and stopped; the rest of its work is not compared here. Times, dates and random texts are masked.

## Result

**None of the 254 programs that a user could have written does something else.** One of our own test programs does, on purpose.

| Folder of 0.7.0 | programs | same | server, same answers | stopped after 60 s | other result | left out | not built by 0.7.0 either | NOT MEASURED |
|---|---|---|---|---|---|---|---|---|
| `examples` (with the exercises) | 187 | 171 | 8 | 0 | 0 | 5 | 3 | 0 |
| `yumiscript_core/templates` | 39 | 34 | 5 | 0 | 0 | 0 | 0 | 0 |
| `ecosystem` | 22 | 22 | 0 | 0 | 0 | 0 | 0 | 0 |
| `tests/fixtures` | 6 | 3 | 3 | 0 | 0 | 0 | 0 | 0 |
| `tests/g2_programs` (our long tests) | 276 | 196 | 0 | 50 | 1 | 2 | 0 | 27 |
| all | 530 | 426 | 16 | 50 | 1 | 7 | 3 | 27 |

* **Other result:** `test_apiruns_stdlib` expects the old text of `testing.equal`, an intended change (below).
* **Stopped after 60 s:** in 45 both were stopped, and what one had printed is the beginning of what the other had printed. In 5 only the old one was stopped. What these 50 do later was not compared.
* **Left out:** programs written to use up the memory or the stack.
* **NOT MEASURED:** 27 programs (`test_progruns_r3_bootstrap_tools`, `test_progruns_r3_independent_frontend`, `test_progruns_r3_language_gaps`, `test_progruns_r4_cli_yumiscript`, `test_progruns_y1_bootstrap_tools`, `test_progruns_y1_ypm_yumiscript`, `test_progruns_y1_native_system`, `test_progruns_y1_native_web`, `test_progruns_y1_releases_native`, `test_progruns_y1_secrets_module`, `test_release_clean`, `test_release_repro_ports`, `test_release_wheel_native`, `test_replay_all`, `test_same_outputs_dynamic`, `test_selfhost_chain`, `test_selfhost_oracle`, `test_snippets_platform`, `test_snippets_release`, `test_snippets_source_extension`, `test_snippets_telegram`, `test_snippets_workflow`, `test_tools_testrun`, `test_tuples_port`, `tg_fake_api`, `tools_lib`, `vmruns_lib`): stopped because the machine was busy and the freeze waited. They had been compared with the tree before the last repairs of the runtime (`51892e8`),
  without a difference that comes from the release. The full check runs their present versions.

## What `yumiscript check` says about them

* **No correct program is refused.** 499 programs had no finding in 0.7.0. One of them has an error now: `examples/native/v2/unsupported_string_plus_int.yus`, `print("a" + 1)`, which always ended with an error when it ran.
* **New warnings:** 94, all of one kind, W401 (nobody uses this name), exit status 0. No W302 and no other kind. 25 of them stand in programs that a user could have written:

* `ecosystem/api/client.yus:24:1` nobody uses the import json
* `ecosystem/http/http.yus:2645:5` nobody uses has_len
* `ecosystem/postgres/postgres_async.yus:23:1` nobody uses the import encoding
* `ecosystem/sqlite/sqlite.yus:398:5` nobody uses code
* `ecosystem/sqlite/sqlite_async.yus:15:1` nobody uses the import string
* `ecosystem/websocket/sse.yus:13:1` nobody uses the import collections
* `examples/apps/realtime/realtime.yus:20:1` nobody uses the import files
* `examples/apps/support_bot/support_bot.yus:35:1` nobody uses the import codec
* `examples/native/system/transform_executable.yus:6:1` nobody uses the import string
* `examples/native/unsupported_import.yus:1:1` nobody uses the import math
* `examples/native/v2/unsupported_import.yus:1:1` nobody uses the import x
* `examples/reference_apps/chat/src/main.yus:12:1` nobody uses the import string
* `examples/reference_apps/tgbot/src/main.yus:10:1` nobody uses the import string
* `yumiscript_core/templates/platform/src/admin.yus:7:1` nobody uses the import time
* `yumiscript_core/templates/platform/src/bot.yus:10:5` nobody uses user
* `yumiscript_core/templates/platform/src/main.yus:1:1` nobody uses the import api
* `yumiscript_core/templates/platform/src/main.yus:2:1` nobody uses the import admin
* `yumiscript_core/templates/platform/src/main.yus:6:1` nobody uses the import database
* `yumiscript_core/templates/platform/src/main.yus:7:1` nobody uses the import sqlite
* `yumiscript_core/templates/platform/src/pay.yus:2:1` nobody uses the import sign
* `yumiscript_core/templates/platform/src/pay.yus:4:1` nobody uses the import crypto
* `yumiscript_core/templates/platform/src/pay.yus:5:1` nobody uses the import string
* `yumiscript_core/templates/platform/src/pay.yus:6:1` nobody uses the import sys
* `yumiscript_core/templates/platform/src/pay.yus:7:1` nobody uses the import time
* `yumiscript_core/templates/platform/src/paysim.yus:9:1` nobody uses the import string

* `yumiscript test` on the 17 test files of examples and templates: the same result.

## Intended changes

Each one is a program in `devtools/compat/changes.py`, which shows both answers. How to change a program: the project notes.

| Change | 0.7.0 | 0.8.0 |
|---|---|---|
| `3 == 3 == 3` | `false` (compared `true` with 3) | `true` |
| `f"${price}"` | the signs `${price}` | the value |
| `v.get("a")` of a map | an error | `null` or the value |
| `var xs: list[int]`, `xs[0] = "a"` | passed in a native program | an error |
| `e.kind`, `e.message`, `e.place` of a caught text | an error | the kind, the text, the place |
| `testing.equal(1, 2)` | `values are not equal` | `values are not equal: got 1, expected 2` |
| a library module without `import` | `unknown name` | works |
| `yumiscript test`: `fn test_a() { … }` that nobody calls | nothing happens, the file passes | it is run |
| the JSON answer 500 of `std.web` | carries the text of the error | only `request_id` (SEC-23) |

No program of the tree above used one of the first five.

## How deep a recursion goes

Deepest call that works, `ulimit -s` 8 MB, found by halves to about 50 calls; `tests/test_native_stack_use.py` guards it:

| Function | main program, 0.7.0 → 0.8.0 | green thread, 0.7.0 → 0.8.0 |
|---|---|---|
| `return 1 + f(n - 1)` | 131 050 → 262 090 | 61 400 → 122 800 |
| `for child in tree { s = s + f(child) }` | 52 400 → 87 300 | 24 550 → 40 900 |

This comparison also led to SEC-22, SEC-23 and SEC-27 ([SECURITY_AUDIT_REPORT.md](security/SECURITY_AUDIT_REPORT.md), section 0.8.0); they are repaired.

## Speed

Processor seconds, the best of three runs, a busy machine (load 19 to 30), measured before the last repairs of the runtime; the programs are the ones that were used while the compiler was made faster, so other programs gain less. Python is 3.14.4.

| program | old | new | Python | old / new | outputs |
|---|---|---|---|---|---|
| arrays100/ints | 58.78 | 0.20 | 3.18 | 297.8 | equal |
| arrays100/floats | over 120 s | 0.09 | 0.97 |  | equal |
| arrays100/fields | 3.98 | 0.16 | 0.43 | 24.9 | equal |
| arrays100/matrix | 3.09 | 0.09 | 0.86 | 33.7 | equal |
| arrays100/params | 3.25 | 0.38 | 0.81 | 8.7 | equal |
| arrays100/toplevel | 1.27 | 0.02 | 0.54 | 68.9 | equal |
| cross050/fib32 | 0.04 | 0.02 | 0.35 | 1.5 | equal |
| cross050/float | 1.25 | 0.02 | 0.30 | 68.0 | equal |
| cross050/dicts | 0.28 | 0.15 | 0.29 | 1.8 | equal |
| cross050/strings | 0.12 | 0.05 | 0.20 | 2.3 | equal |
| cross050/collections | 0.08 | 0.04 | 0.18 | 1.8 | equal |

