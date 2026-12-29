# Бот профилей

## Запуск в 5 строк

1. `yumiscript init mybot --template telegram`, затем `cd mybot`.
2. `yumiscript test` запускает тест заготовки (сеть не нужна); он должен закончиться строкой `1/1 passed`.
3. Получите токен у @BotFather и задайте его: `export TELEGRAM_BOT_TOKEN=...` (в git токен не кладите).
4. `yumiscript run`, затем напишите боту `/start`. Ctrl+C останавливает бота.
5. Шаги 3 и 4 требуют настоящего Telegram, тест их не проходит. Один экземпляр на токен; `YUMI_DB` задайте абсолютным путём.

Установите YumiScript, укажите TELEGRAM_BOT_TOKEN в окружении и при необходимости TELEGRAM_ADMIN_ID. Выполните `yumiscript test`, затем `yumiscript run`. Начните с /start. Ctrl+C завершает long polling. Используйте один экземпляр poller на токен. Укажите абсолютный YUMI_DB за пределами каталога релизов. Инструкция фонового запуска находится в документации YumiScript.
