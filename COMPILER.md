# Сборка программы

```sh
yumiscript build shop.yus -o shop                              # программа для этой системы, один файл
yumiscript build shop.yus --target=aarch64-linux -o shop-arm   # для другой: x86_64-linux, aarch64-linux, x86_64-windows, aarch64-macos
yumiscript build game.yus --web -o game.html                   # одна страница для браузера
yumiscript build water.yus --android -o water.apk              # пакет для Android
yumiscript compile hello.yus -o hello.ybc                      # байткод для yumiscript run
```

- Компилятор написан на YumiScript и пишет машинный код сам: GCC, Clang, Python и Rust не нужны. Программа для Linux ни от чего в системе не зависит.
- SQLite, `https://` и HTTPS-сервер работают через программы-помощники из архива (`yhp-sqlite-lib`, `yhp-sqlite`, `yhp-tls`, `yhp-tlsd`). Базе нужна библиотека SQLite из системы, а где её нет, программа `sqlite3`; для `https://` нужна программа `openssl`: в архивах для Mac и Windows она лежит рядом с помощниками, на Linux берётся из системы. Если вы переносите программу на другой компьютер, положите папку `helpers` рядом с ней или назовите её в `YUMI_HELPER_DIR`. На Mac и на Windows `yumiscript build` сам кладёт эту папку рядом с программой, которой она нужна.
- Где это проверено: [PLATFORMS](docs/PLATFORMS.md). Устройство: [BUILD_ON_YUMISCRIPT](docs/BUILD_ON_YUMISCRIPT.md).
