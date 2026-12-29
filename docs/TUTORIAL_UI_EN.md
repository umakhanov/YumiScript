# An application with a window, buttons and pictures

In half an hour you will write three programs: a window with a button, a shopping list that remembers its items, and a small game. The same file works in a window on a computer, in a browser and on an Android phone. You write only YumiScript: no HTML, CSS, JavaScript or Kotlin.

Everything on this page is run by a test (`tests/docs/test_tutorial_ui.py`): it creates the files, starts the programs and presses the buttons in a real browser. The Android package is built by the test, but it does not start on a phone there. The window was checked on Linux; on Windows and macOS it has only been tried with stand-ins, not on real computers.

## What you need

- YumiScript with the commands of [GETTING_STARTED.md](GETTING_STARTED.md): `yumiscript version` answers.
- For a window on Linux: the package `libwebkit2gtk-4.1-0`, or Chrome, Chromium or Edge.
- You know variables, `if`, `for` and `fn`. If not, start with [TUTORIAL_EN.md](TUTORIAL_EN.md).

```sh
mkdir -p ~/my-app
cd ~/my-app
```

## 1. A window with a button

Create the file `hello.yus`:

```yumiscript native file=hello.yus
var count = 0

fn view() {
    return ui.column([
        ui.title("Hello"),
        ui.text("Pressed: " + str(count)),
        ui.button("Press me", fn() { count += 1 })
    ], {"padding": 24})
}

ui.run("Hello", view)
```

```sh window
yumiscript run hello.yus
```

A window opens. Press the button: the number grows. Close the window to end the program.

How it works:

- `view()` describes the whole screen: a column with a title, a text and a button.
- After every press YumiScript calls `view()` again and changes on the screen only what is different. You change a variable, the screen follows.
- `fn() { count += 1 }` is a function without a name. The button calls it when it is pressed.
- `{"padding": 24}` is the style: free space around the content.

## 2. A shopping list that remembers

Create `shopping.yus`:

```yumiscript native file=shopping.yus
var items = ui.kept("items", [])
var typed = ""

fn save(changed) {
    items = changed
    ui.keep("items", items)
}

fn add() {
    if typed == "" { return null }
    save(items + [{"name": typed, "bought": false}])
    typed = ""
}

fn turn(place, bought) {
    var changed = items
    changed[place]["bought"] = bought
    save(changed)
}

fn view() {
    var lines = []
    for i in range(len(items)) {
        lines.add(ui.toggle(items[i]["name"], items[i]["bought"], fn(on) { turn(i, on) }))
    }
    return ui.column([
        ui.title("Shopping"),
        ui.card([
            ui.field("What to buy", typed, fn(value) { typed = value }, add),
            ui.button("Add", add, enabled = typed != "")
        ]),
        ui.card(lines),
        ui.button("Clear the list", fn() { save([]) }, {"background": "#b42318"})
    ], {"max_width": 480, "margin": "0 auto", "padding": 24})
}

ui.run("Shopping", view, {"accent": "#0f7b6c", "background": "#f3f7f5"})
```

```sh window
yumiscript run shopping.yus
```

Type "Bread" and press Enter or the button. Close the program and start it again: the list is still there.

- `ui.field` shows what is in `typed` and calls the function with every new text. Its last argument, `add`, is called on Enter.
- `ui.keep("items", items)` stores a value, `ui.kept("items", [])` reads it at the next start. `[]` is the answer when nothing was stored.
- `enabled = typed != ""` switches the button off while the field is empty.
- The map at the end of `ui.run` holds the colors of the whole program. `accent` is the color of the buttons.

## 3. When something is wrong

Make a mistake on purpose: `colour` instead of `color`.

```yumiscript native file=broken.yus
fn view() { return ui.title("Hi", {"colour": "red"}) }

ui.run("Broken", view)
```

```sh window
yumiscript run broken.yus
```

The window shows the text of the error with the unknown name `colour`, and nothing else happens. Correct the word and start again.

## 4. A game

A picture that moves is a `draw.canvas` with figures. YumiScript calls the function `frame` for every picture on the screen, about 60 times a second. Create `game.yus`:

```yumiscript native file=game.yus
let player = draw.rect(180, 270, 60, 16, "#38bdf8", 8)
let ball = draw.circle(200, 0, 10, "#fbbf24")
var score = 0
var over = false

fn again() {
    score = 0
    over = false
    ball.y = 0
}

fn frame(event) {
    if over { return null }
    if event.held("Left") and player.x > 0 { player.x -= 320 * event.dt }
    if event.held("Right") and player.x < 340 { player.x += 320 * event.dt }
    if event.down { player.x = event.x - 30 }
    ball.y += (160 + score * 15) * event.dt
    if draw.hit(player, ball) {
        score += 1
        draw.sound(660, 0.1)
        ball.y = 0
        ball.x = random.integer(20, 380)
    }
    if ball.y > 320 {
        over = true
        draw.sound(180, 0.4)
    }
}

fn view() {
    var parts = [ui.title("Catch the ball"), ui.text("Score: " + str(score)), draw.canvas(400, 300, [player, ball])]
    if over { parts.add(ui.button("Play again", again)) }
    return ui.column(parts, {"max_width": 440, "margin": "0 auto", "padding": 20})
}

ui.run("Catch the ball", view, {"background": "#0b1020", "text": "#e5e9f0"}, frame)
```

```sh window
yumiscript run game.yus
```

Move with the arrow keys or with a finger.

- `event.dt` is the time since the last picture in seconds. Speed times `event.dt` gives the same speed on a fast and on a slow computer.
- `event.held("Left")` is true while the key is down; `event.down`, `event.x` and `event.y` belong to the mouse or the finger.
- `draw.hit` tells whether two figures touch. `draw.sound(660, 0.1)` plays a tone of 660 hertz for 0.1 seconds.

## 5. Give it to others

A page for the browser is one file. Send it or put it on any web server:

```sh
yumiscript build shopping.yus --web -o shopping.html
```

```text
shopping.html
```

A program for this computer:

```sh
yumiscript build shopping.yus --desktop -o shopping
```

```text
shopping
```

If the program uses a database or https, a folder `helpers` appears beside it: give it away together with the program.

A package for an Android phone:

```sh
yumiscript build shopping.yus --android -o shopping.apk --id=com.example.shopping --name=Shopping
```

```text
note: new signing key [ANY]android.key: keep it safe and secret, an update must be signed with the same key
shopping.apk
```

Copy `shopping.apk` to the phone and open it there. The phone asks whether it may install an application from this source. Keep the file `android.key`: without it you cannot publish an update of your application.

The browser or the phone needs Chrome or Edge 95, Safari 15.2 (iOS 15.2), Firefox 100 or newer. On an old phone the application itself says what to update: "Android System WebView" and Chrome in Google Play.

## 6. Start from something finished

Five templates are ready to be changed; each has rules in a separate file and a test for them:

| Command | What it is |
|---|---|
| `yumiscript init NAME --template ui` | a reading list for the browser |
| `yumiscript init NAME --template desktop` | notes for the computer |
| `yumiscript init NAME --template mobile` | habits for the phone |
| `yumiscript init NAME --template game2d` | a 2D game with levels of difficulty and sound |
| `yumiscript init NAME --template game3d` | a 3D game |

```sh
yumiscript init river --template game2d > /dev/null
cd river
yumiscript test
```

```text
...
1/1 passed
```

```sh window
yumiscript run
```

Dragging, the camera, a map, a voice and other things people take JavaScript for: [WITHOUT_JAVASCRIPT.md](WITHOUT_JAVASCRIPT.md).

All functions are listed in [STANDARD_LIBRARY.md](../STANDARD_LIBRARY.md), `std.ui` and `std.draw`.
