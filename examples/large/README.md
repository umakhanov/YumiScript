# Backoffice: a program of some size

The office of a small trading company: customers, products, discounts, a warehouse, purchases, orders, invoices, payments, reports. Everything is written in YumiScript; the database is one SQLite file. It is also the test bed for large projects: what was measured on it stands in [docs/stages/s_large.md](../../docs/stages/s_large.md) (Russian).

## Try it

```sh
cd examples/large
BACKOFFICE_PASSWORD="correct horse battery" yumiscript run src/cli.yus user ann "Ann Lee" owner
yumiscript run src/cli.yus demo
yumiscript run
```

Open http://127.0.0.1:8080 and sign in as `ann`. `demo` writes half a year of trade; leave it out to begin with an empty office. `yumiscript test` runs the tests.

## What it does

- **Orders**: draft, confirmed (the goods are reserved), shipped (the goods leave, the invoice is written). Discounts by price list, category and number of pieces; credit limits.
- **Invoices**: numbers without gaps, VAT by rate, payments in parts, credit notes, a PDF for the customer.
- **Warehouse**: a list of movements, so every number can be explained; counting the shelf; purchases that arrive in parts; the average cost of a piece.
- **People**: five roles, a log of every change, keys for other programs.
- **Reports**: sales and profit by month, customer and product, VAT, debts by age, the worth of the warehouse, what does not sell.
- **By itself**: reminders for late invoices, a list of what to order, a daily copy of the database. A job that fails is tried again.
- **Files**: CSV in and out; a file with one wrong line changes nothing.
- **For programs**: JSON under `/api/v1`, described at the top of `src/api/api.yus`.

## Where things are

| Folder | What |
|---|---|
| `src/core` | money, days, forms, pages of a list, CSV, PDF, errors; knows nothing about the business |
| `src/data` | the only module that talks to the database |
| `src/people`, `customers`, `products`, `stock`, `purchases`, `sales` | the rules, one folder for each part of the business |
| `src/reports`, `exchange`, `jobs` | what is read, moved and done by itself |
| `src/web`, `src/api` | the edges: they ask the rules and show the answer |
| `src/main.yus`, `src/cli.yus` | the server and the command line |
| `tests` | seven programs; `test_web` talks to the running server |

## Settings

`BACKOFFICE_DATA` (the database file), `YUMI_PORT`, `PUBLIC_HOST` (behind a TLS proxy), `MAIL_URL` and `MAIL_KEY` (an HTTP mail service; without them letters wait in the list on the page Jobs). The name and address of the company: `cli set company "North & Co"`.

## Limits

- The PDF knows Western European letters only: the built-in fonts of PDF have no others.
- Letters need a mail service with an HTTP address: YumiScript has no SMTP yet.
- A CSV table is pasted into the page or read by the command line.
- It is an example: no accountant has checked it, and it was not used in a real company.
