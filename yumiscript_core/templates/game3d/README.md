# Sky Roller, a 3D game in YumiScript

## Quick start (5 lines)

1. `yumiscript init roller --template game3d`, then `cd roller`.
2. `yumiscript test` plays whole runs without a window; it must end with `1/1 passed`.
3. `yumiscript run` opens the game: Left and Right change the place, Space jumps.
4. `yumiscript build --web -o roller.html` writes it for a browser.
5. `yumiscript build --android -o roller.apk --id=com.example.roller` writes it for a phone.

Roll a ball over tiles in the sky, jump over gaps, collect gems, reach the gate.

- `src/rules.yus`: the way, the ball, the rules. `ROWS` is the length of the way.
- `src/main.yus`: what is seen and heard: boxes, balls, a camera, a light and fog.
- Escape, another tab or a locked phone: a pause. The ♪ button turns the sound off and on, and that is remembered.
- The picture is as sharp as the screen; on a slow phone it is drawn with fewer points by itself, so that it stays smooth.
