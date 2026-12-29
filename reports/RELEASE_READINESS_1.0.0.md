# YumiScript 1.0.0 — release readiness

Date: 2026-12-29. Version: 1.0.0, stable: from here a program that runs keeps running with every 1.x (`docs/COMPATIBILITY_1_0.md`).
Branch `dev/1.0-yumi` of the private repository. Seed of the compiler: `131abe72f12bfdb5`. The rows down to "The night of 29 December" were measured while the language was still called Mantos; what was measured under its name YumiScript has a part of its own.

## Verdict

**Ready to be published by the owner.** Every check that can be made without real services and without other people is green on the last commit or on the same bytes. What was not checked stands below; it is not small: real Telegram, payments, AI services and logins, people who begin, an audit from outside.

## The runs, in order

| Run | Commit | Result |
|---|---|---|
| 1.0.0-rc.1 (25 December) | `5c7654e0` | rejected: a login guard of several processes counted wrongly |
| 1.0.0-rc.2 (25 December): 339 modules, 238 programs, the isolated run, two hours of load | `6911ebac` | no fault left in the language; the report of that candidate is kept |
| 1.0.0-rc.3 (27 December): 347 modules, 238 programs | `188291dd` | two faults in the code: a query after a killed database helper failed once, `yumiscript -c` said a hint twice; the rest were tests and old recordings |
| two hours of five programs under load | `6bee1b80` | PASS: 585,000 requests, no unexpected answer, memory stands still |
| the kits of rc.3 on real systems | `188291dd` | MacBook Air M2, macOS 27.2: 89 of 89. macOS 15.8.3 on an M1: 89 of 89. Windows Server 2025: 75 of 75 |
| 1.0.0: recordings; 238 programs | `7d4fe79e` | no answer changed against rc.3; 235 green in one run, three too slow under load, green alone |
| 1.0.0, first recording: 345 modules | `7d4fe79e` | 342 green; `test_a64_breadth` and `test_sqlite_library` were faults of the tests, repaired; `test_telegram` too slow under load, green alone |
| a real ARM64 processor under Linux | the same | **no program started**: the table of the heap ended at addresses of 2^47. Repaired, 1.0.0 recorded again |
| 1.0.0, second recording (seed `1c7e9388`): 366 modules, 238 programs, the isolated run | `439db714` | green after repairs of tests, tables and recordings |
| two hours of load on it | `fd3f7d53` | **FAIL**: the living memory of the site went up by 7 MiB after half an hour and stayed: the runtime kept the address of the last large text (repaired) |
| 1.0.0, third recording (seed `006909e0`): 366 modules, 238 programs, the isolated run, two hours of load | `6850995f` | all green, 570,000 requests; the samples of the chat led to a second fault: an address behind the end of a large object counted as a reference to it, and memory grew with the connections (6.6 to 14.7 MiB with 120 people; 6.5 to 6.9 after the repair) |
| 1.0.0, fourth recording (seed `e0c58264`): 366 modules on another computer (2 cores, Ubuntu 24.04, OpenSSL 3.0.13) | `9746abde` | 351 green; the server of the project was away for nine hours. Faults found: signatures of packages did not work with OpenSSL 3.0 and on Windows, licence texts were missing in the archives (both repaired); the other causes are below |
| 366 modules again on the server of the project | `6b0b78ff` | 362 green at once; two held tables that did not count a new test (written again), two were too slow or too early beside other work; all four green when repeated |
| 365 modules on the public copy as a git repository | `ea43ab3d` | 364 green at once; `docs/test_doc_blocks` looked for two files that are not public, repaired in `6e29f59c` and green on the public copy |
| the 238 programs | `812f1331` and after | all green but three that are the isolated run itself (it stands in its own line) |
| the public copy in an empty root | `6e29f59c` | ALL CHECKS PASSED: 71 checks, 133 test programs; 123 programs need what is not there and are counted as not measured |
| two hours of load with the released files | `6b0b78ff` | PASS: 578,000 requests, no unexpected answer, memory stands still (site 14.4 to 14.5 MiB, chat 3.8 to 3.8) |
| release files | last commit | built twice and on two computers, byte for byte the same; nothing private in them; the wheel of the public copy is the released one |
| the kits on real systems (programs of `26cb385b`, the same bytes as in the release) | | Windows Server 2025: 88 of 88. macOS 15.8.3 on an M1: 102 of 102. Ubuntu 22.04 and 24.04: 36 of 36. ARM64 Linux: 17 of 17. Android 14 and 15 (emulator): 11 of 11. Android 11 with an old browser part: says what to do. Safari on macOS and in the simulator of an iPhone 16 Pro: no failure. In the night of 29 December one build of WebKit (26.6 of Playwright, Linux) closed the page of the template `landing`: letters that came in with a blur over moving spots. The blur of the letters is gone and the page opens there; the real Safari showed no failure with the new archives |
| https on real Windows and macOS | the same | ordinary sites and late answers right; the site with bad certificates (badssl.com) broke many connections, also those of curl: none of its certificates was ever accepted |
| the owner's MacBook | the same | not run yet with this build when this report was written; the kit of rc.3 passed 89 of 89 there (macOS 27.2). Still so on 29 December |

## The night of 29 December

The rows above are about the seed `e0c58264`. In the night the language, the bots and the pages were tried the way a stranger does, the faults were repaired and everything was recorded again (seed `62fb8247`). What a person sees of it stands in the CHANGELOG.

| Run | Commit | Result |
|---|---|---|
| 369 modules on the server of the project | `78259be4` | 366 green. `test_short_forms` was a fault: the reference called a function "Closure" in an error where the machines say "Function"; repaired in `a5277ef7`. `test_native_manifest_net` had recordings from before a change of the pages; `test_vm_yumiscript` ran with a machine of 27 December, green with the one of this tree |
| the public copy, 368 modules | `5fc30394` | 363 green. The five others are green when repeated on the public copy of `572a45c6` or explained above: `test_short_forms` (the fault above), `test_native_manifest_net` and `test_native_manifest_tools` (old recordings), `security/test_new_in_100` (2.08 s where 2 are allowed, beside other work; green with less of it), `platform/test_win_target` (one "page fault" of Wine 9 while a program was killed; the cause is not known, green in the repetition) |
| the modules that the repairs touch, again | `a5277ef7`, `572a45c6` | all green: `test_short_forms`, `test_selfhost_analyzer`, `test_selfhost`, `test_std_yumiscript`, `test_native_manifest_tools`, `test_native_manifest_net`, `test_build_tools_yumiscript`, `test_release`, `test_release_wheel`, `test_delivery`, `test_native_diff_manifest`, `test_native_zip_deflate`, `test_stdlib`, `test_checker` |
| the 238 programs, second computer; what was red there on the server of the project | `a5277ef7`, `572a45c6` | 236 green, the two others are the isolated run itself. Five were red at first because their recordings or expectations were older than changes of this night made on purpose (a missing file in plain words, sixteen chats at once, 303 after a note, the seed, the functions of bits); each is named in REFERENCE_CHANGES or in its commit. Two are red on the second computer and green on the server: the bytes of a file of SQLite, the buffers of the kernel |
| the public copy in an empty root | `572a45c6` | ALL CHECKS PASSED: 71 checks, 133 test programs; 123 programs need what is not there and are counted as not measured. The run before it, on `5fc30394` with `a5277ef7`, had four red programs: the old recordings named above |
| two hours of load with the released files | seed `62fb8247` | PASS: 584,000 answers, no unexpected one. Memory stands still in five of six programs (site 14.5 to 14.6 MiB, chat 3.9 to 3.9). The bot of `booking` goes from 1.3 to 2.5 MiB, as in the runs before it; what holds it stands below, in the run of the evening |
| release files | `5fc30394`, `a5277ef7` | nine files built on two computers, every sum equal. Between the two commits only the wheel and `YumiScript-1.0.0.zip` changed, the archives for Mac, Windows and Linux did not |
| the kits on real systems, the archives of `5fc30394` | | Windows Server 2025: 88 of 88. Ubuntu 22.04 and 24.04: 36 of 36. ARM64 Linux: 17 of 17. Android 14 and 15 (emulator): 11 of 11. Android 11: says what to do. Safari on macOS and in the simulator of an iPhone: no failure. macOS 15.8.3 on an M1: 102 of 102 (GitHub had no machine three times and gave one at the fourth). The three archives for people are the same bytes since then |
| https on real Windows and macOS, the same archives | | all passed; a server with certificates of our own: 5 of 5 on each. Some answers of badssl.com did not come and are not measured |

Not measured in this night: a service of `systemd --user` on a real system; whether the sound is heard on Android; Safari on a real iPhone; the contrast of a text over a picture or a gradient; anything with the real Telegram; people who begin.

## Under the name YumiScript

On 29 December the language got its name. The compiler, the runtime, the tools, the archives and the endings of files changed with it, so the release files are new ones and older runs do not speak for them. How the renaming was done and what else differs in the recordings: `docs/security/REFERENCE_CHANGES_1.0.0.md`.

| Run | Commit | Result |
|---|---|---|
| the recordings: 282 of 528 files are the old ones with the new names, byte for byte; the others taken apart by kind and reason | `425b6da4` | every other difference has its reason there |
| 370 modules on the server of the project | `c4dc21c4` | 366 green. The four others are green when repeated on `282d3637`: `apps/test_https` (a fault, repaired, see below), `test_native_manifest_net` (network recordings of before, taken again after this commit), `platform/test_win_target` (a pause of a program under Wine beside other work), `test_telegram` (1.47 s where 1.4 are allowed, beside other work) |
| the test programs, without the isolated run | `c4dc21c4`, `425b6da4` | all green but eight at first: seven had older recordings or a table that counts files, one cut seven letters from the name of a folder where the new name has eleven; all eight green on the later commit. `test_release_clean` was red once on `425b6da4` for a line of a new test, green on `282d3637` |
| two hours of load with the released files, first run | `bd6815aa` | **FAIL**: the median answers became slower, of `api` from 4.5 to 8.3 ms, of the bot from 6.8 to 17.4, of `chat` from 4.6 to 15.3. The full run, recordings and repetitions ran beside it, and the load of the computer rose from 11 to 20; that this is the whole cause is a guess until the second run. 581,000 answers, memory stands still in five of six programs (site 14.4 to 14.6 MiB, chat 3.8 to 3.9), the bot of `booking` goes from 1.3 to 2.5 MiB as before |
| two hours of load again, on a quieter computer | `425b6da4` | PASS: 584,000 answers, no unexpected one. The median answers became a little quicker (`api` 4.0 to 3.7 ms, the bot 5.8 to 4.5, `chat` 3.9 to 3.7), so the slowness of the first run came from what ran beside it. Memory stands still in five of six programs (site 14.6 to 14.7 MiB). The bot of `booking` goes from 1.3 to 2.5 MiB: `std.telegram` remembers the numbers of the last 20,000 to 40,000 messages, so that none is answered twice, and the pace of up to 10,000 chats; older ones are let go. 356,000 questions for news without a message left the memory of the same bot at 6 MiB |
| the public copy, 369 modules | `425b6da4` | 366 green. `apps/test_large_example` and `test_checker` were a fault of the export: a new rule took four files of the large example away; repaired in `d5c96474`, which also makes the export say it when a file is missing. `apps/test_sqlite_library`: the test wrote to a program that had ended; repaired in the same commit. The three are green on the copy of the later commit |
| the public copy in an empty root | `4ffa046d` | ALL CHECKS PASSED |
| release files | `425b6da4`, `282d3637` | nine files built on two computers: the eight without the source archive have equal sums; the source archive differs by one line of a test between the two commits |
| the kits on real systems, the archives of `282d3637` | | Windows Server 2025: 88 of 88 (87 of 88 before: the kit held a signed example made under the old name). Ubuntu 22.04 and 24.04: 36 of 36. ARM64 Linux: 17 of 17. Android 14 and 15 (emulator): 11 of 11. Android 11: says what to do. The Mac kit on macOS 15.8.3 (Apple M1): 102 of 102; https on macOS 26 with these archives and on macOS 15 with the archives of `bd6815aa`: all passed; Safari on macOS and in the simulator of an iPhone 16 Pro: no failure. NOT MEASURED: the Mac kit on macOS 26 (GitHub had no machine), the owner's MacBook under this name. |
| https on a real Windows, the same archives | | all passed |

Repaired on the way: `yhp-tlsd` called a key with a passphrase "not a readable PEM private key" when an empty passphrase happened to open its envelope; such a key was never accepted.

## Faults that the last week found, all repaired

| Fault | In 0.6.0 to 0.6.2? (none of them was published) |
|---|---|
| A row of more than 64 KB in SQLite could be written and not read, and could break the connection (SEC-41) | yes |
| A site in several processes with two login guards: one forgot the failures of the other (SEC-40) | yes |
| A program that `yumiscript run` had built could be read by every user of the computer (SEC-42) | yes |
| On Windows a program was looked for by its name also on the current drive (SEC-43) | no, those versions build nothing for Windows |
| A bot with more than 4 MB of waiting messages asked for the same ones for ever | yes |
| `sum` of floats lost what additions round away; chains of `+` took the cube of their length to build | yes |
| The runtime kept large objects alive: an address in a global after its use; an address behind the end of an object | not looked at |
| A function of a green thread that ended without `coro.exit` crashed the program (internal module) | not looked at |
| A bot rewrote its table of seen updates for every message after 20,000 of them | not looked at |
| A file that held the boundary of its own upload in the middle of a line was refused | not looked at |
| `ypm sign` and `ypm verify` failed with OpenSSL 3.0 (Ubuntu 24.04) and on Windows; a good signature was refused, never a bad one accepted | not looked at |
| The wheel lacked the text of the Apache licence, the archives NOTICE and AUTHORS | not looked at |

No time limit was raised, no test was removed or skipped to be green. Every changed expectation with its cause: `docs/security/REFERENCE_CHANGES_1.0.0.md`.

## The three goals

| Goal | Before (0.6.2 or 24 December) | Now | Beside |
|---|---|---|---|
| Learned more easily than Python | — | **not proven**: nobody outside the project has tried it. Of 50 new beginner mistakes 40 of 49 get good advice before the start (24 December: 10 of 48). Closed sets of the night of 29 December, before and after rules made from other lines: habits of Python and JavaScript 22 and 28 of 38, of Excel and Scratch 1 and 27 of 28; one author wrote the mistakes, the rules and the judgement, so these are no numbers for other people | the test with people is ready |
| Written shorter than Python | — | 31 pairs of programs: 11.7 lines and 123 tokens on average | Python: 18.4 lines, 144 tokens |
| One language for the work of several | Linux only | sites, bots, databases, windows, games, Android packages, Windows, macOS, Linux from one source | what is missing: `docs/FEATURES_VS_RU.md` |
| Speed of built programs | — | 30 tasks: at most 3.0 times the time of g++ -O2 | as fast as Python 3.13 in the worst, 70 times faster in the best |
| Speed of `yumiscript run`, a million turns | 0.36 s | 0.011 s | Python 0.07 to 0.1 s |

## Not verified

- Red on the second computer and not faults of the programs: `test_sqlite_library` (a race of the test), `test_win_target` (one path with Wine 9), `test_native_diff_manifest` (the version of SQLite in the file), `test_native_sse_hub` and one recording of `test_native_manifest_net` (the buffers of the kernel), `test_native_kdf` (load, green alone). Tests that need tools of the old server were skipped there; they were green on `6850995f`.
- Packages cannot be signed on Windows (the secret key would have to lie in a file); they are verified there.
- On a new emulator of Android 14 the application was lost from the screen in 3 of 60 starts, about a minute after the first one. Android ended it: Google Play services changed their own modules and restarted ("Module config changed, forcing restart"), and Android then ends every application that holds one of their content providers, here that of the fonts, which the WebView holds (`ApplicationExitInfo` 12, DEPENDENCY DIED). Nothing in the program fell. A phone can do the same when Play services renew themselves; the program is then closed and has to be opened again. The check writes such an end down with the words of Android and begins its list again; every other loss is a failure.
- Under the name YumiScript: the two hours of load on a quiet computer (open); the Mac kit on macOS 26; the MacBook of the owner.
- People who begin; Windows 10 and 11 of people, a window of a program on Windows, SmartScreen and antivirus programs; an Android phone (only the emulator of Android 14 and 15, 11 of 11).
- Real AI services, a real Telegram bot, real mail; weeks of work.
- The rights of the built file of `yumiscript run` were tested by its author only.
- Internal audit only.

## Known and left

- `test_vscode_real` needs a real editor and is NOT MEASURED without one. With one it is red, under the old name too: it looks for `sort` in the list of suggestions, and that stands below the twelve lines that the editor shows. The faults are the test's; with a copy that does not ask for `sort` both of its tests pass.
- The start of a small program with `yumiscript run`: 0.01 s on Linux, 0.04 to 0.2 s on macOS, 0.09 s on Windows.
- SQLite row by row is 4 times slower than in Python. Limits: `KNOWN_LIMITATIONS.md`.

## Needs the owner

1. Publication in `umakhanov/YumiScript`, the signed tag and the signature of `SHA256SUMS`: by hand, `texts/UPLOAD_GUIDE_MACOS_RU.md` of the delivery.
2. Merge into the private `main` and the private tag: not done, needs the owner's word.
