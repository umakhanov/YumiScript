# Community: Telegram + панель администратора

## Запуск в 5 строк

1. `yumiscript init community --template fullstack`, затем `cd community`.
2. `yumiscript test` запускает тест заготовки (сеть не нужна); он должен закончиться строкой `1/1 passed`.
3. Задайте `TELEGRAM_BOT_TOKEN`, `YUMI_ADMIN_TOKEN` (24 символа и больше) и общий абсолютный `YUMI_DB`.
4. В одном терминале `YUMI_ROLE=bot yumiscript run`, в другом `YUMI_ROLE=panel yumiscript run` (панель на http://127.0.0.1:8123).
5. Шаги 3 и 4 требуют настоящего Telegram, тест их не проходит; подробности ниже.

Укажите общий абсолютный YUMI_DB, TELEGRAM_BOT_TOKEN и YUMI_ADMIN_TOKEN (≥24 символов). Запустите в одном терминале `YUMI_ROLE=bot yumiscript run`, в другом `YUMI_ROLE=panel yumiscript run`. Выполните `yumiscript test`. Бот принимает /subscribe и /unsubscribe в личном чате. Панель расположена на loopback, авторизация через Authorization: Bearer. GET / показывает число подписок. POST /settings принимает JSON с title, POST /notify — с chat и text. GET /audit возвращает журнал без текста уведомлений. Для ручной работы используйте curl через SSH или клиента, который добавляет заголовок Authorization. Уведомления отправляются одному указанному подписчику за запрос.

Снимки deploy содержат только исходники и пакетные зависимости. Храните базу и переменные окружения вне снимков. Как запускать программу всегда, сказано в DEPLOYMENT.md из поставки YumiScript.
