# Licensing of YumiScript / Лицензирование YumiScript

| Part | Paths | License |
|---|---|---|
| Runtime, standard library, ecosystem packages | `selfhost/native/rt/`, `selfhost/native/rtbundle.yus`, `selfhost/std/`, `ecosystem/`, `selfhost/build/deflate.yus`, `selfhost/build/gzip.yus`, `selfhost/build/zipwriter.yus` (used by the standard library) | **Apache-2.0** (`LICENSE-APACHE-2.0`) |
| Project templates and examples | `yumiscript_core/templates/`, `examples/` | **Apache-2.0** |
| Everything else: compiler, VM, command line, package manager, editor tools, build and test tools, helper programs, Python reference implementation, Rust reference VM | all other paths | **GPL-3.0-only** (`LICENSE`) with the additional terms of `governance/ADDITIONAL_TERMS.md` |
| Third-party components | see `THIRD_PARTY_NOTICES.md` | their own licenses |

**What this means for users.** Programs you write in YumiScript are yours: the compiled program contains the runtime and
the standard library, which are under Apache-2.0, so you may sell or keep your application closed. When you distribute
it, Apache-2.0 asks you to include a copy of the Apache license and the attribution notices of `NOTICE` (for example in
an "About" or "Licenses" screen or a file next to the program).

**What this means for derived versions of YumiScript.** The compiler and tools stay under GPL-3.0: a distributed modified
compiler must come with its source code, keep the attribution to the original project and be marked as modified.

**Compatibility.** The FSF and the ASF both consider Apache-2.0 compatible with GPL-3.0, so the compiler (GPL-3.0) may
embed the Apache-2.0 runtime. The direction is one-way: Apache-2.0 parts must not import GPL-3.0 parts. The import graph
of the Apache-2.0 paths was checked on 2026-12-15: it reaches only the files listed in the first row.

---

**Пользователям.** Программы на YumiScript принадлежат вам: скомпилированная программа содержит runtime и стандартную
библиотеку под Apache-2.0, поэтому приложение можно продавать и не раскрывать. При распространении Apache-2.0 требует
приложить текст лицензии Apache и уведомления об авторстве из `NOTICE` (например, в разделе «О программе» или в файле
рядом с программой). **Производным версиям YumiScript:** компилятор и инструменты остаются под GPL-3.0 — модифицированный
компилятор распространяется с исходниками, с сохранением атрибуции оригинального проекта и пометкой о модификации.
**Совместимость:** FSF и ASF считают Apache-2.0 совместимой с GPL-3.0 (только в одну сторону: части под Apache-2.0 не
должны импортировать части под GPL-3.0 — граф импортов проверен).
