# YumiScript notes

## Quick start (5 lines)

1. `yumiscript init mynotes --template notes`, then `cd mynotes`.
2. `yumiscript test` runs the test of the template; it must end with `1/1 passed`.
3. `yumiscript run` starts the server: it prints the address and keeps running.
4. Open http://127.0.0.1:8123 in a browser, or try `curl http://127.0.0.1:8123/health`.
5. Stop it with Ctrl+C. `YUMI_PORT` picks another port, `YUMI_NOTES_DB` an absolute path for the database.

Run with `yumiscript run` and test with `yumiscript test`.

Open http://127.0.0.1:8123 and stop the process with Ctrl+C.
Use YUMI_NOTES_DB for an absolute external SQLite path during deployment.
The health endpoint is /health. Set YUMI_PORT to select a different port.
