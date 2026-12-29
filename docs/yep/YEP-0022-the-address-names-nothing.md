# YEP-0022: what the address names and the program does not have is a 404 / Чего нет по адресу, то 404

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
In a handler of `web.get`, `web.post`, `web.put`, `web.patch`, `web.delete`: when a map has no such key, and the key is the value of a part of the path, the answer is 404, not 500.

```yumiscript native
var books = {1: {"title": "Dune"}}
let app = web.app()
web.get(app, "/books/:id", fn(id: int) => books[id])
web.put(app, "/books/:id", fn(id: int, title: str) { books[id]["title"] = title })
web.delete(app, "/books/:id", fn(id: int) { books.remove(id) })
web.run(app, 8000)
```

`GET`, `PUT` and `DELETE` of `/books/9` answer 404. No new name, no new syntax.

## Motivation
The goal of the owner is a REST API in 5 to 15 lines. The pair program `12_rest_api` had 17:

| Lines | What for | What a beginner must know |
|---|---|---|
| 2 | `books`, `last`: the store and the number | a map; `var` |
| 1 | `find`: the book or a 404 | `web.found`; `.get` gives `null`; why `books[id]` is not enough |
| 3 | the application, the list, the start | an address and a function; a parameter with a default value; `keep` |
| 6 | add | parameters come from the JSON; `web.abort`; `web.json(..., 201)` |
| 1 | read one | `:id`; a function given by name |
| 4 | delete | that `find(id)` is called only for its 404; no answer means 204 |

Types read from the JSON body, a map or a list as the answer and `web.found` are there since 0.8.0. What was left: a third of the knowledge and 4 of the 17 lines were about a thing that is not there.
The shortest program (`books[id]`) was wrong: it answered 500.

## Specification
* The error must be that of a missing key (`e.kind == "key"`, YEP-0018), thrown by `m[key]`, `m[key][...] = ...` or `m.remove(key)`, also inside a function that the handler calls, and nobody caught it.
* The key must be equal to the value of a parameter that comes from the path, after its conversion: `7` for `id: int`, `'7'` for a text.
* Then the answer is the usual page or JSON of a 404, without the key and without a place in the program. The place is told on standard error instead:
  * under `yumiscript dev` and under `yumiscript run` in a terminal always, once a minute for one place of the program, so a robot cannot fill the screen;
  * in a built program when `web.access_log` is on, for every such request.

  `{"level": "info", "message": "GET /price/7: 404, no such key: shop.yus:4:55: 7"}`
* Everything else stays a 500: another key, a key from the query or the body, a place in a list (`xs[9]`), a text thrown by the program.
* `web.route` is unchanged. `web.found(value, text)` stays: for a value that may be `null` (a row of a database) and for a text of its own.

## Compatibility
Only a request that was answered 500 changes. A program that relied on this 500 is not known; `web.on_error` gets the status 404 for it now.

## Risk
A fault can look like a 404: a handler that looks up the same `id` in two maps, and the second one lost the entry. The line on standard error is there for it: the author sees it while the program is written. A built program without an access log says nothing. A missing key that is not in the address, the usual fault, is not hidden.

## Alternatives rejected
* **`web.resource(app, "/books", {"title": "str"})`: the whole API in one line.** The shortest. But it is a second way to make the same five addresses, and the first wish of a real program (who may delete? what else to check?) needs an option of it or a rewrite.
* **`null` answers 404 for `GET`.** 0.8.0 says that `null` is 204 without a body, and programs may rely on it. It would not help `remove` or a change either.
* **Every missing key is a 404.** Hides faults: a wrong name in the program would look like a wrong address.
* **`web.post` answers 201 by itself.** Right for "add", wrong for a sign-in, a search, a calculation.
* **A class as the type of the body, `fn(book: NewBook)`.** Good for large bodies, but longer for small ones, and it needs JSON of class objects first (row 61 of FEATURES_VS_RU.md).
* **Limits in the annotation, `title: str(1..200)`.** Saves one line of 17 and is new syntax for every function.

## Result
[benchmarks/rest](../../benchmarks/rest/README.md): 17 to 13, 24 to 19 and 20 to 15 lines. The goal is met by two of the three programs.

## Tests
`tests/apps/test_std_web_params.py` (`test_what_the_address_names_and_the_map_does_not_have_is_404`), `benchmarks/rest/test_rest.py`; the second map: `tests/test_dev_native.py` (`test_a_404_of_a_missing_key_is_told_to_the_author`).
