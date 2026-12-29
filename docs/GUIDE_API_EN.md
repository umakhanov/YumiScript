# Working with other people's APIs: REST, files, events, WebSocket, GraphQL, gRPC

One module, `std.api`, covers everything that speaks HTTP, and `std.grpc` covers gRPC. No code in another language is needed. The test `tests/docs/test_guides.py` builds and runs every program of this page; what it prints is shown below it. In Russian: [GUIDE_API_RU.md](GUIDE_API_RU.md).

The programs work only as native programs (`yumiscript build`, or `yumiscript run` of the native YumiScript): the Python version does not have these modules.

## A server to try things on

To stay independent of the internet, start a toy shop of your own. Save the file and run `yumiscript run shop.yus`; it stays at `http://127.0.0.1:8000`.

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

## The first request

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

- One question needs no client: `api.get("http://127.0.0.1:8000/toys/1")`, `api.post("http://127.0.0.1:8000/toys", {"name": "doll", "price": 7})`. For many questions to one service a client is shorter: the address, the sign-in and the time-outs stand in it once.
- `api.get`, `post`, `put`, `patch` and `delete` return the whole answer: `ok`, `status`, `headers`, `body`, `json`. A bad status is not thrown, so you can look at it.
- `api.must(answer)` gives the parsed JSON, and throws an error with the address and the text of the answer when the status is bad.
- `api.typed(answer, shape)` also checks the shape: `"int"`, `"str"`, `"float"`, `"bool"`, `"any"`; `"str?"` allows `null`; `["str"]` is a list. The error names the place: `$.price: expected int, got str`.

## Signing in, time limits, retries

```yumiscript fragment
let c = api.client("https://api.example.com/v1", auth = api.bearer(system.getenv("SHOP_TOKEN")), timeout = 5, retries = 4)
```

A connection on which nothing arrives for 5 seconds counts as lost. Temporary failures (a broken connection, 429, 500, 502, 503, 504) are tried again up to 4 times with a growing pause, but only for requests that are safe to repeat. `POST` is not repeated unless you write `retry_unsafe = true`.

Other ways to sign in:

```yumiscript fragment
let a = api.client(address, auth = api.basic("ann", password))
let b = api.client(address, auth = api.header("X-API-Key", key))
let d = api.client(address, auth = api.oauth2("https://id.example.com/token", id, secret, "read write"))
```

An OAuth2 token is fetched when it is needed, kept until it expires, and renewed.

## Redirects

An answer such as 301 or 307 is followed, up to five times, in every function. Another server gets none of your keys and headers, a redirect from `https://` to `http://` is an error, and so is one from the internet to an address of your own computer or network. `redirects = 0` gives you the answer itself.

An address that a visitor typed needs one word more, or he could ask the inner parts of your server through your program:

```yumiscript fragment
fn title_of(address) {
    let c = api.client(address, inner = false, redirects = 3, timeout = 5)
    return api.get(c, "/")["status"]
}
```

`inner = false` refuses `localhost`, `10.…`, `192.168.…`, `169.254.169.254` and the like, also behind a name.

## Keys

Take a key from an environment variable; never write it into a program. `print(c)` shows `<Client>`, and in error texts the key is replaced by `***`, even when the server repeated it in its answer. Over `http://` a key is sent only to this same computer.

## All pages of a list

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

When a service gives the next page by a marker, use `api.paginate_cursor(c, path, null, "data", "next", "after")`; when it gives a link in the `Link` header, use `api.paginate_link(c, path)`.

## Files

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

Files travel in pieces and are never held in memory whole. A downloaded file appears under its name only when all of it has arrived, so a broken connection leaves no half file.

## Events and WebSocket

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

`next()` waits for the next event and answers `false` when the stream has ended. With an `https://` address the WebSocket becomes `wss://` by itself.

## GraphQL

```yumiscript fragment
let data = api.graphql(c, "/graphql", "query($id: ID!) { user(id: $id) { name } }", {"id": 7})
print(data["user"]["name"])

let ticks = api.subscribe(c, "/graphql", "subscription { ticks }")
while ticks.next() { print(ticks.data["ticks"]) }
```

GraphQL errors are thrown with the path of the field. `partial = true` returns what did arrive.

## A ready client from an OpenAPI description

When a service is described in OpenAPI 3.0 or 3.1 (JSON), a command writes the functions. Our shop serves its own description:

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

The result is an ordinary `.yus` file you can read, and field names are checked before anything is sent. The command lists what it could not express. With `--strict` it then writes nothing.

YAML is not read: convert the description to JSON first.

## gRPC

The service, described in Protocol Buffers. The program `protoc` is not needed:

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

The server (`yumiscript run greeter_server.yus`):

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

The client:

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

- Messages are ordinary maps. A field the description does not have, or a value of the wrong type, is an error that names the field.
- A stream of requests: `let s = service.method(c)`, then `s.send({...})` as often as needed and `s.reply()`. Streams both ways: `s.send`, `s.next()`, `s.finish()`.
- The time limit `timeout` travels to the server. A handler sees what is left in `call.left()`.
- TLS: an `https://` address for the client, `grpc.run(server, 50051, "0.0.0.0", {"cert": "cert.pem", "key": "key.pem"})` for the server.
- One sign-in check for all methods: `grpc.before(server, fn(call) => ...)`; the key is in `call.metadata["authorization"]`.

Not there: compression, retries, load balancing, the reflection and health services.
