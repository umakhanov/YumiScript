# A landing page with movement

## Quick start (5 lines)

1. `yumiscript init mypage --template landing`, then `cd mypage`.
2. `yumiscript test` runs the test of the template; it must end with `1/1 passed`.
3. `yumiscript run` starts the page: it prints the address and keeps running.
4. Open http://127.0.0.1:8123. With `yumiscript dev` in place of `yumiscript run` the open page shows every change of `src/page.yus` at once.
5. Stop it with Ctrl+C. `YUMI_PORT` picks another port, `YUMI_DB` an absolute path for the database.

Colours, words and blocks are in `src/page.yus`. The form saves addresses into SQLite (`src/app.yus`). No HTML, CSS, JavaScript or SQL.

Страница с анимацией. Цвета, слова и блоки лежат в `src/page.yus`: меняйте и смотрите, `yumiscript dev` сразу показывает новое. Форма сохраняет адреса в SQLite. Писать HTML, CSS, JavaScript и SQL не нужно. Все эффекты с примерами: `docs/MOTION_RU.md`.
