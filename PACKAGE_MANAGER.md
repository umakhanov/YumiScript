# Пакеты

Пакет это папка с кодом, которым пользуются несколько программ. Здесь мы сделаем пакет `greet` и программу, которая им пользуется. YumiScript уже распакован: [QUICKSTART.md](QUICKSTART.md), шаг 1.

## Свой пакет

```sh
mkdir -p ~/work && cd ~/work
yumiscript init greet
```

Пакетом другие пользуются через его главный файл, `greet/src/main.yus`. Напишите в нём:

```yumiscript file=greet/src/main.yus check
fn hello(name) { return "Hello, " + name + "!" }
```

## Взять пакет в программу

```sh
yumiscript init app
cd app
yumiscript add greet --path ../greet
```

Имя после `pkg.` это имя пакета. `src/main.yus`:

```yumiscript file=src/main.yus fragment
import pkg.greet as greet
print(greet.hello("Ann"))
```

```sh
yumiscript install
yumiscript run
```

```text
1 packages locked
note: this program cannot be built yet (the import of a package at 1:1), so it runs slowly, step by step
Hello, Ann!
```

Строка `note:` предупреждает: программу с пакетом YumiScript пока выполняет шаг за шагом, `yumiscript build` её не собирает.

- `yumiscript.toml` хранит список пакетов, `yumiscript.lock` точные версии и суммы SHA-256. Оба файла держите вместе с программой.
- Пакет изменился: `yumiscript update`. Больше не нужен: `yumiscript remove greet`. `yumiscript clean` очищает скачанное.

## Отдать пакет другим

Общего хранилища пакетов в сети пока нет. Вместо него служит папка, общая для всех, или свой адрес `https://`:

```sh
cd ~/work/greet
yumiscript publish --registry ~/work/packages
cd ~/work
yumiscript init other
cd other
yumiscript add greet 0.1.0 --registry ~/work/packages
```

Версию пакета меняют в его `yumiscript.toml`. Вместо точной версии можно написать `^0.1.0` (совместимые новее) или `*`.

## Подписи

Подпись доказывает, что пакет сделал тот, кому вы доверяете. Пакет из сети (`https://`) без подписи `add`, `install` и `update` не возьмут; из папки можно. Нужна программа `openssl`.

Кто публикует, один раз делает пару ключей и подписывает каждую версию:

```sh
cd ~/work/greet
yumiscript-ypm keygen private.key public.key
YUMI_YPM_SIGN_KEY=private.key yumiscript publish --registry ~/work/signed
```

Закрытый ключ `private.key` никому не давайте. Команда `keygen` печатает отпечаток ключа. Кто берёт пакеты, записывает в файл отпечаток и открытый ключ, по строке на каждого, кому верит:

```sh
cd ~/work
echo "$(yumiscript-ypm fingerprint greet/public.key) $(cat greet/public.key)" > trusted.txt
export YUMI_YPM_TRUSTED_KEYS=~/work/trusted.txt
yumiscript init careful
cd careful
yumiscript add greet 0.1.0 --registry ~/work/signed
```

С этой переменной подпись нужна каждому пакету, и из папки тоже. Чей ключ подошёл, запоминает `yumiscript.lock`. Взять неподписанный пакет из сети можно только явно: `YUMI_YPM_ALLOW_UNSIGNED=1`.

Подробности: [BUILD_ON_YUMISCRIPT.md](docs/BUILD_ON_YUMISCRIPT.md), «Round 22».
