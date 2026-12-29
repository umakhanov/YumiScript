# A web application in YumiScript

## Quick start (5 lines)

1. `yumiscript init books --template ui`, then `cd books`.
2. `yumiscript test` checks the rules of the list; it must end with `1/1 passed`.
3. `yumiscript run` opens the application in a window. Close the window to end it.
4. `yumiscript build --web -o books.html` writes the page as one file.
5. Open `books.html` in a browser or put it on any web server. No database and no variables are needed.

One page with everything inside: no HTML, CSS or JavaScript to write.

- `src/main.yus`: what is on the page. `view()` is called again after every press and shows what has changed.
- `src/books.yus`: the list itself, without a page, so it can be tested.
- Pictures go into a directory `assets` next to `src/main.yus`: `ui.picture("assets/cat.png", "A cat")`.
