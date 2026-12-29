# Pictures: another size, words on a photograph, JPEG, PNG and WebP

One module, `std.image`, without other programs: a photograph of a visitor becomes small, loses what the camera wrote about the place, gets words and a sign, and is saved. In Russian: [PICTURES_RU.md](PICTURES_RU.md). It works in native programs only.

```yumiscript native expect="1200 630"
let photo = image.blank(4000, 3000, "#335577")
let card = photo.cover(1200, 630).round(24)
card.save("card.webp")
print(card.width, card.height)
```

`image.open("holiday.jpg")` opens a file. Every step gives a new picture, the old one stays as it is.

| Step | What it does |
|---|---|
| `p.fit(1200, 1200)` | the whole picture inside of a frame, a small one stays small |
| `p.cover(300, 300)` | fills the frame, what does not fit is cut off on both sides |
| `p.resize(800)`, `p.resize(800, 600)` | this width (the form stays), or exactly this size |
| `p.crop(x, y, width, height)` | a part |
| `p.turn(90)`, `p.mirror()` | clockwise; left becomes right |
| `p.round(20)`, `p.blur(12)` | round corners; out of focus |
| `p.over(sign, x, y, opacity = 0.5)` | another picture on top |
| `p.text(words, x, y, font, size = 40)` | words, see below |
| `p.save("a.webp", quality = 82)` | `.jpg`, `.png` or `.webp` by the name |
| `p.bytes("jpeg")` | the same as bytes, for the answer of a site or for an API |

`image.info(file)` says width, height and format without unpacking the picture. `image.blank(w, h, color)` is an empty one.

## The photograph of a visitor

```yumiscript check
let app = web.app()
web.limits(app, upload = 20000000, on_disk = true)
web.post(app, "/photo", fn(req) {
    try {
        let small = image.open(req["files"]["photo"]).fit(1600, 1600)
        return web.data(small.bytes("webp"), "image/webp")
    } catch problem { return web.text("This photograph cannot be read", 400) }
})
```

- Larger files and many visitors at once: `web.limits(app, upload = 50000000, on_disk = true)`. A file of more than 256 KB waits on the disk and not in memory: `file["path"]` in place of `file["data"]`. `image.open` and `web.save_upload` take it by themselves; what was not saved is deleted after the answer.
- `web.save_upload` looks at the end of the name and not at the content. The file is answered as the kind of that end with `nosniff`, so a page under the name `.png` does not open as a page. A `.html` or `.svg` of a visitor in `web.static` opens, but its scripts do not run.
- A photograph is turned the way the camera was held.
- What the camera wrote (the place, the time, its name) is not in the saved file.
- A file can say that it is enormous. More than 50 million pixels (25 in a file of a visitor; 50 in an ordinary JPEG of a telephone that is only made smaller, to a third of its sides or less) are refused before anything is unpacked; `image.open(file, most = 100)` sets another limit.
- A large photograph takes up to a second, and the other visitors wait. `image.beside(req["files"]["photo"], fn(photo) => image.open(photo).fit(1600, 1600).bytes("webp"))` does it in a process of its own, two at most at a time, and the memory goes back. Do not call `parallel.map` for it yourself: a hundred photographs at once take all the memory.
- A damaged file is an error that you can catch, never the end of the program. 120,000 damaged files were tried.
- A step works until it is done, and the server waits. For many large photographs take [`std.tasks` or several processes](../CONCURRENCY.md).

## Words

```yumiscript check
let font = image.font("fonts/Rubik.ttf")
let card = image.open("cake.jpg").cover(1200, 630)
card.text("Медовик", 60, 60, font, size = 96, color = "#ffffff").text("от 900 рублей", 60, 180, font, size = 48).save("card.jpg")
```

The font is a file of your project, `.ttf` or `.woff`. Fonts packed as WOFF2 and fonts with CFF outlines (`.otf`) are not read: take the same font as `.ttf`. `width = 600` lets a long line go on below, `align` is `"left"`, `"center"` or `"right"`. `font.width("words", 48)` says how wide a line will be. Arabic, Hindi and other scripts that join letters are not laid out, and there are no coloured emoji.

## What is read and written

| | Read | Written |
|---|---|---|
| JPEG | baseline and progressive, also CMYK | yes |
| PNG | all kinds, 16 bits become 8 | yes |
| WebP | with and without loss, opacity | with loss, opacity exactly |
| GIF | the first picture | no |
| HEIC (iPhone) | with `ffmpeg` on the server | no |

HEIC holds a picture as a film does, and YumiScript leaves that to `ffmpeg` (`sudo apt install ffmpeg`). Without it `image.open` says so. It was tried with a file made here in the way an iPhone makes it, not with a photograph of an iPhone. Whether Safari turns a photograph into JPEG by itself when a field accepts only `image/jpeg` was **not checked**.

## How fast

A photograph of 4000 x 3000 pixels to 1200 x 900, opened and made smaller: 0.24 s and 75 MiB of memory. Pillow 13 (Python with libraries in C) took 0.13 s with `thumbnail` on the same computer. Saving that small picture: JPEG 0.03 s (Pillow 0.005), WebP 0.22 s (0.11), PNG 0.23 s (0.14). The size of WebP files is that of `libwebp` at the same quality, within a few percent, on the pictures of the test.
