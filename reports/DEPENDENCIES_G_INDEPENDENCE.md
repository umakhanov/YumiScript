# Оставшиеся зависимости стадии G и решение по помощникам (mhp-tls, mhp-sqlite)

> Язык тогда назывался Mantos, теперь это YumiScript.

Дата: 2026-12-07. Основание: ветка `dev/g-independence` (от `769e4b6`), запуск `selfhost/build/independence.mnts` на сервере разработки (журнал и итоговый отчёт: рабочие заметки проекта). Статусы: VERIFIED / PARTIAL / TODO / BLOCKED; процентов нет; пропуск не успех. Уже сделанное до этого раунда (самосборка, шесть инструментов, неподвижная точка, ZIP/wheel без сжатия, `cicheck` hygiene/zones/independence) здесь не повторяется — см. рабочие заметки проекта.

## 1. Что закрыто в этом раунде (на Mantos)

| Что | Чем | Статус |
|---|---|---|
| deflate, inflate, gzip | `deflate.mnts`, `gzip.mnts` (ветка `dev/g-packaging`, свои тесты и фаззинг там); `release zip|wheel` сжимают по умолчанию (`--store` — без сжатия), `release gzip|gunzip` | VERIFIED (см. отчёт ветки g-packaging) |
| Подготовка шести файлов выпуска без Python/sh/tar/gzip/git | `selfhost/build/artifacts.mnts`: дерево с версией, 44 примера, детерминированный tar, gzip, wheel, ZIP, CLI и VM, `sums`, `check` | VERIFIED: `tests/test_artifacts_mantos.py`, раздел (i) отчёта независимости |
| Состав выпуска без Rust | решение 2026-12-07: `mantos-linux-x86_64` = нативный CLI на Mantos, `mantos-rt-linux-x86_64` = Mantos VM, `mantosc-linux-x86_64`; Rust-сборки — необязательный эталон `reference-rust-*` вне `SHA256SUMS` | VERIFIED (собранный CLI печатает версию и запускает программу) |
| Воспроизводимость артефактов | два запуска в разных каталогах дают те же байты (включая `SHA256SUMS`) | VERIFIED: раздел (j) |
| Проверка «чистого окружения» | `independence.mnts`: (g) менеджер пакетов, (h) прикладные программы, (i) артефакты, (j) воспроизводимость, таблица вердиктов по шагам | VERIFIED для перечисленных в отчёте шагов |

## 2. Инвентаризация оставшихся зависимостей

| № | Что | Зачем нужно сейчас | Как закрыть / чем заменено | Статус |
|---|---|---|---|---|
| 1 | `mhp-sqlite` (C: `sqlite_helper.c`, 163 строки клея + SQLite amalgamation); сборка `gcc` | `std.sqlite`, `std.database` (SQLite) | раздел 3 | PARTIAL: поставляется собранным, воспроизводимо; клей написан на C вручную |
| 2 | `mhp-tls` (Go: `tls_pipe.go`, 110 строк над `crypto/tls`); сборка `go` 1.24.7 | `https://`, `std.http` с TLS; `wss://`, HTTPS-реестр MPM | раздел 3 | PARTIAL: то же |
| 3 | Тесты: ≈140 модулей Python `unittest` (`tests/*.py`) | дифференциальные и системные проверки | харнес Mantos есть (`mtest.mnts`, `testrun.mnts`, 11 + новые `.mnts`-тесты); порт модулей идёт по классам: сначала не зависящие от Python-эталона (логика std, формат, архивы, анализатор), потом дифференциальные (эталон остаётся необязательным) | TODO (по модулям); харнес VERIFIED |
| 4 | Python-эталон (`mantos.py`, `mantos_core`) | оракул дифференциальных тестов, таблицы паритета | по решению владельца остаётся необязательным эталоном; для сборки и поставки не нужен (проверено в чистом корне) | VERIFIED (как необязательный) |
| 5 | Rust VM (`native_runtime`, cargo) | стадия 0 без семени, эталон VM | семя заменяет; остаётся необязательным эталоном | VERIFIED (как необязательный) |
| 6 | `scripts/ci_check.py`: `build`, `regression`, `selfcompile` | CI-проверки | `cicheck.mnts` уже покрывает hygiene/zones/independence; `selfcompile` по сути `bootstrap.mnts`; `regression` = порт тестов (п. 3); `build` запускает cargo — убрать после п. 3 | PARTIAL |
| 7 | `scripts/native_bootstrap.py`: ЦП-время и пиковая RSS | замеры K | нужен `rusage` в `std.process` (системный вызов `wait4` в рантайме; меняет runtime → пересборка семени); до этого только стенные часы | TODO |
| 8 | `mantos-rt-linux-x86_64` и `mantos-linux-x86_64` в выпуске (раньше Rust-ELF) | файлы выпуска | закрыто решением 2026-12-07: это Mantos-сборки (VM и CLI), Rust — необязательный эталон | VERIFIED |
| 9 | Генераторы таблиц: `gen_unicode.py`, `gen_uni.py`, `gen_tables.py`, `cli_parity.py`, `std_coverage.py` | Юникод-таблицы (читают `unicodedata`), таблицы паритета | результаты закоммичены; порт: читать зафиксированный `UnicodeData.txt` и эталонный `--help` на Mantos | TODO (нужны только для регенерации) |
| 10 | `scripts/github_release.sh` (`sh`, `sha256sum`, `gh`) | публикация | `release verify` заменяет `sha256sum -c`; публикует владелец с `gh` на своей машине; Mantos-публикация через API GitHub зависит от TLS (п. 2) | TODO / зависит от п. 2 |
| 11 | Линуксовый ARM64 (qemu-user), WASM (node, Chrome), Windows (Wine), macOS | стадия I, не G | не относится к цепочке G | BLOCKED на стороне стадии I |
| 12 | `scripts/install_user.py`, `verify_installed.py`, `rename_sources.py` | установка эталона, разовая миграция | не входят в цепочку; установка Mantos — `mantos dist` | VERIFIED (не нужны) |
| 13 | Зелёные потоки: одно ядро, x86-64 | — | вне G | см. HANDOFF |

Всё, что выше помечено VERIFIED (кроме строк 4–5, необязательных эталонов), проверено в корне без `/bin`, `/usr`, `/lib`, `/proc`, с пустым окружением (отчёт независимости). Строки 1–2 — единственные места, где цепочка поставки упирается в чужой язык или чужой файл.

## 3. Помощники mhp-sqlite и mhp-tls: архитектурно верное решение

Требования владельца: не переписывать криптографию (TLS) и SQLite; не писать вручную код на C/Go/Rust; основная цепочка остаётся статической и без libc. Проверенные системные библиотеки и готовые бинарные помощники допустимы.

Варианты:

| Вариант | Суть | За | Против |
|---|---|---|---|
| A. Неизменённые готовые программы за протоколом на Mantos | SQLite: официальная оболочка `sqlite3` (режим `.mode json`, `.parameter set`, процесс живёт между запросами). TLS: `openssl s_client -quiet -verify_return_error -verify_hostname ИМЯ -CAfile/системный набор` как канал через pipe; для сервера `openssl s_server` | нет рукописного чужого кода вообще; реализации проверены миром; системные пакеты допустимы; клей (кавычки, разбор ответов) пишется на Mantos и тестируется в харнесе Mantos | текстовый протокол: экранирование параметров (литералы SQL, BLOB как `x'..'`), разбор ошибок по тексту, полузакрытие потока у `s_client`; версия берётся из системы (дрейф); медленнее встроенного помощника |
| B. FFI в системные `.so` (libsqlite3, libssl) | компилятор Mantos выпускает динамически скомпонованный ELF (PT_INTERP, DT_NEEDED, GOT/PLT) | самый «настоящий» путь; без процессов-посредников | большая работа в компиляторе и рантайме; ломает инвариант «ни PT_INTERP, ни PT_DYNAMIC» основной цепочки; только отдельным необязательным профилем и позже |
| C. Помощники как есть, собранные один раз из закреплённых исходников и поставляемые с `SHA256SUMS` | сегодняшнее состояние (`experiments/syslib/helpers/build.sh`, два одинаковых прогона) | закрывает критерий G7 буквально: для сборки поставки gcc и Go не нужны | остаются 273 строки рукописного C/Go; пересборка требует gcc и Go |

Рекомендация: **A как основной путь, C как запасной**, B отложить.
1. Бэкенд «system» для `std.sqlite` и для TLS в `std.http`/`std.net`: протокол на Mantos поверх `std.process`, выбор по порядку: `mhp-*` рядом с `mantos` (если есть, поведение не меняется) → системные `sqlite3` / `openssl` → именованная ошибка (как сейчас).
2. Те же тесты (`test_native_database_full`, `test_native_http`, `test_helper_build`) прогонять против обоих бэкендов; расхождения записывать, не ослаблять.
3. После паритета убрать из дерева `sqlite_helper.c` и `tls_pipe.go`, оставить `SOURCES.lock` и инструкцию «взять готовые бинарники»; поставка кладёт закреплённые по хешу бинарники `sqlite3` и `openssl` (или документирует системные пакеты) в `helpers/`.
4. Критерий G7 после этого читается без исключений: ни одна часть поставки не требует `gcc` и `go`.

Проверено в этом раунде (только осуществимость, реализации нет): на сервере разработки `sqlite3` 3.46.1 принимает через stdin `.mode json`, `.parameter set @a 42`, выполняет запросы с параметрами, при ошибке в одной команде продолжает работу; `openssl s_client -quiet -verify_return_error -verify_hostname localhost -CAfile cert.pem` против локального `openssl s_server` соединяется и передаёт данные (HTTP/1.0 200), а при чужом имени хоста проверка не проходит. Статус решения на начало раунда: TODO; выполнено в разделе 5 (оценка объёма было:: бэкенд SQLite — один модуль на Mantos плюс тесты; бэкенд TLS — один модуль и тесты полузакрытия и ошибок проверки сертификата; обе работы не затрагивают компилятор, поэтому семя не пересобирается).

## 4. Следующий шаг

1. Бэкенд «system» для SQLite и TLS (раздел 3), затем удаление рукописных `sqlite_helper.c`/`tls_pipe.go`.
2. Порт модулей unittest на харнес Mantos по классам (строка 3); `rusage` в `std.process` (строка 7).


## 5. Результат раунда G.7 (вариант A выполнен; ветка `dev/g-syshelpers`)

**Что сделано.** В обязательной цепочке нет ни одной самописной строки на C или Go. Три помощника заменены программами на Mantos поверх неизменённых системных программ; протоколы MHP1-TSV и MHP1-TLS и поиск помощников (`$MANTOS_HELPER_DIR`, рядом с `mantos`, `./helpers`) не менялись, поэтому клиенты (`std.sqlite`, `std.database`, `ecosystem/sqlite` включая асинхронный, `std.http`, `ecosystem/http`, PostgreSQL по TLS) остались как были.

| Было | Стало | Системная программа | Статус |
|---|---|---|---|
| `mhp-sqlite` (163 строки C + amalgamation, gcc) | `selfhost/helpers/mhp_sqlite.mnts` (Mantos): те же строки протокола, параметры через `.parameter set`, ответы из `.mode quote`, процесс `sqlite3` живёт между запросами | `sqlite3` >= 3.35 (`$MANTOS_SQLITE`, иначе `/usr/bin`, `/bin`, `/usr/local/bin`, PATH) | VERIFIED (тесты ниже), различия PARTIAL: список ниже |
| `mhp-tls` (110 строк Go) | `selfhost/helpers/mhp_tls.mnts` (Mantos): сборка командной строки, ожидание отчёта о рукопожатии, строка `OK ...`, дальше `openssl s_client` делит с помощником stdin/stdout | `openssl` >= 3.0 (`$MANTOS_OPENSSL`, иначе те же каталоги, PATH): `s_client -brief -ign_eof -verify_return_error -verify_hostname/-verify_ip -servername -min_protocol TLSv1.2 [-CAfile F -no-CApath -no-CAstore] [-starttls postgres]` | VERIFIED для https и PostgreSQL STARTTLS; обычный http к имени закрыт отдельно (см. ниже); PARTIAL: `--plain` самого помощника, полузакрытие |
| `mhp-sign` (Go, ed25519) | `selfhost/mpm/sigtool.mnts` (используется `mantos-mpm` напрямую) + командная строка `selfhost/helpers/mhp_sign.mnts` (те же команды и коды выхода) | `openssl genpkey / pkey -pubout / dgst -sign|-verify` | VERIFIED: форматы файлов ключей, отпечатков и подписей не менялись (вектор 1 и 2 RFC 8032, 13 тестов `test_native_mpm_signing`) |

Версии на сервере разработки: `sqlite3 3.46.1`, `OpenSSL 3.5.5`; `gcc` есть, `go` лежит вне PATH (`tools/go-1.24.7`).

**Проверка наличия и версии.** Помощники проверяют программу при запуске: `sqlite3 program not found: install the sqlite3 package (version 3.35 or newer) or set MANTOS_SQLITE`, `sqlite3 program is too old: X.Y`, `openssl program not found: install OpenSSL 3.x or set MANTOS_OPENSSL`, `openssl program is too old: ...` (ошибка отвечает на `open` / приветствие `ERR`). `mantos dist` печатает найденные версии обеих программ.

**Поставка.** `mantos dist` без `--helpers` собирает `helpers/mhp-sqlite` и `helpers/mhp-tls` компилятором из `selfhost/helpers` (плюс `SHA256SUMS`, `MANIFEST`); gcc и go не нужны. `--helpers DIR` по-прежнему копирует готовые (в том числе старые C/Go) помощники.

**Что осталось и почему.**
- `experiments/syslib/helpers/sqlite_helper.c`, `tls_pipe.go`, `build.sh`, `pack.sh`, `SOURCES.lock`, `EXPECTED`, `vendor/` ОСТАВЛЕНЫ как необязательный «ускоренный» бэкенд (SQLite 3.54.1 из закреплённого amalgamation, статический, без внешних программ, нужен для изолированного корня без системных программ): их пока проверяют существующие тесты `tests/apps/test_helper_build.py` (воспроизводимая сборка) и классы `TestChroot`, `TestHttpsWithPrebuiltHelper` в `test_prebuilt_helpers.py` (запуск в корне без sqlite3/openssl/libc), а правило «тесты не удалять» и решение о выводе этих тестов принадлежат владельцу. Они НЕ входят ни в `dist`, ни в `artifacts`, ни в цепочку независимости (теперь отдельная строка в таблице «чего ещё требует полный выпуск»). Go-помощник подписи `experiments/syslib/helpers/sign` УДАЛЁН: все тесты подписи зелёные на openssl.
- Без `gcc`/`go` перечисленные тесты пропускаются с причиной (SKIP не засчитывается).

**Различия бэкенда `sqlite3` от C-помощника (явный список; все остальные тесты дают тот же вывод).**
1. Коды ошибок: оболочка отдаёт первичный код; расширенный восстанавливается для ограничений по тексту (NOT NULL 1299, CHECK 275, FOREIGN KEY 787, UNIQUE 2067 / PRIMARY KEY 1555 по первичному ключу таблицы); ошибки подготовки без кода в оболочке отдаются как 1.
2. (закрыто 2026-12-09) Имена столбцов пустого результата: для читающего запроса (SELECT, WITH, VALUES) помощник узнаёт имена, не исполняя запрос: `SELECT * FROM (SELECT 1) LEFT JOIN (<запрос>) ON 0` печатает заголовок; повторы имён подзапрос переименовывает (`id:1`), помощник это отменяет. Проверка «duplicate SQL column names» для пустого результата срабатывает как в эталоне. Остаток: оператор, не являющийся SELECT/WITH/VALUES и возвращающий строки (PRAGMA, EXPLAIN, `... RETURNING`), без строк имён не сообщает.
3. (закрыто 2026-12-09) NUL в тексте результата: читающий запрос оборачивается в `WITH q(c0..) AS (<запрос>) SELECT CASE WHEN текст с NUL THEN '@@N<случайная метка>'||hex(c) ...`, помощник разбирает hex и возвращает значение целиком (тест `test_nul_bytes_in_text_parameters_are_kept` печатает `len(row["name"])` и сами значения, как эталон). Параметры с NUL по-прежнему передаются как BLOB с `CAST(? AS TEXT)`. Остаток: то же, что в п. 2 (PRAGMA, EXPLAIN, RETURNING: значение обрывается на NUL).
4. (закрыто 2026-12-09) Отрицательный ноль: при оболочке со SQL-функциями math (проверяется один раз при open: `atan2(0.0, -0.0) > 3`) обёртка отдаёт метку, помощник возвращает `-0.0`. Без math-функций в сборке `sqlite3` остаётся `0.0`.
5. `exec`/`query` выполняют весь текст запроса (C-помощник подготавливал только первое выражение); `std.sqlite` второе выражение отвергает раньше. Строка `go` или `/` внутри SQL-текста для оболочки завершает выражение.
6. `changes` для не-DML выражения — то, что было у соединения (в C-помощнике так же, но запрос с параметрами сначала пишет их в `temp.sqlite_parameters`, и эта таблица видна SQL программы).
7. Версия SQLite — системная (3.46.1), не закреплённая 3.54.1.
8. До 61 параметра не ограничено помощником, но число полей строки протокола — 64, как раньше.

**Различия `openssl s_client` от Go-помощника.** Приветствие содержит имена OpenSSL (`OK TLSv1.3 TLS_AES_256_GCM_SHA384`); `--plain` самого `mhp-tls` (обычный TCP к имени хоста) не поддерживается и отвечает `ERR --plain is not supported ...` (для байтового ретранслятора нужен код копирования, которого в Mantos без изменений рантайма нет), но это больше не дефект клиентов: **обычный http к DNS-имени закрыт в клиентах** (`std.http`, `ecosystem/http` синхронный и асинхронный): имя разрешает неизменённая системная программа `getent ahostsv4 ИМЯ` (`ecosystem/helpers/helpers.mnts`, `resolve_ipv4`: кэш на процесс, таймаут запроса, поиск в `/usr/bin`, `/bin`, `/usr/local/bin`, PATH), затем прямое соединение `std.net`, без процесса-помощника. `$MANTOS_HOSTS_FILE` (файл формата `/etc/hosts`) читается первым — хук для тестов и песочниц без getent. Именованные ошибки: `cannot resolve the host name ИМЯ (getent ahostsv4 found no IPv4 address)` и `... the system program getent is not available (install libc-bin / glibc-common, or give an IPv4 address ...)`. Только IPv4 (как и раньше `std.net`). VERIFIED: `test_http_to_a_host_name_goes_through_the_helper` теперь выполняется всегда (имя `mantos-plain.test` из тестового hosts-файла против эталона с `localhost`), `test_unresolvable_name_is_a_named_error`; разрешение через настоящий `getent`/DNS в тесте не измерено (NOT MEASURED), кроме непроходимого случая `.invalid`; IPv6-имена и AAAA — NOT MEASURED. Программа-помощник `mhp-tls` требуется только для https; конец stdin не делает half-close TLS (`-ign_eof`: читает до закрытия сервером; `Connection: close`, который всегда шлёт `std.http`, этим не затронут), серверы, ждущие `close_notify` перед ответом, — NOT MEASURED. Проверка цепочки, имени хоста (`hostname mismatch`), SNI, закрепление `--ca` (только указанный файл), STARTTLS PostgreSQL — проверены тестами; mTLS не было и нет.

**Не измерено.** Скорость (лишний процесс между клиентом и `sqlite3`, ожидаем порядка десятков мкс на запрос вместо 13 мкс); работа в изолированном корне без системных программ с Mantos-помощниками (нужны `sqlite3`/`openssl` и их библиотеки); `sqlite3` и `openssl` других версий и на других платформах (только 3.46.1 и 3.5.5 на Linux x86-64); LibreSSL (отвергается как «not OpenSSL 3.x»).

### 5.x Догонка после слияния candidate-5 (2026-12-08)

Функциональные потери закрыты без ослабления проверок.

- Тексты TLS-ошибок `mhp-tls` приведены к виду Go (`tls: failed to verify certificate: x509: ...`, `x509: certificate signed by unknown authority`); приветствие `OK TLS 1.3 <cipher>`. Проверка сертификата не отключается (флага нет); `--ca FILE` доверяет только этому файлу.
- PostgreSQL: ответ `N` на SSLRequest даёт «server does not support TLS», режим `prefer` откатывается на открытое соединение, `require`/`verify-*` остаются ошибкой. Отсутствующий CA-файл: `tls: reading the CA file: open PATH: no such file or directory`.
- SQLite: из текстов ошибок убран суффикс ` (N)` оболочки `sqlite3` (приведено к тексту эталона). NUL внутри текстового результата и имена столбцов пустого результата: см. пункты 2-4 списка различий (закрыты для SELECT/WITH/VALUES).
- Подпись пакетов: `openssl dgst -sign/-verify` (Ed25519), в том числе для пустого сообщения.
- Обычный http к DNS-имени и `--plain`: имя разрешается в Mantos (`helpers.resolve_ipv4`: `MANTOS_HOSTS_FILE`, затем `getent ahostsv4`, кэш процесса, именованные ошибки), затем прямое TCP; помощник не нужен.
