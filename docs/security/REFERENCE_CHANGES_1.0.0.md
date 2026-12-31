# Changes of recorded expectations in 1.0.0, and why

Same rule as in 0.7.0 and 0.8.0: a recording is taken again only by its own recorder, from the present reference (Python), never by editing an expected value. A recorder keeps only a test that passes, so the
Python test's own assertions still hold. No recording has fewer sessions or steps than before; the two places with fewer cases are named below.

## Faults that the comparison found; the code was repaired

* `yumiscript run`: `collections.reversed((1, 2))` was refused, the reference, a built program and the Rust machine answer `[2, 1]` (`selfhost/vm/yumiscript_vm.yus`; `tests/fixtures/broken_promises/a_tuple_given_to_the_functions_of_collections.yus`).
* `yumiscript run`: a float divided by zero said "division by zero" instead of "float division by zero". `tests/test_broken_promises.py` runs its programs in the YumiScript machine too now; it did not before.
* A built program with a database that ended without `close` left `-wal` and `-shm` beside the file; the reference does not (`selfhost/helpers/yhp_sqlite.yus`; held by the recorded runs of the template `api`).

## Recordings that depend on the tree

`devtools/tree_recordings.py` names them: hashes and sizes of files, of executables and of the seed, lists of the files of the repository, line numbers in its sources, the version 0.8.0 -> 1.0.0-rc.1 (`1.0.0rc1` in the name of a wheel). New among them:
`snippets/wheel_oracle.json`.

## Recordings whose answer changed

| What changed | Where | Why |
|---|---|---|
| `let x: float = 1` is 1.0, `list[float]` and `map[str, float]` take whole numbers; the errors "expected float, found int" are gone | `reference_runs` r0246, `native/test_native_numeric`, `analyzer_oracle`, `snippets/release` `test_strict_types`, `test_audit2_ports` | YEP-0027 |
| `list`, `map`, `set`, `tuple` alone are types (`list[any]`); "expected [, got =" is gone | `frontend_oracle`, `selfhost_oracle`, `oracle_methods/frontend`, `analyzer_oracle`, `snippets/release` `test_invalid_type_syntax` | YEP-0026 |
| An object that is a value is printed with its fields: `P(4, 1)`, was `<P>` | `native/test_native_localtypes`, `test_native_unions` | YEP-0026 (`struct`) |
| `Special("t", 4)` would fill a private field and is refused; the case gives its arguments by name, or everything behind it would no longer be compared | `snippets/native_runtime`, `frontend_oracle` (`tests/test_native_runtime.py`) | YEP-0026 |
| A member of an enum has a `name` | `reference_runs_g3` r0265 | YEP-0031 |
| An error names the calls it came through: "f called at FILE:LINE:COL" | `independent_frontend`, `native/test_native_tasks`, `test_native_tuples`, `test_native_v3_more`, `tools/test_vm_yumiscript`, `test_vm_scopes`, `test_cli_yumiscript` (profile), `progruns/r1` `test_exceptions...` | YEP-0024 |
| 500 calls in each other fit; the endless recursion of the REPL meets the limit of steps before that of calls | `independent_frontend` "recursion across modules", `tools/test_cli_yumiscript` (REPL) | YEP-0033 |
| There is no limit of steps unless somebody asks for one: `--max-steps` stands in the programs and in the logs of `testrun` | `independent_frontend` "instruction budget is shared", `progruns/r1` `test_budgets...`, `tools/test_testrun_native*`, `test_build_tools_yumiscript*` | 93ff1e6e |
| "Exceeds the limit (4300 digits) ...; split the number into parts first", was a sentence about Python's `sys` | `reference_runs` r0111, `reference_runs_g3` r0289, r0312, `vmruns/std_yumiscript` JSON (with the old sentence put back the hashes are the old ones) | c9d609e6 |
| `tasks.map` takes (list, function) | `reference_runs_g3` r0304, r0305 | fca804b6 |
| `std.logging.format` is no public name; the names of `std.datetime` and others are | `vmruns/std_yumiscript` `test_every_claimed_name...`, `oracle_methods/analyzer` | fca804b6 |
| A negative number to a fraction: "a negative number cannot be raised to a fraction" | `native/test_native_math` | 600d4cce |
| A text `%` a decimal names both kinds | `native/test_native_decimal` | cac6ce5b |
| "declared inside a function or a block" | `native/test_native_classes`, `test_native_localtypes`, `test_native_v3` | f83cf1d9 |
| "an int has no 'answer'" | `snippets/release` `test_namespace` | 0.8.0, not taken again then |
| `yumiscript fix` in the usage; `yumiscript test [target] [names ...]` | `tools/test_cli_yumiscript`, `test_ypm_commands` | the command `fix` (fca804b6); chosen test functions (5a2840ba) |
| `yumiscript fmt` keeps the rights of a file (was 600) | `tools/test_ypm_commands`, five sessions | d67aab26 |
| A release that `yumiscript deploy` made is checked with all its files, a file put beside them is an error | `progruns/y1` `test_the_snapshot_is_verified` | cdd3b4ab |
| Files of the test trees of the runtime bundle | `tools/test_build_yumiscript_more` | 6fda6eab |
| Examples and templates in the new ways; `annotations.yus` is formatted by `yumiscript fmt` (baa06b32) | `reference_runs` r0077, `native/test_native_helpers`, `bench_main`, `cliruns/s1`, `snippets/platform`, `source_extension` | 854cedc4 |

Fewer cases: `cliruns/s1` `test_every_required_template...` has 16 runs, had 20: the template `fullstack` has a page of `std.ui` and is tested with the native tool (`test_every_template_with_a_page_of_std_ui...`).
`reference_runs` r0075 is among the excluded ones: the recipe asks a server through `std.api`, which the reference does not have.

## Taken again after the rehearsal of 24 December (branch `dev/1.0-freeze-try`, commit 21edc587)

The rehearsal explained every change since 0.8.0 with the table above. Against its recordings the ones of 1.0.0-rc.1 differ only here:

| What changed | Where | Why |
|---|---|---|
| Sources, hashes, sizes, lists of files, the seed | the recordings that hold them; a source that did not change compiles to the same bytes as in the rehearsal | the tree moved on; `rtbundle.yus` has 37 files, it had 36: the machine of `std.regex` is new |
| The two programs `soak_churn.yus` and `soak_site.yus` moved from the folder of `scripts/dev/soak.py` into `tests/load/`, and so in the lists of sources | `oracle_methods/frontend`, `selfhost_oracle`, `progruns/r2` `test_the_whole_project...` | `scripts/dev` is not part of a release: in an unpacked release the lists named files that are not there |
| The check of the names of the library reads `tests/fixtures/regex_model.yus` in the place of `std/regex.yus` | `vmruns/std_yumiscript` | `std.regex` runs on a machine of the native runtime that the Rust VM does not have; the model is what the machine is held to |
| The bootstrap report compares s1 without its store with s0 | `snippets/build_tools` | the seed carries the runtime as ready code; the compiler that the Rust VM builds has none. The line of the tool in YumiScript did not change |
| `files.read_text` reads a file of 8 MiB and a byte and more, up to 256 MiB unless the program says another limit; `read_bytes` keeps 8 MiB. A wrong number of arguments of `read_text` is told like that of a function in YumiScript ("missing argument path"); the cases for a function of the runtime ask `files.size` | `equiv` (the name of a test), `reference_outputs/native_system`, `native/test_native_system` s0010 (8 cases, there were 6) | 12788ab9 |
| `database.insert` takes a list of rows, so what is no map is named by its row: "... for every row, row 0 is none" | `db_api`, `oracle_methods/same_outputs` | e6495abb |
| The programs that run `std.regex` on a VM read the model in YumiScript; all 6355 answers are the same as before | `oracle_methods/std` | 8553e893: the machine of `std.regex` stands in the native runtime |

## 1.0.0-rc.2 against 1.0.0-rc.1

| What changed | Where | Why |
|---|---|---|
| Sources, hashes, sizes, lists of files, the seed, the version (`1.0.0rc2` in the name of a wheel) | the recordings that hold them | the tree moved on; the notes of rc.1 stand in `docs/history/` |
| The help and the usage of every command come from one table: "usage: yumiscript repl" without `[-h]`, the option named by what it takes, `yumiscript help COMMAND`; the first page of `yumiscript` | `tools/test_cli_yumiscript`, `test_cli_web_g3a`, `test_dev_native_g3a`, `test_hygiene_yumiscript`, `test_ypm_commands`, `test_releases_native`, `cli_oracle` | 1d26ce2b: the pages are the ones of YumiScript and no longer those of the argument parser of Python; 149820cd says so in `test_cli_parity` |
| The help of `yumiscript telegram-sim`; the test and its recording are called `test_help` now, they were `test_help_is_the_references` | `progruns/p2` `test_telegram_sim_native` | 1d26ce2b: the words are YumiScript's own, the options are still held to the reference by the Python test; of its two runs the one of YumiScript is recorded, the page of the reference is no answer to replay |
| 34 steps, there were 40 | `tools/test_releases_native` `test_argparse_texts` | the six that ask for the help of a command are no question for the reference any more; `tests/test_cli_help.py` asks them (1d26ce2b) |
| "`frobnicate` is no command of YumiScript, `yumiscript help` lists them", was "is not available in the command line yet" | `tools/test_cli_yumiscript` | 1d26ce2b |
| The hash and the bytes of `selfhost/build/procs.yus` | `oracle_methods/frontend`, `selfhost_oracle`, `tools/test_build_yumiscript_g3c` | d9e3c242: without a shell a large input goes to a program over a connection; two full pipes waited for each other for ever. No answer changed; `snippets/release_repro` holds the file of a fixed old commit and stays |
| A file that a step leaves as the set-up wrote it is recorded with its hash, where "=" stood | the manifests of `tools` whose every session was taken again | the form of the recorder; the same file is asked for |

## 1.0.0-rc.3 against 1.0.0-rc.2

| What changed | Where | Why |
|---|---|---|
| Sources, hashes, sizes, lists of files, the seed, the version (`1.0.0rc3` in the name of a wheel) | the recordings that hold them | the tree moved on; the notes of rc.2 stand in `docs/history/` |
| An enum is a value: `let s = Status` prints and compares, was "the enum Status cannot be a value of its own in a built program" | `native/test_native_classes` `test_refused` (28 steps, there were 11: a program that is built also runs, with and without the optimizer) | 4483c9b8 |
| `yumiscript run --vm FILE` where `yumiscript run FILE` stood | `tools/test_cli_yumiscript` s0014, `test_hygiene_yumiscript` s0002, `test_testrun_native` | 681d3536: `yumiscript run` builds the program; the tests of the virtual machine ask for it (afbfa1ad, c9cd3bd0) |
| `yumiscript test` shows the line of the program under every failure, it was missing where the test imports a module | `tools/test_hygiene_yumiscript` s0002, step 6; `tools/test_build_tools_yumiscript` s0005 | 6228ef6c: `std.testing` brings no other place in |
| The module of characters that are not shown is `_unprintable.yus`, `_unicode_tables.yus` before | `native/test_native_helpers` `test_probe_main` (the list of files that a program loads) | cb332dd5 |
| `@{"a", "b"}` where `@{"b", "a"}` stood in one call | `oracle_methods/std` `test_collections_differential` | the order in which the test writes a set of Python; the answer is the same |

## 1.0.0 against 1.0.0-rc.3

What is new in the recordings; the answers of programs are the same:

| What changed | Where | Why |
|---|---|---|
| Sources, hashes, sizes, lists of files, the seed, the version | the recordings that hold them | the tree moved on (a helper that ended, 3ceeff14; programs by their name on Windows, 6d93d2a0; `system.executable()` under `yumiscript run`, 1522ea54); the notes of rc.3 stand in `docs/history/` |
| `@{"b", "a"}` where `@{"a", "b"}` stood in one call | `oracle_methods/std` `test_collections_differential` | the order in which the test writes a set of Python is another one in every run; the answer is the same |
| The projects of `yumiscript init` have no `.sql` files: the tables stand in `src/tables.yus` (`miniapp`, `platform`) or in the program (`database.model`, `find`, `insert`, `update`, `count`) | `tools/test_ypm_commands`, `cli_oracle`, `net/test_miniapp`, `net/test_platform`, `net/test_templates`, `snippets/platform`, `snippets/source_extension`, `snippets/wheel_oracle`, `oracle_methods/frontend`, `selfhost_oracle` | everything of a project is written in YumiScript. `miniapp`, `platform`, `website`, `fullstack` and `landing` use names that the reference in Python does not have (`std.ui`, now also `database.model` with keys, indexes and `database.step`): their tests build and run them with the `yumiscript` of the tree and ask everything that they asked before; that a new release brings a new column is tested with a line in `src/tables.yus` where a second `.sql` file stood. `api`, `telegram` and `notes` still run under both |
| A database that the old `.sql` files of these templates made goes on with all its rows | `tests/apps/test_ref_old_databases.py` (no recording) | the files are kept as data of this test, in `tests/apps/old_sql` |
| A condition of `std.database` is `database.more(5)`, not `[">", 5]`; a list or a map as a value is an error (SEC-54). `yumiscript_core/db.py` does the same. The programs of the tests write their conditions this way; `any_of([])` says "std.database.any_of: expected a list of 1 to 1000 values" where `find` said "IN needs a nonempty list", and the error stands at the call that makes the condition | `db_api`, `pg_api`, `pg_orm`, `native/test_native_database_full_more`, `apiruns/database`, `oracle_methods/same_outputs`, `tests/g2_programs/db_*_probe.yus` | SEC-54. The recorder of `apiruns` writes a condition as the call that makes it, so that no step is lost |
| `any_of`, `at_least`, `at_most`, `ilike`, `is_not`, `less`, `like`, `more`, `none_of` in the list of names of `std.database` | `oracle_methods/analyzer`, `std_reference` | the functions of SEC-54 |
| A whole number of a model is `bigint` in PostgreSQL, `integer` before | `pg_orm` | adc8b721: a number of YumiScript has 64 bits |
| `init --template landing`, and one template more in every list of them | `cli_oracle`, `tools/test_ypm_commands`, `snippets/source_extension`, `snippets/wheel_oracle`, `analyzer_oracle_more` | the template came with 1.0.0 |
| Taken anew with the native tool, `record_net.py --twice --native`: these projects run with the `yumiscript` of the tree and not with the reference | `net/test_miniapp`, `net/test_platform`, `net/test_templates` | the same tests are replayed as before (12, 19 and 3), one more in `platform` (20) |
| The rights of files that the tests write: 644 where 600 stood, directories in another order among them | `tools/test_build_yumiscript_g3c`, `tools/test_cicheck_yumiscript`, `tools/test_cicheck_yumiscript_g3c` | the rights of the folder in which the recording was taken; the tool keeps those of the file that it writes again |
| Two workers end at the same moment: their lines on the error output in the other order | `tools/test_cli_yumiscript` s0028 | which of the two is first is chance |
| A new SQLite file is for its owner only (0600), 0644 in the reference; the programs ask for exactly 0600 | `tests/g2_programs/apiruns_lib.yus` | 37de0756: a database holds what belongs to others |
| `telegram.upload` takes files up to 50 MB, as Telegram does; the reference 4 MB | `telegram_miniapp`, the step "too large" | std.telegram of 1.0 |
| The bot asks for updates again after one second while a chat is still answered; a final refusal of that question ends it when the chat is done. The third answer of the simulator takes 1.5 s, so that the order is not chance | `net/test_native_telegram` n0022 | std.telegram of 1.0 (b8681b47); the reference asks when the batch is done |
| The pages of a Mini App are allowed by the hash of their code, and the code comes from the compiler: these recordings are taken again with every new seed | `net/test_miniapp`, `net/test_platform`, `net/test_templates` | `Content-Security-Policy` |
| One comparison more, `database.at_most` | `db_api`, `oracle_methods/same_outputs` | SEC-54: the conditions are functions |
| The isolated run knows one dynamic file by its exact name, `yhp-sqlite-lib` with the static `yhp-sqlite` beside it; every other one is an error, with a negative control in each run | `selfhost/build/independence.yus`, step (f) | the helper came with 1.0 and opens the SQLite library of the system; it is optional |
| Packages are signed and verified with `openssl pkeyutl -rawin`, not with `openssl dgst`, which knows Ed25519 only in later versions of OpenSSL 3 (not in 3.0.13 of Ubuntu 24.04). Status 1 of openssl is a wrong signature only with its words; everything else is status 3. The bytes of a signature are the same (RFC 8032) | `selfhost/ypm/sigtool.yus`; the recordings that hold the sources | an error of openssl was told as a wrong signature |
| The seed is over 8 MiB: a tree is copied without the program `cp` | `test_tools_cicheck_native`, `test_tools_cicheck_native_more` | the empty root has no `cp` |
| An address behind the end of a large object is no reference to it; the end of the function of a green thread is the end of the thread. No answer of a program changes: only the hashes and sizes of the seed, the bundles, the executables and the files | the recordings that hold them | the memory of the chat grew in steps of 1 MB (soak of 2026-12-27); one more seed |
| The runtime forgets the address of the last text or block of a library call; `process.kill` on Windows of a program that has just ended is no error. No answer of a program changes: only the hashes and sizes of the seed, the bundles, the executables and the files | the recordings that hold them | the memory of a site stood 7 MiB higher for a while (soak of 2026-12-27); one more seed |
| A text over several lines: the first and the last line end and the indentation of the program are no part of it; `f"""…"""` (YEP-0034). In the recordings: the engine of `std.game` and what `yumiscript test` puts behind a program have no empty line at their ends | `frontend_oracle`, `selfhost_oracle`, the recordings that hold these sources | 1.0.0, night of 2026-12-29; the reference does the same |
| Too deep or too long source, a number of too many digits: one error with a place in the reference, the compiler and both machines ("maximum nesting or recursion depth exceeded", "invalid numeric literal") | `frontend_oracle`, `selfhost_oracle` where they hold such a source | it was a hang, an error without a place or another text in each of them |
| `match (x) { … }` and `throw (x)` are read as `match` and `throw` | the same | they were errors in all of them |
| `remove_tree` in the list of names of `std.files`, six functions of bits in that of `std.math`; seven lines more in `docs/PUBLIC_NAMES.txt` | `oracle_methods/analyzer`, `std_reference` | new in 1.0.0 |
| `std.files.remove` in the reference, as the built programs have it | the list of names of `std.files` | the table of STANDARD_LIBRARY.md names it |
| A default value that names its own or a later parameter | `tests/fixtures/default_names.yus` (new) | the built program crashed, the reference is as it was |

## The night of 28 December: std.telegram against the page of the Bot API (branch `dev/1.0-night-tg`)

| What changed | Where | Why |
|---|---|---|
| An error of the Bot API has Telegram's own words behind the number: `Telegram API error (403): Forbidden: bot was blocked by the user`. The key and the address of the bot are never in them | `yumiscript_core/apps_telegram.py` and std.telegram alike; every recording that holds such a line | "(400)" alone told nobody what was wrong |
| The simulator counts in UTF-16, reads the marks of `parse_mode` HTML, wants rows of buttons and refuses an empty `callback_data` | `yumiscript_core/telegram_sim.py` and `selfhost/cli/sim.yus` alike | Telegram does so; a kinder simulator hides faults |
| A bot answers 16 chats at once when nothing is said, before 1 (`telegram.bot`) and 4 (`telegram.serve`); one chat goes in order as before | `yumiscript_core/apps_telegram.py` and std.telegram alike; recordings in which several chats are answered may have another order between the chats | one person who waits for an AI stopped all others |
| `upload(bot, chat, "audio", file)` sends the sound; before it was refused as a bad kind | both; `telegram_miniapp` (`upload.yus`, `reference.json`): the line "bad kind" | `album` sent sounds already |
| `test_ref_tgbot`, the same update twice: the counter "dups" of the program is 0, before it was 1. New in the test: the update comes a third time after a restart and is still answered once | `tests/apps/test_ref_tgbot.py` | `telegram.webhook` itself lets an update through once, so the second line of the program sees no repetition |

## The night of 28 December: pages, templates and hints (branch `dev/1.0-night-ui`), and the merge

| What changed | Where | Why |
|---|---|---|
| The page of `std.game`: another look, another engine, a larger board in the template | `yumiscript_core/apps_game.py` and std.game alike | the old page was bare |
| `h1,p{...;text-wrap:pretty}` in the common style of pages, and with it the hash of the style in the policy | network recordings of miniapp, platform, templates | no word stands alone in the last line |
| The templates notes, website, platform, landing, game, miniapp, ui, desktop, mobile, fullstack | `cli_oracle`, `cliruns/s1`, `tools/test_ypm_commands`, network recordings | look, contrast of 4.5, a price as a person reads it |
| `yumiscript test` of a program that cannot be built: "not supported yet: ..." with its place, without words about the inside of YumiScript | `tools/test_build_tools_yumiscript` s0004; `test_build_tools_yumiscript` | a person cannot do anything with them |
| `yumiscript build --with`: the sentence about the Rust command is gone | `tools/test_toolchain_layout` s0006 | the same |
| A redirect to an address with other letters is written with %XX; an upload of a refused kind is 415, a too large one 413, both were 500; a change that names only the page of another site in `Referer` is 403; a page or svg that a visitor sent comes with `Content-Security-Policy: sandbox` | `yumiscript_core/apps_web.py`, `web_ext.py` and std.web alike | faults found by an attack |
| `yumiscript fmt` indents a function that stands behind a text over several lines; before, its lines stayed as they were | `tools/test_ypm_commands` s0039; the reference formats alike | the rest of a file is no text |
| An error calls a function, a class and `len` or `print` where a value belongs "Function", in the tree and in the bytecode of the reference; before "Closure", "RecordType", "VMRecord", "builtin_function_or_method" | `yumiscript_core/runtime.py`, `bytecode.py`; `test_short_forms.test_every_kind_has_one_name` asks 22 kinds of values on every machine; no recording held such a name, only the size of the wheel changes (`native/test_native_zip_deflate_more`) | the built programs and both virtual machines said so already |
| `yumiscript run` of a program that imports an own file that is not there says `there is no file … to import`; the reference and the machine keep "[Errno 2] No such file or directory", which stays in the recording as `reference_err`. The other 820 answers of the recording are equal | `oracle_methods/independent_frontend.json`, the cases "missing file", "outside the folder" and "directory named like a module"; its recorder | a beginner reads no "[Errno 2]"; the hint stands in the terminal |
| `test_net3_telegram_ports`, the methods `test_filters` and `test_dialogue_steps_memory_and_database`: the order of the messages is asked for strictly inside a chat, between chats only that every message came, once | `tests/g2_programs/test_net3_telegram_ports.yus` | a bot answers sixteen chats at once since this night; which of two chats is answered first was never promised |
| `test_net6_workflow`: a note sent to `/notes` answers 303 with the address `/`, and the note is looked for on that page; before, 200 with the page itself | `tests/g2_programs/test_net6_workflow.yus` | the template notes was changed so that a reload of the page does not keep a note twice |
| A decimal number that no number can hold is "invalid numeric literal" and no more an infinity that the machine refuses | `test_native_numeric` | the row about too many digits above |

`test_templates.TemplateTests.test_telegram_template_conversation_on_the_simulator` is recorded for a bot that answers 16 chats at once (`devtools/record_net.py --chats`): the replay asks for the recorded order inside of every chat and lets different chats and the question for news come as they come. Two messages of one chat that changed their places are red (`test_native_manifest_net`). The session of `test_miniapp...test_bot_opens_the_mini_app_and_counts_users` is the one of before; the five recordings of `test_secrets_module` too (their program has not changed).

## The name YumiScript (29 December, branch `dev/1.0-yumi`, from d0ff112e)

The language got its name before the first publication. The rule for the recordings: nothing may change but the name. No limit and no threshold of a test was changed.

How it was done, and how it can be checked again:

1. One table of names (`devtools/rename_language.py`) changed the tree and the recordings: Mantos is YumiScript, `.mnts` `.yus`, `mantosc` `yumic`, `MANTOS_` `YUMI_`, `mpm` `ypm`, `.mbc` `.ybc`, `mhp-` `yhp-`, `.mpkg` `.ypkg`, `MEP` `YEP`.
2. What was red on these translated recordings was taken again from tests that pass, and so were the recordings that take only minutes. What was green on them stayed as the table made it: it is the old recording, and the programs with the new name answer it.
3. `rename_language.py compare d0ff112e` puts the new names into the old recordings and compares: 282 of 528 files are the same to the byte. `rename_kinds.py OLDTREE` takes the others apart. It works out by itself which sum a text or a file of the tree has with the new names, so a sum that only the name explains is no difference. What is left is listed here.
4. The families `analyzer`, `frontend`, `std`, `vm` and `selfhost`, and what looked like an old change in `vmruns`, were taken again on the OLD tree on the same day, so that an old change is not taken for one of the name.

| What differs, and is not the name itself | Where | Why |
|---|---|---|
| Sums and sizes of what the compiler and the tools make: programs, `.ybc` files, archives, the wheel, lock files, folders of releases | `progruns`, `cliruns`, `native`, `tools`, `snippets/ypm`, `registry_https`, `release_repro`, `build_tools`, `same_outputs` | the names stand in these files; the replay asks the program for these bytes |
| Signs at the head of files: `MANTOSBC` is `YUMISCBC`, `MANTOSBUNDLE` is `YUMISCBUNDLE` | `.ybc`, bundles, `oracle_methods/vm`, `native_runtime` | eight and twelve letters, as before |
| Columns and numbers of letters: "main.yus:1:51" was 1:52; frames of tables, `Content-Length`, lengths of sources | `analyzer_oracle`, `frontend_oracle`, `reference_runs` r0261, `test_cli_yumiscript`, network recordings | `.yus` is a letter shorter than `.mnts`, `yumiscript` four longer than `mantos` |
| Order of names in listings and archives | `tools`, `native`, `std`, `selfhost_oracle`, `release_repro` | the lists are sorted, and `y` does not stand where `m` stood |
| Programs that are made by breaking the text of others at places counted in letters | `frontend_oracle` "generated", `oracle_methods/frontend` "malformed", `oracle_methods/std` | the same start number breaks a text of another length at another place |
| Letters and code points of the word itself (`["M", "a", "n", ...]`, `[77, 97, 110, ...]`) | `vmruns/std_yumiscript`, `oracle_methods/std` | the name was material of a test. Of the 24 runs of `vmruns` with another sum the old tool gives in 8 the new output when the names in it are changed; the other 16 take the word apart, which no table can translate |
| "expected a relative .yus path", was "a relative .mnts (or legacy .mantos) path" | `analyzer_oracle`, `independent_frontend`, `snippets/release`, `test_vm_yumiscript_imports` | there is one ending now. The second one was for programs from before the first version, and none was ever published. The tests of `test_source_extension` ask now that another ending is refused, and their names say so; `equiv`, `reference_only` and the names of six recordings follow |
| The first line of `yumiscript help` | `test_cli_yumiscript` s0018 | with the longer name the old line did not fit 80 letters |
| `selfhost/cli/oldname.yus`, one more file of the tools | `test_build_yumiscript_g3c`, `oracle_methods/frontend`, `selfhost_oracle` | the command `migrate-name` changes a project with the old name |
| The rule for a script that renamed the endings long ago is gone, with the script | `toolchain_zones` | `rename_language.py` stands in its place |
| The time of the day, ports, keys made for a run, names of temporary folders, the kernel in `yumiscript doctor`, objects of a `.git` folder | `tools/test_cicheck*`, `test_native_kdf`, `cli_oracle`, network recordings | they differ at every recording |
| `relrepo`, `cwd`, `mask_port`, `literal_sends`; `LANG` and `PYTHONIOENCODING` of the computer that records | `progruns`, `vmruns`, `snippets`, `net` | fields that the recorders write today and did not write when the old recording was taken |
| 13 programs in the place of 6 | `vmruns/std_yumiscript` "regex and validation" | an old change. Taken on the old tree on the same day it has 13 programs too, and all 13 are, with the new names, the new ones to the byte; the same for "logging format" |
| `remove`, `remove_tree`, `bit_and`, `bit_or`, `bit_xor`, `bit_not`, `shift_left`, `shift_right` in the list of known names | `oracle_methods/analyzer` | an old change: taken on the old tree on the same day the list has them too |
| The colours of a warning in the template `miniapp` | `net/test_miniapp`, the bot that opens the application | an old change of the night before (contrast): that session was the one from before it |
| The sum and the lengths of `selfhost/helpers/yhp_tlsd.yus` | `oracle_methods/frontend`, `selfhost_oracle`, `test_build_yumiscript_g3c`, `progruns/r2` of the analyzer | a repair, not the name: a key with a passphrase is known by its own header and no more by the words of openssl, which are others when an empty passphrase opens it by chance. `apps/test_https` holds two such keys; the helper before the repair called both "not a readable PEM private key" |
| The sum of the small archive | the tests of the release tools, `test_the_archive_does_not_ask_zlib` | its folder is called `yumiscript/`; with the folder called `mantos/` the tool of today writes the old sum |
| Another sum in session s0001 | `tools/test_native_digest` | the sum of a file that holds the name; the compiler of the reference writes the same bytes |
| The signed package that the kits for Windows and Mac check | `platform/kit_common/new_tool.yus` | the name stands in what is signed ("yumiscript-ypm-signature-v1"), so a signature under the old name is refused, as it must be. The example is signed anew with a key that was made for it and thrown away |

`test_miniapp` "input limits" answers `Retry-After: 59` or `60`, as the second falls: its session is one in which the replay gives the recorded second.

## How things are compared

* How deep a runaway recursion comes ("called at ... (524285 times)") depends on the length of the environment: a count of a thousand and more is masked by the recorders and the replays.
* `yumiscript check` tells E22x, W40x and W50x, the reference does not: the replay leaves these lines out, as `tests/test_ypm_commands.py` does.
* `test_tools_native_v3`: `getrandom` at the start of a program (the keys of maps, security report of 1.0), as `tests/test_native_v3.py`. `test_tuples_port`: `(1, x)`, a text in a tuple has no quotes.

## The second issue of 1.0.0 (31 December 2026)

The first files of 1.0.0 were replaced by these before anybody was asked to use them (see the release notes). What was taken again against the first issue:

* **Recordings that depend on the tree:** hashes, sizes, lists of files, line numbers, names of temporary folders, objects of git in copied repositories. No answer of a program changed by that.
* **`std_reference.json`:** `std.coro.nudge` is new in the runtime; the snapshot says that the Rust machine does not have it.
* **Sessions of the network** (`net/test_miniapp`, `test_platform`, `test_practical`, `test_templates`): the pages of the templates are written with parts in braces and got new rules of style. The first
  byte that differs is each time a rule of the page's own style sheet (`.table[data-sort] thead`) or the hash of that sheet in the header `Content-Security-Policy`. Requests, codes of answers, cookies and
  the data are what the same Python tests demand.

* **`frontend_oracle.json`:** 5 of 500 sources made by chance (11, 143, 167, 175, 471) are refused with another first error. `hrow {}` and values in brackets over lines are read further than before
  (parts in braces and lists by loops, YEP-0035 and 0036), so the error is met later. None of them is accepted now, and none that was accepted is refused; the reference and the compiler say the same.
* **`snippets/wheel_oracle.json`:** the wheel has one file more, `yumiscript_core/partnames.py`.

| Test | What changed | Why |
|---|---|---|
| `apps/test_ref_chat` (300 clients) | the client of the test looks at the frames that came in one read with the answer 101 | the last client had its greeting unread in its own buffer (994 bytes); the server had sent it. What is demanded is the same |
| `apps/test_ref_miniapp_browser` (a session that ends) | the session lasts 2 seconds and not 1, the test waits 3.6 and not 2.6 | the end is a whole second: a session of 1 second made at x.98 was over before the page repeated its request |
| `apps/test_accounts`, `test_visual`, `test_check_places`, `test_hardening`, `test_std_yumiscript`, `tests/docs/test_doc_blocks.py`, `test_build_yumiscript` | new modules in the lists, names of functions of the runtime, a wait for a picture that is drawn in place of a fixed 700 ms | the runtime and the library have grown; the reasons stand beside the lines |

No limit of time was raised to make a test pass, no test was taken away.

A fault that the comparison with the first issue found: `print(log, add("a"))`, where `add` does `log = log + [x]`, showed the list as it was after the call, because a saving of copies took such an
assignment for harmless. Repaired; `tests/test_beside_calls.py` makes such programs by chance and holds them to the machine.
