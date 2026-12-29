# Bookmarks API - REST, OpenAPI, tokens

*English first, русская версия ниже.*

## English

A JSON REST API to save, tag and search bookmarks: accounts, API tokens (shown once, stored as a SHA-256 hash, with expiry and revocation), validation from schemas that OpenAPI publishes, paging, search, quotas, rate limits, `/openapi.json` and `/docs`.

Part of the YumiScript reference applications (`examples/reference_apps/`): everything the browser or a client receives is produced by this YumiScript program (std.web templates and handlers, std.database / SQLite); the only
other files are one small stylesheet / script served as static text. No Node, Python or other runtime is needed to run it.

### Build and run

```sh
# 1. a compiler from this repository (about 4 s) and the SQLite helper the apps use through std.database
./bootstrap/yumic-seed build selfhost/yumic.yus -o /tmp/yumic --profile=v3
mkdir -p /tmp/helpers && /tmp/yumic build selfhost/helpers/yhp_sqlite.yus -o /tmp/helpers/yhp-sqlite --profile=v3   # needs the sqlite3 command-line tool in PATH
# 2. the app (one static executable)
/tmp/yumic build examples/reference_apps/api/src/main.yus -o /tmp/api-app --profile=v3
# 3. run it
cd examples/reference_apps/api
cp env.example .env     # edit it (see the table below), then:
set -a; . ./.env; set +a
YUMI_HELPER_DIR=/tmp/helpers /tmp/api-app      # the first line printed is the address, e.g. http://127.0.0.1:8080
```

```sh
B=http://127.0.0.1:8080
curl -s -H 'Content-Type: application/json' -d '{"username":"alice","password":"a long password"}' $B/v1/users
TOKEN=$(curl -s -H 'Content-Type: application/json' -d '{"username":"alice","password":"a long password"}' $B/v1/tokens | sed 's/.*"token": "\([^"]*\)".*/\1/')
curl -s -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"url":"https://example.com/","title":"Example","tags":["demo"]}' $B/v1/bookmarks
curl -s -H "Authorization: Bearer $TOKEN" "$B/v1/bookmarks?tag=demo&limit=10"
```
Open `/docs` in a browser for the generated documentation, `/openapi.json` for the OpenAPI document.

### Settings (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `DATA_DIR` | `./data` | where the SQLite file is kept (created on start) |
| `YUMI_PORT` | `8080` | port (0 = any free port; the address is the first line printed) |
| `PUBLIC_HOST` | `(empty)` | the public host name behind your TLS proxy: Secure cookie, exact Host/Origin |
| `TRUST_PROXY` | `(empty)` | `1`: take the client address from `X-Forwarded-For` |
| `RATE_LIMIT` | `300` | requests per minute and client address (std.web rate limit) |
| `MAX_TOKENS` | `10` | live tokens per user |
| `MAX_BOOKMARKS` | `1000` | bookmarks per user |
| `AUTH_LIMIT` | `60` | requests per minute and address to /v1/users and /v1/tokens |
| `LOGIN_FAILURES, LOGIN_LOCKOUT` | `5, 900` | wrong passwords before a name+address is locked for that many seconds |
| `PASSWORD_ITERATIONS` | `600000` | PBKDF2 iterations of new passwords |

### Routes

| Route | What it does |
|---|---|
| `POST /v1/users` | register {username, password} |
| `POST /v1/tokens, GET /v1/tokens, DELETE /v1/tokens/:id` | sign in -> token (once); list and revoke tokens |
| `GET /v1/me` | who am I |
| `POST/GET /v1/bookmarks, GET/PATCH/DELETE /v1/bookmarks/:id` | bookmarks: `q`, `tag`, `limit` (1-100), `offset` |
| `GET /v1/tags` | tags with counts |
| `GET /health, /openapi.json, /docs` | status, OpenAPI 3.0.3 document, generated documentation page |

### Security and design notes

- Tokens: `mbk_` + 64 hex digits (256 random bits), sent as `Authorization: Bearer ...`; only the SHA-256 is stored; `days` (1-365, default 30) sets the expiry; revocation is immediate; a token in the query string, a cookie or another header is not accepted. The API sets no cookies.
- Authentication is checked before validation (an unauthenticated request with a broken body gets 401, not 422). Somebody else's id is always 404. Bodies must be `application/json`; a one-element array is not accepted where a single value is expected.
- Every error has one shape: `{"error": {"status", "code", "message", "fields"?, "request_id"}}`. CSP `default-src 'none'`; a request with a foreign `Origin` is refused (this API is for servers and tools, not for pages of other sites).

### Deployment

The program listens on 127.0.0.1 only (std.web). In production put a TLS reverse proxy (nginx, Caddy) in front of it and set `PUBLIC_HOST=your.host.name` (then the session cookie
is `Secure`/`__Host-`, and Host and Origin must match exactly) and `TRUST_PROXY=1` (the client address is taken from `X-Forwarded-For`, which only your proxy may set). Back up `DATA_DIR`
(one SQLite file plus its `-wal`/`-shm` files: copy it with `sqlite3 FILE ".backup OUT"` or while the app is stopped). The tables stand in `src/tables.yus`: a new column goes in there and is in the database at the next start.

### Tests

```sh
cd tests/apps && python3 -m unittest -v test_ref_api            # HTTP tests, a YumiScript unit test and the browser tests (Chromium via Playwright)
python3 tests/load/ref_soak.py --app api --minutes 10 --clients 50   # from the repository root: the soak test (the owner runs it for 60 minutes)
```
The harness builds the compiler from `bootstrap/yumic-seed`, builds the app and the SQLite helper, starts the app on a free port in a fresh data directory and talks to it over HTTP.
Browser tests need Python with Playwright and a Chromium (`YUMI_TEST_CHROME`); without them they are SKIPPED with the reason (a skip is not a pass).

Layout: `src/` (YumiScript sources: `main.yus`, `app.yus`, `store.yus` and so on), `templates/` and `static/` (where the app has pages), `tests/` (a YumiScript unit test),
`env.example` (the settings). Shared helpers are in `../common/` (forms and CSRF in `webkit.yus`, off-thread password hashing in `passwords.yus`).

---

## Русский

JSON REST API для сохранения, тегирования и поиска закладок: учётные записи, API-токены (показываются один раз, хранятся как SHA-256, со сроком и отзывом), проверка по схемам, которые публикует OpenAPI, страницы, поиск, квоты, лимиты частоты, `/openapi.json` и `/docs`.

Часть эталонных приложений YumiScript (`examples/reference_apps/`): всё, что получает браузер или клиент, создаёт эта программа на YumiScript (шаблоны и обработчики std.web, std.database / SQLite); остальное - один небольшой
файл стилей / скрипта, отдаваемый как статический текст. Для запуска не нужны Node, Python и другие среды.

### Сборка и запуск

```sh
# 1. компилятор из этого репозитория (около 4 с) и помощник SQLite, через который приложения работают с std.database
./bootstrap/yumic-seed build selfhost/yumic.yus -o /tmp/yumic --profile=v3
mkdir -p /tmp/helpers && /tmp/yumic build selfhost/helpers/yhp_sqlite.yus -o /tmp/helpers/yhp-sqlite --profile=v3   # нужна утилита sqlite3 в PATH
# 2. приложение (один статический исполняемый файл)
/tmp/yumic build examples/reference_apps/api/src/main.yus -o /tmp/api-app --profile=v3
# 3. запуск из каталога приложения (шаблоны, статика и миграции читаются из APP_ROOT)
cd examples/reference_apps/api
cp env.example .env     # отредактируйте (см. таблицу ниже), затем:
set -a; . ./.env; set +a
YUMI_HELPER_DIR=/tmp/helpers /tmp/api-app      # первая строка вывода - адрес, например http://127.0.0.1:8080
```

```sh
B=http://127.0.0.1:8080
curl -s -H 'Content-Type: application/json' -d '{"username":"alice","password":"a long password"}' $B/v1/users
TOKEN=$(curl -s -H 'Content-Type: application/json' -d '{"username":"alice","password":"a long password"}' $B/v1/tokens | sed 's/.*"token": "\([^"]*\)".*/\1/')
curl -s -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"url":"https://example.com/","title":"Example","tags":["demo"]}' $B/v1/bookmarks
curl -s -H "Authorization: Bearer $TOKEN" "$B/v1/bookmarks?tag=demo&limit=10"
```
Откройте `/docs` в браузере - страница документации создаётся автоматически; `/openapi.json` - документ OpenAPI.

### Настройки (переменные окружения)

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `DATA_DIR` | `./data` | где лежит файл SQLite (создаётся при старте) |
| `YUMI_PORT` | `8080` | порт (0 - любой свободный; адрес - первая выведенная строка) |
| `PUBLIC_HOST` | `(empty)` | публичное имя хоста за вашим TLS-прокси: Secure-cookie, точные Host/Origin |
| `TRUST_PROXY` | `(empty)` | `1`: брать адрес клиента из `X-Forwarded-For` |
| `RATE_LIMIT` | `300` | запросов в минуту с одного адреса (лимит std.web) |
| `MAX_TOKENS` | `10` | действующих токенов на пользователя |
| `MAX_BOOKMARKS` | `1000` | закладок на пользователя |
| `AUTH_LIMIT` | `60` | запросов в минуту с адреса к /v1/users и /v1/tokens |
| `LOGIN_FAILURES, LOGIN_LOCKOUT` | `5, 900` | неверных паролей до блокировки пары имя+адрес на столько секунд |
| `PASSWORD_ITERATIONS` | `600000` | итераций PBKDF2 для новых паролей |

### Маршруты

| Маршрут | Что делает |
|---|---|
| `POST /v1/users` | регистрация {username, password} |
| `POST /v1/tokens, GET /v1/tokens, DELETE /v1/tokens/:id` | вход -> токен (один раз); список и отзыв токенов |
| `GET /v1/me` | кто я |
| `POST/GET /v1/bookmarks, GET/PATCH/DELETE /v1/bookmarks/:id` | закладки: `q`, `tag`, `limit` (1-100), `offset` |
| `GET /v1/tags` | теги со счётчиками |
| `GET /health, /openapi.json, /docs` | статус, документ OpenAPI 3.0.3, страница документации |

### Безопасность и устройство

- Токены: `mbk_` + 64 hex-цифры (256 случайных бит), передаются как `Authorization: Bearer ...`; хранится только SHA-256; `days` (1-365, по умолчанию 30) задаёт срок; отзыв действует сразу; токен в строке запроса, cookie или другом заголовке не принимается. API не ставит cookie.
- Аутентификация проверяется до валидации (запрос без токена с битым телом получает 401, а не 422). Чужой id всегда даёт 404. Тела - только `application/json`; массив из одного элемента не принимается там, где ждут одно значение.
- У всех ошибок один вид: `{"error": {"status", "code", "message", "fields"?, "request_id"}}`. CSP `default-src 'none'`; запрос с чужим `Origin` отклоняется (API для серверов и утилит, не для страниц чужих сайтов).

### Развёртывание

Программа слушает только 127.0.0.1 (std.web). В продакшене поставьте перед ней TLS-прокси (nginx, Caddy) и задайте `PUBLIC_HOST=ваш.домен` (тогда cookie сессии `Secure`/`__Host-`,
а Host и Origin должны совпадать точно) и `TRUST_PROXY=1` (адрес клиента берётся из `X-Forwarded-For`, который вправе ставить только ваш прокси). Делайте резервные копии `DATA_DIR`
(один файл SQLite и его `-wal`/`-shm`: копируйте через `sqlite3 ФАЙЛ ".backup КОПИЯ"` или при остановленном приложении). Таблицы описаны в `src/tables.yus`: новая колонка пишется туда и появляется в базе при следующем старте.

### Тесты

```sh
cd tests/apps && python3 -m unittest -v test_ref_api            # HTTP-тесты, юнит-тест на YumiScript и браузерные тесты (Chromium через Playwright)
python3 tests/load/ref_soak.py --app api --minutes 10 --clients 50   # из корня репозитория: длительный тест (владелец гоняет его 60 минут)
```
Стенд собирает компилятор из `bootstrap/yumic-seed`, собирает приложение и помощник SQLite, запускает приложение на свободном порту в чистом каталоге данных и говорит с ним по HTTP.
Браузерным тестам нужны Python с Playwright и Chromium (`YUMI_TEST_CHROME`); без них они ПРОПУСКАЮТСЯ с указанием причины (пропуск - не успех).

Состав: `src/` (исходники на YumiScript: `main.yus`, `app.yus`, `store.yus` и т. д.), `templates/` и `static/` (если у приложения есть страницы), `tests/` (юнит-тест на YumiScript),
`env.example` (настройки). Общие помощники - в `../common/` (формы и CSRF в `webkit.yus`, хеширование паролей вне основного потока в `passwords.yus`).
