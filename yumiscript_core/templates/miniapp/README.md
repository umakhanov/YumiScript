# Mini App «Задачи»

## Запуск в 5 строк

1. `yumiscript init tasks --template miniapp`, затем `cd tasks`.
2. `yumiscript test` проверяет подпись и токены; он должен закончиться строкой `1/1 passed`.
3. Задайте токен бота: `export TELEGRAM_BOT_TOKEN=...` (в git токен не кладите).
4. `yumiscript run` запускает сайт и API на http://127.0.0.1:8123; бот: `YUMI_ROLE=bot MINIAPP_URL=https://ваш-домен yumiscript run`.
5. Войти можно только из Telegram: в обычном браузере страница так и скажет. Подробности ниже.

Telegram Mini App на YumiScript: бот открывает мини-приложение, сервер проверяет подпись `initData`,
выдаёт короткую сессию и отдаёт REST API задач. Всё написано на YumiScript: экран — `src/client.yus` (`std.ui`), сервер — `src/routes.yus`, бот — `src/bot.yus`.
Сервер отдаёт экран браузеру сам (`web.program`), собирать его отдельно не нужно.

## Быстрый старт

    yumiscript test                      # проверка подписи и токенов
    export TELEGRAM_BOT_TOKEN=...    # токен от @BotFather (в репозиторий не кладите)
    yumiscript run                       # сайт и API на http://127.0.0.1:8123

Откройте `http://127.0.0.1:8123` в обычном браузере: страница честно сообщит, что вход возможен только из Telegram.
Бот запускается отдельным процессом: `YUMI_ROLE=bot MINIAPP_URL=https://ваш-домен yumiscript run`.

## Как устроена защита

- Клиентским данным нельзя верить: `tg.verify_init_data` проверяет подпись токеном бота и срок (`MINIAPP_INIT_MAX_AGE`).
- После проверки выдаётся подписанная сессия `tg.session_token`; она передаётся в заголовке `Authorization: Bearer`, поэтому cookie и CSRF не нужны.
- Каждый запрос к задачам ограничен владельцем (`user_id`), чужие записи недоступны по номеру.
- `initData` принимается один раз (`MINIAPP_REPLAY_GUARD`, хранилище `YUMI_AUTH_DB`): перехваченную копию нельзя использовать снова. После перезагрузки страницы экран (`ui.account`) берёт токен, который хранит вкладка; если сессия истекла — откройте мини-приложение заново.
- `POST /api/logout` закрывает токен сразу, `POST /api/logout-all` — все входы человека на всех устройствах.

## Что требует настоящего Telegram

Цвета темы Telegram, `Telegram.WebApp.initData` и кнопка бота проверяются только в настоящем клиенте.
Локально тесты подписывают `initData` тестовым токеном (`tg.sign_init_data`) и подставляют заглушку `Telegram.WebApp` в настоящем Chrome.

## Эксплуатация

- Разработка: `yumiscript run`. Продакшен: `YUMI_WEB_MODE=production yumiscript run --workers 2` (несколько процессов на одном порту).
- HTTPS и домен нужны Telegram: поставьте обратный прокси с сертификатом перед портом приложения.
- PostgreSQL: `DATABASE_URL=postgresql://...`; таблицы те же, из `src/tables.yus`.
- Резервная копия SQLite: `std.database.backup`. Новую колонку впишите в `src/tables.yus`: она появится при следующем запуске, данные останутся.
