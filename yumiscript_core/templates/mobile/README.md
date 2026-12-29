# A phone application in YumiScript

## Quick start (5 lines)

1. `yumiscript init habits --template mobile`, then `cd habits`.
2. `yumiscript test` checks the rules; it must end with `1/1 passed`.
3. `yumiscript run` shows the application in a window; make it narrow like a phone.
4. `yumiscript build --android -o habits.apk --id=com.example.habits --name=Habits` writes the package.
5. Send `habits.apk` to an Android phone and open it there.

Daily habits with the last seven days and a row of days that should not break.

Choose an `--id` of your own. The first build makes the signing key `android.key`. Keep it safe and secret: an update must be signed with the same key. A picture `assets/icon.png` next to `src/main.yus` becomes the icon.
The same program as a web page: `yumiscript build --web -o habits.html`.
