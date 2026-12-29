# YEP-0001: one interface for the browser, the desktop, the phone and games / Единый интерфейс

**Status:** Accepted for 1.0 (2026-12-22, lead engineer; the names may still change before the 1.0 freeze) · **Author:** YumiScript project · **Created:** 2026-12-22

## Summary
The program describes its interface once, in YumiScript: `std.ui` for parts, layout, look and events, `std.draw` for 2D and 3D pictures inside the same tree. `yumiscript build` turns the
same file into a web page, a desktop program or an Android package. The user writes no HTML, CSS, JavaScript, Java or Kotlin; whatever a platform needs is generated.
Implementation: `selfhost/std/ui.yus`, `selfhost/std/draw.yus`; the experiment that came first is described in `docs/stages/J_UI_SPIKE_REPORT.md`.

## Motivation
Today `std.ui` prints HTML (`element`, `render`, `page`) and behaviour needs a `js` argument; `std.game` has a fixed game loop written in JavaScript. Neither allows an application
written only in YumiScript (MASTER_REQUIREMENTS.md, 2б). In Python the same task needs Flask plus HTML/JS, or Tkinter, which has no browser or phone.

## Specification

### The model
* State is ordinary variables. `view()` returns a tree of parts. A handler is an ordinary function. After every event `view` is called again and the difference is shown.
* `ui.run(title, view, theme = {}, frame = null)` is the last line of a program. `frame(event)` is called about 60 times a second when given.
* Errors are ordinary YumiScript errors with positions; the window shows them.

### `std.ui`: parts
| Call | Meaning |
|---|---|
| `text(value)`, `title(value)`, `link(label, address)` | text; everything is escaped; an address is https, http, mailto or tel |
| `button(label, press, enabled = true)` | `press()` |
| `field(label, value, change, enter = null, hidden = false)` | one line of text; `change(text)` at every key, `enter()` at Enter; `hidden` for a password |
| `area(label, value, change, lines = 4)` | several lines |
| `choice(label, options, value, change)`, `date(label, value, change)` | one of several texts; a day as `"2026-12-31"` |
| `slider(label, value, low, high, change, step = 1)`, `toggle(label, on, change)` | a number; true or false |
| `picture(source, label)` | `"assets/cat.png"`, an https address or the bytes of a picture; `label` is read aloud |
| `open_file(label, opened, kinds = "")` | the user chooses a file: `opened({"name", "bytes"})` |
| `list(items)`, `progress(share)` | |
| `tap(children, press, name = "")` | several parts pressed as one, for example a line of a list |
| `column`, `row`, `grid`, `card` `(children)`, `dialog(children, close)` | layout; a window over the page, shown while the view returns it |
| `keyed(key, item)` | an item of a list whose items are added, removed or moved: its field keeps the cursor |
| `part(kind, props, children, events)` | the general form, for part libraries |

### `std.ui`: requests
| Call | Meaning |
|---|---|
| `every(seconds, action)`, `after(seconds, action)`, `stop(number)` | time |
| `task(work, done)` | the screen is updated, then `work()` runs, then `done(result)` |
| `request(method, address, done, body = null, headers = {})` | HTTP beside the interface: `done({"status", "headers", "body", "error"})` |
| `go(name)`, `back()`, `place()` | pages; the back button of the browser and the phone works |
| `keep(name, value)`, `kept(name, default)` | values that are there again at the next start |
| `today()`, `theme(look)` | the date where the user is, `"2026-12-31"`; another look from now on, for example a dark one |
| `notice(text)`, `notify(title, text)`, `copy(text)`, `save_file(name, data)` | a short message; one outside the window; the clipboard; give the user a file |

Every part also takes `style = {...}`. A bare number is in pixels. Names: `padding margin gap width height max_width min_width min_height background color size weight font line_height spacing
radius border shadow opacity align justify text_align grow wrap overflow position top left right bottom transform transition cursor columns`; and `hover`, `phone` (a narrow screen), `dark`
hold a style of their own. An unknown name is an error, not silence. The theme sets `background surface text muted accent on_accent line radius space font` for all parts at once.

A component is a function that returns a part; there is nothing else to learn.

### `std.draw`
| Call | Meaning |
|---|---|
| `canvas(width, height, shapes)` | a 2D picture |
| `rect(x, y, width, height, color, corner = 0)`, `circle(x, y, radius, color)`, `line(x, y, to_x, to_y, color, width = 2)`, `label(value, x, y, size, color, align = "left")`, `sprite(picture, x, y, width, height)` | shapes: objects with the fields `x y w h color text picture size turn alpha`. A program keeps them and changes them: `ball.x = ball.x + 3` |
| `scene(width, height, camera, solids, light = ..., fog = 0)` | a 3D picture with depth, a light, textures and fog; `camera` is `{"at": [x, y, z], "to": [x, y, z], "angle": degrees}` |
| `box(x, y, z, width, height, depth, color, picture)`, `cube(x, y, z, size, ...)`, `ball(x, y, z, radius, ...)` | solids: objects with `x y z w h d turn_x turn_y turn_z color picture glow` |
| `texture(name, rows, palette)`, `image(name, "assets/cat.png")` | a picture made in YumiScript; one from a file |
| `hit(a, b)`, `distance(a, b)`, `sound(hertz, seconds)`, `play("assets/coin.mp3")` | collision (rectangles, circles, boxes, balls), sound |

`event` of a frame: `event.dt` (seconds), `event.held("Left")` while a key is down, `event.pressed("Space")` once when it goes down, `event.x`, `event.y`, `event.down`, `event.tapped` (mouse or finger, in
the units of the picture). Keys are places on the keyboard, so `"A"` is the same key in every language.

### Example 1: a form
```yumiscript native
import std.ui as ui

var name = ""
var sent = false

fn set_name(value) { name = value }
fn send() { sent = true }

fn view() {
    if sent { return ui.title("Thank you, " + name) }
    return ui.card([
        ui.title("Sign up"),
        ui.field("Name", name, set_name),
        ui.button("Send", send, enabled = name != "")
    ])
}

ui.run("Sign up", view)
```

### Example 2: a dashboard with its own look
```yumiscript native
import std.ui as ui

let NIGHT = {"background": "#14110f", "surface": "#1f1b18", "text": "#f5efe8", "accent": "#ff8a3d", "radius": 4, "font": "Georgia, serif"}

fn number(label, value, share) {
    return ui.card([ui.text(label), ui.text(value, {"size": 34, "weight": 700}), ui.progress(share)], {"hover": {"transform": "translateY(-3px)"}})
}

fn view() {
    return ui.column([
        ui.title("Bakery"),
        ui.grid([number("Orders", "458", 0.76), number("Revenue", "3 120", 0.52), number("Returns", "7", 0.08)])
    ], {"max_width": 900, "margin": "0 auto", "padding": 32, "phone": {"padding": 16}})
}

ui.run("Bakery", view, NIGHT)
```

### Example 3: a small game
```yumiscript native
import std.ui as ui
import std.draw as draw

let seed = draw.circle(300, 96, 8, "#fbbf24")
let me = draw.rect(20, 80, 32, 32, "#38bdf8")
var won = false

fn frame(event) {
    if event.held("Right") { me.x = me.x + 180 * event.dt }
    if event.held("Left") { me.x = me.x - 180 * event.dt }
    if draw.hit(me, seed) and not won {
        won = true
        draw.sound(660, 0.1)
    }
}

fn view() {
    if won { return ui.title("Found it") }
    return draw.canvas(400, 200, [seed, me])
}

ui.run("Seed", view, frame = frame)
```

### Commands
`yumiscript run app.yus` opens a window. `yumiscript build app.yus --web -o app.html` writes one page with everything inside, `--desktop -o app` one program,
`--android -o app.apk --id=com.example.app [--name=TEXT] [--version=1.0] [--version-code=1] [--key=FILE]` a signed package (without `--key`: `android.key` beside the program, made at the first build).
Pictures and sounds lie in `assets` beside the program; `assets/icon.png` is the icon on a phone.

### Between the program and the platform (internal, not public)
One event in, a list of operations out (`selfhost/std/ui.yus`, the comment at "applications"). An event is answered before the next is taken. The host knows nothing about the program,
so a new platform needs a new host and no change of programs.

### What differs between the platforms
| | Browser | Desktop (Linux) | Android (built, not yet run on a device) |
|---|---|---|---|
| `task` | the work stops the page while it runs | the window stays alive while the work waits (network, sleep); pure computing stops it | as in the browser |
| `request` | only servers that allow the page (CORS) | every server (https needs the TLS helper) | as in the browser |
| `keep` | storage of the browser for this address | `~/.local/share/NAME/kept.json` | storage of the application |
| `save_file` | download | `~/Downloads` | does nothing yet: the package has no code for it |
| `open_file` | yes | yes | does nothing yet |
| `notify` | after the user allows it | `notify-send`, otherwise a notice | a notice |
| `std.files`, `std.process`, databases | no | yes | no |

### Not there yet
Tables, drag and drop, context menus, a choice of several, right-to-left layout, reading the clipboard, sharing, the camera.

## Compatibility
`ui.element/render/page` and `game.world/sprite/page` stay as they are and keep their tests; the new names do not collide with them (`std.draw` is a new module because `std.game.sprite`
already means something else). `yumic build --target=wasm32` makes the module. The Python reference does not have applications: they are a native-only addition, like `std.signal`.

## Performance and safety impact
Measured numbers are in the report. Texts never become markup; style values cannot leave their rule; the desktop program listens on 127.0.0.1 only, on a random port, behind a random 128-bit address.

## Alternatives considered
Generated JavaScript, an own X11 renderer, a widget toolkit per platform, a bundled browser: the report says why not.

## Tests
`tests/apps/test_ui.py`; the three examples above are checked and built by `tests/docs/test_doc_blocks.py`.
