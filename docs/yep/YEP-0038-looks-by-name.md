# YEP-0038: the look of a part by name / Вид части по имени

**Status:** Draft · **Author:** YumiScript project · **Created:** 2026-12-30

## Summary
```yumiscript native
let p = card(padding = 24, radius = 18, hover = {"background": "#f0f4ff"}) {
    title("Tea", size = 32)
    text("A cup for the evening", color = "#667085")
}
print("font-size:32px" in ui.html("Tea", p))
```

## Motivation
The look was a map: `ui.card([...], style = {"padding": 24, "radius": 18})`. Quotes around every word, a colon in place of `=`, braces that mean something else than the braces of the parts. The words are the same ones, now written like
every other argument.

## Specification
* In a call of a part of `std.ui` every word of a look (`padding`, `color`, `size`, `hover`, `phone`, …, the list is in `selfhost/partnames.yus`) may be given by name. It goes into `style`.
* **What moves a part is a word too**: `card(appear = "up", tilt = 8, hover = "lift") { ... }` is `ui.hover(ui.tilt(ui.appear(ui.card(...), "up"), 8), "lift")`, which had to be read from the inside. These are the functions of
  `std.ui` that take a part first: `appear`, `tilt`, `glow`, `parallax`, `write`, `flow`, `magnet`, `zoom`, `on_scroll`, `animate`, `shared`, `mark` and others. `true` takes them as they are, `reveal = true`; a map gives several of their
  parameters, `appear = {"kind": "up", "delay": 0.2}`. `hover` with a map is a look and with a text a movement.
* A parameter that the part has itself is stronger: `width` of `ui.carousel` is the width of its cards.
* `style = {...}` stays, for a look that is kept under a name and used in several places. When both are given, the word by name wins: `card(style = calm, padding = 8)`.
* `hover`, `focus`, `phone`, `tablet`, `wide`, `dark` and the others that count only sometimes take a map, as before.
* A word that is not known is an error at its place, with the nearest known one.

## Compatibility
Such a word was an error, `unknown argument padding`.

## Rejected
A chain behind the part, `card { ... }.padding(24)`: what the reader wants to know first stands last. Classes with short names, as in Tailwind: a second language inside of texts, where a mistake is no error.

## Tests
`tests/test_parts.py`: the same HTML as with the map.
