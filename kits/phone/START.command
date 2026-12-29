#!/bin/sh
# YumiScript on an iPhone: this Mac shows three pages to the phone in the same Wi-Fi.  Double click, or:  sh START.command
# Nothing is installed, nothing is sent to the internet.  Close the window (or Ctrl+C) to end.
# (KIT_MODEL=1, KIT_ADDRESS and KIT_OPEN let the project test this script on Linux.)
kit=$(cd "$(dirname "$0")" && pwd) || exit 1
cd "$kit" || exit 1
if [ "${KIT_MODEL:-}" != 1 ]; then
    if [ "$(uname -s)" != Darwin ]; then echo "Этот набор запускают на Mac."; exit 2; fi
    xattr -dr com.apple.quarantine "$kit" 2>/dev/null
    # with the second start a double click is enough
fi
chmod +x bin/serve START.command 2>/dev/null
[ "${KIT_MODEL:-}" = 1 ] || { KIT_COPY=pbcopy; export KIT_COPY; }
address=${KIT_ADDRESS:-}
if [ -z "$address" ]; then
    way=$(route -n get default 2>/dev/null | awk '/interface:/ {print $2}')
    for i in $way en0 en1 en2 en3; do [ -n "$address" ] || address=$(ipconfig getifaddr "$i" 2>/dev/null); done
fi
if [ -z "$address" ]; then echo "Mac не подключён к Wi-Fi. Подключите его к той же сети, что и iPhone, и запустите ещё раз."; exit 1; fi
case "$address" in 192.168.*|10.*|172.1[6-9].*|172.2?.*|172.3[01].*) ;; *) echo "Внимание: адрес $address не похож на домашнюю сеть. Если включён VPN, выключите его на Mac и на iPhone." ;; esac
server=""
trap 'kill $server 2>/dev/null; exit 0' INT TERM HUP
answers() { curl -s -m 3 -o /dev/null "http://127.0.0.1:$1/"; }
try() {   # PORT COMMAND...
    port=$1; shift
    "$@" & server=$!
    for i in 1 2 3 4 5 6 7 8 9 10; do
        sleep 0.5
        kill -0 "$server" 2>/dev/null || return 1
        answers "$port" && return 0
    done
    kill "$server" 2>/dev/null; return 1
}
for p in 8000 8017 8034; do
    answers "$p" && continue                    # another program has this port
    if try "$p" ./bin/serve pages "$address" "$p"; then ${KIT_OPEN:-open} "http://127.0.0.1:$p/start"; echo "Когда закончите, закройте это окно."; wait "$server"; exit 0; fi
done
echo ""
echo "Сервер на YumiScript на этом Mac не запустился. Напишите об этом: такая строка и нужна разработчикам. Проверка iPhone работает и без него."
for p in 8000 8017 8034; do
    answers "$p" && continue
    if try "$p" env LC_ALL=C perl server.pl pages "$p"; then echo ""; echo "Откройте Safari на iPhone и наберите адрес:   http://$address:$p"; echo "Когда закончите, закройте это окно."; wait "$server"; exit 0; fi
done
echo "Не получилось открыть ни один порт. Пришлите этот текст."
exit 1
