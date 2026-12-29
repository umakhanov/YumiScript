# chat: чат реального времени на YumiScript / realtime chat in YumiScript

[Русский](#русский) | [English](#english)

---

## Русский

Комнаты, никнеймы, история в SQLite, WebSocket, браузерный клиент с переподключением. Один нативный бинарник, написанный целиком на YumiScript:
сервер (`std.web`), хранилище (`std.database`), а страница — программа на YumiScript (`src/client.yus`, `std.ui`), которую сервер отдаёт браузеру (`web.program`). HTML, CSS и JavaScript в проекте нет. Ни Node, ни Python во время работы не нужны.
Страница работает на телефоне (проверено в Chromium 375x667) и на компьютере (1280x800).

### Что умеет

- Комнаты (`[a-z0-9_-]{1,32}`), адрес `/r/ИМЯ` открывает страницу с уже подставленной комнатой.
- Никнейм 1..24 символа, уникальный в комнате (занятый ник: закрытие `4001`, страница показывает ошибку и не переподключается по кругу).
- История в SQLite: при входе страница запрашивает `/api/history/ИМЯ`, кнопка «Load older messages» листает дальше (`before=ID`).
- Переподключение: экспоненциальная задержка (0,5 с, 1 с, 2 с ... до 15 с, с разбросом), при возврате сервер досылает пропущенное (`after=<последний id>`), сообщение, набранное без связи, уходит повторно и сохраняется один раз (повтор определяется по `cid`).
- Защита: текст вставляется в страницу только через `textContent` (разметка в сообщениях не исполняется), CSP без `unsafe-inline` (встроенные скрипт и стиль названы хэшем SHA-256), проверка `Origin` при апгрейде (чужой источник даёт 403), ограничение частоты (token bucket на соединение, серия отказов закрывает соединение кодом 1008), лимиты на размер сообщения, число комнат, людей в комнате и соединений.
- `permessage-deflate` (включён по умолчанию, `--no-deflate` выключает). Замечание: сжатие увеличивает память на соединение (измерено: 300 клиентов, 5,3 -> 57,7 МБ со сжатием против 5,3 -> 18,8 МБ без него; см. `docs/stages/H8B_REPORT.md`).

### Сборка и запуск

```sh
# компилятор: yumic (из поставки YumiScript); помощник SQLite yhp-sqlite должен быть найден (YUMI_HELPER_DIR, каталог рядом с программой или ./helpers)
yumic build src/main.yus -o chat --profile=v3
export YUMI_HELPER_DIR=/путь/к/каталогу/с/помощниками
./chat --port 8080 --db chat.db
# -> http://127.0.0.1:8080  (откройте в браузере; в двух вкладках под разными никами)
```

Все параметры: `./chat --help`; каждый есть и как переменная окружения `CHAT_<ИМЯ>` (например `CHAT_PORT`, `CHAT_DB`). Файл `env.example` содержит их с комментариями.
`./chat --print-config` показывает итоговые значения. Программа слушает только `127.0.0.1`: для выхода в интернет поставьте перед ней обратный прокси с HTTPS
(для WebSocket нужен `wss://`; прокси обязан передавать заголовки `Upgrade`/`Connection` и `Origin`/`Host` без изменений, иначе проверка `Origin` откажет).
Таблицы описаны в `src/store.yus`; новая колонка появляется в базе при следующем старте.

### Протокол WebSocket

Адрес `ws://ХОСТ/ws/КОМНАТА?nick=ИМЯ[&after=ID]`. Кадры текстовые, JSON; бинарный кадр закрывает соединение кодом 1003.

| Кто | Кадр | Смысл |
|---|---|---|
| сервер | `{"t":"hello","room","nick","online","users","max_text"}` | первый кадр после входа |
| сервер | `{"t":"replay","messages":[...],"more":bool}` | только если был `after`: пропущенные сообщения |
| сервер | `{"t":"join"\|"leave","nick","online"}` | вход и выход других |
| сервер | `{"t":"msg","id","nick","text","ts","cid"}` | сообщение (отправитель тоже получает своё и узнаёт его по `cid`) |
| сервер | `{"t":"error","code"}` | `bad_json`, `bad_message`, `empty`, `rate`, `too_big` |
| клиент | `{"t":"msg","text","cid"}` | отправить; `cid` необязателен, но по нему повтор не дублируется |
| клиент | `{"t":"ping"}` / сервер `{"t":"pong"}` | поддержание связи (страница шлёт раз в 20 с) |

Коды закрытия: `1000` обычное, `1001` сервер останавливается (SIGTERM), `1008` слишком частые сообщения, `1003` бинарный кадр, `4001` ник занят, `4002` плохая комната или ник, `4003` комната полна или слишком много комнат, `4009` сообщение слишком большое.
HTTP: `GET /`, `GET /r/КОМНАТА`, `GET /api/history/КОМНАТА?before=ID&limit=N`, `GET /api/rooms`, `GET /health`, `GET /metrics`.

### Проверка

Из корня репозитория, компилятор дерева собирается обычным образом, тесты используют его автоматически:

```sh
cd tests/apps
python3 -m unittest -v test_ref_chat            # протокол и HTTP, включая 300 одновременных клиентов
python3 -m unittest -v test_ref_chat_browser    # Chromium: телефон 375x667 и компьютер 1280x800, переподключение (нужны Playwright и YUMI_TEST_CHROME)
# нагрузочный прогон (10 минут; для длинного прогона --minutes 60):
python3 soak_ref_chat.py --binary ./chat --minutes 10
```

Без Playwright или Chromium браузерные тесты пропускаются с пояснением; пропуск не считается пройденной проверкой.

### Устройство

`src/main.yus` (маршруты, WebSocket, лимиты), `src/rules.yus` (проверки комнаты, ника, текста), `src/store.yus` (SQLite), `src/client.yus` (страница), `tests/apps/soak_ref_chat.py`.

---

## English

Rooms, nicknames, SQLite history, WebSocket, and a browser client that reconnects. One native binary written entirely in YumiScript: the server (`std.web`), the storage
(`std.database`), and the page, a YumiScript program (`src/client.yus`, `std.ui`) that the server carries (`web.program`). There is no HTML, CSS or JavaScript in the project. No Node and no Python at run time. The page works on a phone
(tested in Chromium at 375x667) and on a desktop (1280x800).

### Features

- Rooms (`[a-z0-9_-]{1,32}`); `/r/NAME` opens the page with the room filled in.
- Nickname 1..24 characters, unique in a room (a taken nickname closes with `4001`; the page shows the error instead of reconnecting in a loop).
- History in SQLite: the page loads `/api/history/NAME`; the "Load older messages" button pages back (`before=ID`).
- Reconnect: exponential backoff (0.5 s, 1 s, 2 s ... up to 15 s, with jitter); on return the server replays what was missed (`after=<last id>`); a message typed offline is sent again and stored once (de-duplicated by `cid`).
- Security: text goes into the page only through `textContent` (markup in messages never runs), CSP without `unsafe-inline` (the inline script and style are named by SHA-256 hash), `Origin` check on upgrade (a foreign origin gets 403), rate limit (a token bucket per connection; a run of rejected messages closes it with 1008), limits on message size, number of rooms, people per room and connections.
- `permessage-deflate` (on by default, `--no-deflate` turns it off). Note: compression costs memory per connection (measured with 300 clients: 5.3 -> 57.7 MB with it, 5.3 -> 18.8 MB without; see `docs/stages/H8B_REPORT.md`).

### Build and run

```sh
# compiler: yumic (from a YumiScript distribution); the SQLite helper yhp-sqlite must be found (YUMI_HELPER_DIR, the program's own directory, or ./helpers)
yumic build src/main.yus -o chat --profile=v3
export YUMI_HELPER_DIR=/path/to/the/helpers
./chat --port 8080 --db chat.db
# -> http://127.0.0.1:8080  (open it in two browser tabs under different nicknames)
```

All options: `./chat --help`; each one is also an environment variable `CHAT_<NAME>` (`CHAT_PORT`, `CHAT_DB`, ...). `env.example` lists them with comments. `./chat --print-config`
shows the effective values. The program listens on `127.0.0.1` only: to publish it, put a reverse proxy with HTTPS in front (WebSocket then runs as `wss://`; the proxy must pass
`Upgrade`/`Connection` and leave `Origin`/`Host` untouched, or the `Origin` check will refuse). The tables stand in `src/store.yus`; a new column is in the database at the next start.

### WebSocket protocol

URL `ws://HOST/ws/ROOM?nick=NAME[&after=ID]`. Text frames, JSON; a binary frame closes the connection with 1003.

| From | Frame | Meaning |
|---|---|---|
| server | `{"t":"hello","room","nick","online","users","max_text"}` | first frame after joining |
| server | `{"t":"replay","messages":[...],"more":bool}` | only with `after`: the missed messages |
| server | `{"t":"join"\|"leave","nick","online"}` | others coming and going |
| server | `{"t":"msg","id","nick","text","ts","cid"}` | a message (the sender gets its own too and recognises it by `cid`) |
| server | `{"t":"error","code"}` | `bad_json`, `bad_message`, `empty`, `rate`, `too_big` |
| client | `{"t":"msg","text","cid"}` | send; `cid` is optional but makes a resend harmless |
| client | `{"t":"ping"}` / server `{"t":"pong"}` | keep-alive (the page sends one every 20 s) |

Close codes: `1000` normal, `1001` server stopping (SIGTERM), `1008` too many messages, `1003` binary frame, `4001` nickname taken, `4002` bad room or nickname, `4003` room full or too many rooms, `4009` message too big.
HTTP: `GET /`, `GET /r/ROOM`, `GET /api/history/ROOM?before=ID&limit=N`, `GET /api/rooms`, `GET /health`, `GET /metrics`.

### Tests

From the repository root (the tests build the program with the tree's compiler themselves):

```sh
cd tests/apps
python3 -m unittest -v test_ref_chat            # protocol and HTTP, including 300 simultaneous clients
python3 -m unittest -v test_ref_chat_browser    # Chromium: phone 375x667 and desktop 1280x800, reconnect (needs Playwright and YUMI_TEST_CHROME)
# soak run (10 minutes; use --minutes 60 for the long one):
python3 soak_ref_chat.py --binary ./chat --minutes 10
```

Without Playwright or Chromium the browser tests are skipped with a reason; a skip is not a pass.

### Layout

`src/main.yus` (routes, WebSocket, limits), `src/rules.yus` (room, nickname and text checks), `src/store.yus` (SQLite), `src/client.yus` (the page), `tests/apps/soak_ref_chat.py`.
