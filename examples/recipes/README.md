# Рецепты / Recipes

Короткие программы. Скопируйте файл в свою папку и запустите. / Short programs: copy a file into your folder and run it.

- Прочитать JSON, [`read_json.yus`](read_json.yus): создайте `profile.json` командой `printf '%s' '{"name":"YumiScript"}' > profile.json`, потом `yumiscript run read_json.yus`.
- Сложить столбец CSV, [`csv_total.yus`](csv_total.yus): `yumiscript run csv_total.yus` печатает 7.
- Таблица SQLite, [`sqlite.yus`](sqlite.yus): `yumiscript run sqlite.yus` печатает YumiScript. Нужна программа `sqlite3`.
- Один адрес сайта, [`route.yus`](route.yus): `yumiscript run route.yus`, потом откройте напечатанный адрес с путём `/hello/YumiScript`.
- Спросить чужой API, [`bot_api.yus`](bot_api.yus): пусть работает `route.yus`; `RECIPE_API=http://127.0.0.1:ПОРТ/hello/bot yumiscript run bot_api.yus`.
- Продавать в Telegram за звёзды, [`stars.yus`](stars.yus), и видео из картинок, [`film.yus`](film.yus): [STARS_AND_FILMS](../../docs/STARS_AND_FILMS.md).
- Уменьшить фотографию, [`photo.yus`](photo.yus): `yumiscript build photo.yus -o photo && ./photo`, откройте напечатанный адрес и выберите снимок.

Ещё два примера из папки [`examples`](..): [`calculator.yus`](../calculator.yus), введите 8, знак / и 2, получится 4.0; [`modules/main.yus`](../modules/main.yus), программа из двух файлов, печатает `80.0`.
