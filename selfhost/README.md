# selfhost: YumiScript written in YumiScript

What a user downloads is built from this folder. The implementations in Python (`yumiscript_core/`) and Rust (`native_runtime/`) are older;
the tests compare YumiScript with them. How to build: [BUILD_ON_YUMISCRIPT](../docs/BUILD_ON_YUMISCRIPT.md).
По-русски: из этой папки собрано всё, что получает пользователь; реализации на Python и Rust старше, с ними сверяют тесты.

From a text to a program:

| Step | Files |
|---|---|
| text to tokens to a tree | `lexer.yus`, `parser.yus` |
| what `yumiscript check` says | `analyzer*.yus`, `checker*.yus`, `checks.yus`; hints: `hints.yus`, `hints_ru.yus` |
| a program for the processor | `native/`: `ir3.yus`, `codegen.yus`, `x86.yus`, `elf.yus`; other systems (ARM64, macOS, Windows, WebAssembly): `native/targets/` |
| what every built program carries: memory, texts, lists, the network | `native/rt/`, bundled in `native/rtbundle.yus` |
| bytecode and the machine that runs it | `compiler.yus`, `values.yus`, `vm/` |

| Folder or file | What it is |
|---|---|
| `yumic.yus` | the compiler as a command; `bootstrap/yumic-seed` is this file, built by itself |
| `cli/` | the command `yumiscript`, the editor service, the bot simulator, packages for Android |
| `std/` | the standard library |
| `ypm/` | the package manager |
| `helpers/` | small programs for SQLite, TLS and signatures |
| `format.yus`, `fix.yus` | `yumiscript fmt`, `yumiscript fix` |
| `ui/` | the JavaScript behind windows and games in a browser; whoever writes in YumiScript writes none |
| `build/` | the tools that build, test and pack a release |

Build the compiler by itself, twice, and compare:

```sh
./bootstrap/yumic-seed build selfhost/yumic.yus -o one --profile=v3
./one build selfhost/yumic.yus -o two --profile=v3
cmp one two && cmp two bootstrap/yumic-seed && echo the same bytes
```
