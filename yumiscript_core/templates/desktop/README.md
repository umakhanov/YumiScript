# A desktop application in YumiScript

## Quick start (5 lines)

1. `yumiscript init notes --template desktop`, then `cd notes`.
2. `yumiscript test` checks the rules; it must end with `1/1 passed`.
3. `yumiscript run` opens the window. Close the window to end the program.
4. `yumiscript build --desktop -o notes` writes one program that needs no YumiScript on the other computer.
5. `./notes` starts it; add `--target=x86_64-windows -o notes.exe` to line 4 for a Windows computer.

Notes with a window, search, a dark look and a file to export. Everything is kept by itself.

On Linux the window needs WebKitGTK 4.1 (`libwebkit2gtk-4.1-0`) or a Chromium browser. The notes are kept in `~/.local/share/main/kept.json` with `yumiscript run`, in `~/.local/share/NAME/kept.json`
for a built program NAME.
