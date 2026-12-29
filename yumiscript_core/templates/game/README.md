# YumiScript game

## Quick start (5 lines)

1. `yumiscript init mygame --template game`, then `cd mygame`.
2. `yumiscript test` runs the test of the template; it must end with `1/1 passed`.
3. `yumiscript run` starts the server: it prints the address and keeps running.
4. Open http://127.0.0.1:8123 in a browser, or try `curl http://127.0.0.1:8123/`.
5. Stop it with Ctrl+C. `YUMI_PORT` picks another port. No database and no variables are needed.

Run with `yumiscript run` and test with `yumiscript test`.
The server listens on http://127.0.0.1:8123 by default. Stop it with Ctrl+C.
