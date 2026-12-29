# Сайт или бот, который работает всегда (Linux)

Нужны сервер с Linux x86-64 и обычный пользователь на нём. YumiScript распакован на сервере: [QUICKSTART.md](QUICKSTART.md), шаг 1. Здесь мы выложим «заметки»; со своим проектом всё так же, начните с шага 2.

## 1. Постоянное место для YumiScript и проекта

Команда из открытого окна не переживёт перезагрузку, поэтому переименуйте распакованную папку в `~/yumiscript`. Из папки, где вы распаковали архив:

```sh
mv yumiscript-*/ ~/yumiscript
export PATH="$HOME/yumiscript:$PATH"
mkdir -p ~/work && cd ~/work
yumiscript init notes --template notes
```

## 2. Выложить

```sh
cd ~/work/notes
yumiscript test
yumiscript deploy --to ~/live/notes
```

```text
PASS /home/you/work/notes/tests/test_notes.yus
1/1 passed
Selected [ANY]. Restart the application to use it.
note: it is started with yumiscript run --release /home/you/live/notes
```

`deploy` копирует исходники и пакеты в новый снимок и выбирает его. Базы и ключей в снимке нет, их держат отдельно: у нас база будет в `~/data/notes`.

**Папки рядом с `src`.** Всегда едут с программой `migrations`, `public`, `static`, `templates` и `locales`. Остальное `deploy` не берёт и говорит об этом строкой `Not taken: …`: другие папки, внутри этих пяти `uploads`, `data`, `node_modules` и файлы больше 20 МБ. Нужно что-то из этого, добавьте в конец `yumiscript.toml` строку `[deploy]` и под ней `take = "fonts, public/film.mp4"`.

Базы (`.sqlite`, `.db`) и ключи (`.key`, `.pem`) не едут никогда, даже названные. О `tests`, `build` и скрытых папках `deploy` молчит.

## 3. Проверить руками

```sh
mkdir -p ~/data/notes
```

```sh server
cd ~/data/notes
YUMI_PORT=8123 YUMI_NOTES_DB=$HOME/data/notes/notes.sqlite ~/yumiscript/yumiscript run --release ~/live/notes
```

Во втором окне терминала:

```sh
curl -fsS http://127.0.0.1:8123/health; echo
```

```text
ok
```

Остановите программу: Ctrl+C.

<!-- test: stop -->

## 4. Запускать вместе с системой

За программой следит `systemd`: запускает после перезагрузки и поднимает, если она упала. Опишите ему, что делать, в файле `~/.config/systemd/user/notes.service`:

```sh
mkdir -p ~/.config/systemd/user
```

```ini file=~/.config/systemd/user/notes.service
[Unit]
Description=Notes

[Service]
WorkingDirectory=%h/data/notes
Environment=YUMI_PORT=8123
Environment=YUMI_NOTES_DB=%h/data/notes/notes.sqlite
ExecStart=%h/yumiscript/yumiscript run --release %h/live/notes
Restart=on-failure
RestartSec=2
UMask=0077

[Install]
WantedBy=default.target
```

`%h` это ваша домашняя папка. Теперь включите:

```sh systemd
systemctl --user daemon-reload
systemctl --user enable --now notes.service
curl -fsS --retry 10 --retry-connrefused http://127.0.0.1:8123/health; echo
```

```text
...
ok
```

И один раз скажите системе не останавливать ваши программы, когда вы выходите из SSH, и запускать их после перезагрузки (может понадобиться администратор):

```sh login
loginctl enable-linger
```

Что пишет программа: `journalctl --user -u notes.service -n 50`.

**Ключи** (`TELEGRAM_BOT_TOKEN` и другие) не пишите в этот файл. Положите их в `~/data/notes/keys.env`, по строке `ИМЯ=значение`, выполните `chmod 600 ~/data/notes/keys.env` и добавьте в `[Service]` строку `EnvironmentFile=%h/data/notes/keys.env`.

## 5. Обновить

Измените программу, проверьте и выложите снова. Для примера поменяем заголовок страницы:

```sh
cd ~/work/notes
sed -i 's/let heading = .*/let heading = "My notes"/' src/notes.yus
yumiscript test
yumiscript deploy --to ~/live/notes
```

И перезапустите. Пока программа запускается, `curl` может написать, что ответа ещё нет, и спросит снова:

```sh systemd
systemctl --user restart notes.service
curl -fsS --retry 10 --retry-connrefused http://127.0.0.1:8123/ | grep -o "<h1>My notes</h1>"
```

```text
...
<h1>My notes</h1>
```

## 6. Вернуть, как было

```sh
yumiscript rollback --to ~/live/notes
```

```sh systemd
systemctl --user restart notes.service
```

Возвращается программа, а не данные. Поэтому перед тем, как менять таблицы, сделайте копию базы. Программу останавливать не нужно, копия будет целой:

```sh
cd ~/data/notes
echo 'database.backup("notes.sqlite", "copy.sqlite")' > copy.yus
yumiscript run copy.yus
```

Файла `copy.sqlite` до этого быть не должно: старую копию YumiScript не затирает. Новая колонка сама появится в базе при запуске новой версии, строки останутся.

Вернуть данные из копии: остановите программу и выполните

```sh systemd
systemctl --user stop notes.service
cd ~/data/notes
echo 'database.restore("notes.sqlite", "copy.sqlite", replace = true)' > back.yus
yumiscript run back.yus
systemctl --user start notes.service
```

Не кладите копию на место командой `cp`: если программа упала, рядом лежит `notes.sqlite-wal`, и SQLite допишет из него в вашу копию то, что вы хотели отменить.

## 7. Открыть в интернет

Программа отвечает только своему компьютеру. Наружу её выпускают nginx с HTTPS или сам YumiScript (`web.https`): [учебник](docs/TUTORIAL_WEBAPP_RU.md), раздел 9. Несколько ядер: [WORKERS.md](WORKERS.md).

Если обработчики сайта подолгу считают сами, а сайт открыт всем, добавьте в программу `web.cpu_limit(app, 2)`: иначе один тяжёлый запрос держит остальных посетителей. По умолчанию предела нет.

Команды этой страницы выполняет проверка `tests/docs/test_clean_system.py` на чистом Linux. Службой там управляет настоящий `systemd --user` (версия 259): программа поднимается после падения и после нового запуска systemd. Не проверено: `loginctl`, `journalctl` и перезагрузка настоящего сервера.
