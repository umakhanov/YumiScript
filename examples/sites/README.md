# Sites and a bot in one file each

Every folder holds one program without HTML, CSS or JavaScript. `cd` into it and run `yumiscript run main.yus`; a site is then at http://localhost:8000. Names, texts and figures are invented.

| Folder | What it is | To look at |
|---|---|---|
| [product](product/main.yus) | a page for a product | a living background, sections, numbers that count |
| [portfolio](portfolio/main.yus) | a designer of letters | large type, a page for every work, a letter that is kept in a file |
| [restaurant](restaurant/main.yus) | menu, hours, a table | reservations with checks, SQLite |
| [shop](shop/main.yus) | nine things in 3D | search, a basket, orders |
| [dashboard](dashboard/main.yus) | numbers of a ferry line | charts, periods, light and dark |
| [accounts](accounts/main.yus) | habits, each person sees their own | sign-in, roles |
| [motion](motion/main.yus) | a night on a train | pages that stand still, pass sideways and answer the scroll |
| [bot](bot/main.yus) | a purse in Telegram | `yumiscript telegram-sim examples/sites/bot/tests/talk.json --run examples/sites/bot/main.yus` tries it without Telegram |

How they are written: [SITES_RU](../../docs/SITES_RU.md) and the [course of seven days](../../docs/course/ru/README.md), both in Russian.
