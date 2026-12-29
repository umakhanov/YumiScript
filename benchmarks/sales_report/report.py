import argparse, csv, datetime, html, sys, time
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path


def cents(text):
    return int((Decimal(text) * 100).quantize(Decimal(1)))


def count(path, shown=5):
    months, shops, products = Counter(), Counter(), Counter()
    rows = money = bad = 0
    wrong = []
    with open(path, encoding="utf-8", newline="") as file:
        reader = csv.reader(file)
        names = next(reader, None)
        if names is None:
            sys.exit("the file is empty")
        for name in ("date", "shop", "product", "quantity", "price"):
            if name not in names:
                sys.exit(f"the first line has no column {name}")
        for number, cells in enumerate(reader, 2):
            if not cells:
                continue
            try:
                if len(cells) != len(names):
                    raise ValueError(f"{len(names)} cells expected, {len(cells)} found")
                row = dict(zip(names, cells))
                total = int(row["quantity"]) * cents(row["price"])
                months[row["date"][:7]] += total
                shops[row["shop"]] += total
                products[row["product"]] += total
                money += total
                rows += 1
            except (ValueError, InvalidOperation) as error:
                bad += 1
                if len(wrong) < shown:
                    wrong.append(f"line {number}: {error}")
    if bad > len(wrong):
        wrong.append(f"and {bad - len(wrong)} more")
    return rows, wrong, money, months, shops, products


def show(money):
    return f"{money / 100:,.2f}".replace(",", " ")


def table(title, sums, total):
    rows = "".join(f"<tr><td>{html.escape(name)}</td><td>{show(value)}</td><td>{value * 100 / total:.1f} %</td></tr>" for name, value in sums)
    return f"<h2>{title}</h2><table><tr><th>{title}</th><th>Money</th><th>Part</th></tr>{rows}</table>"


def bars(sums):
    top = max(value for _, value in sums)
    out = []
    for i, (name, value) in enumerate(sums):
        height = value * 200 / top
        out.append(f'<rect x="{i * 50 + 10}" y="{220 - height:.1f}" width="40" height="{height:.1f}" fill="#3b82f6"/><text x="{i * 50 + 30}" y="235" font-size="9" text-anchor="middle">{name}</text>')
    return f'<svg viewBox="0 0 {len(sums) * 50 + 20} 240" role="img">{"".join(out)}</svg>'


def page(result, source, top):
    rows, wrong, money, months, shops, products = result
    in_order = sorted(months.items())
    parts = ["<h1>Sales</h1>", f"<p>{html.escape(source)}, {rows} rows, {datetime.datetime.now():%Y-%m-%d %H:%M}</p>", f"<h2>Total</h2><p>{show(money)}</p>", bars(in_order),
             table("Month", in_order, money), table("Shop", shops.most_common(top), money), table("Product", products.most_common(top), money)]
    if wrong:
        parts.append("<h2>Lines left out</h2>" + "".join(f"<p>{html.escape(line)}</p>" for line in wrong))
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Sales</title>'
            "<style>body{font:16px system-ui;max-width:800px;margin:auto;padding:16px}table{width:100%;border-collapse:collapse}td,th{padding:6px;text-align:left}</style>" + "".join(parts) + "</html>")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    parser.add_argument("--out", default="report.html")
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--every", type=float, default=0, help="minutes")
    options = parser.parse_args()
    if not Path(options.file).exists():
        sys.exit(f"no such file: {options.file}")
    while True:
        result = count(options.file)
        Path(options.out).write_text(page(result, Path(options.file).name, options.top), encoding="utf-8")
        print(f"{result[0]} rows, {show(result[2])}, {len(result[1])} notes about wrong lines: {options.out}")
        if not options.every:
            break
        time.sleep(options.every * 60)


if __name__ == "__main__":
    main()
