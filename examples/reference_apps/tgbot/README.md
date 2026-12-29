# tgbot: Telegram-бот на YumiScript / Telegram bot in YumiScript

[Русский](#русский) | [English](#english)

---

## Русский

Бот целиком на YumiScript (`std.telegram`): команды, inline-клавиатуры, диалог из нескольких шагов, состояние в SQLite, два режима приёма обновлений: long polling и webhook.
Один нативный бинарник, без Node и Python во время работы. Все проверки идут против локального симулятора Bot API (`yumiscript_core/telegram_sim.py`): настоящий токен и сеть не нужны.
Проверка с настоящим токеном описана в `docs/stages/H8B_OWNER_STEPS.md`; она НЕ выполнялась.

### Что умеет бот

| Команда | Действие |
|---|---|
| `/start`, `/help` | приветствие с кнопками меню, список команд |
| `/note ТЕКСТ`, `/notes` | сохранить заметку (до `--max-notes`); список по страницам с кнопками «следующая/предыдущая» и «Delete #N» |
| `/counter` | счётчик на inline-кнопках `-1`, `+1`, «Reset» (сообщение редактируется на месте) |
| `/name` | диалог: бот спрашивает имя, следующее сообщение сохраняется как ответ; `/cancel` выходит из диалога |
| `/lang` | переключение русский/английский (хранится в SQLite) |
| `/stats`, `/ping` | свои числа; «жив ли бот» |
| `/admin` | только для id из `TELEGRAM_ADMIN_IDS`: общая статистика; остальным вежливый отказ |

Прочее: неизвестные команды и не текстовые сообщения получают понятный ответ; команды группы, адресованные другому боту (`/start@other_bot`), игнорируются; защита от флуда (по умолчанию 8 обновлений от одного пользователя за 10 с, остальное молча отбрасывается);
исходящие сообщения ограничены по частоте (1 в секунду на чат, как просит Telegram); ошибки API 429 (ждём `retry_after`) и 5xx (повтор с задержкой для получения обновлений) обрабатываются; ошибка 401 при запуске останавливает программу с кодом 1.

### Режимы

- `--mode polling` (по умолчанию): цикл `getUpdates`, смещение хранится в SQLite, поэтому перезапуск не повторяет и не теряет обновления. При старте вызывается `deleteWebhook`. Программа печатает `READY`, когда готова.
- `--mode webhook`: HTTP-сервер на `127.0.0.1:PORT`, `POST /webhook`. Заголовок `X-Telegram-Bot-Api-Secret-Token` обязан совпасть с `--webhook-secret` (иначе 403); тело должно быть JSON (415/400 иначе); повторная доставка того же `update_id` отвечает 200 и не обрабатывается второй раз.
  При старте вызывается `setWebhook` с `--webhook-url` (публичный `https://.../webhook`) и секретом. HTTPS и публичный адрес даёт обратный прокси (Telegram принимает только HTTPS на портах 443, 80, 88, 8443).

Токен и секрет вебхука никогда не печатаются и не попадают в журнал (проверяется в каждом тесте).

### Сборка и запуск

```sh
yumic build src/main.yus -o tgbot --profile=v3
export YUMI_HELPER_DIR=/путь/к/каталогу/с/помощниками      # помощник SQLite yhp-sqlite
export TELEGRAM_BOT_TOKEN=...            # токен из @BotFather (см. env.example; в репозиторий не кладётся)
export TELEGRAM_ADMIN_IDS=12345          # необязательно: id администраторов через запятую
./tgbot --mode polling --db bot.db

# webhook (за обратным прокси с HTTPS):
BOT_WEBHOOK_SECRET=длинная_случайная_строка ./tgbot --mode webhook --port 8081 --webhook-url https://example.org/webhook
```

Параметры: `./tgbot --help` (каждый есть как `BOT_<ИМЯ>`), `./tgbot --print-config` (секреты показываются как `***`). Для локальных проверок без Telegram задайте `TELEGRAM_API_URL=http://127.0.0.1:ПОРТ` и запустите симулятор: `yumiscript telegram-sim`.

### Проверка

```sh
cd tests/apps
python3 -m unittest -v test_ref_tgbot        # 40 проверок против симулятора: обе моды, все команды и кнопки, ошибки API, секрет вебхука, повторы
# нагрузочный прогон, обе моды одновременно (10 минут; для длинного прогона --minutes 60):
python3 soak_ref_tgbot.py --binary ./tgbot --minutes 10
```

### Устройство

`src/main.yus` (настройки, запуск режимов), `src/handlers.yus` (команды, кнопки, диалог, защита), `src/texts.yus` (тексты на двух языках), `src/store.yus` (SQLite and the tables), `tests/apps/soak_ref_tgbot.py`.

---

## English

A bot written entirely in YumiScript (`std.telegram`): commands, inline keyboards, a multi-step dialogue, state in SQLite, and two ways to receive updates: long polling and webhook.
One native binary, no Node or Python at run time. All checks run against the local Bot API simulator (`yumiscript_core/telegram_sim.py`): no real token and no network.
A check with a real token is described in `docs/stages/H8B_OWNER_STEPS.md`; it has NOT been done.

### What the bot does

| Command | Action |
|---|---|
| `/start`, `/help` | greeting with menu buttons, the command list |
| `/note TEXT`, `/notes` | save a note (up to `--max-notes`); a paged list with previous/next buttons and "Delete #N" |
| `/counter` | a counter on inline buttons `-1`, `+1`, "Reset" (the message is edited in place) |
| `/name` | dialogue: the bot asks for a name, the next message is taken as the answer; `/cancel` leaves the dialogue |
| `/lang` | switch Russian/English (kept in SQLite) |
| `/stats`, `/ping` | your numbers; "is the bot alive" |
| `/admin` | only for ids in `TELEGRAM_ADMIN_IDS`: overall statistics; others get a polite refusal |

Also: unknown commands and non-text messages get a clear answer; group commands addressed to another bot (`/start@other_bot`) are ignored; flood protection (by default 8 updates of one user per 10 s, the rest silently dropped);
outgoing messages are rate-limited (1 per second per chat, as Telegram asks); Bot API errors 429 (waits `retry_after`) and 5xx (retried with backoff when receiving updates) are handled; a 401 at start stops the program with exit code 1.

### Modes

- `--mode polling` (default): a `getUpdates` loop; the offset is kept in SQLite, so a restart neither repeats nor loses updates. `deleteWebhook` is called at start. The program prints `READY` when set up.
- `--mode webhook`: an HTTP server on `127.0.0.1:PORT`, `POST /webhook`. The header `X-Telegram-Bot-Api-Secret-Token` must equal `--webhook-secret` (403 otherwise); the body must be JSON (415/400 otherwise); a repeated delivery of the same `update_id` is answered 200 and not processed twice.
  At start `setWebhook` is called with `--webhook-url` (the public `https://.../webhook`) and the secret. HTTPS and the public address come from a reverse proxy (Telegram accepts HTTPS on ports 443, 80, 88, 8443 only).

The token and the webhook secret are never printed or logged (checked in every test).

### Build and run

```sh
yumic build src/main.yus -o tgbot --profile=v3
export YUMI_HELPER_DIR=/path/to/the/helpers            # the SQLite helper yhp-sqlite
export TELEGRAM_BOT_TOKEN=...            # the token from @BotFather (see env.example; never committed)
export TELEGRAM_ADMIN_IDS=12345          # optional: comma-separated administrator ids
./tgbot --mode polling --db bot.db

# webhook (behind a reverse proxy with HTTPS):
BOT_WEBHOOK_SECRET=a_long_random_string ./tgbot --mode webhook --port 8081 --webhook-url https://example.org/webhook
```

Options: `./tgbot --help` (each is also `BOT_<NAME>`), `./tgbot --print-config` (secrets shown as `***`). For local checks without Telegram set `TELEGRAM_API_URL=http://127.0.0.1:PORT` and run the simulator: `yumiscript telegram-sim`.

### Tests

```sh
cd tests/apps
python3 -m unittest -v test_ref_tgbot        # 40 checks against the simulator: both modes, every command and button, API errors, webhook secret, repeats
# soak run, both modes at once (10 minutes; use --minutes 60 for the long one):
python3 soak_ref_tgbot.py --binary ./tgbot --minutes 10
```

### Layout

`src/main.yus` (options, starting the modes), `src/handlers.yus` (commands, buttons, dialogue, protection), `src/texts.yus` (texts in two languages), `src/store.yus` (SQLite and the tables), `tests/apps/soak_ref_tgbot.py`.
