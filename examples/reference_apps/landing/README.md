# Sever: a landing page with movement

*English first, русская версия ниже.*

An invented lamp and its page: living light behind the title, large letters that light up while one reads, three scenes while the page stands still, a grid of cards that lean towards the mouse, a small 3D program inside the page, numbers that run up, a carousel, prices, and a form that writes into SQLite. Everything is written in `.yus` files; there is no HTML, CSS, JavaScript or SQL.

```sh
cd examples/reference_apps/landing
yumiscript run src/main.yus          # then http://127.0.0.1:8080
```

* `src/content.yus`: the words. Change them and it is your page.
* `src/views.yus`: how it looks and moves. Every effect is explained in [MOTION_EN](../../../docs/MOTION_EN.md).
* `src/lamp.yus`: the lamp in 3D, a program of its own that stands in the page.
* `src/app.yus`: the server and the form. `DATA_DIR` (default `./data`) holds the database, `YUMI_PORT` picks the port.

The people in the testimonials are invented and the page says so. The fonts Unbounded and Onest have the licence in `fonts/OFL.md`. A shorter page to begin with: `yumiscript init mypage --template landing`.

## По-русски

Придуманная лампа и её страница: живой свет за заголовком, крупный текст, который загорается по мере чтения, три сцены, пока страница стоит на месте, карточки, которые наклоняются к мыши, маленькая 3D-программа внутри страницы, растущие числа, карусель, цены и форма с записью в SQLite. Всё написано в файлах `.yus`, без HTML, CSS, JavaScript и SQL.

Слова лежат в `src/content.yus`, вид и движение в `src/views.yus`, лампа в `src/lamp.yus`, сервер и форма в `src/app.yus`. Все эффекты с примерами: [MOTION_RU](../../../docs/MOTION_RU.md). Короткая страница для начала: `yumiscript init mypage --template landing`.
