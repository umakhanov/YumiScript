# Обычные работы с данными / Everyday work with data

Семь работ на YumiScript и на Python с одним ответом: CSV (`examples/reference_apps/sales_report`), JSON, журнал с regex, сортировка и группировка, большой текст, SQLite по одной строке (`base`) и списком (`base_many`). Seven tasks in both languages with the same answer.

```sh
python3 make.py /tmp/data            # 160 MB, always the same bytes
python3 measure.py /tmp/data         # processor time, the best of five; --only base,text  --runs 3
```

`base` and `base_many` need the helper `yhp-sqlite` in `YUMI_HELPER_DIR` and the program `sqlite3`. Числа и что они значат: [PERFORMANCE](../../docs/PERFORMANCE.md).
