# Примеры для независимого runtime `yumiscript-rt`

    yumiscript compile bigint.yus -o bigint.ybc
    yumiscript run bigint.ybc          # эталон (Python)
    yumiscript-rt bigint.ybc           # независимый runtime (Rust), тот же вывод

`bigint`, `exceptions`, `tuples_and_arguments`, `objects` выполняются обоими runtime с одинаковым stdout и кодом выхода (проверяет tests/test_native_runtime.py).
`needs_modules` показывает границу: `yumiscript-rt` завершается кодом 3 и пишет, чего не хватает (импорты); Python-эталон выполняет программу.
