# YumiScript api

## Quick start (5 lines)

1. `yumiscript init myapi --template api`, then `cd myapi`.
2. `yumiscript test` runs the test of the template; it must end with `1/1 passed`.
3. `yumiscript run` starts the server: it prints the address and keeps running.
4. Try `curl http://127.0.0.1:8123/health` and `curl http://127.0.0.1:8123/hello/YumiScript` (no token needed).
5. `/items` needs `YUMI_API_TOKEN` (set it before `yumiscript run`) and an absolute `YUMI_DB`; send it as `Authorization: Bearer TOKEN`.

Run with `yumiscript run` and test with `yumiscript test`.
The server listens on http://127.0.0.1:8123 by default. Stop it with Ctrl+C.
Try http://127.0.0.1:8123/hello/YumiScript.

Задайте YUMI_API_TOKEN и абсолютный YUMI_DB. GET /health доступен без авторизации. GET/POST /items и GET/PUT/PATCH/DELETE /items/:id требуют Authorization: Bearer. Для создания и правки JSON содержит title (1–180 символов). GET / возвращает 404; демонстрация /hello/YumiScript и /echo сохранена. Запуск и деплой описаны в DEPLOYMENT.md.
