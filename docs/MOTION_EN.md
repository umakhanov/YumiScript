# Movement on a page

An effect takes a part of the page and gives it back. So effects stand in each other: `ui.hover(ui.appear(card), "lift")`. The same works on a page of a server (`ui.html`), in a program in the browser, in a window and on Android. There is no JavaScript or CSS to write.

A page to begin with: `yumiscript init mypage --template landing`. A large example: [examples/reference_apps/landing](../examples/reference_apps/landing/README.md).

## Effects

**Coming into sight**

```yumiscript native
ui.appear(ui.card { text("Hello") }, "blur", delay = 0.2)
```

Kinds: `up`, `down`, `left`, `right`, `zoom`, `blur`, `fade`, `flip`. `again = true`: every time.

**A list, one after another**

```yumiscript native
ui.appear(ui.grid {
    text("one")
    text("two")
    text("three")
}, stagger = 0.1)
```

`stagger` is the pause between two parts, in seconds.

**Under the mouse and the finger**

```yumiscript native
ui.hover(ui.link("Buy", "/buy"), "shine")
```

Kinds: `lift`, `grow`, `press`, `shine`.

**Leaning towards the mouse**

```yumiscript native
ui.tilt(ui.card { text("Card") }, 8)
```

The number is in degrees.

**A light under the mouse**

```yumiscript native
ui.glow(ui.card { text("Card") }, "#7aa2ff")
```

**A movement of your own**

```yumiscript native
ui.animate(ui.icon("M5 12l4 4L19 7"), [{"scale": 1}, {"scale": 1.2}], seconds = 2, repeat = true, back = true)
```

A step is a style. `ease`: `smooth`, `linear`, `in`, `out`, `in_out`, `spring`, `steps`. `repeat = true`: for ever; `back`: there and back.

**Steps at places of your own**

```yumiscript native
ui.animate(ui.text("Jump"), {0: {"move": [0, 0]}, 40: {"move": [0, -30]}, 100: {"move": [0, 0]}}, ease = "spring")
```

The numbers are percents of the time.

**Tied to the scroll position**

```yumiscript native
ui.on_scroll(ui.heading("Read me"), [{"opacity": 0.1}, {"opacity": 1}, {"opacity": 0.1}])
```

The first style at the lower edge of the screen, the last one at the upper edge.

**Slower than the page**

```yumiscript native
ui.parallax(ui.picture("/files/hill.jpg", "A hill"), 0.3)
```

A negative number is faster than the page.

**How far one has read**

```yumiscript native
ui.reading_bar()
```

**The page stands still**

```yumiscript native
ui.pinned(screens = 3) {
    on_scroll(ui.title("Big"), [{"scale": 0.4}, {"scale": 1.5}])
}
```

For three screens of scrolling. `on_scroll` inside follows that time.

**Scenes one after another**

```yumiscript native
ui.scenes {
    title("Morning")
    title("Day")
    title("Night")
}
```

**A text piece by piece**

```yumiscript native
ui.write(ui.title("Made with light"), "words")
```

`words`, `letters` or `typing`. A screen reader gets the whole text.

**Colours in the letters**

```yumiscript native
ui.flow(ui.title("Aurora"), ["#7dffd0", "#7aa2ff", "#d58bff"])
```

**A number that runs up**

```yumiscript native
ui.count_up(12500, after = "+")
```

`digits`: after the point; `split`: between the thousands.

**A running row**

```yumiscript native
ui.marquee(seconds = 30) { ["Fast", "Quiet", "Light"].map(fn(word) => span(word)) }
```

It stands still under the mouse.

**A row that is turned**

```yumiscript native
ui.carousel(label = "Reviews", seconds = 5) {
    card { text("One") }
    card { text("Two") }
}
```

Without `seconds` it moves by hand only.

**A living background**

```yumiscript native
ui.over(ui.backdrop("silk", ["#13d39a", "#4a62ff"])) { title("On light") }
```

Kinds: `aurora`, `silk`, `orb`, `stars`, `particles`, `grid`, `grain`. `ui.over` puts parts in front of any background: a picture, a film, a 3D scene.

**Glass**

```yumiscript native
ui.glass(ui.card { text("Clear") })
```

`ui.glass(item, tint = "#0b0f17", cover = 0.95)`: dark glass for a bar over a text.

**A picture that comes nearer**

```yumiscript native
ui.zoom(ui.picture("/files/hill.jpg", "A hill", aspect = "16 / 9", fit = "cover"))
```

`fit` cuts the picture to its frame.

**A film**

```yumiscript native
ui.video("/files/sea.mp4", "The sea")
```

Without sound it plays by itself; `sound = true` gives buttons. MP4 plays in every browser. `web.static` gives out files up to 16 MB.

**A program in the page**

```yumiscript native
ui.embed("/lamp", "A lamp in 3D", height = 400)
```

On the server: `web.program(app, "/lamp", "lamp.yus", {"inside": true})`. This is how a 3D scene of `std.draw` comes into a page.

**A picture that opens large**

```yumiscript native
ui.lightbox(ui.picture("/small.jpg", "The sea"), name = "sea", label = "The sea") {
    picture("/large.jpg", "The sea")
}
```

Arrows and a swipe go to the next one, Escape closes. Every window has its own name.

**Before and after**

```yumiscript native
ui.compare(ui.picture("/before.jpg", "Before"), ui.picture("/after.jpg", "After"), "How much of the first is seen")
```

**Pictures of different heights, without holes**

```yumiscript native
ui.masonry(width = 260, gap = 12) {
    picture("/a.jpg", "One")
    picture("/b.jpg", "Two")
}
```

**Words over a picture, under the mouse**

```yumiscript native
ui.column(position = "relative") {
    picture("/a.jpg", "One")
    reveal(ui.text("One"))
}
```

**A light of your own**

```yumiscript native
ui.over(ui.paint([["fog", "#ff8f6b", {"size": 1.4, "speed": 0.5}], ["rays", "#ffd9a0", {"amount": 0.6}]])) {
    title("Morning")
}
```

Layers: `fog`, `waves`, `rays`, `rings`, `lights`, `dots`. The graphics card adds them up for every point.

**A picture that bends under the mouse**

```yumiscript native
ui.bend(ui.picture("/sea.jpg", "The sea"), 1)
```

A phone shows it as it is.

**One shape flows into another**

```yumiscript native
ui.morph(
    ["M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z", "M4 4h16v16H4z", "M12 3l9 18H3z"],
    6,
    "#ffb86b",
    width = 200,
    height = 200
)
```

**A menu for the keyboard**

```yumiscript native
ui.commands([["New chat", "/chat"], ["Prices", "/prices", "what it costs"]], "Where to?")
```

Ctrl+K opens it, or `ui.popup_button("Search", "commands")`.

**While something is on its way**

```yumiscript native
ui.skeleton(3)
```

**A sound as bars**

```yumiscript native
ui.wave([0.2, 0.7, 1, 0.5, 0.3], share = 0.4, color = "#7aa2ff")
```

## Styles

**Gradient**

```yumiscript native
ui.card(background = ui.gradient(["#7aa2ff", ["#ff7ad9", 80]], 135)) { }
```

**Letters with a gradient**

```yumiscript native
ui.title("Dawn", fill = ui.gradient(["#4aa8ff", "#ffc9a3"], 90))
```

**A size that fits every screen**

```yumiscript native
ui.title("Large", size = ui.fluid(40, 120))
```

**Phone, tablet, computer**

```yumiscript native
ui.grid(columns = [2, 1], tablet = {"columns": [1]}, phone = {"gap": 8}, desktop = {"gap": 40}) {
    text("a")
}
```

**Mouse, finger, keyboard**

```yumiscript native
ui.link("Go", "/", hover = {"color": "#7aa2ff"}, active = {"scale": 0.97}, focus = {"outline": "2px solid"})
```

**A grid with names**

```yumiscript native
ui.grid(areas = ["menu page"], columns = [1, 3]) {
    text("menu", area = "menu")
    text("page", area = "page")
}
```

**Fading out**

```yumiscript native
ui.picture("/files/hill.jpg", "A hill", mask = ui.fade_out("bottom"))
```

**Mixing with what is behind**

```yumiscript native
ui.title("Light", blend = "screen")
```

**A font of your own**

```yumiscript native
ui.title("Mine", font = ui.font("Mine", "/files/mine.woff2"))
```

**Other look for less movement**

```yumiscript native
ui.card(rotate = 4, still = {"rotate": 0}) { }
```

## From page to page

`ui.html("Title", page, {"page_change": "fade"})` on a server, `ui.page_change("fade")` in a program. There are `fade`, `slide` and `zoom`. A browser that cannot do it (it needs Chrome 126 or Safari 18.2, in a program Chrome 111 or Safari 18) changes the page at once.

## What happens by itself

- A person who asked the system for less movement sees the page without it.
- Without JavaScript and on paper everything is visible.
- Living backgrounds are drawn only while they are on the screen, and with fewer pixels on a slow phone.
- Values of styles are checked before the page exists: a text of a visitor does not get into a style.
- A page without effects gets no line of script.
- On an old phone (Chrome before 104, Safari before 14.1) parts still appear, but without moving.
