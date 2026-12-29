# Security Policy / Политика безопасности

## Supported versions

| Version | Security fixes |
|---|---|
| the two latest minor releases of 1.x | yes |
| 0.x (internal versions) | no, please move to 1.0: programs of 0.6 keep working ([COMPATIBILITY_1_0](docs/COMPATIBILITY_1_0.md)) |

1.0.0 is the first official release.

## Reporting a vulnerability

**Do not open a public issue.** Use GitHub **Private Vulnerability Reporting**: repository → **Security** →
**Report a vulnerability**. No personal e-mail address is published. Please include:

- the affected version (`yumiscript version`) and platform;
- the component (compiler, VM, native runtime, standard library module, package manager, tool, release artifact);
- a minimal reproducer (a `.yus` program, input file or request), the observed and the expected behaviour;
- your assessment of the impact, and how you would like to be credited.

Only test against your own installations. Do not access other people's data, do not degrade services, do not use social
engineering. Good-faith research that follows this policy will not be pursued legally by the project.

## What happens next — timeline

| Step | Target |
|---|---|
| Acknowledgement | within 3 working days |
| Triage: reproduced or not, severity, affected versions | within 10 working days |
| Fix for Critical / High | as soon as possible, target 30 days |
| Fix for Medium / Low | next scheduled release, target 90 days |
| Public disclosure | when the fix is released, at the latest 90 days after the report unless agreed otherwise |

The reporter is kept informed at each step. If the issue is actively exploited, the project may publish mitigations
before a fix is available.

## Severity

The project scores issues with **CVSS v4.0** (base score) and assigns one of four levels:

| Level | Typical examples in YumiScript |
|---|---|
| **Critical** | memory corruption or code execution reachable from untrusted *input data* of a YumiScript program (network request, file, JSON/XML, package archive); signature or integrity bypass of official releases or package verification |
| **High** | sandbox / capability escape of the embedding Loader; TLS certificate or host-name verification bypass; path traversal or symlink attacks in `std.web` static files, `std.files` or `yumiscript-ypm`; authentication bypass in `std.web` sessions, Telegram initData / webhook checks |
| **Medium** | denial of service by small input (crash by signal, hang, unbounded memory) in a server-facing API; disclosure of secrets in error messages or logs; injection through header / argument / SQL parameter handling |
| **Low** | resource exhaustion that needs large input or a local attacker; hardening gaps (e.g. missing PIE); timing differences without a practical attack |

Out of scope: a YumiScript program that its own author writes to do harm (programs run with the user's rights, like
Python or Go programs); compiling deliberately huge source files; denial of service against a development server
started with `yumiscript dev`; vulnerabilities of the operating system, `openssl` or `sqlite3` themselves (report them
upstream — we will update our guidance).

## Fix and release process

1. A private **GitHub Security Advisory** is opened; the fix is developed in its private fork, with a regression test.
2. Severity and affected versions are recorded; a **CVE** is requested through GitHub (CNA) for Medium and above.
3. A **security release** is built with the normal reproducible build, checked by the full test suite, and signed
   (`SHA256SUMS` + `SHA256SUMS.sig`, `RELEASE_VERIFICATION.md`).
4. The advisory is published together with the release: description, affected and fixed versions, severity, workaround,
   credit. The release notes start with a **Security** section.
5. If a release key or an official release is compromised, `docs/security/REVOCATION.md` is followed.

## Security properties and limits

What YumiScript checks, what it trusts and the capability map for embedding: `docs/security/TRUST_MODEL.md`. The latest
audit: `docs/security/SECURITY_AUDIT_REPORT.md`. No independent third-party audit or certification has been done yet.

**How much is read.** A file that the author names (`files.read_text`, `json.load`): up to 256 MiB, or `limit = BYTES`; an ordinary file is
measured before anything is read, and a device, a pipe or `/proc`, which have no size, stop at 8 MiB. What comes from outside keeps its own,
smaller bounds: 256 KiB for the body of a request, 8 MiB for uploaded files, HTTP answers, XML and unpacked gzip. A site that lets a visitor
choose the path of a file it reads has to give its own `limit`. Too little memory is an error that a program can catch. Checked by
`tests/security/test_read_limits.py`.

---

# Политика безопасности (по-русски)

**Поддержка:** исправления безопасности выходят для двух последних минорных версий 1.x. Версии 0.x не исправляются: перейдите на 1.0,
программы 0.6 работают ([COMPATIBILITY_1_0](docs/COMPATIBILITY_1_0.md)). 1.0.0 — первый официальный выпуск.

**Как сообщить:** не создавайте публичный issue. Репозиторий → **Security** → **Report a vulnerability** (закрытое
сообщение GitHub, личная почта не публикуется). Укажите версию (`yumiscript version`), компонент, минимальный пример
воспроизведения, ожидаемое и фактическое поведение, оценку последствий и как вас упомянуть. Проверяйте только на своих
установках; добросовестное исследование по этим правилам не преследуется.

**Сроки:** подтверждение — 3 рабочих дня; разбор и оценка критичности — 10 рабочих дней; исправление критичных и
высоких — как можно скорее, цель 30 дней; средних и низких — в ближайшем выпуске, цель 90 дней; публикация — вместе с
исправлением, не позже 90 дней после сообщения, если не договорились иначе.

**Критичность:** оценка CVSS v4.0 и уровни Critical / High / Medium / Low (таблица выше). Вне рамок: вред, который
автор программы делает своей же программой; компиляция заведомо огромных исходников; DoS сервера разработки
`yumiscript dev`; уязвимости самих ОС, `openssl`, `sqlite3`.

**Сколько читается:** файл, который назвал автор программы (`files.read_text`, `json.load`), до 256 МиБ или до `limit = БАЙТЫ`; размер
обычного файла спрашивают до чтения, у устройства, канала и `/proc` размера нет, их предел 8 МиБ. У того, что приходит извне, пределы свои
и меньше: 256 КиБ на тело запроса, 8 МиБ на загруженные файлы, ответы HTTP, XML и распакованный gzip. Если путь к файлу выбирает
посетитель, поставьте свой `limit`. Нехватка памяти это ошибка, которую программа может поймать.

**Исправление и выпуск:** закрытый GitHub Security Advisory → исправление с регрессионным тестом в закрытом форке →
CVE через GitHub для Medium и выше → воспроизводимая сборка, полный набор тестов, подпись → публикация advisory вместе
с выпуском (раздел **Security** в примечаниях). Компрометация ключа или выпуска — `docs/security/REVOCATION.md`.
