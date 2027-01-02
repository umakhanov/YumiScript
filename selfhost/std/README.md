# selfhost/std — стандартная библиотека YumiScript, написанная на YumiScript (0.4.9, первый срез)

Здесь лежат высокоуровневые алгоритмы стандартной библиотеки, переписанные на самом YumiScript. Каждый модуль `NAME.yus` отдаёт
те же имена и ту же семантику, что эталонный `std.NAME` (Python, `yumiscript_core/stdlib*.py`); эталон служит оракулом в тестах.
Модули работают на Rust-runtime (`native_runtime/target/release/yumiscript`) **без Python**: тест запускает их с пустым окружением.

    import "selfhost/std/json.yus" as json        # путь относительно файла программы, как у любого import "..."
    print(json.encode(json.parse("[1, 2.5, {\"a\": null}]")))

Это **не замена** встроенному `std.*` (оно по-прежнему даёт runtime), а первый шаг к стандартной библиотеке, которую YumiScript
выполняет сам. Заявлено только то, что проверено дифференциальными тестами (см. «Статус»).

## От чего зависят модули (примитивы)

Переносимый алгоритм отделён от платформенного примитива. Модули используют **только**:

| Примитив | Где используется |
|---|---|
| сам язык: целые произвольной длины, `float(текст)`, `int(текст)`, `ord`, `chr`, `try/catch`, контракты типов (для проверки типа) | везде |
| `std.string.chars`, `std.string.slice` (текст в список символов и обратно) | string, collections, json, encoding, path, config, cli |
| `std.collections.list_builder`, `string_builder` (изменяемые буферы с идентичностью) | везде, где строится результат за линейное время |
| `std.cli.args`, `std.cli.program` | cli.args, cli.program (командная строка известна только runtime) |
| `std.files.read_text` | config.load |
| `std.io.write_line` | logging.write (см. «PARTIAL») |

Нативные `std.string.split/upper/...`, `std.json`, `std.collections.sorted` и т. п. модули **не вызывают** (только тестовая оснастка
использует `std.json.encode` Rust-runtime, чтобы напечатать результат, и `std.string.replace`, чтобы склеить сообщение об ошибке в одну строку).
Нет оператора `in`, целочисленного деления, сдвигов и литералов с экспонентой: проверка принадлежности словарю — `m[ключ]` в `try`,
точное деление — арифметика на целых.

Ограничения VM, повлиявшие на устройство кода (измерены, не предположены):

- вызовы вложены не глубже **128 кадров** (`MAX_FRAMES` в `native_runtime/src/vm.rs`; `try` тоже кадр). JSON допускает вложенность 128, поэтому
  `json.parse` и `json.encode` написаны **без рекурсии** (явные стеки); остальная рекурсия (`repr` для сообщений об ошибках,
  проверка хешируемости кортежей) ограничена глубиной ≈ 100;
- превращение целого длиннее 4300 цифр в текст и чтение такого текста **не поддержаны runtime и недоступны для `try`** (выход 3):
  `json` сравнивает величину числа с `10**4300` до любого `str()`/`int()` и выдаёт сообщения CPython сам;
- `std.string.slice`/`s[i]` линейны по длине строки, поэтому текст разбирается через `chars` один раз;
- функции YumiScript имеют фиксированное число параметров: `math.gcd`, `path.join` принимают до 8 аргументов, `collections.set_intersection` — до 3 дополнительных.

## Покрытие: что перенесено и что нет

Таблица порождается скриптом `python3 selfhost/std/coverage.py` (разница имён, экспортируемых эталоном `yumiscript_core.stdlib.MODULES`
и верхним уровнем `NAME.yus`; `--verify` дополнительно загружает каждый модуль на runtime и находит каждое имя). Тест
`CoverageAndDocs.test_readme_embeds_the_current_coverage_table` проверяет, что таблица ниже совпадает с выводом скрипта.

Статусы: **PORTED** — чистый YumiScript; **PRIMITIVE-BACKED** — тонкая обёртка над примитивом runtime с проверками эталона; **PARTIAL** — см. примечание;
**NOT PORTED** — нет, причина названа.

| Module | Reference names | PORTED (pure YumiScript) | PRIMITIVE-BACKED | PARTIAL | NOT PORTED (reason) | Extra names (not in the reference) |
|---|---|---|---|---|---|---|
| std.async | 1 | - | - | gather (same results, order and errors; every function runs on its own green thread (rt/coro.yus), so sleeps and waits overlap like in the reference, CPU work is not sped up; tests/test_native_async.py, tests/test_native_coroutines.py) | - | - |
| std.cli | 4 | parse | args, program | - | options (written in YumiScript in selfhost/std/_more_cli.yus, which only a native build loads (`yumiscript run` builds such a program natively); compared with the reference in tests/test_std_more.py) | - |
| std.collections | 11 | contains, get, items, reversed, set_intersection, sorted, unique | - | - | byte_buffer (mutable object with identity: runtime primitive); list_builder (mutable object with identity: runtime primitive); set_union (a YumiScript set can only be written as a literal: no way to build one from data); string_builder (mutable object with identity: runtime primitive) | - |
| std.compression | 2 | gunzip, gzip | - | - | - | - |
| std.config | 2 | load, parse | - | - | - | - |
| std.crypto | 9 | - | - | - | all 9: cryptography is excluded by the rules | - |
| std.csv | 3 | - | - | - | all 3: not started | - |
| std.database | 42 | add, any_of, at_least, at_most, either, has, ilike, is_not, less, like, linked, more, none_of, page, same, search, totals | all, atomic, backup, blob, close, count, delete, execute, find, get, insert, kind, load, migrate, migration_status, model, open, query, remove, restore, rollback, save, schema_version, transaction, update | - | - | change, close_listener, columns, copy_from, copy_to, drop, listen, next_notification, notify, rename, step, tables, unlisten |
| std.datetime | 12 | add, date, days, format, local, moment, now, parts, timestamp, today, utc, weekday | - | - | - | - |
| std.decimal | 23 | abs, add, compare, div, format, from_minor, is_decimal, is_zero, max, min, modes, mul, neg, parse, round, scale, sign, strip, sub, sum, to_int, to_minor, to_str | - | - | - | - |
| std.encoding | 8 | base64, bytes_to_int, int_to_bytes, text, unbase64, utf8 | - | - | base64url (added to the reference and native runtime in G2 round 6; the pure-YumiScript port is not started); unbase64url (added to the reference and native runtime in G2 round 6; the pure-YumiScript port is not started) | - |
| std.errors | 2 | fail, make | - | - | - | - |
| std.files | 15 | - | - | - | all 15: platform primitive (file system) | - |
| std.http | 5 | join, quote, unquote | json, request | - | - | - |
| std.io | 4 | - | - | - | all 4: platform primitive (stdin/stdout) | - |
| std.json | 4 | encode, parse | - | - | load (written in YumiScript in selfhost/std/_more_json.yus, which only a native build loads; compared with the reference in tests/test_std_more.py); save (written in YumiScript in selfhost/std/_more_json.yus, which only a native build loads; compared with the reference in tests/test_std_more.py) | - |
| std.logging | 1 | - | - | write (same line, but on STDOUT: the runtime has no stderr writer) | - | - |
| std.math | 16 | ceil, e, floor, gcd, is_finite, pi, sqrt | - | - | bit_and (written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py); bit_not (written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py); bit_or (written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py); bit_xor (written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py); cos (libm primitive); log (libm primitive); shift_left (written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py); shift_right (written in YumiScript in selfhost/std/_more_math.yus, which only a native build loads; compared with Python in tests/test_std_more.py); sin (libm primitive: the platform's C library defines the result) | - |
| std.network | 2 | contains, ip | - | - | - | - |
| std.path | 5 | join, name, normalize, parent, suffix | - | - | - | - |
| std.process | 1 | - | - | - | all 1: platform primitive (processes) | - |
| std.random | 5 | choice, integer, real, sample, shuffle | - | - | - | - |
| std.regex | 8 | all, escape, find, groups, has, matches, replace, whole | - | - | - | - |
| std.sqlite | 4 | backup | execute, query, transaction | - | - | - |
| std.statistics | 4 | mean, median, stdev, variance | - | - | - | - |
| std.string | 16 | ends_with, is_alnum, is_digit, is_identifier, is_letter, is_space, join, lower, replace, split, starts_with, trim, upper, valid_code | chars, slice | - | - | - |
| std.system | 5 | - | - | - | all 5: platform primitive (environment, exit) | - |
| std.tasks | 17 | at, cancel, done, drain, every, failed, gather, map, queue, shutdown, sleep, spawn, stats, stop, submit, timeout, wait | - | - | - | - |
| std.testing | 2 | equal, require | - | - | - | - |
| std.threading | 1 | - | - | map (same results, order and errors; `workers` green threads (rt/coro.yus) take the items w, w + workers, ...; sleeps overlap, CPU work is not sped up; tests/test_native_threading.py, tests/test_native_coroutines.py) | - | - |
| std.time | 3 | - | - | - | all 3: platform primitive (clock, sleep) | - |
| std.validation | 3 | identifier, in_range, matches | - | - | - | - |
| std.xml | 1 | parse | - | - | - | - |

Reference names in 33 modules: 241.  PORTED pure: 146; PRIMITIVE-BACKED: 34; PARTIAL: 3; NOT PORTED: 58.  In the 26 modules that have a file here: 183 of 201 names (146 pure).

Reference names in 33 modules: 231.  PORTED pure: 136; PRIMITIVE-BACKED: 34; PARTIAL: 3; NOT PORTED: 58.  In the 26 modules that have a file here: 173 of 191 names (136 pure).

Reference names in 33 modules: 208.  PORTED pure: 124; PRIMITIVE-BACKED: 34; PARTIAL: 3; NOT PORTED: 47.  In the 26 modules that have a file here: 161 of 171 names (124 pure).

Reference names in 33 modules: 208.  PORTED pure: 124; PRIMITIVE-BACKED: 34; PARTIAL: 3; NOT PORTED: 47.  In the 26 modules that have a file here: 161 of 171 names (124 pure).

Reference names in 33 modules: 208.  PORTED pure: 124; PRIMITIVE-BACKED: 34; PARTIAL: 3; NOT PORTED: 47.  In the 26 modules that have a file here: 161 of 171 names (124 pure).

Reference names in 33 modules: 208.  PORTED pure: 124; PRIMITIVE-BACKED: 34; PARTIAL: 3; NOT PORTED: 47.  In the 26 modules that have a file here: 161 of 171 names (124 pure).

Reference names in 33 modules: 208.  PORTED pure: 124; PRIMITIVE-BACKED: 34; PARTIAL: 3; NOT PORTED: 47.  In the 26 modules that have a file here: 161 of 171 names (124 pure).

Reference names in 33 modules: 208.  PORTED pure: 124; PRIMITIVE-BACKED: 34; PARTIAL: 3; NOT PORTED: 47.  In the 26 modules that have a file here: 161 of 171 names (124 pure).

Reference names in 33 modules: 208.  PORTED pure: 124; PRIMITIVE-BACKED: 34; PARTIAL: 3; NOT PORTED: 47.  In the 26 modules that have a file here: 161 of 171 names (124 pure).

Что **не** сделано и почему (коротко): `sin/cos/log` — результат определяет libm платформы, переносимого алгоритма нет; `set_union` — множество YumiScript
можно записать только литералом `@{...}`, собрать из данных нельзя; `list_builder/string_builder/byte_buffer` — изменяемые объекты, примитивы runtime;
`files/time/random/system/io/process/tasks/threading` — платформенные примитивы;
`crypto/database` — исключены правилами; `sqlite` — `execute/query/transaction` через процесс-помощник (`sqlite.yus`, клиент `ecosystem/sqlite` по ссылке `_sqlite_client.yus`), `backup` нет; `http` — `quote/unquote` чистый YumiScript, `request/json` через `std.net` и процесс-помощник `yhp-tls` (`http.yus`); `csv/xml/datetime/decimal/statistics/compression/network` — не начаты (время).

## Известные отличия от эталона

- **regex** (`regex.yus`, движок с откатом поверх явного стека, без рекурсии): лимит шагов — больше 1 000 000 шагов на одну стартовую позицию или 50 000 000 за вызов даёт
  `std.regex.NAME: backtracking step limit exceeded ...` (в эталоне лимита нет). Явно отклоняются (`std.regex.NAME: unsupported ...`): флаги `x` (verbose) и `a`, условные группы
  `(?(1)a|b)`, `\N{name}`, функция вместо шаблона замены. Мелочи: регистронезависимое сравнение — простое понижение регистра `std.string.lower` (знак Кельвина и длинная s
  не равны `k`/`s`), `\d` вне ASCII — `std.string.is_digit` (у CPython `isdecimal`), счётчик повтора больше 100 000 или программа больше 200 000 инструкций — ошибка «pattern too large».

Каждое отличие либо покрыто тестом, где оно показано явно, либо описано в шапке модуля.

- **json.parse**, lone surrogate (`"\ud800"` без пары): CPython возвращает строку с суррогатом, строка YumiScript её не держит; порт отвечает
  `std.json.parse: lone surrogate escape cannot be represented in a YumiScript string`, и только если в документе нет других ошибок (синтаксис и валидация
  сообщаются раньше, как в эталоне; `JsonPort.test_json_parse_lone_surrogate_is_refused_after_syntax_errors`).
- **json.parse**, вложенность глубже 9998: `JSON nesting exceeds supported depth` (CPython даёт `RecursionError` на глубине, зависящей от стека вызывающего;
  9998 — значение CPython 3.13 при неглубоком стеке). Вложенность 129…9998 даёт `JSON nesting exceeds 128` как в эталоне.
- **json**: bytes не принимаются (в YumiScript их нет); целые длиннее 4300 цифр обрабатываются без конвертации.
- **math**: нет `sin`, `cos`, `log`; `gcd` — не больше 8 аргументов.
- **string**: ошибки числа аргументов (`str.upper() takes no arguments`) — это ошибка YumiScript другого вида;
  `chars` и `slice` — обёртки над примитивами.
- **collections.sorted**: тот же результат для любого полного порядка и тот же текст ошибки `'<' not supported ...` на коротких списках; на списках ≥ 64 элементов порядок сравнений
  не совпадает с CPython (нет галопирования), поэтому порядок элементов при NaN и тип пары в тексте ошибки могут отличаться; `key`/`reverse` можно передать и позицией.
- **collections.set_intersection**: если у равных элементов разные типы (`1`, `1.0`, `True`), в результате остаётся элемент из первого множества, а CPython берёт элемент из итерируемого.
- **encoding.unbase64** принимает только текст (не bytes); **encoding.utf8** не умеет отказывать суррогатам (их нет в строках YumiScript).
- **path**: только POSIX; bytes и `os.PathLike` не бывают; `join` — до 8 аргументов.
- **testing/errors**: текст сообщения для значений-коллекций повторяет Python-`repr` (строки, числа, bool, None, списки, кортежи, словари); экземпляры классов в сообщения не попадают; глубина `repr` ограничена ≈ 100.
- **logging.write** пишет ту же JSON-строку в **stdout**, а не в stderr: у runtime нет примитива записи в stderr.
- **config.load**: если файл не читается, текст ошибки runtime, а не `OSError` Python (общий только префикс `std.config.load:`).
- Юникод: таблицы классов — `yumiscript_core/unicode_data.py` (15.1.0); таблицы регистра, Final_Sigma, непечатаемых символов и идентификаторов
  сгенерированы из CPython 3.13 (`selfhost/std/tools/gen_tables.py`, результат — `_unicode_tables.yus`).

## Статус и тесты

Все тесты — `tests/test_std_yumiscript.py`; один процесс YumiScript обрабатывает сотни и тысячи случаев; YumiScript-сторона запущена с **пустым окружением**.
Сравниваются результат и текст ошибки точно, тип значения входит в сравнение (`1`, `1.0` и `True` различаются).

| Статус | Что | Тесты |
|---|---|---|
| VERIFIED | math: `floor ceil sqrt is_finite gcd pi e` | `MathPort.test_math_differential`, `test_sqrt_exhaustive_small_and_random_bits` (целые и случайные битовые шаблоны, **побитовое** равенство), `test_math_constants` |
| VERIFIED | string: все 14 чисто перенесённых + `chars`, `slice` | `StringPort.test_string_differential`, `StringUnicodeSweep.test_all_code_points` (**все** 1 112 064 кодовых точек: upper, lower, is_letter/digit/alnum/space/identifier), `test_final_sigma_contexts` |
| VERIFIED | collections: `sorted unique items get reversed contains set_intersection` | `CollectionsPort.test_collections_differential` |
| VERIFIED (с названными отличиями) | json: `parse`, `encode` | `JsonPort.test_json_parse_differential`, `test_json_encode_differential`, `test_json_roundtrip_and_key_order`, `test_json_parse_lone_surrogate_is_refused_after_syntax_errors` |
| VERIFIED | encoding: `utf8 text base64 unbase64 int_to_bytes bytes_to_int` | `EncodingPort.test_encoding_differential` |
| VERIFIED | path: все 5 | `PathPort.test_path_differential` |
| VERIFIED | cli.parse, testing.*, errors.*, validation.in_range/identifier | `SmallModulesPort.test_cli_testing_errors_validation_differential`, `SmallModulesPort.test_identifier_every_code_point` (все кодовые точки) |
| VERIFIED | config.parse | `ConfigPort.test_config_differential` |
| VERIFIED (примитивы) | cli.args/program, config.load | `SmallModulesPort.test_cli_args_and_program_forward_the_runtime_values`, `ConfigPort.test_config_load` |
| PARTIAL | logging.write (stdout вместо stderr) | `SmallModulesPort.test_logging_format_matches_the_reference_line_and_write_uses_stdout` |
| VERIFIED (с названными отличиями) | regex: `matches find groups replace escape`, validation.matches | `tests/test_std_regex.py` (761 шаблон, 17 500 вызовов против Python `re`, ошибки с позициями), `SmallModulesPort.test_regex_and_validation_matches_differential` |
| TODO | math.sin/cos/log; collections.set_union и буферы; csv, xml, datetime, decimal, statistics, compression, network | — |
| — | таблица покрытия, README, наличие каждого имени на runtime, наличие дифференциального случая у каждой перенесённой функции | `CoverageAndDocs.*` |

Запуск (целиком около 4 минут на 2 общих vCPU):

    python3 -m unittest discover -s tests -p "test_std_yumiscript.py"
    python3 selfhost/std/coverage.py --verify

Пропуски (`skip`) в этих тестах не используются: если runtime не найден, тест падает.
Бинарь ищется так: `$YUMI_BIN`, затем `native_runtime/target/release/yumiscript`, затем сборка из `tests/nativebuild.py`.

## Скорость (измерено, не заявлено)

Среда: Linux-6.18.44-fc-v1252-x86_64-with-glibc2.39, 2 vCPU (shared), Python 3.13.18, Rust VM <repo>/native_runtime/target/release/yumiscript
5 repeats, median seconds; one YumiScript process ran everything in 86.2s wall (empty environment)

Медиана по 5 повторам; единицы — мс; `Rust runtime builtin` — нативная реализация того же runtime (`n/a` — нет аналога).

| operation | Python reference | Rust runtime builtin | YumiScript port | port / Python |
|---|---|---|---|---|
| json.parse (1 MB) | 22.21 ms | 16.63 ms | 1580.5 ms | 71x slower |
| json.encode (1 MB) | 22.11 ms | 15.79 ms | 898.7 ms | 41x slower |
| string.upper (1 MB) | 2.30 ms | 6.81 ms | 757.9 ms | 330x slower |
| string.lower (1 MB) | 3.83 ms | 5.28 ms | 1247.2 ms | 325x slower |
| string.split whitespace (1 MB) | 9.62 ms | 12.25 ms | 2616.5 ms | 272x slower |
| string.split ' ' (1 MB) | 10.14 ms | 7.67 ms | 1029.6 ms | 102x slower |
| string.replace (1 MB) | 2.36 ms | 1.76 ms | 709.9 ms | 301x slower |
| string.trim (200 KB) | 0.01 ms | 0.01 ms | 5.9 ms | 708x slower |
| string.join (160k words) | 9.57 ms | 7.80 ms | 164.7 ms | 17x slower |
| collections.sorted (100k ints) | 13.69 ms | 22.85 ms | 2793.1 ms | 204x slower |
| collections.sorted (20k strings) | 4.88 ms | 1.75 ms | 443.0 ms | 91x slower |
| collections.unique (100k ints) | 4.49 ms | 9.75 ms | 408.2 ms | 91x slower |
| encoding.base64 (300 KB) | 13.49 ms | n/a | 377.4 ms | 28x slower |
| encoding.unbase64 (400 KB text) | 1.16 ms | 16.83 ms | 759.1 ms | 653x slower |
| encoding.utf8 (400 KB) | 2.14 ms | 3.03 ms | 249.8 ms | 117x slower |
| encoding.text (400 KB) | 22.98 ms | 2.73 ms | 666.2 ms | 29x slower |
| path.normalize (20k paths) | 4.32 ms | n/a | 2290.3 ms | 530x slower |

Вывод: на этих входах порт на YumiScript медленнее Python-эталона в 17–710 раз (в таблице) и медленнее встроенной реализации Rust-runtime в 20–600 раз (отношение столбцов «Rust runtime builtin» и «YumiScript port»). Ускорений не заявляется; цель среза — переносимость и проверяемая точность, а не скорость. Где именно уходит время, отдельно не профилировалось.

Тест `PerformanceSanity.test_performance_table` перепроверяет, что результат на 1 МБ входах равен результату эталона, и печатает такую таблицу; скорость он не проверяет.

## Как пересобрать таблицы Юникода

    python3 selfhost/std/tools/gen_tables.py     # переписывает selfhost/std/_unicode_tables.yus (126 КБ)

## Файлы

- `math.yus string.yus collections.yus json.yus encoding.yus path.yus cli.yus testing.yus errors.yus validation.yus logging.yus config.yus` — модули;
- `_py.yus` — общие помощники (проверки типов через контракты, имена типов как у Python, `repr`, бинарный поиск по диапазонам, текст ошибки `std.M.F: …`);
- `_unicode_tables.yus` — сгенерированные таблицы; `tools/gen_tables.py` — генератор; `coverage.py` — скрипт покрытия.
