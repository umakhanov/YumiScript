#!/usr/bin/env python3
"""Build the iPhone kit: one zip for a Mac that shows the 2D game, the 3D game and an application to an iPhone in the same Wi-Fi (kits/phone).

    YUMISCRIPT=<yumiscript with its tools> YUMIC=<compiler of this tree> python3 platform/make_phone_kit.py OUTPUT_DIRECTORY

The three programs are the templates game2d, game3d and mobile with one line changed: `ui.run` gets the frame counter of kits/phone/measure.yus.  Development tool (not shipped)."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "kits" / "phone"
PAGES = {"game2d": ("game2d", "2D"), "game3d": ("game3d", "3D"), "app": ("mobile", "приложение")}
# the templates speak English; who tries them on a phone or a Mac may not
RUSSIAN = {
    "game2d": [('"Harbour"', '"Пристань"'), ('"Safe in the harbour!"', '"Вы доплыли!"'), ('"You brought ${game.score} lanterns."', '"Собрано фонарей: ${game.score}."'), ('"Sail again"', '"Плыть ещё раз"'),
               ('"The boat is wet through"', '"Лодка промокла"'), ('"You had ${game.score} lanterns. The best trip had $best."', '"Собрано фонарей: ${game.score}. Лучший раз: $best."'), ('"Try again"', '"Ещё раз"'),
               ('"Pause"', '"Пауза"'), ('"The river waits for you."', '"Река подождёт."'), ('"Go on"', '"Дальше"'), ('"Night River"', '"Ночная река"'),
               ('"← →  or your finger: steer the boat"', '"Ведите лодку пальцем или стрелками ← →"'), ('"Lanterns are points, rocks and logs cost a ♥"', '"Фонари это очки, камень или бревно отнимает ♥"'),
               ('"The harbour is one minute away"', '"До пристани одна минута"'), ('"Set sail"', '"Поплыли"'), ('"Lanterns "', '"Фонари "'), ('"Best "', '"Лучший "'), ('"Sound off"', '"Выключить звук"'), ('"Sound on"', '"Включить звук"')],
    "game3d": [('"Through the gate!"', '"Вы прошли ворота!"'), ('"You collected ${game.gems} of ${game.all} gems."', '"Собрано камней: ${game.gems} из ${game.all}."'), ('"Roll again"', '"Катиться ещё раз"'),
               ('"Down into the clouds"', '"Шар упал в облака"'), ('"You had ${game.gems} gems. The best run had $best."', '"Собрано камней: ${game.gems}. Лучший раз: $best."'), ('"Try again"', '"Ещё раз"'),
               ('"Pause"', '"Пауза"'), ('"The ball waits for you."', '"Шар подождёт."'), ('"Go on"', '"Дальше"'), ('"Sky Roller"', '"Шар в небе"'),
               ('"← →  or a touch at the left or right: change the place"', '"Коснитесь слева или справа (или ← →): сменить дорожку"'), ('"Space or a touch in the middle: jump"', '"Коснитесь в середине (или пробел): прыжок"'),
               ('"Green gems are points, the gate is the end"', '"Зелёные камни это очки, жёлтые ворота это конец"'), ('"Start"', '"Начать"'), ('"Gems "', '"Камни "'), ('"Best "', '"Лучший "'), ('"Sound off"', '"Выключить звук"'), ('"Sound on"', '"Включить звук"')],
    "mobile": [('"Drink water", "Walk 20 minutes", "Read ten pages", "Stretch", "Call a friend"', '"Пить воду", "Гулять 20 минут", "Читать десять страниц", "Размяться", "Позвонить другу"'),
               ('"Everything done today. Well done!"', '"На сегодня всё сделано. Отлично!"'), ('", not done"', '", не сделано"'), ('", done"', '", сделано"'), ('"Begin today"', '"Начните сегодня"'), ('"1 day"', '"1 день"'),
               ('str(days) + " days in a row"', '"Дней подряд: " + str(days)'), ('"Remove"', '"Убрать"'), ('str(ready) + " of " + str(len(habits)) + " done"', '"Сделано " + str(ready) + " из " + str(len(habits))'),
               ('"No habits yet. Begin with one small thing."', '"Привычек пока нет. Начните с одной маленькой."'), ('"Add a habit"', '"Добавить привычку"'), ('"A new habit"', '"Новая привычка"'),
               ('"What do you want to do every day?"', '"Что вы хотите делать каждый день?"'), ('"Add"', '"Добавить"'), ('"Or take one of these:"', '"Или выберите готовую:"'), ('"Back"', '"Назад"'),
               ('"Remove this habit?"', '"Убрать эту привычку?"'), ('"Its days are forgotten too."', '"Её дни тоже забудутся."'), ('"Keep it"', '"Оставить"'), ('"Habits"', '"Привычки"')]}
RUN = re.compile(r'(?m)^ui\.run\((".*?"), view, THEME(, frame)?, (language = )?"en"\)$')


def sh(*argv, **kw):
    done = subprocess.run([str(a) for a in argv], capture_output=True, text=True, **kw)
    if done.returncode:
        sys.exit("failed: %s\n%s" % (" ".join(map(str, argv)), (done.stdout + done.stderr)[-2000:]))
    return done.stdout


def programs(yumiscript, out, *options, suffix=""):
    """the three programs with the frame counter, built with OPTIONS"""
    for page, (template, what) in PAGES.items():
        with tempfile.TemporaryDirectory(prefix="phone_") as work:
            source = Path(work) / "src"
            shutil.copytree(ROOT / "yumiscript_core" / "templates" / template / "src", source)
            shutil.copy(KIT / "measure.yus", source)
            main = source / "main.yus"
            text = main.read_text(encoding="utf-8")
            changed, count = RUN.subn(lambda m: f'ui.run({m[1]}, measure.below(view), THEME, measure.counted("{what}"{m[2] or ""}), "ru")', text)
            if count != 1:
                sys.exit(f"{template}: its call of ui.run has another form, change RUN in {__file__}")
            for english, russian in RUSSIAN[template]:
                if english not in changed:
                    sys.exit(f"{template}: no text {english} any more, change RUSSIAN in {__file__}")
                changed = changed.replace(english, russian)
            main.write_text('import "measure.yus" as measure\n' + changed, encoding="utf-8")
            sh(*yumiscript, "build", main, *options, "-o", out / (page + suffix))


def main():
    out = Path(sys.argv[1])
    yumiscript, yumic = [os.environ["YUMISCRIPT"]], os.environ["YUMIC"]
    kit = out / "yumiscript-iphone-kit"
    shutil.rmtree(kit, ignore_errors=True)
    (kit / "bin").mkdir(parents=True)
    (kit / "pages").mkdir()
    programs(yumiscript, kit / "pages", "--web", suffix=".html")
    sh(yumic, "build", KIT / "serve.yus", "-o", kit / "bin" / "serve", "--profile=v3", "--target=aarch64-macos")
    with tempfile.TemporaryDirectory() as work:
        sh(yumic, "build", KIT / "serve.yus", "-o", Path(work) / "serve", "--profile=v3")
        (kit / "pages" / "index.html").write_text(sh(Path(work) / "serve", "list"), encoding="utf-8")
    shutil.copy(KIT / "START.command", kit)
    shutil.copy(KIT / "server.pl", kit)
    archive = out / "yumiscript-iphone-kit.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(kit.rglob("*")):
            if f.is_file():
                info = zipfile.ZipInfo(str(f.relative_to(out)), (2026, 1, 1, 0, 0, 0))
                info.external_attr = (0o100755 if f.name in ("serve", "START.command") else 0o100644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, f.read_bytes())
    print("%s  %d bytes  sha256 %s" % (archive, archive.stat().st_size, hashlib.sha256(archive.read_bytes()).hexdigest()))


if __name__ == "__main__":
    main()
