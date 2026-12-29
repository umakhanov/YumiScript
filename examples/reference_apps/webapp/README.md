# Taskpad - accounts, sessions and CRUD

*English first, русская версия ниже.*

## English

A server-rendered web application: register, sign in and out, change the password, delete the account, and a private task list with create / edit / complete / delete, filters, search and pages.

Part of the YumiScript reference applications (`examples/reference_apps/`): everything the browser or a client receives is produced by this YumiScript program (std.web handlers, std.ui pages, std.database / SQLite); there is no hand-written HTML, CSS or JavaScript. No Node, Python or other runtime is needed to run it.

### Build and run

```sh
# 1. a compiler from this repository (about 4 s) and the SQLite helper the apps use through std.database
./bootstrap/yumic-seed build selfhost/yumic.yus -o /tmp/yumic --profile=v3
mkdir -p /tmp/helpers && /tmp/yumic build selfhost/helpers/yhp_sqlite.yus -o /tmp/helpers/yhp-sqlite --profile=v3   # needs the sqlite3 command-line tool in PATH
# 2. the app (one static executable)
/tmp/yumic build examples/reference_apps/webapp/src/main.yus -o /tmp/webapp-app --profile=v3
# 3. run it
cd examples/reference_apps/webapp
cp env.example .env     # edit it (see the table below), then:
set -a; . ./.env; set +a
YUMI_HELPER_DIR=/tmp/helpers /tmp/webapp-app      # the first line printed is the address, e.g. http://127.0.0.1:8080
```



### Settings (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `DATA_DIR` | `./data` | where the SQLite file is kept (created on start) |
| `YUMI_PORT` | `8080` | port (0 = any free port; the address is the first line printed) |
| `PUBLIC_HOST` | `(empty)` | the public host name behind your TLS proxy: Secure cookie, exact Host/Origin |
| `TRUST_PROXY` | `(empty)` | `1`: take the client address from `X-Forwarded-For` |
| `RATE_LIMIT` | `300` | requests per minute and client address (std.web rate limit) |
| `AUTH_LIMIT` | `20` | requests per minute and address to /login and /register |
| `LOGIN_FAILURES` | `5` | wrong passwords before a name+address is locked |
| `LOGIN_LOCKOUT` | `900` | lock time in seconds |
| `PASSWORD_ITERATIONS` | `600000` | PBKDF2-HMAC-SHA256 iterations of new passwords (tests use 1000) |

### Routes

| Route | What it does |
|---|---|
| `GET /, /health` | landing page, JSON status |
| `GET/POST /register, /login; POST /logout` | accounts and sessions (rate limited) |
| `GET/POST /tasks, GET/POST /tasks/:id/edit, POST /tasks/:id/toggle, POST /tasks/:id/delete` | CRUD of the signed-in user's tasks |
| `GET /account, POST /account/password, POST /account/delete` | account page |

### Security and design notes

- Passwords: PBKDF2-HMAC-SHA256, random 128-bit salt, record `pbkdf2-sha256$ITER$SALT$HASH`; the hashing runs in a child process (the app's own executable started with `--kdf-worker`), so a 0.3 s derivation does not stop other requests; an unknown name costs the same as a wrong password.
- Sessions: HttpOnly SameSite=Strict cookie, 30 min idle / 8 h absolute, the id changes at sign-in, destroyed at sign-out, all sessions of a user end when the account is deleted.
- Every state-changing form carries a session CSRF token (and std.web checks Origin); every query that touches a task names its owner, so another user's task is a 404; `next` / `return_to` accept only local paths.

### Deployment

The program listens on 127.0.0.1 only (std.web). In production put a TLS reverse proxy (nginx, Caddy) in front of it and set `PUBLIC_HOST=your.host.name` (then the session cookie
is `Secure`/`__Host-`, and Host and Origin must match exactly) and `TRUST_PROXY=1` (the client address is taken from `X-Forwarded-For`, which only your proxy may set). Back up `DATA_DIR`
(one SQLite file plus its `-wal`/`-shm` files: copy it with `sqlite3 FILE ".backup OUT"` or while the app is stopped). The tables stand in `src/tables.yus`: a new column goes in there and is in the database at the next start.

### Tests

```sh
cd tests/apps && python3 -m unittest -v test_ref_webapp            # HTTP tests, a YumiScript unit test and the browser tests (Chromium via Playwright)
python3 tests/load/ref_soak.py --app webapp --minutes 10 --clients 50   # from the repository root: the soak test (the owner runs it for 60 minutes)
```
The harness builds the compiler from `bootstrap/yumic-seed`, builds the app and the SQLite helper, starts the app on a free port in a fresh data directory and talks to it over HTTP.
Browser tests need Python with Playwright and a Chromium (`YUMI_TEST_CHROME`); without them they are SKIPPED with the reason (a skip is not a pass).

Layout: `src/` (YumiScript sources: `main.yus`, `app.yus`, `views.yus` (the pages), `store.yus` and so on), `tests/` (a YumiScript unit test),
`env.example` (the settings). Shared helpers are in `../common/` (forms and CSRF in `webkit.yus`, off-thread password hashing in `passwords.yus`).

---

## Русский

Веб-приложение с отрисовкой на сервере: регистрация, вход и выход, смена пароля, удаление учётной записи и личный список задач: создание, правка, отметка, удаление, фильтры, поиск, страницы.

Часть эталонных приложений YumiScript (`examples/reference_apps/`): всё, что получает браузер или клиент, создаёт эта программа на YumiScript (обработчики std.web, страницы std.ui, std.database / SQLite); рукописных HTML, CSS и JavaScript нет.
 Для запуска не нужны Node, Python и другие среды.

### Сборка и запуск

```sh
# 1. компилятор из этого репозитория (около 4 с) и помощник SQLite, через который приложения работают с std.database
./bootstrap/yumic-seed build selfhost/yumic.yus -o /tmp/yumic --profile=v3
mkdir -p /tmp/helpers && /tmp/yumic build selfhost/helpers/yhp_sqlite.yus -o /tmp/helpers/yhp-sqlite --profile=v3   # нужна утилита sqlite3 в PATH
# 2. приложение (один статический исполняемый файл)
/tmp/yumic build examples/reference_apps/webapp/src/main.yus -o /tmp/webapp-app --profile=v3
# 3. запуск из каталога приложения (миграции читаются из APP_ROOT)
cd examples/reference_apps/webapp
cp env.example .env     # отредактируйте (см. таблицу ниже), затем:
set -a; . ./.env; set +a
YUMI_HELPER_DIR=/tmp/helpers /tmp/webapp-app      # первая строка вывода - адрес, например http://127.0.0.1:8080
```



### Настройки (переменные окружения)

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `DATA_DIR` | `./data` | где лежит файл SQLite (создаётся при старте) |
| `YUMI_PORT` | `8080` | порт (0 - любой свободный; адрес - первая выведенная строка) |
| `PUBLIC_HOST` | `(empty)` | публичное имя хоста за вашим TLS-прокси: Secure-cookie, точные Host/Origin |
| `TRUST_PROXY` | `(empty)` | `1`: брать адрес клиента из `X-Forwarded-For` |
| `RATE_LIMIT` | `300` | запросов в минуту с одного адреса (лимит std.web) |
| `AUTH_LIMIT` | `20` | запросов в минуту с адреса к /login и /register |
| `LOGIN_FAILURES` | `5` | неверных паролей до блокировки пары имя+адрес |
| `LOGIN_LOCKOUT` | `900` | время блокировки, секунды |
| `PASSWORD_ITERATIONS` | `600000` | итераций PBKDF2-HMAC-SHA256 для новых паролей (тесты берут 1000) |

### Маршруты

| Маршрут | Что делает |
|---|---|
| `GET /, /health` | главная, статус в JSON |
| `GET/POST /register, /login; POST /logout` | учётные записи и сессии (с лимитом частоты) |
| `GET/POST /tasks, GET/POST /tasks/:id/edit, POST /tasks/:id/toggle, POST /tasks/:id/delete` | CRUD задач вошедшего пользователя |
| `GET /account, POST /account/password, POST /account/delete` | страница учётной записи |

### Безопасность и устройство

- Пароли: PBKDF2-HMAC-SHA256, случайная 128-битная соль, запись `pbkdf2-sha256$ИТЕР$СОЛЬ$ХЕШ`; хеширование идёт в дочернем процессе (тот же исполняемый файл с `--kdf-worker`), поэтому вычисление в 0,3 с не останавливает остальные запросы; неизвестное имя обходится так же дорого, как неверный пароль.
- Сессии: cookie HttpOnly SameSite=Strict, 30 мин простоя / 8 ч всего, идентификатор меняется при входе, уничтожается при выходе, при удалении аккаунта все сессии пользователя завершаются.
- Каждая форма с изменением состояния несёт CSRF-токен сессии (и std.web проверяет Origin); каждый запрос к задаче называет владельца, поэтому чужая задача - это 404; `next` / `return_to` принимают только локальные пути.

### Развёртывание

Программа слушает только 127.0.0.1 (std.web). В продакшене поставьте перед ней TLS-прокси (nginx, Caddy) и задайте `PUBLIC_HOST=ваш.домен` (тогда cookie сессии `Secure`/`__Host-`,
а Host и Origin должны совпадать точно) и `TRUST_PROXY=1` (адрес клиента берётся из `X-Forwarded-For`, который вправе ставить только ваш прокси). Делайте резервные копии `DATA_DIR`
(один файл SQLite и его `-wal`/`-shm`: копируйте через `sqlite3 ФАЙЛ ".backup КОПИЯ"` или при остановленном приложении). Таблицы описаны в `src/tables.yus`: новая колонка пишется туда и появляется в базе при следующем старте.

### Тесты

```sh
cd tests/apps && python3 -m unittest -v test_ref_webapp            # HTTP-тесты, юнит-тест на YumiScript и браузерные тесты (Chromium через Playwright)
python3 tests/load/ref_soak.py --app webapp --minutes 10 --clients 50   # из корня репозитория: длительный тест (владелец гоняет его 60 минут)
```
Стенд собирает компилятор из `bootstrap/yumic-seed`, собирает приложение и помощник SQLite, запускает приложение на свободном порту в чистом каталоге данных и говорит с ним по HTTP.
Браузерным тестам нужны Python с Playwright и Chromium (`YUMI_TEST_CHROME`); без них они ПРОПУСКАЮТСЯ с указанием причины (пропуск - не успех).

Состав: `src/` (исходники на YumiScript: `main.yus`, `app.yus`, `views.yus` (страницы), `store.yus` и т. д.), `tests/` (юнит-тест на YumiScript),
`env.example` (настройки). Общие помощники - в `../common/` (формы и CSRF в `webkit.yus`, хеширование паролей вне основного потока в `passwords.yus`).
