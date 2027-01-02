# YEP-0035: parts in braces / Части в фигурных скобках

**Status:** Draft · **Author:** YumiScript project · **Created:** 2026-12-30

## Summary
What stands in braces behind a call belongs to it. A page is written the way it looks.

```yumiscript native
var notes = []

web.get("/", fn() => page("Guest book") {
    title("Guest book")
    form("/add") {
        field("Your words", name = "words")
        submit("Add")
    }
    for note in notes {
        card { text(note) }
    }
})

web.post("/add", fn(words) {
    notes.add(words)
    return web.redirect("/")
})

web.run()
```

## Motivation
Written with lists the same page is a list in a list in a call: `ui.column([ui.title("Guest book"), ui.form("/add", [...]), ui.column(notes.map(fn(note) => ui.card([ui.text(note)])))])`. Somebody who learns has to count four kinds
of brackets, put commas between parts and none behind the last, and use `map` with a function to show a list. `for` and `if`, which he learnt on the first day, do not work there.

## Specification
* `CALL { ... }`, and `NAME { ... }` in place of `NAME() { ... }`. The braces begin on the line of the call.
* **Every value on a line of its own is a part**, in the order of the lines. `null` is none. A list is its items, so a function may give several parts.
* All statements work inside: `if`, `for`, `while`, `match`, `try`, `let`, `var`, `fn`. A name made inside stays inside. `return`, and `break` or `continue` of a loop around the braces, are errors.
* The parts go as one list to the parameter `children`. All of `std.ui` has it; a function of one's own takes parts the same way:

```yumiscript native
fn panel(name, children) {
    return card {
        heading(name)
        children
    }
}
let p = panel("Today") { text("Tea at five") }
print("Tea at five" in ui.html("Today", p))
```

* **Names of `std.ui` need no `ui.`** where a call has such braces or stands inside of them. A name that the program declares anywhere is stronger. Outside of such braces nothing changes: `text("a")` there is a name of the program.
* Behind `if`, `while`, `for ... in`, `match` and `case` the braces begin the block, as ever. Inside of `( )` and `[ ]` parts may stand there too: `if len(bag { 1 }) == 1 { ... }`.
* `page("Title") { ... }` is a whole page, and `std.web` sends it as one; its HTML is `.text`, for a test or another server. Its parts get a width and a margin; a page with one part that lies as it wants, `region("main") { ... }` or a `column` with a look, gets nothing around it. `web.get`, `web.post`, `web.put`, `web.patch`, `web.delete` without an app, and `web.run()`, are about the one site of the program. With `web.app()`
  everything stays as it was; a program with two sites needs it.

The page is a function, `fn() => page(...)`: it is made anew at every visit, because `notes` has changed since. This is said openly and not hidden, or the first list that does not grow would be a riddle.

## Compatibility
`NAME {` and `NAME(...) {` were errors wherever a value ends a statement, so no older program reads differently. `std.ui`, `std.web` and their functions keep all of their forms.

## Rejected
* A language of its own for pages, or indentation that makes parts: a second set of rules.
* `add(...)` inside of a function: one word more on every line, and forgotten once by everybody.
* The names of `std.ui` without `ui.` everywhere: `text`, `list`, `count` and `range` are names that programs have.
* Parts as a parameter of any name (the last one, as in Kotlin): the reader would have to look up where the braces go. `children` is a word that he meets in the documentation of every part.

## Tests
`tests/fixtures/parts.yus` on every machine and every target and the errors with their places in the three parsers (`tests/test_short_forms.py`); pages, a site over HTTP, the hints in both languages and the list of names
(`tests/test_parts.py`).
