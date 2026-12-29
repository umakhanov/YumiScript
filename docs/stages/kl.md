# Стадии K/L — оптимизация, тестирование, безопасность

Записи участников этой стадии (зона: рабочие заметки проекта, раздел 3). Общие файлы (CHANGELOG, DEVELOPMENT_STATUS, HANDOFF, KNOWN_LIMITATIONS) интегратор обновляет при слиянии из этого файла.

## Занятые задачи
| Задача | Владелец | Ветка | Дата | Статус |
|---|---|---|---|---|

## Статус задач стадии L (качество продукта) и K (проверки)

Состояние на последний коммит ветки `feature/kl-bench-fuzz-security`. Доказательство — команда, которую можно повторить из корня репозитория.

| Задача | Статус | Доказательство |
|---|---|---|
| Документация не врёт: блоки ```yumiscript исполняются | DONE | `python3 -m unittest discover -s tests/docs -t tests/docs` — 11 тестов; 7 блоков README, QUICKSTART, TUTORIAL_RU, LANGUAGE_SPEC, SYSLIB_MECHANISM; полные программы запускаются эталоном и собираются нативно с тем же выводом; режимы `check`, `fragment`, `error`, `file=`, `expect=` |
| Предложения-обещания вывода (`печатает 80.0`, `печатает 7`, `печатает YumiScript`, `Получится 4.0`, `печатает 9.0`) | DONE | `PromisedOutput`, `StandardLibraryTable.test_the_example_sentence_is_true` |
| Команды `yumiscript <слово>` и пути репозитория в тексте страниц существуют | DONE | `CommandsAndPaths` (112 упоминаний команд, 386 путей проверено; исключения: файлы, которые читатель создаёт сам) |
| Таблица экспортов STANDARD_LIBRARY.md не называет несуществующих имён | DONE (в одну сторону) | `StandardLibraryTable`; обратное неверно: в таблице нет 8 экспортов `std.string`, 3 `std.collections`, 3 `std.files`, `std.database`, `std.web`, `std.decimal`, `std.tasks`, `std.telegram` (они перечислены в тексте ниже таблицы, но не по именам) |
| Пробелы компилятора, найденные блоками документации | нет | у всех блоков нативная сборка и вывод совпали; ошибочных страниц исправлено: 6 (метки блоков и `file=`), текст не менялся |
| Блоки `sh` и `text` | TODO | не исполняются (нужны отдельные правила: сеть, установка); проверяются только команды и пути |
| VS Code: грамматика, конфигурация языка, сниппеты | DONE | `python3 -m unittest discover -s tests/editors -t tests/editors` — списки ключевых слов равны лексеру (16 слов, из них true/false/null — константы) и разбору (15 контекстных), встроенные функции равны `tooling.BUILTINS`, токенизатор в стиле TextMate находит те же токены-ключевые слова, что лексер, в `examples/**` (1594 токена), сниппеты разбираются |
| VS Code: расширение подключено к серверу | PARTIAL | `editors/vscode/extension.js` запускает `yumiscript.py lsp` (Python); в редакторе не запускалось (нет VS Code в среде); протокол проверен тестами сервера на YumiScript и прежними тестами `tooling_lsp` |
| Сервер LSP на YumiScript: логика | DONE | `editors/lsp/lsp_core.yus`; `tests/editors/test_lsp.py::CoreTests` — эталон и нативный ELF печатают одно и то же; initialize, диагностики (E-коды, W301), столбцы UTF-16, импорты при пути с пробелом, didChange/didClose, ошибки протокола, shutdown/exit |
| Сервер LSP на YumiScript: кадрирование stdio | DONE | `std.io.read_exact` есть в эталоне, нативном коде и YumiScript VM (G2, раунд 5); `cd tests/editors && python3 -m unittest discover -s . -t .`: 20 тестов OK, в том числе `test_reference_session` и `test_native_session` (пин KL-21 перевёрнут на согласие); Rust VM `read_exact` не знает |
| Расхождение `io.read_line` на конце ввода | DONE (G2) | KL-21: во всех исполнителях `std.io.read_line: EOF when reading a line`; `tests/test_native_stdio.py` и `tests/fuzz/test_runtime_fuzz.py::test_pipe_reading` (400 случаев канала) |
| Дифференциальный фаззер (тихий генератор), мутационный, нагрузочные входы | DONE | `scripts/fuzz_diff.py`, `scripts/fuzz_mutate.py`; на семени b7399e04: 300/300, мутантов 600 без падений |
| Дифференциальный фаззер: классы, структуры, интерфейсы, enum/match, замыкания, параметры по умолчанию | DONE (находки открыты) | `python3 scripts/fuzz_diff.py run --oop --seeds 3200:4200 --jobs 2`: 1000/1000; `--gc-stress 3` 200/200; `--no-opt` 200/200; находки KL-22..KL-26 (тексты ошибок) в `docs/FINDINGS_KL.md`, закреплены в `tests/fuzz` |
| Мутации `examples/**` и программ `tests/test_native_classes.py` / `test_native_closures.py` на новом семени | DONE | `python3 scripts/fuzz_mutate.py run --corpus examples --seeds 0:400` и `--corpus classes --seeds 0:400`: 0 падений, 0 зависаний; только KL-12 и KL-13 |
| Безопасность `poll`, `read_some`, `send_some`, `accept_some`, `process.read_some`, `pbkdf2_hmac_sha256`, `random_bytes` | DONE | `cd tests/security && python3 -m unittest test_security_poll_kdf`: 20 проверок; нарушений не найдено; KL-27 (предел итераций) и расхождение документации записаны |
| Дифференциальный фаззинг рантайма G2 (crypto, base64, `encoding.text`, `files.rename`, `io.read_line`/`read_exact`, `poll`/`read_some`/`send_some`) против hashlib/hmac/base64/binascii/os | DONE (расхождений нет) | `python3 scripts/fuzz_runtime.py all --seeds 0:100`; зафиксированные семена: `cd tests/fuzz && python3 -m unittest test_runtime_fuzz`; прогнано: digest 30000 случаев, text 39494, rename 2673 операции + 3159, stdio 400, poll 2131 клиент: 0 расхождений |
| Фаззинг форматтера `yumiscript-edit fmt` (идемпотентность, сохранение смысла, плоские и беспорядочные входы, нагрузка) | DONE (находка KL-28) | `python3 scripts/fuzz_fmt.py run --seeds 0:400`: 2000 входов, различия только тексты отказов по глубине (класс KL-13); `cd tests/fuzz && python3 -m unittest test_fmt_fuzz` |
| Обзор `is_dir`/`is_file` в `selfhost/analyzer_packages.yus` | DONE (только отчёт) | `docs/FINDINGS_KL.md`, раздел «Раунд 6»: ссылка на каталог вне своей папки считается файлом, конечный `/` у файла даёт «каталог», каталог без права входа даёт исключение; код не менялся |
| Обзор безопасности | DONE (находки открыты) | `tests/security`, 37 проверок; открыты KL-14, KL-15, KL-19 и др., см. `docs/FINDINGS_KL.md` |
| Python 3.14: pathlib | DONE | `yumiscript_core/fsprobe.py`, `tests/security/test_fsprobe.py` |
| KL-08/KL-09 | PARTIAL | эталон и Rust VM — DONE (`tests/fuzz/test_int_text.py`); нативный код — TODO (G), список в `docs/FINDINGS_KL.md` |
| Измерения, профили | DONE | `benchmarks/kl`, `scripts/bench_run.py`, `docs/PERFORMANCE.md` (итоговые таблицы сервера и песочницы, воспроизведение), `docs/FINDINGS_KL.md`; остаток KL-20 записан как KL-29 |

## Журнал
<!-- дата (МСК), что сделано, как проверено, ограничения -->

## Известные ограничения
