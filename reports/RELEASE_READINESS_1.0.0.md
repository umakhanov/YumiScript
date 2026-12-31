# YumiScript 1.0.0 — release readiness

Date: 2026-12-30. Version: 1.0.0, stable: a program that runs keeps running with every 1.x (`docs/COMPATIBILITY_1_0.md`). Branch `dev/1.2-main` of the private repository. Seed of the compiler: `028720f02a774ad4`.

These files take the place of the first ones with this number, which were on the page of the releases for less than two days. This report is about the new files only.

## Verdict

**Ready to be published by the owner.** Every check that can be made without real services and without other people is green on the last commit or on the same programs. What was not checked stands below; it is not small.

## The runs, in order

| Run | Commit | Result |
|---|---|---|
| 376 modules, first half of the work (bots, sites, 3D, databases, API, speed) | `4b3d1e93` | 367 green. Five were too slow beside other work and are green alone; `docs/test_doc_blocks` was a fault of a page, repaired; `apps/test_webapp_e2e` fails on one core with the first files too; two had older recordings |
| review of security of what is new | `ac4d33ac` | seven findings, SEC-57 to SEC-62 and one advice, repaired, each with a test. SEC-57 is in the first files of 1.0.0 too: see the release notes |
| 376 modules, second | `093735ec` | 374 green. `security/test_new_in_100` measures how time grows (3.2 where 3 are allowed, beside other work), green alone; `test_native_manifest_net` had one older session of the Telegram simulator |
| the simpler language: recordings | `0578a306`, `931e7180`, `363b62a6` | what differs has its reason in `docs/security/REFERENCE_CHANGES_1.0.0.md`. The recorder found tables of the parser that stood below their use; moved, no program was touched by it |
| 383 modules | `931e7180` | 378 green at once. `test_native_manifest_tools` and `test_native_manifest_net` had two recordings from before a change made on purpose (`--phone` in the usage of `dev`, the style of the panel), taken again and green. `test_only_yumiscript` found a file for git among the example sites, taken away, green. `test_long_programs` (how time grows) and `apps/test_notices` (a notice in the browser) fell beside other work; the first is green three times of three alone, the second fell once more beside one other module and is green three times of three alone |
| the test programs | `0578a306`, `363b62a6` | 14 were red on the first commit: 12 had recordings or tables from before the last changes, `test_net3_telegram_ports` was too slow beside other work, the wheel had a file that its list did not name. All green on `87309db2` and `58dd7ebf` |
| the public copy in an empty root | `87309db2` | ALL CHECKS PASSED |
| two hours of load with the release files, beside light work | `87309db2` | PASS: 586,000 answers, no unexpected one. Memory in use stands still in five of six programs (site 16.0 to 15.2 MiB, chat 3.9 to 3.9); the bot of `booking` goes from 1.5 to 2.6 MiB, because `std.telegram` remembers the numbers of the last messages. The median answers became a little slower (site 1.6 to 2.0 ms, `api` 2.7 to 3.1), and so did the computer itself (7.8 to 8.7) |
| release files | `58dd7ebf` and the last commit | twelve files built twice, byte for byte the same; the seed is the compiler of the tree; nothing private in them |
| the kits on real systems | programs of `87309db2`, the same compiler | Windows Server 2025: 88 of 88. macOS 26 on an Apple processor: 102 of 102. Ubuntu 22.04 and 24.04: 36 of 36 on each. ARM64 Linux: 17 of 17. Android 14 and 15 (emulator): 11 of 11 on each; whether the sound is heard cannot be measured there. Android 11: says what to do. https on Windows and macOS 26: all passed. Safari and macOS 15 are **not measured** with these files: GitHub had no such machine free in three tries. With the first files Safari on macOS and in the simulator of an iPhone 16 Pro showed no failure and macOS 15.8 passed 102 of 102 |

No limit of time was raised, no test was removed or skipped to be green.

## The simpler language

| Question | Measured | What it does not say |
|---|---|---|
| 100 small tasks beside Python (`docs/TASKS_100.md`) | all: 296 lines and 9,513 signs, Python 501 and 12,071; without the sites 249 and 8,504, Python 382 and 9,444. YumiScript has fewer signs in 59 tasks, Python in 36. Counted in words and signs of the grammar: 3,368 against 3,143, more in YumiScript | both versions of every task are written by the authors |
| Notions for 35 topics | YumiScript 54, Python 77; easier in 18, equal in 12, harder in 5 | the counting is ours |
| A site in seven days | the course and the kit for the trial are ready | **not proven: no beginner has gone through it** |

## Not verified

- People who begin; an audit from outside; real Telegram, payments, AI services, mail and logins; weeks of work.
- The MacBook of the owner with these files.
- Windows 10 and 11 of people, SmartScreen and antivirus programs; an Android phone and an iPhone (only emulator and simulator).
- Packages cannot be signed on Windows; they are verified there.

## Known and left

- SQLite with many small questions takes about a third longer than Python; inserts one by one four times as long. `KNOWN_LIMITATIONS.md`.
- `gap` of a `region` does nothing by itself, and a headline with flowing colours and a tight line loses the feet of its letters. Both were seen on the pictures of the example sites; the examples are right, the library follows in 1.0.1.
- `icon(fill = …)` draws nothing, the first two dates of a narrow chart can touch.
- What cannot be done inside of 1.x stands in `docs/PROPOSALS_2_0.md`.

## Needs the owner

1. Publication in `umakhanov/YumiScript`: the old release and its tag away, the new files, the signed tag, the signature of `SHA256SUMS`.
2. Merge into the private `main`: not done, needs the owner's word.
