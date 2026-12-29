# Бинарник-семя нативного компилятора (0.5.0)

`yumic-seed` — `yumic` (selfhost/yumic.yus), собранный в статический ELF x86-64 для Linux: не использует ни Rust, ни Python, ни libc, ни Cargo, ни GCC.
Он нужен, чтобы получить нативный компилятор **без Rust VM**:

    ./bootstrap/yumic-seed build selfhost/yumic.yus -o yumic --profile=v3     # s1
    ./yumic build selfhost/yumic.yus -o yumic2 --profile=v3                   # s2; cmp yumic yumic2 yumic-seed -> одинаковы

Исходники рантайма зашиты в бинарник (`selfhost/native/rtbundle.yus`, `python3 scripts/gen_rt_bundle.py`), каталог `rt/` не нужен.
Семя получено командой `yumiscript run selfhost/yumic.yus -- build selfhost/yumic.yus -o bootstrap/yumic-seed --profile=v3` (Rust VM, стадия 0) и
побайтно равно результатам стадий 1–3 (`python3 scripts/native_bootstrap.py`, рабочие заметки проекта). Контрольная сумма — в SHA256SUMS релиза.
Доверять двоичному файлу не нужно: `scripts/native_bootstrap.py` воспроизводит его из исходников и сравнивает побайтно.
