# Contributing to YumiScript / Как участвовать в разработке YumiScript

## English

Thank you for helping YumiScript grow. The official project is led by its founder (see `GOVERNANCE.md`); every accepted
contribution is credited in `CONTRIBUTORS.md`.

**Before you start**
- Small fixes (bugs, docs, tests): open a pull request directly.
- Language changes, new standard-library modules, breaking changes: write a **YEP** first (`docs/yep/YEP-0000.md`).
- Security issues: do not open a public issue; follow `SECURITY.md`.

**Pull request rules**
1. One scoped change per pull request, with positive and negative regression tests.
2. The gate must pass: `cicheck --native --yumiscript-only` (build, self-compilation fixed point, regression).
3. Tests are never weakened to make a change pass; a skipped check is not a passed check.
4. Update the documentation that describes the behaviour you changed.
5. Approval by the code owners of every touched area (`.github/CODEOWNERS`) is required; `main` is protected.

**Licensing of contributions.** Contributions are accepted under the
license of the part they change (`LICENSING.md`: GPL-3.0 with the additional terms, or Apache-2.0). Each commit must carry a
`Signed-off-by:` line (Developer Certificate of Origin, https://developercertificate.org): you confirm you have the right
to submit the work. Contributions that include third-party code must name its origin and license. Contributors keep
their copyright; the project does not ask for assignment.

**Responsibility.** Whoever sends a contribution has checked the code and its licensing, whatever tools were used.

## Русский

**Перед началом:** мелкие исправления — сразу pull request; изменения языка, новые модули стандартной библиотеки и
несовместимые изменения — сначала YEP (`docs/yep/YEP-0000.md`); уязвимости — только по `SECURITY.md`, не публично.

**Правила pull request:** одно изменение с позитивными и негативными тестами; проходит `cicheck --native --yumiscript-only`;
тесты не ослабляются ради прохождения, пропуск не равен прохождению; документация обновляется; нужно одобрение
владельцев затронутых областей (`.github/CODEOWNERS`); ветка `main` защищена.

**Лицензирование вклада:** вклад принимается на условиях лицензии проекта; каждый коммит содержит строку
`Signed-off-by:` (Developer Certificate of Origin) — подтверждение права передать код. Сторонний код указывается с
происхождением и лицензией. Участники сохраняют свои авторские права, передача прав не требуется. За проверку
кода и его лицензии отвечает участник, какими бы инструментами он ни пользовался.
