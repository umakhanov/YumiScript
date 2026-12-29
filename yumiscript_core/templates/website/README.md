# YumiScript website

## Quick start (5 lines)

1. `yumiscript init mysite --template website`, then `cd mysite`.
2. `yumiscript test` runs the test of the template; it must end with `1/1 passed`.
3. `yumiscript run` starts the server: it prints the address and keeps running.
4. Open http://127.0.0.1:8123 in a browser, or try `curl http://127.0.0.1:8123/`.
5. Stop it with Ctrl+C. `YUMI_PORT` picks another port, `YUMI_DB` an absolute path for the database.

Run with `yumiscript run` and test with `yumiscript test`.
The server listens on http://127.0.0.1:8123 by default. Stop it with Ctrl+C.

Откройте страницу, сохраните идею и переключите тему. Страница написана на YumiScript (`std.ui` в `src/routes.yus`): HTML, CSS и JavaScript писать не нужно. Новая идея появляется в списке без перезагрузки, а без JavaScript форма работает как обычная. Данные сохраняются в SQLite. При `yumiscript dev` открытая страница обновляется при перезапуске приложения. Для фонового запуска укажите абсолютный YUMI_DB и следуйте DEPLOYMENT.md.
