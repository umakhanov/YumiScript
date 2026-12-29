# Стадия I — кроссплатформенность

Записи участников этой стадии (зона: рабочие заметки проекта, раздел 3). Общие файлы (CHANGELOG, DEVELOPMENT_STATUS, HANDOFF, KNOWN_LIMITATIONS) интегратор обновляет при слиянии из этого файла.

## Занятые задачи
| Задача | Владелец | Ветка | Дата | Статус |
|---|---|---|---|---|
| Матрица платформ, инвентаризация x86-64/Linux, оценки (docs/PLATFORMS.md) | поток стадии I | feature/i-platforms | 2026-12-06 | сделано, измерено в песочнице |
| Тесты tests/platform (пустые rootfs, Alpine/musl, aarch64 под qemu, ABI, установщик, бэкенд aarch64) | поток стадии I | feature/i-platforms | 2026-12-06 | 106 тестов проходят со strict, ни один не пропущен (36 прежних + 38 test_a64_backend + 5 test_target_switch + 8 test_macho + 6 test_wasm + 10 test_pe + 3 test_a64_breadth; 621 с) |
| Прототип AArch64 (selfhost/native/targets/aarch64) | поток стадии I | feature/i-platforms | 2026-12-06 | прототип, заменён бэкендом (строка ниже) |
| Бэкенд Linux AArch64 для профиля v3 (codegen_a64.yus, main_a64.yus) | поток стадии I | feature/i-platforms | 2026-12-06 | **PARTIAL**: работает под qemu-aarch64, на железе не запускался; v1/v2 отклоняются |
| platform/install.sh, verify_sums.py, workflow platform-matrix.yml | поток стадии I | feature/i-platforms | 2026-12-06 | установщик проверен на Linux; workflow НЕ запускался |
| `yumic build --target=x86_64-linux\|aarch64-linux` (driver.yus, yumic.yus; разрешено координатором на один проход) | поток стадии I | feature/i-platforms | 2026-12-06 | сделано: цель по умолчанию побайтно совпадает с прежним выводом (324 сборки), `tests/platform/test_target_switch.py` |
| macOS arm64: писатель Mach-O + самоподпись (selfhost/native/targets/macho) | поток стадии I | feature/i-platforms | 2026-12-06 | **PARTIAL/BLOCKED**: структура проверена (читатель на Python, llvm-objdump/otool, сравнение с ld64.lld); исполнение на macOS не проверено, поддержка macOS НЕ заявляется |

| Windows x86-64: писатель PE32+ (selfhost/native/targets/pe), запуск под Wine, сценарий для владельца Windows | поток стадии I | feature/i-platforms | 2026-12-06 | **PARTIAL/BLOCKED**: структура проверена независимым читателем и llvm-readobj/objdump, обе демо-программы ЗАПУЩЕНЫ под Wine 9.0 (код 42, текст hello), сборка lld-link ведёт себя так же; на Windows не запускалось, поддержка Windows НЕ заявляется; `verify_pe_on_windows.ps1` не исполнялся (PowerShell нет) |
| Ширина AArch64: корпус 375 файлов, наборы стадии G против `--target=aarch64-linux`, эмулированная скорость | поток стадии I | feature/i-platforms | 2026-12-06 | сделано: 317 совпадений, 0 расхождений; 549 тестов G, 459 проходят, 90 не проходят (75 профили v1/v2, 15 по построению стенда; ни одной ошибки кодогенерации); медиана замедления под qemu 4,1 |

## Журнал
- 2026-12-06: qemu-user 8.2.2 получен из архива Ubuntu (apt с частным каталогом состояния, без установки в систему); корневые ФС Alpine 3.25.0 x86_64/aarch64 с python3 3.14.10; binfmt_misc в пользовательском пространстве имён (`platform/rootfs_run.sh`).
- Доказано: статический ELF компилятора-семени и его вывод работают в пустом корне, в busybox, в Alpine/musl, под qemu-x86_64; компилятор в пустом корне собирает побайтно тот же файл. Python-эталон: 3.11-3.13 (glibc), 3.14.10 (musl x86-64 и aarch64 под qemu).
- Прототип AArch64: кодировщик на YumiScript совпадает с LLVM на 44 последовательностях; три демо-программы исполнены под qemu-aarch64; генератор, собранный семенем в нативный ELF, пишет те же файлы, что и эталон.
- Измерено: у aarch64 другое смещение st_mode (16 вместо 24) и значение O_NOFOLLOW; 0x20000 из O_TEMP на aarch64 следует по symlink.

- 2026-12-06 (второй проход): бэкенд AArch64 для профиля v3. `selfhost/native/targets/aarch64/codegen_a64.yus` (кодогенератор по тому же IR, что и `codegen.yus`, которого я не трогал), `main_a64.yus` (драйвер: импортирует `driver.yus`, вызывает `codegen_a64.generate`), ассемблер `a64.yus` расширен (64-битные константы, флаги, логические непосредственные, FP, tbz, адреса меток; 104 последовательности сверены с LLVM побайтно). Системные вызовы рантайма (x86-64) переводятся при генерации кода: перенумерация, open/stat/poll/dup2/fork/rename/mkdir/rmdir/unlink/readlink/chmod, `struct stat`, флаги `O_*`; число без перевода отклоняется при компиляции.
- Измерено под qemu-aarch64 8.2.2 (ядро хоста 6.18, не AArch64): 63 программы examples/native, 7 новых программ (целые/большие, строки, коллекции, замыкания, исключения, числа/FP, GC; GC при `YUMI_GC_STRESS=3`), файлы/каталоги/stdin/cli/exit/log, процессы (fork/exec/pipe/kill/wait/poll, `die_with_parent`), сокеты и `net.poll`, `signalfd`, `time`, `crypto`; компилятор YumiScript, собранный для AArch64 и запущенный под qemu, строит побайтно такие же x86-64 файлы, в том числе самого себя (10 с под qemu); генератор AArch64, собранный для AArch64, пишет тот же файл, что и его x86-64 сборка.
- Не покрыто: настоящее железо/ядро AArch64, потоки, SQLite/TLS-помощники, v1/v2, производительность, наборы G `tests/test_native_*.py` на AArch64, автоматическая повторная генерация с длинными переходами (проверен только принудительный `--far-branches`).

- 2026-12-06 (третий проход): (1) `yumic build --target=x86_64-linux|aarch64-linux`: `driver.build` читает опцию `target` и вызывает `codegen_a64.generate` только для aarch64-linux (импорт `codegen_a64` добавлен в `driver.yus`; стоимость импорта: компилятор вырос с 2 017 521 до 2 190 737 байт (+8,6 %), потому что `codegen_a64` входит в него целиком; генерация x86-64 от него не зависит). Другая цель отклоняется (код выхода 2), aarch64 с профилем не v3 отклоняется (код 1). Цель по умолчанию доказана побайтно: 9 программ x 3 профиля, включая отказы, совпадают с выводом компилятора, собранного до правки; компилятор с переключателем является неподвижной точкой (s1 = s2 = s3). `yumic-a64` работает как раньше; `--target=aarch64-linux` даёт те же байты, что `yumic-a64` (7 программ), и программы запускаются под qemu. (2) Mach-O arm64: `selfhost/native/targets/macho/{macho,macho_main}.yus` (заголовок, __PAGEZERO/__TEXT/__LINKEDIT, LC_UNIXTHREAD без dyld, LC_BUILD_VERSION, LC_CODE_SIGNATURE с самоподписью SHA-256 по страницам 4 КиБ, вычисленной на YumiScript), демо exit42 и hello на BSD-вызовах macOS (`svc #0x80`, номер в x16), `platform/verify_macho_on_mac.sh` для владельца Mac. Ни один файл не запускался на macOS. (3) Заметки по Windows x86-64 и WebAssembly: docs/PLATFORMS.md, раздел 6; писатель модулей WebAssembly (`selfhost/native/targets/wasm`, прототип, не цель компилятора): движок node 22 проверяет модули, `node:wasi` печатает привет и возвращает код 7 (6 тестов). (4) Итог: `tests/platform` 93 теста OK, 0 пропусков; `native_bootstrap.py --quick`: все проверки, кроме одной, пройдены, сбой описан в запросе 14.

## Известные ограничения
- macOS и Windows: ничего не запускалось (нет эмулятора); только кросс-компиляция Go-помощника. Для macOS arm64 есть писатель Mach-O, проверенный только по структуре. Не поддерживаются.
- aarch64: `yumic build --target=aarch64-linux` (профиль v3, PARTIAL, проверен только под qemu-user); `yumic-a64` остаётся отдельной программой с теми же байтами. Rust-VM и SQLite-помощник для aarch64 не собраны. На aarch64-железе или ядре ничего не запускалось.
- .github/workflows/platform-matrix.yml только разобран как YAML; на GitHub не запускался.
- Python 3.10 (минимум по pyproject) здесь не измерялся.

## Запросы к интегратору / стадии G (вне зоны I)
1. tests/test_bytecode.py падает на CPython 3.14.10 (текст ошибки unhashable, путь байткода): yumiscript_core/runtime.py `_legacy_text`.
2. .github/workflows/test.yml: имя wheel 0.4.3 при VERSION 0.5.0 (release.py отклонит).
3. scripts/ci_check.py: добавить tests/platform в PROFILE_TESTS["i"] (сейчас test_platform, test_delivery, test_release).
4. Для второй цели нужно от G: разделить codegen.yus на независимую от цели часть и часть цели; вынести в rt/ именованные константы и обёртки ОС (87 вызовов sys(...) с числами). Подробности и оценки: docs/PLATFORMS.md, разделы 2, 3.
5. Rust-VM, собранная здесь, динамическая glibc (GLIBC_2.34): для независимости от дистрибутива нужна статическая (musl) сборка.

## Запросы к интегратору / стадии G (добавлено вторым проходом)
6. (ВЫПОЛНЕНО в третьем проходе, см. журнал) `driver.yus` / `yumic.yus`: переключатель цели (`--target=x86_64|aarch64`), чтобы `yumic build --target=aarch64` вызывал `codegen_a64.generate` (сейчас `main_a64.yus` копирует 20 строк `driver.build`; `driver.visit` и `driver.loaded` используются как есть, поэтому один процесс = одна компиляция). Затем `scripts/native_bootstrap.py` может проверять и aarch64-цель.
7. `rt/*.yus`: слой констант и обёрток ОС (`SYS_OPEN`, `O_NOFOLLOW`, смещение `st_mode`, `sys_stat(path, buf)`, ...) вместо чисел x86-64 в 143 местах. Пока бэкенд AArch64 переводит их сам (`DIRECT` и `emit_syscall` в `codegen_a64.yus`); при изменении рантайма тест `test_every_system_call_number_of_the_runtime_has_a_translation` покажет, какого номера не хватает. Новые системные вызовы в `rt/` надо сообщать стадии I или сразу добавлять строку в таблицу.
8. `scripts/ci_check.py`: `PROFILE_TESTS["i"]` должен включать `tests/platform` (пункт 3 выше остаётся); `test_a64_backend.py` требует `bootstrap/yumic-seed` и qemu-aarch64-static (`platform/fetch_test_tools.sh`), около 3 минут на 2 vCPU.
9. `.github/workflows/platform-matrix.yml` (интегратор): добавить шаг `python3 -m unittest tests/platform/test_a64_backend.py` для job aarch64-эмуляции; на настоящем `ubuntu-24.04-arm` тот же бэкенд нужно запустить (тест сравнивает с x86-64, которого там нет: нужен режим «сравнение с эталонными выводами» или кросс-запуск).
10. Проверка выбранной стратегии: если G перенесёт проверки деления на ноль/INT64_MIN / -1 в вызывающий код, поведение x86 (`idiv` падает) и AArch64 (`sdiv` молчит) перестанет различаться; сейчас рантайм проверяет делитель сам (проверено тестами чисел).

## Запросы к интегратору / стадии G (третий проход)
11. **Слой системных вызовов в `rt/*.yus` (G). Точный запрос.** Сейчас в 12 файлах `rt/` 138 вхождений `sys(...)` с числами x86-64 (fs 20, mem 18, net 14, poll 13, proc 41, signal 5, sys 16, num 3, hash 3, core 2, stdio 2, kdf 1; около 48 различных положительных номеров; отрицательные -1..-4 это псевдовызовы компилятора, их не трогать). Бэкенд AArch64 переводит их при генерации (`DIRECT`, `emit_syscall` в `codegen_a64.yus`), поэтому сегодня ничего менять не обязательно. Для чистого слоя нужно (всё в `rt/`, без изменения семантики x86-64):
    1. Новый файл `rt/os.yus` (первым в порядке сборки рантайма) с модульными константами цели, значения x86-64 Linux: `SYS_READ=0, SYS_WRITE=1, SYS_OPEN=2, SYS_CLOSE=3, SYS_STAT=4, SYS_FSTAT=5, SYS_LSTAT=6, SYS_POLL=7, SYS_MMAP=9, SYS_MUNMAP=11, SYS_PIPE=22, SYS_DUP2=33, SYS_FORK=57, SYS_EXECVE=59, SYS_EXIT=60, SYS_WAIT4=61, SYS_KILL=62, SYS_GETDENTS64=217, SYS_EXIT_GROUP=231, SYS_PIPE2=293, ...` (по одной константе на каждое число из `grep -o 'sys([0-9]*' rt/*.yus`), а также `O_RDONLY/O_WRONLY/O_CREAT/O_EXCL/O_TRUNC/O_APPEND/O_NONBLOCK/O_CLOEXEC/O_DIRECTORY/O_NOFOLLOW` (на aarch64 различаются x86-64 -> aarch64: `O_DIRECTORY 0x10000 -> 0x4000`, `O_NOFOLLOW 0x20000 -> 0x8000`, `O_DIRECT 0x4000 -> 0x10000`, `O_LARGEFILE 0x8000 -> 0x20000`), `STAT_MODE_OFFSET=24` (aarch64: 16), `STAT_SIZE=144` (aarch64: 128), `AT_FDCWD=-100`.
    2. Заменить в `fs.yus`, `proc.yus`, `net.yus`, `poll.yus`, `signal.yus`, `sys.yus`, `mem.yus` числа на эти имена (механическая правка; `tests/test_native_*.py` и `scripts/native_bootstrap.py --quick` доказывают побайтную неизменность x86-64: имена должны раскрываться в те же константы в IR).
    3. Для вызовов, у которых нет аналога на aarch64 (`open`, `stat`, `lstat`, `poll`, `dup2`, `fork`, `rename`, `mkdir`, `rmdir`, `unlink`, `readlink`, `chmod`, `pipe`), завести обёртки `os_open(path, flags, mode)`, `os_stat(path, buf)`, ... в `os.yus`; тогда бэкенд aarch64 перестанет перенумеровывать и переписывать `struct stat` (сейчас это отдельные подпрограммы и таблица в `codegen_a64.yus`), а `rt/` получит одно место для Mach-O/Win32 (на macOS номера и ABI другие, см. docs/PLATFORMS.md, раздел 6).
    4. До выполнения: любой новый номер `sys(N, ...)` в `rt/` либо добавляется строкой в `DIRECT` (стадия I), либо сообщается мне; страховка: `tests/platform/test_a64_backend.py::SystemLayer::test_every_system_call_number_of_the_runtime_has_a_translation` падает на числе без перевода.
12. Коллизия правок: этот проход меняет в общих файлах только `selfhost/native/driver.yus` (импорт `codegen_a64`, список `TARGETS`, ветка в `build`) и `selfhost/yumic.yus` (разбор `--target=`, usage). Если G правит эти же места, слияние должно сохранить обе ветки `build`; проверка после слияния: `python3 -m unittest tests/platform/test_target_switch.py` (57 с).
13. Для проверки на Mac: `sh platform/verify_macho_on_mac.sh` (нужен Mac на Apple Silicon, `clang` не нужен); при `RESULT: PASS (9 of 9 checks)` (в раунде 4 вместо 6 of 6) владелец может заявлять только «два демо-файла Mach-O arm64 исполняются на macOS такой-то версии», не «macOS поддерживается».
14. **`scripts/native_bootstrap.py` (integrator): one check FAILS because of the target switch, and the fix is a script outside zone I that I was not allowed to edit.** In `--quick` mode (run on this branch before the last merge, `/tmp` report not kept) the line "in a chroot holding only the compiler binary and the .yus sources ... it rebuilds itself identically" fails: the script copies `selfhost/*.yus` and `selfhost/native/*.yus` into the chroot, but `driver.yus` now imports `native/targets/aarch64/codegen_a64.yus` (and that imports `a64.yus`, `elf_a64.yus`), which are not copied. Measured by hand: the same chroot build exits 1 without the directory and exits 0, byte-identical to the host build, after `shutil.copytree(ROOT / "selfhost" / "native" / "targets", iso / "src" / "native" / "targets", dirs_exist_ok=True)` is added after the `selfhost/native/*.yus` copy loop (stage "What the compiler needs at run time", around line 238). All other 17 checks of the same run passed (s0 = s1 = s2 = s3, sha256 78430d0554ab9ab9; 48 program/profile pairs byte-identical; native_main identical). The same applies to any other tool that copies only `selfhost/native/*.yus` as the compiler's source tree: `grep -rn "native').glob\|native\" / \"\*" scripts tests` before integrating.

## Третий проход: журнал и запросы (раунд 3)
- 2026-12-06 (раунд 3): интегратор принял запрос 14 (bootstrap копирует `selfhost/native/targets`), семя пересобрано (неподвижная точка `e9b34a12b75dddc2`). Влито `integration` (af0b0ad).
- Windows: `selfhost/native/targets/pe/{pe,pe_main}.yus`; Wine 9.0 получен без root (`platform/fetch_wine.sh`: пакеты Ubuntu распакованы, три поправки: обёртка `wineserver` заменена ссылкой на `wineserver64`, `zlib1.dll` положен рядом с `user32.dll`, запуск с чистым окружением из-за падения загрузчика `free(): invalid pointer` в длинном окружении песочницы: `platform/wine_run.sh`). `tests/platform/test_pe.py`: 10 тестов, ни одного пропуска. Сценарий для владельца Windows: `powershell -ExecutionPolicy Bypass -File platform\verify_pe_on_windows.ps1`, ожидаемая последняя строка `RESULT: PASS (5 of 5 checks)`; файлы встроены в сценарий (base64, SHA-256), тест проверяет, что они актуальны (`python3 platform/make_verify_pe.py` пересоздаёт сценарий). ASLR не сделан (фиксированная база, без `.reloc`).
- AArch64: `platform/a64_corpus.py` (корпус), `platform/a64_run_suite.py` + `a64_vm_shim.py` (наборы G без изменений: компилятор подменён на `--target=aarch64-linux`, запуск под qemu через binfmt_misc во внутреннем пользовательском пространстве имён, флаги `PF`), `platform/a64_perf.py`. Подробности и числа: docs/PLATFORMS.md, раздел 6.4.
- Что нужно установить для полного прогона tests/platform: docs/PLATFORMS.md, раздел 7 (qemu-user-static, busybox-static, llvm/clang/lld, node 22, Go, Wine; без root: `platform/fetch_test_tools.sh` и `platform/fetch_wine.sh`).

## Запросы к интегратору / стадии G (третий проход, продолжение)
15. **Установка на сервере разработки (владелец):** на 16-ядерном сервере нет qemu, поэтому 58 из 74 тестов `tests/platform` пропускались. Достаточно `sh platform/fetch_test_tools.sh` (без root; около 350 МБ в `~/.cache/yumiscript-platform-tools`) и для Windows-тестов `sh platform/fetch_wine.sh` (около 110 МБ); Node 22 и `llvm`/`clang`/`lld` (apt, нужен root) для тестов Mach-O, PE и WebAssembly. Полный список с тем, какой тест чего требует: docs/PLATFORMS.md, раздел 7. `YUMI_PLATFORM_STRICT=1` в CI превращает отсутствие инструмента в сбой.
16. **G (наборы тестов):** три случая нельзя пройти под эмулятором и их стоит снабдить именованным пропуском «нужен нативный процесс», чтобы запуск против цели AArch64 был зелёным без сокрытия: `test_native_system` (`SyscallTests` через strace, `test_permission_errors` через `setuid`), `test_native_memory` (`ru_maxrss` включает qemu), `test_native_web_tier2.test_sessions_and_login_guard_under_gc_stress` (окно в одну секунду). `test_native_json.JsonEncode.test_integer_digit_limit` падает и с x86-64 (текст ошибки зависит от CPython 3.13.18): это не про AArch64, но стоит проверить ожидаемый текст.
17. **Интегратор (CI):** добавить в `.github/workflows/platform-matrix.yml` job `a64-stage-g-suites` (после `fetch_test_tools.sh`): `cd tests && python3 ../platform/a64_run_suite.py test_native_closures test_native_process test_native_runtime test_native_http` (около 8 минут на 2 vCPU; требует `native_runtime/target/release/yumiscript` или `A64_REAL_VM`).

## Четвёртый проход (раунд 4): журнал
- 2026-12-06: сессия сервера перезапускалась посреди работы; продолжено с сохранённого состояния. Влито `integration` (a33e419, коммит слияния bf5d852).
- **AArch64, цепочка инструментов (коммит 489a68c):** компилятор `yumic`, собранный для aarch64, запущен под qemu: A0 (собран x86-64 семенем) == A1 (собран A0 под qemu) == A2 байт в байт, A1 для x86-64 даёт байты x86-64-компилятора; helper `yhp-sqlite` для aarch64 собран кросс-компиляцией (`platform/build_a64_helpers.sh`) и работает под qemu через binfmt (`platform/with_binfmt.sh`). `tests/platform/test_a64_toolchain.py`: 4 теста, 64 с. Раздел 6.5 в docs/PLATFORMS.md.
- **WebAssembly:** `selfhost/native/targets/wasm/{codegen_wasm,main_wasm}.yus` компилируют программы профиля v3 вместе с рантаймом (`rt/*.yus`) в один wasm32-модуль; хосты `host/yumiscript_host.js` (node и браузер), `host/run_node.js`; страница `browser/index.html`. Весь корпус (380 файлов, `platform/wasm_corpus.py`): 293 совпадают с нативной сборкой, 27 останавливаются на документированных ограничениях хоста (файлы, процессы, сокеты, `getcwd` отвечают ENOSYS), 48 отвергнуты обоими компиляторами одинаково, различий нет. Первая версия давала неверный `int(1.5)` (перепутанные операнды `select` в преобразовании float в int): найдено дифференциальным прогоном, исправлено. Хост был в 100 раз медленнее на коде с аллокациями (рост памяти мелкими шагами, неотсортированный список свободных областей): исправлено. `tests/platform/test_wasm_backend.py`: 14 тестов (включая страницу в headless Chrome). Точный список поддержанного, ограничения и числа: docs/PLATFORMS.md, раздел 6.3. Компилятор на wasm **не** самохостится (фраза «not self-hosted on wasm» проверяется тестом).
- **macOS arm64:** `selfhost/native/targets/macho/darwin_layer.yus` (BSD-номера в `x16`, `svc #0x80`, ошибки через флаг переноса, таблицы errno и флагов), таблицы **генерируются** `platform/gen_darwin_tables.py` из двух независимых публичных источников (Go 1.12 `syscall`, Apple xnu `syscalls.master`); `sysdemo` в `macho_main.yus`; `platform/verify_macho_on_mac.sh` теперь 9 проверок. Только структура: ничего не запускалось на macOS, байты слоя равны байтам ассемблера LLVM для соответствующего текста. `tests/platform/test_darwin_layer.py`: 10 тестов. Список допущений, которые Mac должен проверить: docs/PLATFORMS.md, 6.1.1.
- **Windows:** `selfhost/native/targets/pe/{winlayer,winrt_main}.yus` (HeapAlloc/HeapFree, WriteFile/ReadFile, ExitProcess), `heapdemo.exe` и `catdemo.exe` под Wine 9.0; PowerShell-скрипт владельца теперь с четырьмя встроенными файлами и 11 проверками. Статус остаётся PARTIAL (генератора кода для этой цели нет). `tests/platform/test_pe_runtime.py`: 7 тестов.
- `platform/fetch_wine.sh`: пути `wine`/`wineserver` определяются динамически, результат записывается в `ДИР/wine/layout`, `platform/wine_run.sh` читает этот файл. **Проверено только в песочнице (Ubuntu 24.04); на Ubuntu 26.04 сервера разработки не проверялось** (у меня нет доступа к нему).
- Запросы 16 и 17 теперь даны точным текстом (ниже); `platform/a64_run_suite.py` выставляет `YUMI_EMULATED_TARGET=aarch64-linux`.

## Запросы к интегратору / стадии G (четвёртый проход)
16. **G (наборы тестов): точный текст правки, файлы G не тронуты.** Девять тестов не могут пройти под эмулятором (qemu): они смотрят на системные вызовы самого процесса (`strace`), на x86-64-код (`objdump`), на `setuid` во внутреннем пространстве имён, на `ru_maxrss` (qemu добавляет свой след: 10,23 МиБ против предела 8 МиБ, проверено 2026-12-06 одним запуском) или на окно в одну секунду. Правка добавляет им именованный пропуск при `YUMI_EMULATED_TARGET` (его выставляет только `platform/a64_run_suite.py`; обычные прогоны не затронуты). Файл с этим же текстом: `platform/requests/request16_g_tests.patch`; применить: `git apply platform/requests/request16_g_tests.patch` из корня репозитория. Проверено 2026-12-06: патч применяется к дереву этой ветки; с `YUMI_EMULATED_TARGET=aarch64-linux` все девять тестов пропускаются с причиной «needs a native process of the host architecture (the target aarch64-linux runs under an emulator)», остальные тесты тех же классов выполняются как раньше (`test_readelf_agrees_that_no_segment_is_writable_and_executable` прошёл); без переменной декоратор ничего не делает. `tests/platform/test_requests.py` следит, чтобы файл патча применялся (или уже был применён), давал компилирующиеся файлы и совпадал с этим текстом. `test_native_json.JsonEncode.test_integer_digit_limit` в правку **не** входит: он падает и на x86-64 (зависит от текста CPython), это не вопрос эмулятора.

```diff
--- a/tests/test_native_system.py
+++ b/tests/test_native_system.py
@@ -23,6 +23,10 @@
 import time
 import unittest
 
+# Set by platform/a64_run_suite.py (stage I) and by any other run that executes the compiled programs under an emulator: the target is not the host.
+EMULATED_TARGET = os.environ.get("YUMI_EMULATED_TARGET")
+needs_native_process = unittest.skipIf(EMULATED_TARGET, "needs a native process of the host architecture (the target %s runs under an emulator)" % EMULATED_TARGET)
+
 REFERENCE_HOST = sys.version_info[:2] == (3, 13)
 from pathlib import Path
 
@@ -317,6 +321,7 @@
             self.assertNotIn("Too many open files", done.stdout)
         self.assertEqual(sorted(p.name for p in directory.iterdir() if p.name.startswith("tmp")), [])
 
+    @needs_native_process
     def test_permission_errors(self):
         """EACCES / EPERM: as root the binary runs as the user `nobody` (setuid in the child), otherwise as the current user."""
         directory = Path(tempfile.mkdtemp(prefix="nsys_perm_"))
@@ -489,6 +494,7 @@
         calls = [re.match(r"([a-z_0-9]+)\(", row).group(1) for row in rows if re.match(r"[a-z_0-9]+\(", row)]
         return done, rows, calls
 
+    @needs_native_process
     def test_only_expected_system_calls_and_no_processes(self):
         directory = Path(tempfile.mkdtemp(prefix="nsys_sc_"))
         self.addCleanup(shutil.rmtree, str(directory), True)
@@ -507,6 +513,7 @@
         self.assertIn("getrandom", calls)
         self.assertFalse(any("PROT_EXEC" in r for r in rows if r.startswith("mmap(")), "no executable mapping")
 
+    @needs_native_process
     def test_failure_paths_close_what_they_open(self):
         directory = Path(tempfile.mkdtemp(prefix="nsys_sf_"))
         self.addCleanup(shutil.rmtree, str(directory), True)
--- a/tests/test_native_memory.py
+++ b/tests/test_native_memory.py
@@ -21,6 +21,10 @@
 
 from test_native_backend import EMPTY_ENV, NativeCase, ROOT, check_elf, compile_program, run_reference
 
+# Set by platform/a64_run_suite.py (stage I) and by any other run that executes the compiled programs under an emulator: the target is not the host.
+EMULATED_TARGET = os.environ.get("YUMI_EMULATED_TARGET")
+needs_native_process = unittest.skipIf(EMULATED_TARGET, "needs a native process of the host architecture (the target %s runs under an emulator)" % EMULATED_TARGET)
+
 V3 = ROOT / "examples" / "native" / "v3"
 FLAGS = ("--profile=v3",)
 # the reference prefixes run-time errors with FILE:LINE:COL: (the binary knows no source); the pattern does not eat a leading "[" or ","
@@ -918,6 +922,7 @@
         self.assertEqual((run.returncode, run.stdout), (0, "430\n"), run.stderr)
         self.assertLess(run.rss_mib - run.floor, 4.0, "peak resident set (MiB), it was 141.4 before the ownership analysis")
 
+    @needs_native_process
     def test_sieve_v3_uses_flat_memory(self):
         source = ROOT / "benchmarks" / "cross" / "sieve.yus"
         binary = self.build_file(source, "sieve_v3")
--- a/tests/test_native_web_tier2.py
+++ b/tests/test_native_web_tier2.py
@@ -23,6 +23,10 @@
 import http.client
 import os
 
+# Set by platform/a64_run_suite.py (stage I) and by any other run that executes the compiled programs under an emulator: the target is not the host.
+EMULATED_TARGET = os.environ.get("YUMI_EMULATED_TARGET")
+needs_native_process = unittest.skipIf(EMULATED_TARGET, "needs a native process of the host architecture (the target %s runs under an emulator)" % EMULATED_TARGET)
+
 API = r'''import std.web as web
 let app = web.app()
 let g = web.login_guard()
@@ -283,6 +287,7 @@
         self.assertEqual(done[-5][0], 429)  # the sixth call of the rate-limited group
         self.assertTrue(any(k == "retry-after" for k, v in done[-5][1]))
 
+    @needs_native_process
     def test_sessions_and_login_guard_under_gc_stress(self):
         self.compare(self.fixture_text(), "web2_session_gc", SESSION_STEPS, stress=3)
 
--- a/tests/test_native_v3.py
+++ b/tests/test_native_v3.py
@@ -18,6 +18,10 @@
 
 from test_native_backend import (EMPTY_ENV, NativeCase, ROOT, check_elf, compile_program, run_native, run_reference)
 
+# Set by platform/a64_run_suite.py (stage I) and by any other run that executes the compiled programs under an emulator: the target is not the host.
+EMULATED_TARGET = os.environ.get("YUMI_EMULATED_TARGET")
+needs_native_process = unittest.skipIf(EMULATED_TARGET, "needs a native process of the host architecture (the target %s runs under an emulator)" % EMULATED_TARGET)
+
 V3 = ROOT / "examples" / "native" / "v3"
 FLAGS = ("--profile=v3",)
 POSITION = re.compile(r"[^\s:]+\.yus:\d+:\d+: ")
@@ -399,6 +403,7 @@
         for row in rows:
             self.assertNotRegex(row, r"RWE|\sWE\s")
 
+    @needs_native_process
     def test_objdump_decodes_the_whole_code_segment_without_a_bad_opcode(self):
         if not shutil.which("objdump"):
             self.skipTest("objdump is not installed")
@@ -412,6 +417,7 @@
         self.assertGreater(out.count("\n"), 2000)
 
     @unittest.skipUnless(shutil.which("strace"), "strace is not installed")
+    @needs_native_process
     def test_strace_shows_only_write_exit_and_a_plain_rw_mmap(self):
         binary = self.build_v3(V3 / "trycatch.yus")
         trace = self.tmp / "v3_strace.txt"
@@ -427,6 +433,7 @@
             self.assertIn("PROT_READ|PROT_WRITE,", line)
             self.assertNotIn("PROT_EXEC", line)
 
+    @needs_native_process
     def test_python_host_and_rust_vm_emit_identical_binaries(self):
         # the compiler is run by the Python host here, whatever YUMI_NATIVE_VM says
         import sys
--- a/tests/test_native_numeric.py
+++ b/tests/test_native_numeric.py
@@ -19,6 +19,10 @@
 import tempfile
 import unittest
 
+# Set by platform/a64_run_suite.py (stage I) and by any other run that executes the compiled programs under an emulator: the target is not the host.
+EMULATED_TARGET = os.environ.get("YUMI_EMULATED_TARGET")
+needs_native_process = unittest.skipIf(EMULATED_TARGET, "needs a native process of the host architecture (the target %s runs under an emulator)" % EMULATED_TARGET)
+
 REFERENCE_HOST = sys.version_info[:2] == (3, 13)
 from pathlib import Path
 
@@ -612,6 +616,7 @@
         subprocess.run(["objcopy", "-O", "binary", "--only-section=.text", str(self.tmp / "sse.o"), str(self.tmp / "sse.bin")], check=True, capture_output=True, timeout=60)
         self.assertEqual(ours, (self.tmp / "sse.bin").read_bytes())
 
+    @needs_native_process
     def test_a_float_binary_disassembles_without_bad_opcodes(self):
         if not shutil.which("objdump"):
             self.fail("objdump is required for this test")
```

17. **Интегратор (CI): текст задания** (я добавил его в `.github/workflows/platform-matrix.yml`, файл в зоне I; на GitHub не запускалось). Задание `a64-stage-g-suites` на `ubuntu-24.04`: qemu-user-static и busybox-static, `sh platform/fetch_test_tools.sh`, `kernel.apparmor_restrict_unprivileged_userns=0`, сборка Rust VM (`cargo build --release --offline` в `native_runtime`), затем `cd tests && python3 ../platform/a64_run_suite.py test_native_closures test_native_process test_native_runtime test_native_http` (около 8 минут на 2 vCPU; требует `native_runtime/target/release/yumiscript` или `A64_REAL_VM`). После применения запроса 16 в список можно добавить `test_native_system test_native_v3 test_native_numeric test_native_memory test_native_web_tier2`, но не раньше, чем G примет патч и прогон подтвердит, что они зелёные.

## Какие тесты `tests/platform` перестают пропускаться на сервере разработки (Ubuntu 26.04, root, `. <dev-root>/tools/env.sh`, `TMPDIR=<dev-root>/tmp`)
**Это вывод из того, что каждый тест требует (`require`/`applicable` в коде), а не результат прогона там: у меня нет доступа к серверу; решает прогон интегратора.** Установлено: qemu-user (aarch64, x86_64), Go 1.24.7, busybox, корневые системы alpine с python3, node 22.23.5, clang/lld/llvm-21, PostgreSQL 18, unzip.

| Файл (число тестов) | Что требуется | Ожидание на сервере |
|---|---|---|
| `test_a64_backend` (38), `test_target_switch` (5), `test_a64_breadth` (3) | `bootstrap/yumic-seed`, `qemu-aarch64-static` | перестают пропускаться |
| `test_a64_toolchain` (4): `Fixpoint` (3) | то же | перестают пропускаться |
| `test_a64_toolchain.Helper` (1) | clang+lld, **`apk.static`** (его выдаёт только `fetch_test_tools.sh`), сеть к архиву Alpine (около 175 МБ) для sysroot aarch64, пространство имён или root | **вероятно остаётся пропуском/ошибкой**, пока на сервере нет `apk.static` и доступа к CDN Alpine |
| `test_rootfs` (11) | busybox, Alpine x86_64 с python3, Alpine aarch64 с python3, `qemu-aarch64-static`, `qemu-x86_64-static`, root | перестают пропускаться, если обе корневые системы Alpine (x86_64 и aarch64) с python3 в каталоге инструментов под теми именами, что ищет `_support.py` (`YUMI_PLATFORM_TOOLS`) |
| `test_abi` (2), `test_aarch64` (8) | clang+lld, qemu, Go (`GoHelperForAarch64`) | перестают пропускаться; **не проверено на llvm-21** (в песочнице llvm-18: тексты `llvm-objdump` и ассемблера могли измениться) |
| `test_wasm` (6), `test_wasm_backend` (14 минус страница) | node 22, `llvm-objdump` для двух тестов | перестают пропускаться |
| `test_wasm_backend.BrowserPage` (1) | Chrome/Chromium (`YUMI_CHROME`) | **остаётся пропуском** (с `YUMI_PLATFORM_STRICT=1`: ошибкой), если на сервере нет Chrome |
| `test_macho` (8), `test_darwin_layer` (10) | `llvm-objdump`, clang, `ld64.lld`, `llvm-objcopy` | перестают пропускаться (тоже llvm-21 не проверен) |
| `test_pe` (10: 3 с Wine), `test_pe_runtime` (7: 4 с Wine) | `llvm-readobj`/`llvm-objdump`/`lld-link`; **Wine: `sh platform/fetch_wine.sh`** | тесты без Wine перестают пропускаться; **тесты под Wine остаются пропуском**, пока `fetch_wine.sh` не запущен и не проверен на 26.04 |
| `test_install` (10), `test_python_portable` (5), `test_requests` (5), остальные без внешних инструментов | только Python; `python3.11/3.12/3.13` рядом для `test_python_portable` (по одному тесту на найденный интерпретатор) | `test_python_portable` проходит только для найденных интерпретаторов |

Оставшиеся причины пропуска, которые я ожидаю: Wine (до проверки `fetch_wine.sh` на 26.04), Chrome, `apk.static` для хелпера sqlite aarch64, отсутствующие версии Python. PostgreSQL и unzip моими тестами не используются (PostgreSQL нужен `test_platform`, не входящему в `tests/platform`).

## Windows: генератор кода (декабрь 2026)
- `--target=x86_64-windows` (PARTIAL, только Wine 10.0): `targets/pe/{pe_link,winrt,winrt_bundle}.yus`. Общие файлы изменены минимально: `x86.yus` (`set_os_call`), `codegen.yus` (импорт, псевдовызовы `<= -100`, `windows_image`), `ir3.yus` (`set_runtime_roots`), `driver.yus`, `yumic.yus`. Байты цели Linux не изменились (`test_win_target.LinuxUnaffected`). Семя не пересобрано: это решает интегратор.
- Отчёт и инструкция для владельца: `docs/stages/I_WINDOWS_REPORT.md`.
