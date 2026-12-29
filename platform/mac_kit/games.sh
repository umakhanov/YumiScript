#!/bin/sh
# YumiScript on macOS, the part for the eyes: a small application, the 2D game and the 3D game open one after another, each in the browser of this Mac.  sh games.sh
# Every page measures how smooth it is for 20 seconds and shows a line to copy.  Close the page to go on.  Nothing is installed.
kit=$(cd "$(dirname "$0")" && pwd) || exit 1
trap 'echo ""; echo "Остановлено. Начать заново: вставьте ту же строку ещё раз."; exit 130' INT
if [ "${KIT_MODEL:-}" != 1 ]; then
    if [ "$(uname -s)" != Darwin ]; then echo "Эта проверка запускается только на Mac."; exit 2; fi
    xattr -dr com.apple.quarantine "$kit" 2>/dev/null
fi
# what the programs keep and the window of the browser stay in this folder
YUMI_UI_DATA=$kit/games-data; TMPDIR=$kit/games-tmp; export YUMI_UI_DATA TMPDIR
mkdir -p "$YUMI_UI_DATA" "$TMPDIR"
chmod +x "$kit"/bin/app "$kit"/bin/game2d "$kit"/bin/game3d 2>/dev/null
for one in app:"приложение «Привычки»" game2d:"игра 2D" game3d:"игра 3D"; do
    echo ""
    echo "Открываю в браузере: ${one#*:}. Попробуйте, нажимайте, двигайте. Через 25 секунд на странице появится строка с результатом: скопируйте её."
    echo "Потом закройте страницу, и здесь пойдёт дальше."
    "$kit/bin/${one%%:*}" || echo "Не запустилось (код $?). Это не ваша ошибка: пришлите этот текст, дальше идёт следующее."
done
echo ""
rm -rf "$YUMI_UI_DATA" "$TMPDIR"
echo "Готово. Пришлите три строки, которые скопировали, и напишите, был ли звук в играх."
