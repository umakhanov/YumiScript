# Работа с чужими API: REST, файлы, события, WebSocket, GraphQL, gRPC

Один модуль `std.api` нужен для всего, что говорит по HTTP, и модуль `std.grpc` для gRPC. Кода на других языках не требуется. Все программы этой страницы собирает и запускает тест `tests/docs/test_guides.py`; под каждой показано, что она печатает. По-английски: [GUIDE_API_EN.md](GUIDE_API_EN.md).

Программы ниже работают только собранными (`yumiscript build` или `yumiscript run` нативного YumiScript): в версии на Python этих модулей нет.

## Сервер, на котором будем пробовать

Чтобы не зависеть от интернета, поднимем свой магазин игрушек. Сохраните файл и запустите `yumiscript run shop.yus`; он останется работать на `http://127.0.0.1:8000`.

```yumiscript fragment file=shop.yus
let app = web.app()
var toys = [{"id": 1, "name": "car", "price": 5}, {"id": 2, "name": "ball", "price": 2}, {"id": 3, "name": "kite", "price": 9}]

fn list(req) {
    // two toys on a page
    let page = req["valid"]["query"]["page"]
    var out = []
    for i in range((page - 1) * 2, page * 2) { if i < len(toys) { out.add(toys[i]) } }
    return web.json({"items": out})
}
fn add(req) {
    let given = req["valid"]["body"]
    let toy = {"id": len(toys) + 1, "name": given["name"], "price": given["price"]}
    toys.add(toy)
    return web.json(toy, 201)
}
fn one(req) {
    for toy in toys { if str(toy["id"]) == req["params"]["id"] { return web.json(toy) } }
    web.abort(404, "no such toy")
}
fn news(out) { for i in range(1, 4) { web.event(out, {"number": i}, "news", str(i)) } }
fn talk(conn) {
    while true {
        let text = web.ws_receive(conn)
        if text == null { return null }
        web.ws_send(conn, "you said " + text)
    }
}

web.route(app, "GET", "/toys", list, {"tags": ["toys"], "query": {"page": {"type": "int", "required": false, "default": 1, "min": 1}}})
web.route(app, "POST", "/toys", add, {"tags": ["toys"], "body": {"name": {"type": "str", "min": 1}, "price": {"type": "int"}}, "responses": {"201": "The new toy"}})
web.route(app, "GET", "/toys/:id", one, {"tags": ["toys"]})
web.get(app, "/news", fn(req) => web.sse(news))
web.post(app, "/files", fn(req) => web.json({"size": len(req["files"]["file"][0]["data"])}))
web.get(app, "/price-list", fn(req) => web.stream(fn(out) => web.write(out, "car 5\nball 2\n")))
web.websocket(app, "/talk", talk)
web.openapi(app, "Toy shop", "1.0")
web.run(app, int(system.getenv("PORT", "8000")))
```

## Первый запрос

```yumiscript fragment file=first.yus
let c = api.client(system.getenv("SHOP", "http://127.0.0.1:8000"))
print(api.must(api.get(c, "/toys/1"))["name"])

let toy = api.typed(api.get(c, "/toys/2"), {"id": "int", "name": "str", "price": "int"})
print(toy["name"], toy["price"])

let made = api.must(api.post(c, "/toys", {"name": "doll", "price": 7}))
print(made["id"])

let missing = api.get(c, "/toys/99")
print(missing["ok"], missing["status"])

print(api.get(system.getenv("SHOP", "http://127.0.0.1:8000") + "/toys/1")["json"]["price"])
```

```text output
car
ball 2
4
false 404
5
```

- `api.get`, `post`, `put`, `patch`, `delete` возвращают ответ целиком: `ok`, `status`, `headers`, `body`, `json`. Плохой статус не бросает ошибку, его можно проверить.
- Вопрос один: клиент не нужен, `api.get("http://127.0.0.1:8000/toys/1")`, `api.post("http://127.0.0.1:8000/toys", {"name": "doll", "price": 7})`. Когда вопросов к одной службе много, клиент короче: адрес, вход и сроки стоят в нём один раз.
- `api.must(ответ)` отдаёт разобранный JSON, а на плохом статусе бросает ошибку с адресом и текстом ответа.
- `api.typed(ответ, форма)` ещё и проверяет форму: `"int"`, `"str"`, `"float"`, `"bool"`, `"any"`; `"str?"` допускает `null`; `["str"]` это список. Ошибка называет место: `$.price: expected int, got str`.

## Вход, сроки, повторы

```yumiscript fragment
let c = api.client("https://api.example.com/v1", auth = api.bearer(system.getenv("SHOP_TOKEN")), timeout = 5, retries = 4)
```

Соединение, на котором ничего не приходит 5 секунд, считается потерянным. Временные сбои (обрыв, 429, 500, 502, 503, 504) повторяются до 4 раз с растущей паузой, но только для запросов, которые безопасно повторять. `POST` не повторяется, пока вы не напишете `retry_unsafe = true`.

Другие способы входа:

```yumiscript fragment
let a = api.client(address, auth = api.basic("ann", password))
let b = api.client(address, auth = api.header("X-API-Key", key))
let d = api.client(address, auth = api.oauth2("https://id.example.com/token", id, secret, "read write"))
```

Токен OAuth2 запрашивается сам, хранится до истечения срока и обновляется.

## Перенаправления

Ответ вроде 301 или 307 клиент проходит сам, до пяти раз, в каждой функции. Другой сервер не получает ни ключей, ни ваших заголовков. Переход с `https://` на `http://` это ошибка, как и переход из интернета на адрес вашего компьютера или сети. `redirects = 0` отдаёт сам ответ.

Адресу, который написал посетитель, нужно ещё одно слово, иначе через вашу программу он спросит внутренние части сервера:

```yumiscript fragment
fn title_of(address) {
    let c = api.client(address, inner = false, redirects = 3, timeout = 5)
    return api.get(c, "/")["status"]
}
```

`inner = false` не пускает на `localhost`, `10.…`, `192.168.…`, `169.254.169.254` и подобные адреса, даже если они спрятаны за именем.

## Ключи

Берите ключ из переменной окружения, никогда не пишите его в файл программы. `print(c)` покажет `<Client>`, а в текстах ошибок ключ заменяется на `***`, даже если сервер повторил его в своём ответе. По `http://` ключ отправляется только на этот же компьютер.

## Все страницы списка

```yumiscript fragment file=pages.yus
let c = api.client(system.getenv("SHOP", "http://127.0.0.1:8000"))
for toy in api.paginate_page(c, "/toys", null, "items") { print(toy["name"]) }
```

```text output
car
ball
kite
doll
```

Если служба отдаёт следующую страницу по метке, нужен `api.paginate_cursor(c, путь, null, "data", "next", "after")`; если ссылкой в заголовке `Link`, то `api.paginate_link(c, путь)`.

## Файлы

```yumiscript fragment file=files.yus
let c = api.client(system.getenv("SHOP", "http://127.0.0.1:8000"))
files.write_text("note.txt", "hello")
print(api.must(api.upload(c, "/files", {"file": "note.txt"}, {"title": "A note"}))["size"])

api.download(c, "/price-list", "prices.txt")
print(files.read_text("prices.txt"))
```

```text output
5
car 5
ball 2

```

Файлы идут частями и не занимают память целиком. Скачанный файл появляется под своим именем, только когда он пришёл полностью: после обрыва половины файла не останется.

## События и WebSocket

```yumiscript fragment file=live.yus
let c = api.client(system.getenv("SHOP", "http://127.0.0.1:8000"))
let events = api.stream(c, "/news")
while events.next() { print(events.event, events.data) }

let line = api.websocket(c, "/talk")
line.send("hi")
print(line.receive(5)["data"])
line.close()
```

```text output
news {"number": 1}
news {"number": 2}
news {"number": 3}
you said hi
```

`next()` ждёт следующее событие и отвечает `false`, когда поток закончился. С адресом `https://` WebSocket сам становится `wss://`.

## GraphQL

```yumiscript fragment
let data = api.graphql(c, "/graphql", "query($id: ID!) { user(id: $id) { name } }", {"id": 7})
print(data["user"]["name"])

let ticks = api.subscribe(c, "/graphql", "subscription { ticks }")
while ticks.next() { print(ticks.data["ticks"]) }
```

Ошибки GraphQL бросаются с путём поля. `partial = true` вернёт то, что всё-таки пришло.

## Готовый клиент из описания OpenAPI

Если служба описана в OpenAPI 3.0 или 3.1 (JSON), функции напишет команда. Наш магазин отдаёт описание сам:

```sh
yumiscript api generate http://127.0.0.1:8000/openapi.json -o toys.yus
```

```yumiscript fragment file=use_toys.yus
import "toys.yus" as toys

let c = toys.client(system.getenv("SHOP", "http://127.0.0.1:8000"))
print(toys.post_toys(c, {"name": "top", "price": 1})["id"])
print(toys.get_toys_id(c, "5")["name"])
try { toys.post_toys(c, {"nam": "x"}) } catch problem { print("wrong field") }
```

```text output
5
top
wrong field
```

Получается обычный файл `.yus`: его можно читать, а имена полей проверяются до отправки. Чего команда не смогла выразить, она перечислит. С `--strict` она в таком случае не запишет ничего.

YAML не читается: сначала переведите описание в JSON.

## gRPC

Описание службы на Protocol Buffers. Программа `protoc` не нужна:

```proto file=greeter.proto
syntax = "proto3";
package greeter.v1;

message Name { string name = 1; }
message Greeting { string text = 1; }

service Greeter {
  rpc Greet(Name) returns (Greeting);
  rpc Count(Name) returns (stream Greeting);
}
```

```sh
yumiscript api generate greeter.proto -o greeter.yus
```

Сервер (`yumiscript run greeter_server.yus`):

```yumiscript fragment file=greeter_server.yus
import "greeter.yus" as greeter

fn greet(request, call) {
    if request["name"] == "" { grpc.fail("INVALID_ARGUMENT", "who?") }
    return {"text": "Hello, " + request["name"]}
}
fn count(request, call) { for i in range(1, 4) { call.send({"text": request["name"] + " " + str(i)}) } }

let server = grpc.server()
greeter.serve_greeter(server, {"greet": greet, "count": count})
grpc.run(server, int(system.getenv("PORT", "50051")))
```

Клиент:

```yumiscript fragment file=greeter_client.yus
import "greeter.yus" as greeter

let c = grpc.client(system.getenv("GREETER", "http://127.0.0.1:50051"), timeout = 5)
print(greeter.greet(c, {"name": "Ann"})["text"])

let answers = greeter.count(c, {"name": "Ann"})
while answers.next() { print(answers.value["text"]) }

try { greeter.greet(c, {}) } catch problem { print(grpc.failure(problem)["name"], grpc.failure(problem)["message"]) }
```

```text output
Hello, Ann
Ann 1
Ann 2
Ann 3
INVALID_ARGUMENT who?
```

- Сообщения это обычные словари. Поле, которого нет в описании, и значение не того типа дают ошибку с именем поля.
- Поток запросов: `let s = служба.метод(c)`, затем `s.send({...})` сколько нужно и `s.reply()`. Поток в обе стороны: `s.send`, `s.next()`, `s.finish()`.
- Срок `timeout` передаётся серверу. Обработчик видит остаток в `call.left()`.
- TLS: у клиента адрес `https://`, у сервера `grpc.run(server, 50051, "0.0.0.0", {"cert": "cert.pem", "key": "key.pem"})`.
- Проверка входа для всех методов: `grpc.before(server, fn(call) => ...)`, ключ лежит в `call.metadata["authorization"]`.

Чего нет: сжатия, повторов, распределения нагрузки, служб reflection и health.
