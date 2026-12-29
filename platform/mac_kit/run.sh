#!/bin/sh
# YumiScript on macOS: one run of every program of this kit.  Start it with:   sh run.sh
# It installs nothing, needs no Xcode, no Homebrew, no password.  Everything it writes is in this folder: `work` (removed at the end) and yumiscript-mac-result.txt.
# It never stops at a failure: the failures are what it looks for.
# (KIT_RESULT=FILE writes the result somewhere else; KIT_MODEL=1 lets the project test this script on Linux, where the programs run under a model of macOS; KIT_OPEN=PROGRAM is what opens a page there.)
LC_ALL=C; export LC_ALL        # sed and cut of macOS stop at bytes that are not UTF-8 in any other locale
kit=$(cd "$(dirname "$0")" && pwd) || exit 1
if [ "${KIT_MODEL:-}" != 1 ]; then
    if [ "$(uname -s)" != Darwin ]; then echo "Эта проверка запускается только на Mac."; exit 2; fi
    # uname answers x86_64 in a Terminal that itself runs through Rosetta; the hardware is what counts
    if [ "$(uname -m)" != arm64 ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" != 1 ]; then echo "Нужен Mac с процессором Apple (M1 или новее)."; exit 2; fi
fi
for d in bin expected src archive; do
    [ -d "$kit/$d" ] || { echo "Набор распакован не полностью. Удалите из «Загрузок» папку yumiscript-mac-kit и файл yumiscript-mac-kit.zip, скачайте его ещё раз и вставьте ту же строку."; exit 1; }
done
work=$kit/work
rm -rf "$work"
mkdir -p "$work/tmp" "$work/home" "$work/kit" || { echo "В папку $kit нельзя писать. Распакуйте набор в папку «Загрузки»."; exit 1; }
result=${KIT_RESULT:-$kit/yumiscript-mac-result.txt}
TMPDIR=$work/tmp; export TMPDIR
raw=$work/result.txt
: >"$raw"
note() { printf '%s\n' "$*" >>"$raw"; }
have() { command -v "$1" >/dev/null 2>&1; }
guard=""; site=""
clean() {
    for one in $guard $site; do have pkill && pkill -P "$one"; kill "$one"; done 2>/dev/null
    have pkill && { pkill -f "$work/kit/bin/"; pkill -f "$work/tool/"; pkill -f "$work/a64"; } 2>/dev/null
}
trap 'printf "\n\nПроверка остановлена. Ничего не сломалось: чтобы начать заново, вставьте ту же строку ещё раз.\n"; clean; rm -rf "$work"; exit 130' INT TERM HUP
# a Mac left alone falls asleep in the middle; this ends with the script
if have caffeinate; then caffeinate -i -w $$ >/dev/null 2>&1 & fi

quarantine=none
if have xattr; then
    xattr "$kit/run.sh" 2>/dev/null | grep -q com.apple.quarantine && quarantine=present
fi
# a private copy: the programs create files, and the copy has no "downloaded from the internet" mark
for d in bin expected src archive; do cp -R "$kit/$d" "$work/kit/"; done
have xattr && xattr -dr com.apple.quarantine "$work/kit" 2>/dev/null
bin=$work/kit/bin
want=$work/kit/expected
chmod +x "$bin"/* 2>/dev/null
: >"$work/started"

note "YUMISCRIPT MAC KIT $(cat "$kit/KIT_ID" 2>/dev/null)"
note "date: $(date -u '+%Y-%m-%d %H:%M:%S UTC')"
if have sw_vers; then note "system: $(sw_vers -productVersion) ($(sw_vers -buildVersion))"; fi
note "kernel: $(uname -s) $(uname -r) $(uname -m)"
if have sysctl; then note "chip: $(sysctl -n machdep.cpu.brand_string 2>/dev/null), page size $(sysctl -n hw.pagesize 2>/dev/null), macOS model $(sysctl -n hw.model 2>/dev/null)"; fi
note "limits: stack $(ulimit -s), descriptors $(ulimit -n)"
note "quarantine mark on the kit: $quarantine"
note ""

browser=нет; aftertar=неизвестно; extra=""; new_auto=""
[ "${KIT_MODEL:-}" != 1 ] || new_auto=auto       # the model has no library of SQLite
passed=0; failed=0; count=0; killed=""; names=""
say() { printf '%s\n' "$*"; }
# the first lines of a file, each at most 300 characters
some() { head -n "$2" "$1" 2>/dev/null | cut -c1-300 | sed 's/^/      /' >>"$raw"; }
ok() { passed=$((passed + 1)); note "PASS $1${2:+  ($2)}"; printf .; }
bad() { failed=$((failed + 1)); note "FAIL $1: $2"; names="$names; $1"; 
    if [ "$failed" = 1 ]; then printf '\n  Одна проверка не прошла. Это не ваша ошибка: записано, иду дальше. Следующие такие отмечу крестиком: ×\n  '; else printf '×'; fi
}

# launch SECONDS DIRECTORY OUT ERR COMMAND...    exit status in $code; "$work/late" exists after a timeout
launch() {
    limit=$1; dir=$2; out=$3; err=$4; shift 4
    rm -f "$work/late"
    ( cd "$dir" && HOME=$work/home && export HOME && exec "$@" ) >"$out" 2>"$err" </dev/null &
    child=$!
    ( sleep "$limit"; : >"$work/late"; kill -9 "$child" ) >/dev/null 2>&1 &
    guard=$!
    { wait "$child"; } 2>/dev/null
    code=$?
    have pkill && pkill -P "$guard" 2>/dev/null      # its sleep
    kill "$guard" 2>/dev/null
    { wait "$guard"; } 2>/dev/null
    guard=""
}

# how a status looks: 137 = killed by SIGKILL, ...
status_text() {
    if [ -e "$work/late" ]; then echo "no answer after $limit s"; elif [ "$1" -gt 128 ]; then echo "killed by signal $(($1 - 128))"; else echo "exit status $1"; fi
}

# program NAME EXPECTED SECONDS COMMAND...      compares output, errors and exit status with expected/EXPECTED.{out,err,rc}; EXPECTED "-": exit status 0 is enough
program() {
    name=$1; exp=$2; seconds=$3; shift 3
    count=$((count + 1))
    dir=$work/run/$count; mkdir -p "$dir"
    o=$work/run/$count.out; e=$work/run/$count.err
    launch "$seconds" "$dir" "$o" "$e" "$@"
    wanted=0; [ -f "$want/$exp.rc" ] && wanted=$(cat "$want/$exp.rc")
    problem=""
    if [ "$code" != "$wanted" ]; then problem="$(status_text "$code"), expected $wanted"; fi
    if [ "$exp" != - ] && ! cmp -s "$o" "$want/$exp.out"; then problem="${problem:+$problem; }output differs"; fi
    if [ "$exp" != - ] && [ -f "$want/$exp.err" ] && ! cmp -s "$e" "$want/$exp.err"; then problem="${problem:+$problem; }error text differs"; fi
    if [ -z "$problem" ]; then ok "$name"; last=0; return 0; fi
    last=1
    bad "$name" "$problem"
    if [ "$exp" != - ] && [ -s "$o" ]; then diff -a "$want/$exp.out" "$o" >"$work/diff" 2>&1; note "    difference (< expected, > seen):"; some "$work/diff" 14; fi
    if [ -s "$e" ]; then note "    error output:"; some "$e" 8; fi
    if [ "$code" -gt 128 ] && [ ! -e "$work/late" ]; then killed="$killed $(basename "$1")"; fi
    return 1
}
size() { if [ -f "$1" ]; then wc -c <"$1" | tr -d ' '; else printf 'no file, 0'; fi; }
same() {   # NAME FILE EXPECTED-FILE
    if cmp -s "$2" "$3"; then ok "$1"; else bad "$1" "the files differ ($(size "$2") and $(size "$3") bytes)"; fi
}

section() { note ""; note "== $1"; printf "\n%s\n  " "$2"; }
say "Проверка YumiScript на этом Mac. Примерно 5-10 минут, ничего не устанавливается."
say "Делать ничего не нужно, только не закрывайте это окно и крышку Mac. Каждая точка: одна проверка прошла."
say "Бывает, что новой точки нет минуту или две, это нормально. Остановить: Ctrl+C."

section "1. Controls: files that are not the new target (format proven on 2026-12-06; files of an independent linker)" "Шаг 1 из 8: запускает ли этот Mac такие программы"
program "control: exit42 of the old writer" exit42 20 "$bin/old-exit42"
program "control: hello of the old writer" old-hello 20 "$bin/old-hello"
program "control: sysdemo of the old writer (raw system calls)" old-sysdemo 30 "$bin/old-sysdemo"
program "control: ld64.lld file, libSystem, dyld info" lld-hello 20 "$bin/lld-hello-info"
program "control: ld64.lld file, libSystem, chained fixups" lld-hello 20 "$bin/lld-hello-chained"

section "2. Hello in every variant" "Шаг 2 из 8: первая программа на YumiScript"
program "hello, libSystem + dyld info (THE DEFAULT)" hello 20 "$bin/hello"
default_hello=$last
program "hello, libSystem + chained fixups" hello 20 "$bin/hello-chained"
program "hello, raw system calls" hello 20 "$bin/hello-raw"
if have codesign; then
    for f in hello yumic; do
        if codesign --verify --strict --verbose=2 "$bin/$f" >"$work/sign" 2>&1; then ok "codesign accepts the signature of $f"; else bad "codesign accepts the signature of $f" "refused"; some "$work/sign" 6; fi
    done
    if [ "$default_hello" != 0 ]; then
        cp "$bin/hello" "$bin/hello-resigned"
        codesign --force --sign - "$bin/hello-resigned" >/dev/null 2>&1
        program "hello, signed again by codesign" hello 20 "$bin/hello-resigned"
    fi
else
    note "NOT RUN codesign: not found"
fi
if [ -e /Library/Apple/usr/share/rosetta/rosetta ] || [ "${KIT_X64:-}" = 1 ]; then
    program "x86-64 hello through Rosetta, dyld info" hello-x64 60 "$bin/hello-x64-info"
    program "x86-64 hello through Rosetta, chained fixups" hello-x64 60 "$bin/hello-x64-chained"
else
    note "NOT RUN x86-64 hello: Rosetta is not installed (that is fine)"
fi

section "3. The language" "Шаг 3 из 8: числа, тексты, списки, ошибки"
for p in scalars numeric strings collections closures exceptions gc; do program "language: $p" "a64_$p" 60 "$bin/a64_$p"; done
for p in strings collections closures; do program "language: $p, a collection at every third allocation" "a64_$p" 120 env YUMI_GC_STRESS=3 "$bin/a64_$p"; done
for v in chained raw; do program "language: exceptions, $v" a64_exceptions 60 "$bin/a64_exceptions-$v"; program "language: gc, $v" a64_gc 60 "$bin/a64_gc-$v"; done

section "4. The system: files, processes, signals, sockets, green threads, web server, database" "Шаг 4 из 8: файлы, сеть внутри этого Mac, база данных"
YUMI_KIT_VALUE="значение 1"; YUMI_HELPER_DIR=$bin; export YUMI_KIT_VALUE YUMI_HELPER_DIR
program "system" mac_system 120 "$bin/mac_system" one "two words" три
program "network" mac_net 60 "$bin/mac_net"
program "green threads" mac_green 60 "$bin/mac_green"
program "web server and client" mac_web 90 "$bin/mac_web"
program "JSON in a file" mac_json 30 "$bin/mac_json"
program "window through the browser: an application and two games answer their page" mac_window 60 "$bin/mac_window" "$bin/app" "$bin/game2d" "$bin/game3d"
program "SQLite" mac_sqlite 60 "$bin/mac_sqlite"
program "system, raw system calls (its 3 known gaps are expected)" mac_system-raw 120 "$bin/mac_system-raw" one "two words" три
program "network, raw system calls" mac_net 60 "$bin/mac_net-raw"

section "5. The compiler itself on this Mac" "Шаг 5 из 8: YumiScript собирает сам себя, одна точка будет долгой"
src=$work/kit/src
program "yumic version" yumic-version 30 "$bin/yumic" version
program "yumic compiles hello for macOS" - 60 "$bin/yumic" build "$src/examples/hello.yus" -o "$work/h1" --profile=v3 --target=aarch64-macos
same "  and writes the same file as on Linux" "$work/h1" "$bin/hello"
program "  and the file runs" hello 20 "$work/h1"
program "yumic compiles hello for Linux arm64" - 60 "$bin/yumic" build "$src/examples/hello.yus" -o "$work/h2" --profile=v3 --target=aarch64-linux
same "  and writes the same file as on Linux" "$work/h2" "$want/hello-aarch64-linux"
program "yumic reports an error in a program" yumic-error 30 sh -c 'cd "$1" && exec "$2" build bad.yus -o "$3" --profile=v3 --target=aarch64-macos' sh "$src" "$bin/yumic" "$work/h3"
t0=$(date +%s)
program "yumic compiles itself" - 300 "$bin/yumic" build "$src/selfhost/yumic.yus" -o "$work/m1" --profile=v3 --target=aarch64-macos
note "    took $(($(date +%s) - t0)) s"
same "  and the result is itself, byte for byte (fixed point)" "$work/m1" "$bin/yumic"
program "  and the result works" yumic-version 30 "$work/m1" version
program "yumic with raw system calls compiles hello" - 60 "$bin/yumic-raw" build "$src/examples/hello.yus" -o "$work/h4" --profile=v3 --target=aarch64-macos

section "6. Programs of the repository, compiled and run on this Mac" "Шаг 6 из 8: много маленьких программ подряд, число растёт"
compiler=""
if [ -x "$work/h1" ]; then compiler=$bin/yumic; elif [ -x "$work/h4" ]; then compiler=$bin/yumic-raw; fi
if [ -n "$compiler" ]; then
    good=0; all=0; total=$(wc -l <"$want/corpus/LIST" | tr -d ' ')
    unset YUMI_KIT_VALUE YUMI_HELPER_DIR
    while read -r id path; do
        all=$((all + 1))
        [ $((all % 20)) = 0 ] && printf '%s из %s  ' "$all" "$total"
        d=$work/corpus/$id; mkdir -p "$d"
        launch 60 "$d" "$work/c.out" "$work/c.err" "$compiler" build "$src/$path" -o "$work/a64" --profile=v3 --target=aarch64-macos
        if [ "$code" != 0 ]; then note "FAIL corpus $path: not compiled, $(status_text "$code")"; some "$work/c.err" 3; continue; fi
        launch 60 "$d" "$work/c.out" "$work/c.err" "$work/a64"
        if [ "$code" = "$(cat "$want/corpus/$id.rc")" ] && cmp -s "$work/c.out" "$want/corpus/$id.out" && cmp -s "$work/c.err" "$want/corpus/$id.err"; then good=$((good + 1)); continue; fi
        note "FAIL corpus $path: $(status_text "$code"), expected $(cat "$want/corpus/$id.rc")"
        diff -a "$want/corpus/$id.out" "$work/c.out" >"$work/diff" 2>&1; some "$work/diff" 5
        diff -a "$want/corpus/$id.err" "$work/c.err" >"$work/diff" 2>&1; some "$work/diff" 5
    done <"$want/corpus/LIST"
    if [ "$good" = "$all" ]; then ok "repository programs" "$good of $all"; else bad "repository programs" "$good of $all are right"; fi
else
    note "NOT RUN: no working compiler"
    say "Пропускаю: для этого шага нужен прошлый, а он не прошёл."
fi

section "7. The tool yumiscript for a Mac: the archive that a beginner downloads" "Шаг 7 из 8: то, что скачает новичок. В конце сама откроется страница в браузере, её можно закрыть"
unset YUMI_KIT_VALUE YUMI_HELPER_DIR
new=$work/tool; mkdir -p "$new"
archive=$(ls "$work"/kit/archive/yumiscript-*-macos-arm64.tar.gz 2>/dev/null)
# the page in the archive says: xattr -c, then tar, and the mark of a download is not on the programs.  This copy of the archive gets the mark a browser would give it.
# (without xattr -c the tar of macOS hands the mark on to every file: seen on macOS 27.2, 2026-12-27)
have xattr && xattr -w com.apple.quarantine "0081;00000000;Safari;" "$archive" 2>/dev/null
have xattr && xattr -c "$archive"
program "tar unpacks the archive" - 60 tar xzf "$archive" -C "$new"
M=$(ls "$new"/yumiscript-*/yumiscript 2>/dev/null) || M=$new/no-yumiscript; home=$(dirname "$M")
if have xattr; then
    if xattr "$M" 2>/dev/null | grep -q com.apple.quarantine; then aftertar=есть; note "quarantine mark after tar: PRESENT (the page of the archive needs another line)"; xattr -dr com.apple.quarantine "$new"; else aftertar=нет; note "quarantine mark after tar: none"; fi
fi
program "yumiscript version" yumiscript-version 30 "$M" version
program "yumiscript doctor" - 60 "$M" doctor
note "    what it says:"; some "$work/run/$count.out" 14
t0=$(date +%s)
program "the first program: yumiscript run first.yus" tool-first 60 "$M" run "$home/first.yus"
note "    took $(($(date +%s) - t0)) s"
program "a mistake is shown with its place" - 60 sh -c 'cd "$2" && "$1" run bad.yus 2>&1 | grep "bad.yus:2:7: unknown name: y"' sh "$M" "$src"
program "yumiscript check: a right program" - 60 "$M" check "$home/first.yus"
program "yumiscript check: a wrong program" tool-check 60 sh -c 'cd "$2" && exec "$1" check bad.yus' sh "$M" "$src"
program "yumiscript fmt puts the lines in order" tool-fmt 60 sh -c 'printf "if true {\nprint(1)\n}\n" >f.yus && "$1" fmt f.yus && cat f.yus' sh "$M"
program "a project: init, run, test, build, start" - 180 sh -c '"$1" init p && cd p && "$1" run && "$1" test && "$1" build && ./build/main' sh "$M"
[ "$last" = 0 ] || some "$work/run/$count.out" 12
for t in x86_64-linux x86_64-windows aarch64-macos; do
    program "yumiscript build --target=$t" - 60 "$M" build "$home/first.yus" "--target=$t" -o "$work/first-$t"
    same "  and writes the same file as on Linux" "$work/first-$t" "$want/first-$t"
done
program "  and the program for this Mac runs" tool-first 30 "$work/first-aarch64-macos"
program "an application becomes one page for the browser" - 180 sh -c '"$1" init a --template ui && cd a && "$1" build src/main.yus --web -o page.html && test -s page.html' sh "$M"
program "the language server of VS Code underlines a mistake" - 60 sh -c '"$1" lsp <"$2" | grep E103' sh "$M" "$src/lsp.txt"
# a site in the browser of this Mac: the site writes down who asked for the page
: >"$work/visitors"; : >"$work/site.out"
HOME=$work/home "$M" run "$src/site.yus" "$work/visitors" >"$work/site.out" 2>"$work/site.err" </dev/null &
site=$!
i=0; while [ "$i" -lt 180 ] && ! grep -q '^http://' "$work/site.out"; do kill -0 "$site" 2>/dev/null || break; sleep 1; i=$((i + 1)); done
address=$(grep '^http://' "$work/site.out" | head -n 1)
if [ -z "$address" ]; then bad "a site: yumiscript run site.yus" "no address"; some "$work/site.err" 8
else
    note "    the site started after $i s"
    ${KIT_OPEN:-open} "$address/"
    i=0; while [ "$i" -lt 30 ] && ! grep -q Mozilla "$work/visitors"; do sleep 1; i=$((i + 1)); done
    if grep -q Mozilla "$work/visitors"; then browser=да; ok "a site: the browser of this Mac shows it" "$(grep Mozilla "$work/visitors" | head -n 1 | cut -c1-120)"; else bad "a site: the browser of this Mac shows it" "nobody asked for the page in 30 s"; fi
    sleep 2
    kill -TERM "$site" 2>/dev/null; { wait "$site"; } 2>/dev/null; code=$?; site=""
    if [ "$code" = 0 ] || [ "$code" = 143 ]; then ok "  and it ends when it is told to" "status $code"; else bad "  and it ends when it is told to" "status $code"; fi
fi

section "8. New in 1.0" "Шаг 8 из 8: новое в этой версии"
program "random numbers of the system, classes from JSON, a long Russian text" new_in_100 60 "$bin/new_in_100"
# two runs never draw the same number (getentropy)
"$bin/token" >"$work/t1" 2>"$work/t.err"; "$bin/token" >"$work/t2" 2>>"$work/t.err"
if [ "$(wc -c <"$work/t1" | tr -d ' ')" = 65 ] && ! cmp -s "$work/t1" "$work/t2"; then ok "every process has its own random numbers"; else bad "every process has its own random numbers" "$(head -c 80 "$work/t1"), $(head -c 200 "$work/t.err")"; fi
# the table of functions of the system: hello has an odd number of them, the program with files and processes an even one; both writers of the table
for v in hello hello-chained; do program "a table with an odd number of functions, $v" hello 20 "$bin/$v"; done
program "a table with an even number of functions" mac_system 120 env YUMI_KIT_VALUE="значение 1" "$bin/mac_system" one "two words" три
# what a person does in the first days, by a program in YumiScript (platform/kit_common/new_tool.yus); its lines are the checks
mkdir -p "$work/new"
launch 300 "$work/new" "$work/new.out" "$work/new.err" "$bin/new_tool" "$M" "$work/new" $new_auto
while IFS= read -r line; do
    case $line in
        "ok "*) ok "${line#ok }" ;;
        "FAIL "*) line=${line#FAIL }; bad "${line%% || *}" "${line#* || }" ;;
        "note "*) note "    ${line#note }" ;;
        "line "*) extra=" | ${line#line }" ;;
    esac
done <"$work/new.out"
[ "$code" = 0 ] || { bad "the program of the new checks came to its end" "$(status_text "$code")"; some "$work/new.err" 8; }
program "yumiscript debug: stops, values, steps" debug 60 sh -c 'printf "break 4\nc\np sum\nlocals\nc\n" | "$1" debug "$2" 2>/dev/null' sh "$M" "$src/debug.yus"
program "yumiscript debug: a program that is built first, as sites are" debug_site 120 sh -c 'printf "break 5\nc\nnext\nlocals\nc\n" | "$1" debug "$2" 2>/dev/null' sh "$M" "$src/debug_site.yus"

# what the system says about programs it killed
if [ -n "$killed" ]; then
    printf "\nЧитаю, что система записала об остановленных программах, до минуты...\n"
    note ""; note "== Killed programs:$killed"
    sleep 5
    if have log; then
        launch 60 "$work" "$work/log.out" "$work/log.err" log show --last 10m --style compact --predicate 'eventMessage CONTAINS "yumiscript-mac-kit" OR (sender == "AppleMobileFileIntegrity" AND eventMessage CONTAINS[c] "yumiscript") OR (process == "kernel" AND (eventMessage CONTAINS "CODE SIGNING" OR eventMessage CONTAINS "ASP: Security policy"))'
        note "-- system log"; some "$work/log.out" 40
    fi
    reports=$HOME/Library/Logs/DiagnosticReports
    if [ -d "$reports" ]; then
        n=0
        for f in $(find "$reports" -name '*.ips' -newer "$work/started" 2>/dev/null | tr ' ' '?'); do
            n=$((n + 1)); [ "$n" -gt 5 ] && break
            note "-- crash report $(basename "$f")"
            grep -E '"procName"|"exception"|"termination"|"esr"|"far"|"pc"|"faultingThread"|"asi"|"details"|"reasons"' "$f" >"$work/ips" 2>/dev/null; some "$work/ips" 14
        done
        [ "$n" = 0 ] && note "-- no crash reports were written"
    fi
fi

# the page with movement: only a person sees whether it moves.  Not asked where nobody sits (a test, a script without a terminal)
if [ -d "$src/landing" ] && [ "${KIT_MODEL:-}" != 1 ] && [ -t 0 ] && [ -t 1 ]; then
    : >"$work/landing.out"
    ( cd "$src/landing" && HOME=$work/home DATA_DIR=$work/tmp/landing YUMI_PORT=0 exec "$M" run src/main.yus ) >"$work/landing.out" 2>"$work/landing.err" </dev/null &
    site=$!
    i=0; while [ "$i" -lt 180 ] && ! grep -q '^http://' "$work/landing.out"; do kill -0 "$site" 2>/dev/null || break; sleep 1; i=$((i + 1)); done
    address=$(grep '^http://' "$work/landing.out" | head -n 1)
    if [ -z "$address" ]; then bad "the page with movement starts" "no address"; some "$work/landing.err" 8; extra="$extra | страница с движением: не открылась"
    else
        ok "the page with movement starts" "after $i s"
        ${KIT_OPEN:-open} "$address/"
        printf '\n\nПоследнее. В браузере открылась страница «Север». Прокрутите её до лампы.\nВидите живой свет за заголовком и лампу в объёме? Напишите y (да) или n (нет) и нажмите Enter: '
        read -r seen
        case $seen in y*|Y*|д*|Д*) seen=да ;; n*|N*|н*|Н*) seen=нет ;; *) seen="без ответа" ;; esac
        note "    the person sees the light and the lamp: $seen"; extra="$extra | живой свет и лампа: $seen"
        kill -TERM "$site" 2>/dev/null; { wait "$site"; } 2>/dev/null; site=""
    fi
fi

clean
note ""
if [ "$failed" = 0 ]; then note "RESULT: ALL PASSED ($passed checks)"; else note "RESULT: $failed FAILED, $passed passed"; fi
# no user name in the result; at most 100 KB
me=$(id -un 2>/dev/null)
sed -e "s|$work|KIT|g" -e "s|$kit|KIT|g" -e "s|$HOME|~|g" -e "s|/Users/${me:-nobody}|~|g" "$raw" | head -c 100000 >"$result" || result=$raw
# the short text to send
short=$kit/yumiscript-mac-short.txt
# one line, so that it is easy to send: what ran where, how much passed, and the names of what did not
if have sw_vers; then system="macOS $(sw_vers -productVersion) ($(sw_vers -buildVersion)), $(sysctl -n hw.model 2>/dev/null), $(sysctl -n machdep.cpu.brand_string 2>/dev/null)"; else system="$(uname -s) $(uname -r)"; fi
printf '%s\n' "YUMISCRIPT MAC $(cut -d, -f1 "$kit/KIT_ID" 2>/dev/null) | $system | прошло $passed, не прошло $failed | сайт в браузере: $browser | метка загрузки после распаковки: $aftertar | $(sed 's/.*, //' "$kit/KIT_ID" 2>/dev/null)$extra$(printf '%s' "${names:+ | НЕТ: ${names#; }}" | head -c 900)" >"$short"
[ "$result" = "$raw" ] || rm -rf "$work"
say ""
say ""
if [ "$failed" = 0 ]; then say "Готово: прошли все $passed проверок."
else say "Готово: прошло $passed, не прошло $failed. Ради таких мест проверка и нужна, с вашим Mac всё в порядке."; fi
say ""
say "Пришлите эту строку:"
say ""
cat "$short"
say ""
if [ "${KIT_MODEL:-}" != 1 ] && have pbcopy && LC_ALL=en_US.UTF-8 pbcopy <"$short"; then say "Она уже скопирована: откройте чат и нажмите Cmd+V."; fi
if [ "$failed" != 0 ]; then
    say "И файл yumiscript-mac-result.txt из папки $kit: там написано, что именно не прошло."
fi
say ""
# the sh of macOS (bash 3.2) reads no `case` inside of $( )
case $kit in *[!A-Za-z0-9/._-]*) games="'$kit/games.sh'" ;; *) games=$kit/games.sh ;; esac
[ "$default_hello" != 0 ] || say "Теперь можно посмотреть приложение и две игры, вставьте:  sh $games"
say "Больше ничего не нужно. Папку yumiscript-mac-kit потом можно удалить."
exit 0
