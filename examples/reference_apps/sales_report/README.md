# sales_report: отчёт из большого CSV / a report from a big CSV file

[Русский](#русский) | [English](#english)

## Русский

Команда читает продажи из CSV любой длины, считает по месяцам, магазинам и товарам и пишет одну страницу HTML с диаграммой. Неверные строки пропускает и называет. Три файла, 77 строк без пустых и заметок; четвёртый, `src/make_csv.yus`, только делает данные для пробы.

```sh
yumiscript run src/make_csv.yus sales.csv                # 200 000 строк для пробы
yumiscript build src/main.yus -o report
./report sales.csv --out report.html --top 10
./report sales.csv --every 60                           # заново каждые 60 минут, пока не нажать Ctrl+C
yumiscript test
```

PDF библиотека не умеет: откройте страницу в браузере и выберите «Печать», «Сохранить как PDF».

### Рядом на Python

[`benchmarks/sales_report/report.py`](../../../benchmarks/sales_report/report.py) делает то же самое на стандартной библиотеке Python 3.13. 200 000 строк, 7,1 МБ, одна машина, процессорное время, лучшее из пяти:

| | YumiScript | Python |
|---|---|---|
| строк | 77 | 77 |
| время собранной программы | 0,30 с | 0,55 с |

Все замеры такого рода: [PERFORMANCE](../../../docs/PERFORMANCE.md). Ответы совпадают до цента, это проверяет `tests/apps/test_ref_programs.py`.

## English

A command that reads sales from a CSV file of any length, adds them up by month, shop and product and writes one HTML page with a chart. Wrong lines are left out and named. Three files, 77 lines without blank ones and remarks (a fourth, `src/make_csv.yus`, only makes data to try); the commands are above. `--every 60` makes the page again every 60 minutes.

There is no PDF in the library: open the page in a browser and print it into a file.

The same program for Python 3.13 is in [`benchmarks/sales_report/report.py`](../../../benchmarks/sales_report/report.py): 77 lines too. For 200 000 rows the built YumiScript program takes 0.30 s of processor time and Python 0.55 s. The sums are the same to the cent.
