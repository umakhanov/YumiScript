# expenses: учёт расходов / a book of expenses

[Русский](#русский) | [English](#english)

## Русский

Программа с окном: день, вид, цена; итог месяца, диаграмма по видам, список, выгрузка CSV для Excel. Всё лежит в базе SQLite. Два файла, около 75 строк.

```sh
yumiscript run
yumiscript build src/main.yus --desktop -o build/expenses      # программа для друзей: отдайте её вместе с папкой helpers
yumiscript test
```

| Файл | Что в нём |
|---|---|
| `src/store.yus` | база, деньги в центах, месяцы, CSV |
| `src/main.yus` | окно |

База это файл `expenses.sqlite` в папке, из которой запущена программа; другой называет `EXPENSES_DB`. Нужна системная программа `sqlite3`. CSV ложится в папку загрузок, программа говорит куда.

Проверка: `tests/apps/test_ref_programs.py`, вид программы в Chromium. Само окно системы в этой проверке не открывается.

## English

A program with a window: day, kind, price; the sum of a month, a chart, a list, and a CSV file for a spreadsheet. Everything is kept in an SQLite file. Two files, about 75 lines; the commands are above.

`yumiscript build --desktop` puts a folder `helpers` beside the program: give both away together. The computer needs the program `sqlite3`. The data is in `expenses.sqlite` in the folder where the program was started, or in the file that `EXPENSES_DB` names. `tests/apps/test_ref_programs.py` uses the interface in Chromium; the window of the system itself is not opened by that test.
