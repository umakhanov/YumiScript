# Programs with a language model: std.ai

`std.ai` works the same way with OpenAI, Anthropic, Google Gemini, models on your own computer (Ollama, llama.cpp) and any service compatible with OpenAI. The test `tests/docs/test_guides.py` builds and runs every program of this page. In Russian: [GUIDE_AI_RU.md](GUIDE_AI_RU.md).

**What has been checked.** The tests use the imitators of `examples/ai_imitators`, which compare requests strictly with the documentation of the services. The real services were not called: make your first run with a real key yourself, with a small request.

## Try it without a key

Start the imitator in one window. It is not clever: it answers by simple rules.

```sh
IMITATOR_PORT=8001 yumiscript run examples/ai_imitators/openai.yus
```

In another window:

```yumiscript fragment file=chat.yus
let c = ai.client("openai", "fake-key-0123456789", "demo", system.getenv("AI", "http://127.0.0.1:8001/v1"))
print(ai.chat(c, "Hello"))

let r = ai.ask(c, [{"role": "system", "content": "Be brief"}, {"role": "user", "content": "One"}], {"max_tokens": 100})
print(r["text"])
print(r["stop"], r["usage"]["total"])
```

```text output
You said: Hello
You said: One [system: Be brief]
stop 16
```

`ai.chat` returns the text. `ai.ask` returns everything: `text`, `tool_calls`, `stop` (why the model stopped), `usage` (how many tokens).

A list of messages that a visitor sent may hold the role `system` too, that is orders for the model. Take only `user` and `assistant` from it:
`given.keep(fn(one) => one["role"] in ["user", "assistant"]).map(fn(one) => {"role": one["role"], "content": str(one["content"])})`. Safer still: keep the talk on the server and take one new question from the visitor, for the words of `assistant` can be invented as well.

## A real service: one line

```yumiscript fragment
let a = ai.client("openai", null, "MODEL")
let b = ai.client("anthropic", null, "MODEL")
let d = ai.client("gemini", null, "MODEL")
let e = ai.client("ollama", null, "MODEL")
let f = ai.client("llamacpp", null, "MODEL")
let g = ai.client("https://models.example.com/v1", key, "MODEL")
```

`null` in place of the key means "take it from the usual environment variable": `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`. In place of `MODEL` write the name of a model from the documentation of the service. The rest of the program stays as it is. `ai.supports(c, "embeddings")` tells what a service can do; a call it cannot do is a clear error.

## An answer while it is written

```yumiscript fragment file=stream.yus
let c = ai.client("openai", "fake-key-0123456789", "demo", system.getenv("AI", "http://127.0.0.1:8001/v1"))
let s = ai.stream(c, "one two three")
while s.next() { io.write(s.text) }
print("")
print(s.reply()["stop"])
```

```text output
You said: one two three
stop
```

When the stream breaks off, `next()` throws an error: half an answer cannot be mistaken for a whole one.

## The model calls your functions

```yumiscript fragment file=tools.yus
let c = ai.client("openai", "fake-key-0123456789", "demo", system.getenv("AI", "http://127.0.0.1:8001/v1"))
fn price(name) {
    if name == "car" { return 5 }
    throw "no such toy"
}
let tools = [ai.tool("price", "The price of a toy", {"name": "str"}, price)]
print(ai.run(c, "use price {\"name\": \"car\"}", tools)["text"])
print(ai.run(c, "use price {\"name\": \"moon\"}", tools, {"max_steps": 4})["text"])
```

```text output
Tool said: 5
Tool said: no such toy
```

The function is an ordinary one. Arguments are checked before the call. An error of the function goes to the model as text, so that it can correct itself; `{"tool_errors": "throw"}` throws it to you instead. `ai.run` makes at most 10 requests in a row; `max_steps` changes that.

A model can ask for anything, so do not give it functions that delete or pay without your confirmation.

## An answer of a given shape

```yumiscript fragment file=structured.yus
let c = ai.client("openai", "fake-key-0123456789", "demo", system.getenv("AI", "http://127.0.0.1:8001/v1"))
let city = ai.structured(c, "Name a city", {"name": "str", "population": "int", "tags": ["str"]})
print(city["name"], city["population"], city["tags"])
```

```text output
text 7 [text]
```

An answer that does not fit the shape is an error, not strange data further on in the program.

## Pictures, sound, embeddings

```yumiscript fragment file=media.yus
let c = ai.client("openai", "fake-key-0123456789", "demo", system.getenv("AI", "http://127.0.0.1:8001/v1"))
files.write_bytes("small.png", [137, 80, 78, 71, 1])
print(ai.chat(c, [{"role": "user", "content": [{"type": "text", "text": "What is it?"}, ai.image_file("small.png")]}], {}))

let vectors = ai.embed(c, ["one", "two"])
print(len(vectors), ai.dot(vectors[0], vectors[0]) > 0)

let picture = ai.create_image(c, "a red fox")
files.write_bytes("fox.png", picture["data"])
let sound = ai.speak(c, "Hello")
print(picture["mime"], sound["mime"])
```

```text output
I see a picture of 5 bytes, image/png
2 true
image/png audio/mpeg
```

Speech to text: `ai.transcribe(c, "talk.wav")`.

## Errors

```yumiscript fragment file=failure.yus
// the imitator answers this model name with 429
let c = ai.client("openai", "fake-key-0123456789", "fault-429", system.getenv("AI", "http://127.0.0.1:8001/v1"))
try { ai.ask(c, "Hello") } catch problem {
    let why = ai.failure(problem)
    print(why["kind"], why["status"], why["retry_after"])
}
```

```text output
rate_limit 429 7
```

`kind` is the same for all services: `auth`, `billing`, `not_found`, `too_large`, `rate_limit`, `overloaded`, `server`, `timeout`, `connection`, `interrupted`, `bad_answer`, `refused`, `unsupported`, `tool_limit`, `invalid`. Retries are switched on when the client is made: `ai.client("openai", null, "MODEL", retries = 2)`. In error texts the key is replaced by `***`.

## A service of your own in front of a model

```yumiscript fragment file=service.yus
let model = ai.client("openai", "fake-key-0123456789", "demo", system.getenv("AI", "http://127.0.0.1:8001/v1"))
let app = web.app()
web.require_bearer(app, system.getenv("SERVICE_TOKEN", "only-for-trying"))

fn answer(out, question) {
    let s = ai.stream(model, question)
    while s.next() { web.event(out, {"text": s.text}) }
    web.event(out, "[DONE]")
}
fn ask(req) { return web.sse(fn(out) => answer(out, req["valid"]["body"]["question"])) }
web.route(app, "POST", "/ask", ask, {"body": {"question": {"type": "str", "min": 1, "max": 2000}}})
web.run(app, int(system.getenv("PORT", "8002")))
```

Try it: `curl -N -H "Authorization: Bearer only-for-trying" -H "Content-Type: application/json" -d '{"question": "Hello"}' http://127.0.0.1:8002/ask`.

Every answer is a stream of its own, so many users are answered at the same time. When a client leaves, the next write ends the handler and the request to the model stops. When the model fails before the first word, the client sees an answer that was cut, and the reason is in the log of the server.

## A ready project

`yumiscript init mychat --template ai` creates a chat in the terminal: the answer appears while it is written, and the variable `AI_PROVIDER` chooses the service.
