# Night River, a 2D game in YumiScript

## Quick start (5 lines)

1. `yumiscript init river --template game2d`, then `cd river`.
2. `yumiscript test` plays a whole trip without a window; it must end with `1/1 passed`.
3. `yumiscript run` opens the game: arrow keys, or hold the mouse where the boat shall go.
4. `yumiscript build --web -o river.html` writes it for a browser.
5. `yumiscript build --android -o river.apk --id=com.example.river` writes it for a phone.

Steer a paper boat past rocks and logs, collect lanterns, reach the harbour.

- `src/rules.yus`: the rules. Change `GOAL`, `LANES` or the speed and play again.
- `src/main.yus`: pictures, sound, keys. The boat, the rock and the log are drawn as rows of letters.
- Escape, another tab or a locked phone: a pause. The ♪ button turns the sound off and on, and that is remembered.
- The picture is as sharp as the screen; on a slow phone it is drawn with fewer points by itself, so that it stays smooth.
