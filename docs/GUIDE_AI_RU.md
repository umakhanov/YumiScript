# Программы с нейросетью: std.ai

`std.ai` одинаково работает с OpenAI, Anthropic, Google Gemini, с моделями на своём компьютере (Ollama, llama.cpp) и с любой службой, совместимой с OpenAI. Все программы страницы собирает и запускает тест `tests/docs/test_guides.py`. По-английски: [GUIDE_AI_EN.md](GUIDE_AI_EN.md).

**Что проверено.** Тесты работают с имитаторами из `examples/ai_imitators`, которые строго сверяют запросы с документацией служб. Настоящие службы не вызывались: первый запуск со своим ключом сделайте сами на маленьком запросе.

## Попробовать без ключа

В одном окне запустите имитатор. Он не умный: отвечает по простым правилам.

```sh
IMITATOR_PORT=8001 yumiscript run examples/ai_imitators/openai.yus
```

В другом окне:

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

`ai.chat` возвращает текст. `ai.ask` возвращает всё: `text`, `tool_calls`, `stop` (почему модель остановилась), `usage` (сколько токенов).

Если список сообщений прислал посетитель, он может вписать туда и роль `system`, то есть указания модели. Берите из него только `user` и `assistant`:
`given.keep(fn(one) => one["role"] in ["user", "assistant"]).map(fn(one) => {"role": one["role"], "content": str(one["content"])})`. Ещё надёжнее хранить разговор на сервере и брать от посетителя один новый вопрос: слова `assistant` он тоже может придумать.

## Настоящая служба: одна строка

```yumiscript fragment
let a = ai.client("openai", null, "MODEL")
let b = ai.client("anthropic", null, "MODEL")
let d = ai.client("gemini", null, "MODEL")
let e = ai.client("ollama", null, "MODEL")
let f = ai.client("llamacpp", null, "MODEL")
let g = ai.client("https://models.example.com/v1", key, "MODEL")
```

`null` вместо ключа значит «взять из обычной переменной окружения»: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`. Вместо `MODEL` напишите имя модели из документации службы. Остальная программа не меняется. Чего служба не умеет, скажет `ai.supports(c, "embeddings")`; вызов даст понятную ошибку.

## Ответ по мере появления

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

Если поток оборвался, `next()` бросит ошибку: недописанный ответ нельзя принять за полный.

## Модель вызывает ваши функции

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

Функция обычная. Аргументы проверяются до вызова. Ошибка функции уходит модели как текст, чтобы она могла исправиться; `{"tool_errors": "throw"}` бросит её вам. Больше 10 обращений подряд `ai.run` не делает, предел меняет `max_steps`.

Модель может попросить что угодно, поэтому не давайте ей функций, которые удаляют или платят без вашего подтверждения.

## Ответ нужной формы

```yumiscript fragment file=structured.yus
let c = ai.client("openai", "fake-key-0123456789", "demo", system.getenv("AI", "http://127.0.0.1:8001/v1"))
let city = ai.structured(c, "Name a city", {"name": "str", "population": "int", "tags": ["str"]})
print(city["name"], city["population"], city["tags"])
```

```text output
text 7 [text]
```

Ответ, который не подходит под форму, это ошибка, а не странные данные дальше в программе.

## Картинки, звук, эмбеддинги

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

Распознавание речи: `ai.transcribe(c, "talk.wav")`.

## Ошибки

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

`kind` одинаков у всех служб: `auth`, `billing`, `not_found`, `too_large`, `rate_limit`, `overloaded`, `server`, `timeout`, `connection`, `interrupted`, `bad_answer`, `refused`, `unsupported`, `tool_limit`, `invalid`. Повторы включаются при создании клиента: `ai.client("openai", null, "MODEL", retries = 2)`. Ключ в текстах ошибок заменяется на `***`.

## Своя служба поверх модели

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

Проверка: `curl -N -H "Authorization: Bearer only-for-trying" -H "Content-Type: application/json" -d '{"question": "Hello"}' http://127.0.0.1:8002/ask`.

Каждый ответ идёт своим потоком, поэтому много пользователей получают ответы одновременно. Если клиент ушёл, следующая запись завершит обработчик, и обращение к модели прекратится. Если модель вернула ошибку до первого слова, клиент увидит оборванный ответ, а причина будет в журнале сервера.

## Готовая заготовка

`yumiscript init mychat --template ai` создаёт чат в терминале: ответ печатается по мере появления, служба выбирается переменной `AI_PROVIDER`.
