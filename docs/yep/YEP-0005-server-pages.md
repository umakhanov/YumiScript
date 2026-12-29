# YEP-0005: pages that a server sends / Страницы, которые отдаёт сервер

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-22

## Summary
`ui.html(title, tree, options)` writes the parts of `std.ui` as an HTML page (to read a page somebody else wrote there is `std.html`). The parts are the ones of an application; reading, links and forms work without JavaScript; every text is escaped. `web.page(text)` answers with it.

## Motivation
A site, a shop and a page with an account need no program in the browser, but until now their authors wrote HTML, CSS and JavaScript by hand.

```yumiscript native
import std.ui as ui

fn view(problem) {
    return ui.column([
        ui.title("Write to us"),
        ui.form("/contact", [
            ui.field("Your e-mail", "", name = "email", rules = {"kind": "email", "required": true}, problem = problem),
            ui.submit("Send")
        ])
    ], {"max_width": 480, "margin": "0 auto", "padding": 24})
}

print(len(ui.html("Contact", view("is not an e-mail address"), {"language": "en"})) > 1000)
```

In a server: `fn contact(req) { return web.page(ui.html("Contact", view(""))) }`.

## Specification
* **One description.** Everything of `std.ui` that only shows something is the same in both worlds. New parts, also for applications: `heading`, `alert`, `words` (a paragraph of pieces), `span`, `unseen`, `skip`, `link_to` (parts that
  are one link), `region` (`header`, `main`, `nav`, `footer`, `section`, `article`), `menu`, `item`, `table`, `icon`, `form`, `submit`, `hidden`, `trap`, and `mark` (id and names for addresses and tests), `appear`.
* **Forms.** `ui.form(address, [...])` sends its fields by `name` to the server; with `send = fn(values)` the same form works in an application. `rules` help the browser, the server checks again; `problem` is shown at the
  field and tied to it for a screen reader. A password is never written back. `ask` asks before sending.
* **What needs a running program** (`button`, `tap`, `canvas`, `dialog`, `open_file` ...) is an error with a hint to `link`, `form` and `submit`, not a dead button.
* **Escaping** is not optional: there is no part for raw HTML. Addresses are `https`, `http`, `mailto`, `tel`, a path of the site or `#place`.
* **Style.** The same styles, plus `focus`, `wide` (from 800 px), `fill` (letters filled with a gradient) and a few names. `theme` and `dark` are maps as in `ui.run`. A class name is made from the style, so all
  processes of a server give the same page. The page carries only the rules it uses.
* **Script.** The toolchain's small script (menu on a phone, `appear`, `ask`) is added only when a part wants it; without it the menu stands open and everything is visible.
* **Content policy.** `web.page` adds the hashes of the page's own style and script to the policy of `web.csp`; `'unsafe-inline'` is not needed. With `"style"` and `"script"` in the options both are addresses that the
  server answers: `web.asset(app, "/site.css", ui.page_style(theme, dark))` and `web.asset(app, "/site.js", ui.page_script())`; `web.asset` gives a text of the program an address, a type and an ETag.
* **Places that the server fills later.** `ui.slot(name, [...], "/address")` is filled after the page is shown (`again`: every few seconds), from server-sent events (`how = "feed"`) or from a WebSocket (`how = "socket"`);
  `ui.form(..., into = name)` puts the answer there and the page stays. The server answers with `web.piece(ui.piece([...]))`: again parts of `std.ui`, never HTML of the author. Without JavaScript the slot shows its
  own parts and the form is sent as always (`ui.wants_piece(req)` tells the two apart). `ticket = "telegram"` and the option `"telegram"` make the page a Telegram Mini App.
* `ui.html` keeps nothing between two calls.
* **Light and dark.** `ui.theme_button(label)` switches and the browser remembers. `ui.said()` is the line of a form that shows `say` of `ui.piece` or what went wrong.

### A whole program in the page: `web.program`
Some pages keep a state of their own: a queue of messages without a connection, a screen with tabs. Such a page is a program with `ui.run` in a file of its own:

```text
web.program(app, "/", "client.yus", {"telegram": true})
```

The compiler makes a WebAssembly module of `client.yus` first and puts it into the server, so there is one file to run and nothing to build apart. The page asks this server: `ui.request("GET", "/api/tasks", ...)`.
The browser hears "not changed" (ETag) until there is a new version. With `web.csp` the page adds its hashes and `'wasm-unsafe-eval'` to the policy, for itself only: it allows WebAssembly to be compiled and no
JavaScript `eval`. The third argument must be a text in quotes: the compiler reads it.

* `ui.connect(address, got, changed, alive)`: a WebSocket that comes back by itself (after 0.5, 1, 2 ... 15 seconds, at once when the network returns). `line.send(text, id)` waits until `line.done(id)` and is sent again
  on every new connection. Exactly once needs both sides: the server must know the ids it has seen.
* `ui.account("/api/auth")`: signs in with Telegram's data, sends the token with every `me.ask(...)`, signs in again when the server answers 401 and repeats the request once.
* `ui.main_button`, `ui.back_button` are Telegram's own buttons in a Mini App and ordinary buttons elsewhere; `ui.haptic`; the colours of Telegram come before the look of `run`, also when the user changes them.
* `ui.run(..., dark = {...})`; `ui.follow` for the log of a chat; `ui.page_address`, `ui.show_address`, `ui.window_title`, `ui.focus`, `ui.clock`; `ui.mark(..., data = {...})`.

## Rejected
A second template language or a part for raw HTML (the reason for this change is not to need them). Interfaces whose state lives on the server with a connection per visitor: possible later on the same parts, but handlers
that wait would have to be kept apart per visitor; it needs a decision of its own.

## Compatibility
Old programs keep their meaning: new parameters come last and have defaults. `ui.element`, `ui.render`, `ui.page` stay. Native only, like the applications of YEP-0001.

## Tests
`tests/apps/test_ui_pages.py`, `tests/test_miniapp.py`, `tests/test_platform.py`; the converted projects with their own tests.
