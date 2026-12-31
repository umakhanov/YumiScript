# YumiScript Governance / Управление проектом YumiScript

## English

**Roles.**
- **Founder & Project Lead** (Alzhanbek Umakhanov): final decisions on the official language specification, roadmap,
  architecture, official releases, signing keys and the YumiScript brand; appoints and removes the Core Team.
- **Core Team:** owns subsystems (compiler, runtime, standard library, tooling, documentation, infrastructure), reviews
  YEPs, prepares releases. Appointed by the Project Lead.
- **Maintainers:** trusted developers with merge rights in the areas listed in `.github/CODEOWNERS`; nominated by the
  Core Team, confirmed by the Project Lead.
- **Contributors:** anyone whose contribution has been accepted; listed in `CONTRIBUTORS.md`.

**Decisions.** Day-to-day changes are decided by review: a pull request needs approval from the code owner of every
area it touches and green CI. Language changes, new standard-library modules, breaking changes and policy changes go
through a **YumiScript Enhancement Proposal (YEP)**, see `docs/yep/YEP-0000.md`. The Project Lead accepts or rejects a YEP
after public discussion; the reasons are recorded in the YEP.

**Official releases** are made only from the protected `main` branch, are tagged `vX.Y.Z`, and are signed with the
project's release key (`RELEASE_VERIFICATION.md`). Nobody else may present a release as official.

**Openness.** The plan (`docs/PROPOSALS_2_0.md`), accepted YEPs and release notes are public. The project encourages forks to
send their improvements upstream so that the official YumiScript evolves together with the community.

**Code of conduct.** Be respectful, technical and honest; harassment is not accepted. The Core Team enforces this.

## Русский

**Роли.** Основатель и руководитель проекта (Alzhanbek Umakhanov) принимает окончательные решения по официальной
спецификации языка, дорожной карте, архитектуре, официальным выпускам, ключам подписи и бренду, назначает основную
команду. Основная команда (Core Team) отвечает за подсистемы, рассматривает YEP и готовит выпуски. Мейнтейнеры —
доверенные разработчики с правом слияния в своих областях (`.github/CODEOWNERS`). Участники — все, чей вклад принят
(`CONTRIBUTORS.md`).

**Решения.** Обычные изменения — через ревью: pull request требует одобрения владельцев затронутых областей и
зелёного CI. Изменения языка, новые модули стандартной библиотеки, несовместимые изменения и правила — через
YumiScript Enhancement Proposal (YEP), `docs/yep/YEP-0000.md`; окончательное решение принимает руководитель проекта после
открытого обсуждения, причины записываются в YEP.

**Официальные выпуски** делаются только из защищённой ветки `main`, получают тег `vX.Y.Z` и подписываются ключом
проекта. Никто другой не может выдавать выпуск за официальный. Дорожная карта, принятые YEP и заметки к выпускам
публичны. Проект поощряет передачу улучшений из форков в основной проект.
