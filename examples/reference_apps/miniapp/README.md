# miniapp: Telegram Mini App на YumiScript / Telegram Mini App in YumiScript

[Русский](#русский) | [English](#english)

---

## Русский

Страница, которая открывается внутри Telegram (Mini App), и её сервер: проверка `initData`, пользовательская сессия, JSON API и SQLite. Один нативный бинарник на YumiScript;
страница — программа на YumiScript (`src/client.yus`, `std.ui`), которую сервер отдаёт браузеру (`web.program`). HTML, CSS и JavaScript в проекте нет. Ни Node, ни Python во время работы не нужны.
Небольшая настоящая функция: **список задач с очками**. За первое завершение задачи начисляется награда (по умолчанию 10), раз в сутки (UTC) можно забрать бонус (5);
повторное завершение той же задачи очков не даёт. Данные у каждого пользователя свои.

### Как это работает

1. Telegram открывает страницу и даёт ей `Telegram.WebApp.initData`, строку вида `query_id=...&user={...}&auth_date=...&hash=...`.
2. Страница отправляет её серверу: `POST /api/session` с заголовком `Authorization: tma <initData>`.
3. Сервер проверяет подпись ровно так, как описано в документации Telegram: `secret = HMAC_SHA256(ключ="WebAppData", сообщение=токен бота)`, `hash = HMAC_SHA256(ключ=secret, сообщение=строки "ключ=значение" без поля hash, отсортированные по ключу и склеенные через \n)`,
   сравнение постоянное по времени; `auth_date` не старше `--init-max-age` (86400 с) и не из будущего. Ответ: `401 {"error": "missing" | "invalid" | "expired"}` или токен сессии.
4. Токен сессии (`std.telegram.session_token`, HMAC с `--session-secret`, срок `--ttl`, 3600 с) передаётся дальше в `Authorization: Bearer ...`. Выход (`POST /api/logout`) отзывает токен (список отозванных хранится в SQLite и переживает перезапуск).
   Когда токен истёк, страница молча входит заново тем же `initData` и повторяет запрос.

Токен бота (`TELEGRAM_BOT_TOKEN`) и `--session-secret` нигде не печатаются.

### Интерфейс в Telegram

- Цвета берутся из `Telegram.WebApp.themeParams` (переменные CSS `--bg --text --hint --link --btn --btn-text --bg2 --bad`), светлая/тёмная схема из `colorScheme`; при событии `themeChanged` цвета обновляются на лету; без параметров темы действуют встроенные цвета.
- Главная кнопка Telegram (`MainButton`) работает как «Add task»: показывается, когда в поле есть текст; собственная кнопка страницы в этом случае скрыта.
- `BackButton` показывается на экране статистики и возвращает к списку. Вибро-отклик (`HapticFeedback`) на успех.
- Вёрстка для телефона (поле ввода 16 px, цели нажатия не меньше 40 px, нет горизонтальной прокрутки), на компьютере колонка по центру.
- Страница в окне Telegram Web: сервер разрешает встраивание только страницам `web.telegram.org`, `webk.telegram.org`, `webz.telegram.org` (`frame-ancestors`, `web.embed`); заголовка `X-Frame-Options: DENY` нет.
- Вне Telegram страница показывает «Open this page from Telegram…» и ничего не запрашивает у API.

**Про обычный браузер и тесты.** Настоящий скрипт `https://telegram.org/js/telegram-web-app.js` подключён в странице и в бою грузится с telegram.org. Тесты не ходят в сеть:
они подменяют ответ на этот адрес локальной заглушкой `tests/fixtures/telegram_stub.js` (объект `window.Telegram.WebApp` с `initData`, `themeParams`, `MainButton`, `BackButton` и т. д.),
а `initData` с настоящей подписью (на выдуманном токене) выдают сами. Заглушку можно так же подключить вручную, чтобы пробовать страницу в обычном браузере (в инструментах разработчика, через перехват запроса). Приложение само заглушку не отдаёт.
Тесты показывают, что страница и сервер работают вместе в обычном Chromium; как это выглядит и ведёт себя в настоящих клиентах Telegram, ими НЕ проверено.

### Сборка и запуск

```sh
yumic build src/main.yus -o miniapp --profile=v3
export YUMI_HELPER_DIR=/путь/к/каталогу/с/помощниками
export TELEGRAM_BOT_TOKEN=...                 # токен бота, которому принадлежит Mini App (проверка подписи initData)
export MINIAPP_SESSION_SECRET=...             # случайная строка от 16 символов (подпись токенов сессии)
./miniapp --port 8082 --db miniapp.db
# -> http://127.0.0.1:8082
```

Telegram открывает только `https://`-страницы: поставьте обратный прокси с HTTPS (программа слушает `127.0.0.1`), укажите его адрес в BotFather (кнопка меню бота или Mini App) и в кнопке `web_app` бота.
Пошаговая инструкция с настоящим токеном: `docs/stages/H8B_OWNER_STEPS.md`. Параметры: `./miniapp --help`, каждый есть как `MINIAPP_<ИМЯ>`; `--print-config` скрывает секреты.

### API

| Запрос | Ответ |
|---|---|
| `POST /api/session` (`Authorization: tma <initData>`) | `200 {"token","expires_in","user","start_param"}`, `401 missing/invalid/expired` |
| `POST /api/logout` | `200 {"ok":true}`, повторно `401` |
| `GET /api/me` | `{"user","points","open","done"}` |
| `GET /api/tasks`, `POST /api/tasks {"title"}` | список и очки; `201 {"task","points"}`, `422 bad_title`, `409 limit` (`--max-open`, по умолчанию 50 открытых) |
| `POST /api/tasks/ID/toggle` | `{"task","awarded","points"}`; `404` для чужой или несуществующей задачи |
| `DELETE /api/tasks/ID` | `{"ok":true}` или `404` |
| `POST /api/bonus` | `{"awarded","points"}` или `409 already_claimed` |
| `GET /`, `GET /health`, `GET /metrics` | страница, проверка, счётчики |

Всё кроме `/api/session` требует `Authorization: Bearer <token>` (`401 unauthorized`). Лимит запросов к `/api`: `--api-rate` в минуту на адрес (429).
CSP: `default-src 'none'`, скрипты только по хэшу встроенного блока и `https://telegram.org`, `connect-src 'self'`; текст задач вставляется только через `textContent`.

### Проверка

```sh
cd tests/apps
python3 -m unittest -v test_ref_miniapp            # протокол и HTTP: initData (верная, подделанная, просроченная, чужого бота, из будущего, дубли полей...), сессии, API, CSP
python3 -m unittest -v test_ref_miniapp_browser    # Chromium 375x667 и 1280x800 с заглушкой Telegram (нужны Playwright и YUMI_TEST_CHROME)
# нагрузочный прогон (10 минут; для длинного прогона --minutes 60):
python3 soak_ref_miniapp.py --binary ./miniapp --minutes 10
```

Без Playwright или Chromium браузерные тесты пропускаются с пояснением; пропуск не считается пройденной проверкой.

### Устройство

`src/main.yus` (настройки, проверка `initData`, сессии, API), `src/store.yus` (SQLite), `src/client.yus` (страница), `tests/fixtures/telegram_stub.js`, `tests/apps/soak_ref_miniapp.py`.

---

## English

The page that opens inside Telegram (a Mini App) and its server: `initData` validation, a user session, a JSON API and SQLite. One native YumiScript binary;
the page is a YumiScript program (`src/client.yus`, `std.ui`) that the server carries (`web.program`); there is no HTML, CSS or JavaScript in the project. No Node and no Python at run time.
A small real feature: a **task list with points**. The first completion of a task pays a reward (10 by default), a daily bonus (5) can be claimed once per UTC day;
finishing the same task again pays nothing. Every user has their own data.

### How it works

1. Telegram opens the page and gives it `Telegram.WebApp.initData`, a string like `query_id=...&user={...}&auth_date=...&hash=...`.
2. The page sends it to the server: `POST /api/session` with the header `Authorization: tma <initData>`.
3. The server checks the signature exactly as Telegram documents: `secret = HMAC_SHA256(key="WebAppData", message=bot token)`, `hash = HMAC_SHA256(key=secret, message=the "key=value" lines without the hash field, sorted by key and joined with \n)`,
   compared in constant time; `auth_date` no older than `--init-max-age` (86400 s) and not in the future. The answer is `401 {"error": "missing" | "invalid" | "expired"}` or a session token.
4. The session token (`std.telegram.session_token`, an HMAC with `--session-secret`, lifetime `--ttl`, 3600 s) goes on in `Authorization: Bearer ...`. Logout (`POST /api/logout`) revokes the token (the revocation list is in SQLite and survives a restart).
   When the token has expired the page silently signs in again with the same `initData` and repeats the request.

The bot token (`TELEGRAM_BOT_TOKEN`) and `--session-secret` are never printed.

### The interface inside Telegram

- Colours come from `Telegram.WebApp.themeParams` (CSS variables `--bg --text --hint --link --btn --btn-text --bg2 --bad`), the light/dark scheme from `colorScheme`; on `themeChanged` the colours update live; without theme parameters the built-in colours apply.
- Telegram's `MainButton` is "Add task": it shows when the field has text; the page's own button is hidden then.
- `BackButton` shows on the statistics screen and returns to the list. Haptic feedback on success.
- Phone layout (16 px input, tap targets of at least 40 px, no horizontal scroll); on a desktop a centred column.
- Inside Telegram Web: the server allows framing only by `web.telegram.org`, `webk.telegram.org`, `webz.telegram.org` (`frame-ancestors`, `web.embed`); there is no `X-Frame-Options: DENY`.
- Outside Telegram the page says "Open this page from Telegram..." and asks the API for nothing.

**About a plain browser and the tests.** The real script `https://telegram.org/js/telegram-web-app.js` is in the page and loads from telegram.org in production. The tests use no network:
they answer the request for that URL with the local stand-in `tests/fixtures/telegram_stub.js` (a `window.Telegram.WebApp` with `initData`, `themeParams`, `MainButton`, `BackButton`, ...),
and they make a correctly signed `initData` themselves (with a made-up token). You can wire the stub the same way by hand to try the page in an ordinary browser (request interception in the developer tools). The application itself never serves the stub.
The tests show that the page and the server work together in plain Chromium; how it looks and behaves inside the real Telegram clients has NOT been checked by them.

### Build and run

```sh
yumic build src/main.yus -o miniapp --profile=v3
export YUMI_HELPER_DIR=/path/to/the/helpers
export TELEGRAM_BOT_TOKEN=...                 # the token of the bot that owns the Mini App (used to verify initData)
export MINIAPP_SESSION_SECRET=...             # a random string of at least 16 characters (signs session tokens)
./miniapp --port 8082 --db miniapp.db
# -> http://127.0.0.1:8082
```

Telegram opens `https://` pages only: put a reverse proxy with HTTPS in front (the program listens on `127.0.0.1`), give its address to BotFather (the bot's menu button or a Mini App) and to the bot's `web_app` button.
Step by step with a real token: `docs/stages/H8B_OWNER_STEPS.md`. Options: `./miniapp --help`, each is also `MINIAPP_<NAME>`; `--print-config` hides the secrets.

### API

| Request | Answer |
|---|---|
| `POST /api/session` (`Authorization: tma <initData>`) | `200 {"token","expires_in","user","start_param"}`, `401 missing/invalid/expired` |
| `POST /api/logout` | `200 {"ok":true}`, again `401` |
| `GET /api/me` | `{"user","points","open","done"}` |
| `GET /api/tasks`, `POST /api/tasks {"title"}` | the list and points; `201 {"task","points"}`, `422 bad_title`, `409 limit` (`--max-open`, 50 open by default) |
| `POST /api/tasks/ID/toggle` | `{"task","awarded","points"}`; `404` for somebody else's or a missing task |
| `DELETE /api/tasks/ID` | `{"ok":true}` or `404` |
| `POST /api/bonus` | `{"awarded","points"}` or `409 already_claimed` |
| `GET /`, `GET /health`, `GET /metrics` | the page, a health check, counters |

Everything except `/api/session` needs `Authorization: Bearer <token>` (`401 unauthorized`). Rate limit on `/api`: `--api-rate` per minute per address (429).
CSP: `default-src 'none'`, scripts only by the hash of the inline block and `https://telegram.org` (`'wasm-unsafe-eval'` lets the WebAssembly program be compiled, JavaScript `eval` stays forbidden), `connect-src 'self'`; task text is inserted only with `textContent`.

### Tests

```sh
cd tests/apps
python3 -m unittest -v test_ref_miniapp            # protocol and HTTP: initData (correct, tampered, expired, other bot, from the future, duplicate fields...), sessions, API, CSP
python3 -m unittest -v test_ref_miniapp_browser    # Chromium 375x667 and 1280x800 with the Telegram stand-in (needs Playwright and YUMI_TEST_CHROME)
# soak run (10 minutes; use --minutes 60 for the long one):
python3 soak_ref_miniapp.py --binary ./miniapp --minutes 10
```

Without Playwright or Chromium the browser tests are skipped with a reason; a skip is not a pass.

### Layout

`src/main.yus` (options, `initData` check, sessions, API), `src/store.yus` (SQLite), `src/client.yus` (the page), `tests/fixtures/telegram_stub.js`, `tests/apps/soak_ref_miniapp.py`.
