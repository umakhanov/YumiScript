# YumiScript Market - a shop with a local payment simulator

*English first, русская версия ниже.*

## English

A demo shop: 12 demo products in 4 categories, catalogue with search / category / sort / pages, product pages, a session cart, checkout, a LOCAL payment simulator with signed events, order pages and an admin area (orders, status changes, stock and prices, new products). Orders and payments are stored in SQLite; money is integer cents.

Part of the YumiScript reference applications (`examples/reference_apps/`): everything the browser or a client receives is produced by this YumiScript program (std.web handlers, std.ui pages, std.database / SQLite); there is no hand-written HTML, CSS or JavaScript. No Node, Python or other runtime is needed to run it.

### Build and run

```sh
# 1. a compiler from this repository (about 4 s) and the SQLite helper the apps use through std.database
./bootstrap/yumic-seed build selfhost/yumic.yus -o /tmp/yumic --profile=v3
mkdir -p /tmp/helpers && /tmp/yumic build selfhost/helpers/yhp_sqlite.yus -o /tmp/helpers/yhp-sqlite --profile=v3   # needs the sqlite3 command-line tool in PATH
# 2. the app (one static executable)
/tmp/yumic build examples/reference_apps/shop/src/main.yus -o /tmp/shop-app --profile=v3
# 3. run it
cd examples/reference_apps/shop
cp env.example .env     # edit it (see the table below), then:
set -a; . ./.env; set +a
YUMI_HELPER_DIR=/tmp/helpers /tmp/shop-app      # the first line printed is the address, e.g. http://127.0.0.1:8080
```

Demo data: 12 products come from `src/tables.yus` (one is sold out, one has 3 left). Set `ADMIN_PASSWORD` to use `/admin/login`.

### Settings (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `DATA_DIR` | `./data` | where the SQLite file is kept (created on start) |
| `YUMI_PORT` | `8080` | port (0 = any free port; the address is the first line printed) |
| `PUBLIC_HOST` | `(empty)` | the public host name behind your TLS proxy: Secure cookie, exact Host/Origin |
| `TRUST_PROXY` | `(empty)` | `1`: take the client address from `X-Forwarded-For` |
| `RATE_LIMIT` | `300` | requests per minute and client address (std.web rate limit) |
| `ADMIN_USER` | `admin` | name of the admin |
| `ADMIN_PASSWORD` | `(empty)` | password of the admin; EMPTY = the admin area is switched off |
| `PAYMENT_WEBHOOK_SECRET` | `(random per start)` | shared secret that signs payment events; set it only if an outside party must call /webhooks/payment |
| `PENDING_SECONDS` | `1800` | an unpaid order is cancelled (goods back in stock) after this many seconds |
| `AUTH_LIMIT / ADMIN_LIMIT / WEBHOOK_LIMIT` | `20 / 120 / 120` | requests per minute and address to the admin sign-in / admin area / webhook |
| `LOGIN_FAILURES, LOGIN_LOCKOUT` | `5, 900` | login guard of the admin sign-in |
| `PASSWORD_ITERATIONS` | `600000` | PBKDF2 iterations of the admin password record |

### Routes

| Route | What it does |
|---|---|
| `GET /, /catalog, /product/:slug` | catalogue and product pages |
| `GET /cart, POST /cart/add, /cart/update, /cart/remove` | the cart (in the session) |
| `GET/POST /checkout, GET/POST /pay/:ref, GET /order/:ref, POST /order/:ref/retry` | delivery form, card form (simulator), order status, try again |
| `POST /webhooks/payment` | signed payment event (HMAC-SHA256 in `X-Signature`), applied once per event id |
| `GET/POST /admin/login, POST /admin/logout, GET /admin, /admin/orders, /admin/orders/:id, POST /admin/orders/:id/status, GET/POST /admin/products, POST /admin/products/:id` | admin area |

### Security and design notes

- Payment simulator (src/payments.yus): NO real provider, key or network. Test cards: `4242 4242 4242 4242` approved, `4000 0000 0000 0002` declined, `4000 0000 0000 9995` insufficient funds; any other valid number is declined. The card number is checked (Luhn, expiry, CVC), handed to the simulator and never stored or logged; only the last four digits are kept.
- The simulator reports the result as a JSON event signed with HMAC-SHA256 over its exact bytes; the shop verifies the signature in constant time, checks the amount, and applies each event id once (a duplicate changes nothing). The same function serves `POST /webhooks/payment`.
- Stock is taken with a conditional UPDATE inside the transaction that creates the order, so two buyers of the last item cannot both get it; goods go back when a payment fails, an order is cancelled, refunded or expires; prices are always read from the database, never from the browser.
- Admin: sign-in with a login guard and rate limit, session id rotated at sign-in, CSRF token on every action; customer-supplied text is escaped everywhere.

### Deployment

The program listens on 127.0.0.1 only (std.web). In production put a TLS reverse proxy (nginx, Caddy) in front of it and set `PUBLIC_HOST=your.host.name` (then the session cookie
is `Secure`/`__Host-`, and Host and Origin must match exactly) and `TRUST_PROXY=1` (the client address is taken from `X-Forwarded-For`, which only your proxy may set). Back up `DATA_DIR`
(one SQLite file plus its `-wal`/`-shm` files: copy it with `sqlite3 FILE ".backup OUT"` or while the app is stopped). The tables stand in `src/tables.yus`: a new column goes in there and is in the database at the next start.

### Tests

```sh
cd tests/apps && python3 -m unittest -v test_ref_shop            # HTTP tests, a YumiScript unit test and the browser tests (Chromium via Playwright)
python3 tests/load/ref_soak.py --app shop --minutes 10 --clients 50   # from the repository root: the soak test (the owner runs it for 60 minutes)
```
The harness builds the compiler from `bootstrap/yumic-seed`, builds the app and the SQLite helper, starts the app on a free port in a fresh data directory and talks to it over HTTP.
Browser tests need Python with Playwright and a Chromium (`YUMI_TEST_CHROME`); without them they are SKIPPED with the reason (a skip is not a pass).

Layout: `src/` (YumiScript sources: `main.yus`, `app.yus`, `views.yus` (the pages), `store.yus` and so on), `tests/` (a YumiScript unit test),
`env.example` (the settings). Shared helpers are in `../common/` (forms and CSRF in `webkit.yus`, off-thread password hashing in `passwords.yus`).

---

## Русский

Демо-магазин: 12 демо-товаров в 4 категориях, каталог с поиском / категорией / сортировкой / страницами, страницы товаров, корзина в сессии, оформление заказа, ЛОКАЛЬНЫЙ симулятор оплаты с подписанными событиями, страницы заказов и админка (заказы, смена статусов, остатки и цены, новые товары). Заказы и платежи хранятся в SQLite; деньги - целые центы.

Часть эталонных приложений YumiScript (`examples/reference_apps/`): всё, что получает браузер или клиент, создаёт эта программа на YumiScript (обработчики std.web, страницы std.ui, std.database / SQLite); рукописных HTML, CSS и JavaScript нет.
 Для запуска не нужны Node, Python и другие среды.

### Сборка и запуск

```sh
# 1. компилятор из этого репозитория (около 4 с) и помощник SQLite, через который приложения работают с std.database
./bootstrap/yumic-seed build selfhost/yumic.yus -o /tmp/yumic --profile=v3
mkdir -p /tmp/helpers && /tmp/yumic build selfhost/helpers/yhp_sqlite.yus -o /tmp/helpers/yhp-sqlite --profile=v3   # нужна утилита sqlite3 в PATH
# 2. приложение (один статический исполняемый файл)
/tmp/yumic build examples/reference_apps/shop/src/main.yus -o /tmp/shop-app --profile=v3
# 3. запуск из каталога приложения (миграции читаются из APP_ROOT)
cd examples/reference_apps/shop
cp env.example .env     # отредактируйте (см. таблицу ниже), затем:
set -a; . ./.env; set +a
YUMI_HELPER_DIR=/tmp/helpers /tmp/shop-app      # первая строка вывода - адрес, например http://127.0.0.1:8080
```

Демо-данные: 12 товаров стоят в `src/tables.yus` (один распродан, у другого осталось 3). Задайте `ADMIN_PASSWORD`, чтобы войти на `/admin/login`.

### Настройки (переменные окружения)

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `DATA_DIR` | `./data` | где лежит файл SQLite (создаётся при старте) |
| `YUMI_PORT` | `8080` | порт (0 - любой свободный; адрес - первая выведенная строка) |
| `PUBLIC_HOST` | `(empty)` | публичное имя хоста за вашим TLS-прокси: Secure-cookie, точные Host/Origin |
| `TRUST_PROXY` | `(empty)` | `1`: брать адрес клиента из `X-Forwarded-For` |
| `RATE_LIMIT` | `300` | запросов в минуту с одного адреса (лимит std.web) |
| `ADMIN_USER` | `admin` | имя администратора |
| `ADMIN_PASSWORD` | `(empty)` | пароль администратора; ПУСТО = админка выключена |
| `PAYMENT_WEBHOOK_SECRET` | `(random per start)` | общий секрет подписи событий оплаты; задавайте, только если /webhooks/payment должен вызывать кто-то снаружи |
| `PENDING_SECONDS` | `1800` | неоплаченный заказ отменяется (товар возвращается) через столько секунд |
| `AUTH_LIMIT / ADMIN_LIMIT / WEBHOOK_LIMIT` | `20 / 120 / 120` | запросов в минуту с адреса: вход в админку / админка / вебхук |
| `LOGIN_FAILURES, LOGIN_LOCKOUT` | `5, 900` | защита входа администратора |
| `PASSWORD_ITERATIONS` | `600000` | итераций PBKDF2 для записи пароля администратора |

### Маршруты

| Маршрут | Что делает |
|---|---|
| `GET /, /catalog, /product/:slug` | каталог и страницы товаров |
| `GET /cart, POST /cart/add, /cart/update, /cart/remove` | корзина (в сессии) |
| `GET/POST /checkout, GET/POST /pay/:ref, GET /order/:ref, POST /order/:ref/retry` | доставка, форма карты (симулятор), статус заказа, повторить |
| `POST /webhooks/payment` | подписанное событие оплаты (HMAC-SHA256 в `X-Signature`), применяется один раз на id события |
| `GET/POST /admin/login, POST /admin/logout, GET /admin, /admin/orders, /admin/orders/:id, POST /admin/orders/:id/status, GET/POST /admin/products, POST /admin/products/:id` | админка |

### Безопасность и устройство

- Симулятор оплаты (src/payments.yus): НИКАКОГО настоящего провайдера, ключей и сети. Тестовые карты: `4242 4242 4242 4242` - успех, `4000 0000 0000 0002` - отказ банка, `4000 0000 0000 9995` - недостаточно средств; любой другой корректный номер отклоняется. Номер проверяется (Луна, срок, CVC), передаётся симулятору и нигде не хранится и не пишется в журнал; сохраняются только последние четыре цифры.
- Симулятор сообщает результат JSON-событием, подписанным HMAC-SHA256 по его точным байтам; магазин проверяет подпись за постоянное время, сверяет сумму и применяет каждый id события один раз (повтор ничего не меняет). Эту же функцию использует `POST /webhooks/payment`.
- Остаток списывается условным UPDATE в транзакции создания заказа, поэтому двое покупателей последней штуки не получат её оба; товар возвращается при неудачной оплате, отмене, возврате и истечении времени; цены всегда берутся из базы, а не из браузера.
- Админка: вход с защитой от подбора и лимитом частоты, идентификатор сессии меняется при входе, CSRF-токен на каждом действии; текст, введённый покупателем, везде экранируется.

### Развёртывание

Программа слушает только 127.0.0.1 (std.web). В продакшене поставьте перед ней TLS-прокси (nginx, Caddy) и задайте `PUBLIC_HOST=ваш.домен` (тогда cookie сессии `Secure`/`__Host-`,
а Host и Origin должны совпадать точно) и `TRUST_PROXY=1` (адрес клиента берётся из `X-Forwarded-For`, который вправе ставить только ваш прокси). Делайте резервные копии `DATA_DIR`
(один файл SQLite и его `-wal`/`-shm`: копируйте через `sqlite3 ФАЙЛ ".backup КОПИЯ"` или при остановленном приложении). Таблицы описаны в `src/tables.yus`: новая колонка пишется туда и появляется в базе при следующем старте.

### Тесты

```sh
cd tests/apps && python3 -m unittest -v test_ref_shop            # HTTP-тесты, юнит-тест на YumiScript и браузерные тесты (Chromium через Playwright)
python3 tests/load/ref_soak.py --app shop --minutes 10 --clients 50   # из корня репозитория: длительный тест (владелец гоняет его 60 минут)
```
Стенд собирает компилятор из `bootstrap/yumic-seed`, собирает приложение и помощник SQLite, запускает приложение на свободном порту в чистом каталоге данных и говорит с ним по HTTP.
Браузерным тестам нужны Python с Playwright и Chromium (`YUMI_TEST_CHROME`); без них они ПРОПУСКАЮТСЯ с указанием причины (пропуск - не успех).

Состав: `src/` (исходники на YumiScript: `main.yus`, `app.yus`, `views.yus` (страницы), `store.yus` и т. д.), `tests/` (юнит-тест на YumiScript),
`env.example` (настройки). Общие помощники - в `../common/` (формы и CSRF в `webkit.yus`, хеширование паролей вне основного потока в `passwords.yus`).
