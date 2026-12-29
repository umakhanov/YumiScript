# bricks: игра с уровнями / a game with levels

[Русский](#русский) | [English](#english)

## Русский

Мяч, ракетка и стена из кирпичей: три уровня, прочные кирпичи, очки, три жизни, звук. Лучший счёт и начатый уровень помнятся. Одна программа работает в браузере, в окне и на Android. Три файла, около 170 строк.

```sh
yumiscript run                                              # окно на этом компьютере
yumiscript build src/main.yus --web -o bricks.html         # один файл для браузера
yumiscript build src/main.yus --android -o bricks.apk --id=com.example.bricks --name=Bricks
yumiscript test
```

| Файл | Что в нём |
|---|---|
| `src/levels.yus` | стены буквами: новый уровень это ещё один текст |
| `src/rules.yus` | мяч, удары, очки; ничего не рисует, поэтому проверяется без окна |
| `src/main.yus` | меню, клавиши и палец, рисунок |

Проверка: `tests/apps/test_ref_programs.py` играет пальцем в Chromium размером с телефон. Пакет для Android собран, **на телефоне НЕ ПРОВЕРЕН**.

## English

A ball, a paddle and a wall: three levels, bricks that take one, two or three hits, points, three lives, sounds. The best result and the level you have reached are kept. One program for the browser, a window and Android. Three files, about 170 lines; the commands are above.

A level is a text in `src/levels.yus`. The rules in `src/rules.yus` draw nothing, so their tests need no window. `tests/apps/test_ref_programs.py` plays it with a finger in Chromium with the size of a phone. The package for Android was built and **NOT tried on a phone**.
