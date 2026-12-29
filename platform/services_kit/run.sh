#!/bin/sh
# The kit of the services on a Mac.  Start it in a Terminal with:   sh run.sh
# It installs nothing and asks for no password of the Mac.  All that it writes is in this folder: `work`, removed at the end, and services-result.txt, one line without any key.
# The program is bin/services, its source services.yus.  Keys are typed into that program; this script never sees one.
# (KIT_MODEL=1 lets the project test it on Linux with imitators of the services.)
LC_ALL=C; export LC_ALL
unset HISTFILE
kit=$(cd "$(dirname "$0")" && pwd) || exit 1
if [ "${KIT_MODEL:-}" != 1 ]; then
    if [ "$(uname -s)" != Darwin ]; then echo "Эта проверка запускается только на Mac."; exit 2; fi
    if [ "$(uname -m)" != arm64 ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" != 1 ]; then echo "Нужен Mac с процессором Apple (M1 или новее)."; exit 2; fi
    if [ ! -t 0 ] || [ ! -t 1 ]; then echo "Запустите набор в программе «Терминал»: ему нужно задать вам вопросы."; exit 2; fi
fi
for one in bin/services helpers/yhp-tls film.mp4 voice.ogg KIT_ID; do
    [ -f "$kit/$one" ] || { echo "Набор распакован не полностью. Удалите из «Загрузок» папку yumiscript-services-kit и файл yumiscript-services-kit.zip, скачайте его ещё раз и вставьте ту же строку."; exit 1; }
done
work=$kit/work
rm -rf "$work"
( umask 077; mkdir -p "$work/tmp" "$work/home" ) || { echo "В папку $kit нельзя писать. Распакуйте набор в папку «Загрузки»."; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
clean() {
    [ ! -t 0 ] || stty echo 2>/dev/null       # the program hides what is typed; if it was stopped just then, the Terminal must show letters again
    rm -rf "$work"
}
trap 'printf "\n\nПроверка остановлена. Ключи нигде не остались. Чтобы начать заново, вставьте ту же строку ещё раз.\n"; clean; exit 130' INT TERM HUP
if have caffeinate; then caffeinate -i -w $$ >/dev/null 2>&1 & fi

# a private copy without the mark "downloaded from the internet"
for d in bin helpers; do cp -R "$kit/$d" "$work/"; done
have xattr && xattr -dr com.apple.quarantine "$work" 2>/dev/null
chmod +x "$work"/bin/* "$work"/helpers/* 2>/dev/null

# https:// needs OpenSSL 3, and macOS has LibreSSL.  The openssl of the archive of YumiScript and its roots of trust lie beside yhp-tls, which finds them by itself: nothing of this Mac takes their place
unset YUMI_OPENSSL SSL_CERT_FILE SSL_CERT_DIR OPENSSL_CONF
ssl=$work/helpers/openssl
if [ "${KIT_MODEL:-}" = 1 ]; then ssl=${KIT_OPENSSL:-none}; YUMI_OPENSSL=$ssl; export YUMI_OPENSSL; fi
case $(OPENSSL_CONF=/dev/null "$ssl" version 2>/dev/null) in
    "OpenSSL 3."*) ;;
    *)  echo "На этом Mac не запустилась программа для защищённого соединения из этого набора."
        echo "Ключи не понадобились. Пришлите эту строку:  YUMISCRIPT SERVICES $(cat "$kit/KIT_ID") | openssl не запустился, macOS $(sw_vers -productVersion 2>/dev/null)"
        clean; exit 1 ;;
esac

echo "Проверка YumiScript с настоящими сервисами. Ничего не устанавливается."
echo "Ключи вы вводите только здесь. Они не записываются на диск, не попадают в итог и пропадут, когда проверка закончится."
echo "Остановить в любой момент: Ctrl+C."
HOME=$work/home TMPDIR=$work/tmp YUMI_HELPER_DIR=$work/helpers KIT_FILES=$kit KIT_LINE=$work/line.txt
export HOME TMPDIR YUMI_HELPER_DIR KIT_FILES KIT_LINE
cd "$work" || exit 1
# what the program writes for its author goes nowhere: it could hold a name
"$work/bin/services" 2>/dev/null
code=$?

if have sw_vers; then system="macOS $(sw_vers -productVersion), $(sysctl -n hw.model 2>/dev/null)"; else system=$(uname -s); fi
line=$(cat "$work/line.txt" 2>/dev/null)
[ "$code" = 0 ] || line="${line:-нет итога} | программа остановилась, код $code"
result=$kit/services-result.txt
printf '%s\n' "YUMISCRIPT SERVICES $(cat "$kit/KIT_ID") | $system | $line" >"$result"
cd "$kit" || exit 1
clean
echo ""
echo "Готово. Пришлите эту строку, ключей и имён в ней нет:"
echo ""
cat "$result"
echo ""
if [ "${KIT_MODEL:-}" != 1 ] && have pbcopy && LC_ALL=en_US.UTF-8 pbcopy <"$result"; then echo "Она уже скопирована: откройте чат и нажмите Cmd+V."; echo ""; fi
echo "Осталось убрать за собой:"
echo "  1. Удалите тестового бота: @BotFather, команда /deletebot. Его ключ сразу перестанет работать."
echo "  2. Если вводили ключ ИИ или Google, удалите его в кабинете сервиса, если он был только для проверки."
echo "  3. Папку yumiscript-services-kit можно удалить."
