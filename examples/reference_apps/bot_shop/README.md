# bot_shop: магазин в Telegram / a shop in Telegram

[Русский](#русский) | [English](#english)

## Русский

Покупатель в боте выбирает товары, меняет корзину, платит по ссылке и слышит, когда деньги пришли и когда посылка ушла. У хозяина страница со входом: заказы, товары, цены. Заказ держит товар 30 минут; не оплатили, он снова на полке. Восемь файлов, около 230 строк.

Три программы с одними настройками ([`env.example`](env.example)):

```sh
export PAY_KEY=$(head -c 24 /dev/urandom | base64)       # общий ключ магазина и оплаты
yumiscript run src/password.yus                             # пароль хозяина, один раз
yumiscript run                                               # страница хозяина: http://127.0.0.1:8000
YUMI_PORT=8001 yumiscript run src/pay.yus                 # имитатор оплаты
TELEGRAM_BOT_TOKEN=... yumiscript run src/bot.yus
yumiscript test
```

| Файл | Что в нём |
|---|---|
| `src/store.yus` | товары, корзины, заказы; каждое изменение одной транзакцией |
| `src/bot.yus` | разговор и кнопки |
| `src/app.yus`, `src/pages.yus` | страница хозяина и `/paid`, куда сообщает служба оплаты |
| `src/seal.yus` | подпись: сумму в ссылке и сообщение об оплате не подделать |
| `src/pay.yus` | **имитатор** службы оплаты: карт не берёт, денег не двигает |

Повторное «оплачено» ничего не меняет, чужая подпись и другая сумма отвергаются, два покупателя не купят одну последнюю чашку.

Проверка: `tests/apps/test_ref_bot_shop.py`. **Всё на имитаторах**: ни настоящий Telegram, ни настоящая оплата НЕ ПРОВЕРЕНЫ. Для настоящей замените `pay.yus` службой, у которой есть договор с вами, и её подписью в `seal.yus`.

## English

A buyer chooses goods in the bot, changes the cart, pays behind a link and hears when the money is here and when the parcel leaves. The owner has a page with a password: orders, goods, prices. An order keeps its goods for 30 minutes. Eight files, about 230 lines; the commands are above, three programs share the settings of [`env.example`](env.example).

`src/pay.yus` is an **imitator** of a payment service: it takes no card and moves no money. The shop and the service sign what they tell each other (`src/seal.yus`), so nobody can change a sum or invent a payment, and the same notice twice changes nothing.

`tests/apps/test_ref_bot_shop.py` plays the whole way with a simulator of Telegram and the imitator: **neither the real Telegram nor a real payment was tried**.
