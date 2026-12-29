# Стадия J — расширенная экосистема (контракты, не реализация)

Начата (поток J, ветка `feature/j-ecosystem`): нативные `std.game` и `std.ai`, проверка браузерной цели `--web` в настоящем браузере. Остальное (настольные и мобильные приложения, графические интерфейсы) не начато. Конечные требования не сокращаются.

| Направление | Предпосылки (должны быть проверены) |
|---|---|
| Настольные приложения | цели ОС из стадии I; библиотека окон/ввода через согласованный FFI (INTERFACES.md, раздел 9) |
| Мобильные приложения | macOS ARM64 / iOS-сборка из стадии I; упаковка и подпись — решение владельца |
| Игры | графика и звук через нативные библиотеки; быстрые контейнеры и замыкания из стадии G |
| ИИ-приложения | HTTP/HTTPS клиент и JSON из стадии H |
| Графические интерфейсы | та же основа, что у настольных приложений |
| Браузерные приложения | WebAssembly-цель из стадии I |

## Занятые задачи
| Задача | Статус | Проверка |
|---|---|---|
| `std.game` нативно | VERIFIED (с названными отличиями) | `tests/apps/test_game_native.py` |
| `std.ai` нативно (клиент) | VERIFIED (с названными отличиями; https и тайм-аут 30 с не проверялись) | `tests/apps/test_ai_native.py` |
| браузерная цель `compile --web` | VERIFIED для поддерживаемого подмножества, в Chrome без головы | `tests/test_web_headless.py` |
| Desktop, Mobile, GUI | PARTIAL: `std.ui` и `std.draw`, `yumiscript build --web`, `--desktop`, `--android`; проверено на Linux x86-64; контракт `docs/yep/YEP-0001-ui.md`; Windows, macOS, iOS и запуск на Android нет | `tests/apps/test_ui.py` |

## Журнал

### 2026-12-06 J-1: `std.game` и `std.ai` в нативном профиле

**Что сделано.** Два модуля на YumiScript, упакованных в компилятор как `sqlite`/`http`/`ui` (`selfhost/std/game.yus`, `selfhost/std/ai.yus`; `STD_MODULES` в `scripts/gen_rt_bundle.py` и в `selfhost/build/rtbundle_lib.yus`, `selfhost/native/rtbundle.yus` перегенерирован, `gen_rt_bundle.py --check` чист). Ни `SYS_LIBRARY`, ни `TYPE_CODES`, ни файлы рантайма не менялись: нового системного вызова не нужно. `ai` использует нативные `std.http` (`request`: `std.net` для петли, `yhp-tls` для https и имён), `std.json`, `std.encoding`. Файлы корпуса `examples/apps/game.yus`, `serve_game.yus`, `ai_chat.yus` собираются нативно без изменений (были отказы `std.game.world`, `std.ai.client`).

**Что такое эталон.** У `std.game` нет модели тиков на стороне хоста: «мир» (`world(title, width = 640, height = 400)`) это описание сцен (`sprite(world, scene, role, x, y, width, height, color)`, роли `player`/`wall`/`coin`), а `page(world)` пишет одну самодостаточную HTML-страницу с canvas, весь игровой цикл (стрелки, касание, стены, монеты, переход к следующей сцене, звук) выполняет браузер; скрипт страницы побайтно тот же, что у эталона. У `std.ai` нет локального или поддельного провайдера: `client(base_url, token, model)` говорит с тем адресом, который дали (https где угодно, http только к localhost, 127.0.0.1 и ::1), `chat`, `structured` (JSON-объект) и `stream` (SSE, обратный вызов по кускам), `image` (часть сообщения с картинкой), `dot` (скалярное произведение, `math.fsum`). Поддельный сервер есть только в тестах.

**Все имена есть.** `game.world`, `game.sprite`, `game.page`, `ai.client`, `ai.chat`, `ai.structured`, `ai.stream`, `ai.image`, `ai.dot`: неподдержанных функций нет. Перечень отличий ниже полный; каждое проверено или названо непроверенным.

**Изменения эталона** (`yumiscript_core/apps_game.py`, `apps_ai.py`; оба нужны для дифференциала, ничего другого не менялось): `print(world)` и `print(client)` дают `<World>` и `<Client>` (раньше Python-repr датакласса и адрес объекта: нестабилен от запуска к запуску); не-мир первым аргументом `sprite`/`page`, не-клиент первым аргументом `chat`/`structured`/`stream` и не-текстовый адрес в `client` дают `ValueError` (`expected a game world`, `expected an AI client`, `use an HTTPS provider URL or a loopback HTTP endpoint`) вместо `AttributeError` Python, который программа поймать не могла (выход с трассировкой интерпретатора).

**Отличия нативного кода от эталона (полный список).**
| Что | Эталон | Нативно |
|---|---|---|
| неверное число аргументов | `TypeError` с текстом Python | ошибка компиляции |
| `ai.stream`: когда вызывается обратный вызов | по мере прихода данных (`http.client`, `readline`) | после получения всего ответа (`std.http.request` возвращает готовое тело); порядок вызовов и итоговая ошибка те же |
| `ai.stream`, ответ оборван посреди chunked-тела | `AI stream ended before [DONE]` | `AI response interrupted` |
| тело ответа больше 8 МиБ | `AI response exceeds size limit` | `AI provider connection failed` (предел 8 МиБ в `std.http`; 4..8 МиБ даёт правильное сообщение) |
| тело не UTF-8 (в том числе у ответа 4xx/5xx), UTF-16/32 | байты разбирает `json.loads`; статус проверен до чтения | `invalid AI response` / `invalid AI stream event` вместо `AI provider returned HTTP N`; UTF-16 не разбирается; строка-комментарий SSE с неверным UTF-8 ломает весь поток |
| NaN, Infinity, числа, переполняющие double, в ответе | `json.loads` принимает | строгий `std.json.parse`: `invalid AI response` / `invalid AI stream event`; в `structured` текст `invalid JSON number: NaN` |
| заголовки запроса | `Host`, `Accept-Encoding: identity`, `Content-Length`, `Content-Type`, `Authorization` (http.client) | то же плюс `Connection: close` и `User-agent` в стиле urllib (пишет `std.http`); сравнивались `Host`, `Content-Type`, `Authorization`, тело и путь |
| путь с пробелом, управляющим символом или не-ASCII; имя хоста не-ASCII | пробел и управляющие: `AI provider connection failed`; не-ASCII путь: `UnicodeEncodeError` | везде `AI provider connection failed`; `client` не-ASCII хост принимает (как эталон), запрос к нему не выполняется |
| объект-значение в сообщениях | `Object of type Function is not JSON serializable` | тот же текст для функций и экземпляров классов (в эталоне имя типа экземпляра может быть другим) |
| вложенность сообщений глубже 900 | `RecursionError` (не ловится) | `maximum recursion depth exceeded while encoding a JSON object` |
| IPv6 в скобках в `client` | проверка модулем `ipaddress` | своя проверка (группы, `::`, IPv4-хвост, зона); тексты ошибок для неверных адресов совпадают для проверенных форм (`Invalid IPv6 URL`, `An IPv4 address cannot be in brackets`), остальное перебором не проверялось |
| поля клиента и мира | недоступны (`member access requires a module or object`) | поля клиента закрытые (`_`), доступ из программы даёт ошибку другого текста |
| https и имена хостов | `http.client` | через помощника `yhp-tls` (как `std.http`); без него `AI provider connection failed` |
| тайм-аут 30 с на каждое ожидание | есть | есть (передаётся в `std.http.request`), тестом не проверялся (тест длился бы 30 с) |

**Проверка.** Все обращения к сети идут на петлю (loopback) к серверу в процессе теста; настоящих ключей, провайдеров и внешней сети нет.
- `tests/apps/test_ai_native.py` (2 теста, 0 пропусков): поддельный провайдер на сокетах отвечает заготовленными байтами по полю `model` запроса (79 сценариев (158 вызовов `chat`/`structured`/`stream`) и ещё около 45 отдельных проверок: JSON-ответы, статусы 2xx/3xx/4xx/5xx, обрывы, пустой ответ, RST, мусор, chunked, короткое тело, BOM, ответы на границе 4 МиБ, `structured` с семью видами неверного JSON, 35 разных SSE-потоков: CRLF, несколько строк `data:`, комментарии, неполные события, пустые `choices`, `delta` без `content`, строки на границе 65536 байт, поток больше 4 МиБ, исключение в обратном вызове; построение запроса: текст с экранированием, словари с ключами разных типов, числа, NaN, множество, функция, слишком большой запрос; токен, пути `/v1`, `/v1/`, пусто, `//`, порт; `image`, `dot`). Программа выполняется эталоном и нативной сборкой; stdout (195 строк) совпадает построчно, кроме 12 строк, перечисленных в `EXPECTED_DIFFERENCES` теста (это отличия таблицы выше, проверяются точно), а запросы, которые увидел сервер (метод, путь, `Host`, `Content-Type`, `Authorization`, тело), совпадают байт в байт. Второй тест: то же под `YUMI_GC_STRESS=3` без тяжёлых сценариев.
- Случайные проверки вне репозитория (в историю не вошли, в тест вошли образцы): 550 вызовов `dot` со случайными и вырожденными векторами (большие и малые степени, int вне double, inf, nan, bool, текст) и 46 адресов `client` совпали с эталоном; `fsum` написан по алгоритму CPython (частичные суммы, особые значения, коррекция half-even).
- `tests/apps/test_game_native.py` (8 тестов, 0 пропусков при установленных Chrome и Rust VM): сценарная программа (около 60 вызовов: проверки аргументов, все тексты ошибок, экранирование названий сцен и заголовка, формат чисел, тождество мира, страница из 7 сцен с 300 спрайтами, 35 тыс. байт вывода) совпадает с эталоном (и под GC-стрессом); примеры собираются; `game.yus` запускается; `serve_game` обслуживается эталоном и нативным кодом на порту 8000, `GET /` даёт те же статус, тип и тело (если порт занят, тест берёт копию с другим номером порта); `ai_chat` с одним stdin и поддельным провайдером печатает то же и отправляет те же запросы (с `Authorization`), без провайдера завершается так же; страница `std.game` выполняется в Chrome без головы и показывает первую сцену; Rust VM отвечает `not ported to the Rust runtime yet` (код 3): эталона для сравнения у него нет, это проверка отказа, не дифференциал (пропускается с причиной, если Rust VM не собран).
- `tests/test_build_yumiscript.py` (31 тест): списки файлов `selfhost/std` в образцах расширены на `game` и `ai` (запись в `docs/TESTING.md`).

**Не проверялось.** https-провайдер и цепочка сертификатов (путь `yhp-tls` проверен `tests/test_native_http.py`, но не с `std.ai`); тайм-аут 30 с; настоящий провайдер; YumiScript VM (`selfhost/vm`: `STD_KNOWN` знает имена `game` и `ai`, `STD_FUNCTIONS` их функций не содержит, запуска не было); Windows, macOS, AArch64 (нативная сборка только x86-64 Linux в песочнице); скорость `ai.stream` на потоках в десятки МиБ; `serve_game` под нагрузкой (это `std.web`, зона G); `std.web.html` страницы игры в настоящем браузере через сеть (в Chrome проверена страница-файл).

### 2026-12-06 J-2: браузерное приложение (`compile --web`) выполнено в Chrome без головы

**Что делает `yumiscript compile --web` / `build --web` сейчас** (Python-эталон и нативный `yumiscript` дают один и тот же файл побайтно, `tests/test_cli_web.py`): один самодостаточный HTML-файл; скрипт запускает программу в Web Worker (ограничения: 3 секунды, 5000 строк вывода) и дописывает каждую строку `print` в элемент `<pre>`. Это не WebAssembly (цель I) и не оболочка приложения.

**Подмножество языка (точно).** Поддерживается: целые (64 бита, проверка переполнения `integer overflow`), булевы, `+ - *`, унарный минус, сравнения, `and`/`or`/`not`, `var`/`let` (в том числе с аннотациями `int`/`bool`), присваивание, `if`/`else`, `while`, `break`/`continue`, `print` с одним значением. Отказ (код 1, текст эталона): строки и числа с плавающей точкой, функции, `for`, `/` и `%`, вызовы встроенных функций кроме `print`, `print` с несколькими аргументами, вложенные модули, `import`. Нет ни доступа к DOM, ни событий, ни состояния между запусками: «состояние и вид» возможны только как цикл и построчный вывод целых и булевых значений.

**Пример и проверка.** `examples/browser/bounce.yus` (прыгающий мяч: состояние высота и скорость, вид строка на каждый такт, 61 строка). `tests/test_web_headless.py` (3 теста, 0 пропусков при установленном Chrome): страницы восьми программ (в том числе пример, большие числа, пустая программа, 3000 строк) открываются в Chrome без головы (`--dump-dom`), текст в `<pre>` равен выводу интерпретатора эталона; переполнение показано на странице, лишние строки после него не выводятся; предел 5000 строк срабатывает. Не проверено: бесконечный цикл (страница не заканчивается, предел 3 секунды в `--virtual-time-budget` не наступает, `dump-dom` не возвращается), Safari и Firefox, мобильные браузеры.

**Настольные, мобильные приложения, GUI.** Не начаты и не заявляются: нет ни окон/ввода (FFI, `docs/INTERFACES.md`, раздел 9), ни iOS/macOS/Android-сборок (стадия I), ни физических устройств.

**Запросы к другим агентам.** G: `std.web` ярус 3 и `std.threading` не нужны для J-1; когда G обновит `selfhost/std/web.yus`, `serve_game` стоит перепроверить (`tests/apps/test_game_native.py`). H: если `std.http` получит потоковое чтение тела, `ai.stream` можно перевести на него (изменить только `_completion` в `selfhost/std/ai.yus`) и снять отличия о размере и времени вызова обратного вызова. Интегратору: перегенерировать `selfhost/native/rtbundle.yus` после слияния (`python3 scripts/gen_rt_bundle.py`), если `STD_MODULES` другого поток изменился.

### 2026-12-22 J-11: проекты без рукописных HTML, CSS и JavaScript (YEP-0005)

Каждый проект переведён на части `std.ui`; его прежние тесты проходят с теми же проверками. Если проверка называла подробность разметки, которая законно изменилась, она записана в таблице «Изменённые проверки».

| Проект | Итог | Проверка |
|---|---|---|
| `examples/reference_apps/site` | переведён: `src/views.yus` вместо 12 шаблонов, CSS, JS и SVG; проверки не менялись. Вид близок к прежнему, но не тот же | `tests/apps/test_ref_site.py` |
| `examples/reference_apps/webapp` | переведён: `src/views.yus` вместо 8 шаблонов, CSS, JS и SVG; проверки не менялись | `tests/apps/test_ref_webapp.py` |
| `examples/reference_apps/shop` | переведён: `src/views.yus` вместо 14 шаблонов, CSS, JS и SVG | `tests/apps/test_ref_shop.py` |
| `examples/apps/support_bot` | переведён: `views.yus` вместо 4 шаблонов; страница Mini App получает части от сервера (`/app/hello`, `/app/plan`, `/app/logout`), API не изменился; параметра `--templates` больше нет | `test_support_bot.py`, `test_webapp_e2e.py`, `test_hardening.py`, `test_miniapp_pages.py` |
| `examples/apps/miniapp` | переведён: `page.yus` вместо шаблона; параметра `--templates` больше нет | `test_miniapp_native.py`, `test_miniapp_pages.py` |
| `examples/apps/chat_ws.yus` | переведён: страница из `ui.slot` с WebSocket; протокол не изменился | `tests/test_native_web_ws.py`, `test_live_pages.py` |
| `examples/apps/realtime` | переведён: WebSocket и события на странице из `ui.slot` | `test_websocket_native.py`, `test_live_pages.py` |
| `examples/apps/notes_api` | переведён: `page.yus` вместо HTML, CSS и JS; страница работает и без JavaScript; REST API и раздача файлов из `--public` не изменились | `tests/apps/test_notes_api.py` |
| `yumiscript_core/templates/website` | переведён: `src/routes.yus` на `ui.html` вместо CSS и JS; форма без перезагрузки и без JavaScript, светлый и тёмный вид, строгая политика содержимого | `test_browser.py`, `test_practical.py`, `test_templates.py`, `test_workflow.py` |
| `yumiscript_core/templates/miniapp` | переведён: `src/client.yus` (программа `ui.run`, её отдаёт `web.program`) вместо `public/`; API не изменился | `tests/test_miniapp.py` |
| `yumiscript_core/templates/platform` | переведён: `src/client.yus` вместо `public/`; API и панель не изменились | `tests/test_platform.py`, новый класс `MiniAppPageTests` |
| `examples/reference_apps/chat` | переведён: `src/client.yus` (программа `ui.run`) вместо HTML, CSS и JS в `assets.yus`; протокол и API не изменились | `test_ref_chat.py`, `test_ref_chat_browser.py` (новые: потерянный ответ не удваивает сообщение, `eval` запрещён) |
| `examples/reference_apps/miniapp` | переведён: `src/client.yus` вместо `assets.yus`; кнопки, вибрация и цвета Telegram через `std.ui`; API не изменился | `test_ref_miniapp.py`, `test_ref_miniapp_browser.py` |

**Изменённые проверки.**

| Тест | Было | Стало | Почему |
|---|---|---|---|
| `test_ref_shop.py`, 14 строк | `&euro;49.00`, `2 &times; ...` | `€49.00`, `2 × ...` | `ui.html` пишет знак сам, а не его имя в HTML; в браузере это один и тот же текст |
| `test_miniapp_native.py`, страница | `data-endpoint="/api/auth"` | `data-load="/api/me"` | адрес, по которому страница спрашивает пользователя, теперь стоит в свойстве `ui.slot`; спрашивает она GET, ответ тот же |
| запуск в `test_support_bot.py`, `test_hardening.py`, `test_miniapp_native.py`, `test_invalid_utf8.py` | `--templates КАТАЛОГ` | без параметра | каталога шаблонов больше нет; сами проверки прежние |
| `test_notes_api.py`, раздача файлов | файлы брались из `examples/apps/notes_api/public` | те же файлы из `tests/fixtures/static_site` | прежний сайт примера теперь служит образцом для проверки раздачи файлов; сравнение побайтное, как было |
| `tests/docs/test_doc_blocks.py`, `test_every_native_only_name_exists` | строки `ui, draw, api, grpc` | `ui, web, draw, api, grpc` | в `STANDARD_LIBRARY.md` появилась строка `std.web` (`page`, `piece`, `asset`); проверка её имён стала строже, а не слабее |
| `test_browser.py`, сайт | `page.wait_for_function(выражение)` | `wait_true(page, выражение)` с тем же выражением | у страницы теперь строгая политика содержимого, а Playwright для этого вызова нужен запрещённый ею `eval` |
| `test_practical.py`, скрипт сайта | скрипт страницы запускался в Node с самодельным `document` | те же проверки в Chromium: тема, её сохранение, текст вместо разметки, пустая форма, сообщение | прежний скрипт сайта больше не существует; добавлена проверка, что нет ошибок и нарушений политики |
| `test_miniapp.py`, файлы | `public/index.html`, `app.js`, `app.css` | `src/client.yus` | экран написан на YumiScript |
| `test_miniapp.py`, опасный цвет | переменная `--button` пуста | цвет кнопки на экране такой же, как без него | проверяется то, что видит человек |
| `test_miniapp.py`, боевой режим | Uvicorn, иначе пропуск | `yumiscript run --workers 2` | нативный сервер работает группой процессов; раньше тест пропускался |
| `test_platform.py`, файлы | `public/index.html` | `src/client.yus` | то же |
| `test_ref_chat.py`, `test_ref_miniapp.py`, политика | в политике нет текста `unsafe-eval` | нет источника `'unsafe-eval'`; `'wasm-unsafe-eval'` есть | **ослабление политики, а не только проверки:** страница теперь WebAssembly, браузеру нужно разрешение её собрать. `eval` JavaScript по-прежнему запрещён, это проверяет `test_javascript_eval_stays_forbidden` |
| `test_ref_chat_browser.py`, имя автора | `.meta b` | `.nick` | другой элемент, тот же текст |
| `test_ref_chat_browser.py`, сжатие | `window.__chat.ws.extensions` | ответ сервера на рукопожатие в сетевом журнале браузера | внутреннего состояния страницы больше нет; виден сам протокол |
| `test_ref_chat_browser.py`, попытки | `window.__chat.tries` | число WebSocket, которые открыл браузер после остановки сервера | то же |
| `test_ref_chat_browser.py`, пропущенные сообщения | тест закрывал сокет страницы и вызывал событие `online` | настоящий обрыв: браузер ходит через прокси, который рвёт связь и потом пропускает её | проверка строже: страница возвращается сама |
| `test_ref_chat_browser.py`, ширина | `#log` ищется и на форме входа | до входа меряется вся страница | журнала до входа нет |
| `test_ref_miniapp_browser.py`, тема | `data-scheme`, `--btn` | `data-theme`, `--accent` | имена `std.ui` |
| `test_ref_miniapp_browser.py`, повторный вход | `window.__app.token` изменился | сервер насчитал ещё один вход (`/metrics`) | видно со стороны сервера |
| `test_ref_miniapp_browser.py`, вне Telegram | `window.__app.token` пуст | страница не послала ни одного запроса к `/api/` | проверяется то, что ушло в сеть |

**Программы только для нативного `yumiscript`.** Решение координатора от 2026-12-22: эталон на Python не обязателен для программ с `std.ui`. Их тесты создают, проверяют и запускают проект нативной командой, как это делает пользователь (`tests/native_cli.py`); проверки поведения сохранены.

| Программа | Чего нет в эталоне |
|---|---|
| шаблон `website` | `ui.html`, `web.page`, `web.piece`, `web.asset` |
| шаблоны `miniapp`, `platform` | `ui.run`, `ui.account`, `web.program` |
| шаблоны `ui`, `desktop`, `mobile`, `game2d`, `game3d`, примеры `examples/ui` | `ui.run`, `std.draw` |
| `examples/reference_apps`, `examples/apps` | всегда собирались нативно |

### 2026-12-23 Скорость игр в Chromium

Команда: `cd tests/apps && YUMI_UI_SPEED=1 python3 -m unittest test_ui_templates.Used.test_the_games_at_60_frames_a_second test_ui.Browser.test_500_moving_figures_at_60_frames_a_second`. Сервер с 16 ядрами без видеокарты, рядом шла другая работа (нагрузка 7–11). Видеокарту в этом Chromium заменяет программа (SwiftShader), поэтому числа говорят о ней, а не о телефоне или настоящей видеокарте.

| Игра | Экран | Кадров в секунду | Работа программы на кадр | 95 кадров из 100 не дольше |
|---|---|---|---|---|
| 2D | телефон 390×844, двойная плотность | **29,2** | 1,58 мс | 66,6 мс |
| 2D | 1280×860 | 59,4 | 1,70 мс | 16,8 мс |
| 3D | телефон 390×844, двойная плотность | **41,4** | 1,53 мс | 50,0 мс |
| 3D | 1280×860 | 57,2 | 1,68 мс | 16,8 мс |
| 500 движущихся фигур | 1280×720 | 59,0 | 3,65 мс | не измерялось |

- На телефоне порог теста (57) не пройден, и тест это показывает. Программа тратит на кадр меньше 2 мс из 16,7, остальное время уходит на рисование.
- Отдельный замер: 2D-игра с тем же экраном телефона без эмуляции видеокарты (`--disable-gpu`) даёт 60,0; с эмуляцией и одинарной плотностью 59,0, с двойной 32–39. 3D с одинарной плотностью даёт 55,7, с двойной 43–47.
- На настоящем телефоне и с настоящей видеокартой: НЕ ИЗМЕРЕНО.
