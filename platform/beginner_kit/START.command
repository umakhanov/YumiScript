#!/bin/sh
# Пять маленьких задач на YumiScript.  Ничего не устанавливается и никуда не отправляется.   Mac: sh START.command     Linux: sh START.sh
kit=$(cd "$(dirname "$0")" && pwd) || exit 1
cd "$kit" || exit 1
PATH=$kit/yumiscript:$PATH; KIT_VERSION=$(cat VERSION); export PATH KIT_VERSION
if [ "$(uname -s)" = Darwin ]; then
    if [ "$(uname -m)" != arm64 ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" != 1 ]; then echo "Нужен Mac с процессором Apple (M1 или новее)."; exit 2; fi
    xattr -dr com.apple.quarantine "$kit" 2>/dev/null
    KIT_OPEN="open -e"; KIT_COPY=pbcopy; export KIT_OPEN KIT_COPY
    # without the tools of Xcode /usr/bin/python3 only offers to install them
    if xcode-select -p >/dev/null 2>&1; then KIT_PYTHON=$(command -v python3); fi
    show=open
else KIT_PYTHON=$(command -v python3); show=xdg-open; fi
KIT_PACKED=1; export KIT_PACKED KIT_PYTHON
if ! yumiscript version >/dev/null 2>&1; then echo "YumiScript здесь не запускается. Пришлите это:"; yumiscript version; uname -a; exit 1; fi
${KIT_SHOW:-$show} first-day.html >/dev/null 2>&1 || echo "Откройте в браузере файл first-day.html из этой папки: это «Язык первого дня»."
yumiscript run kit.yus
echo ""
echo "Окно можно закрыть. Файл с результатом лежит в папке $kit"
