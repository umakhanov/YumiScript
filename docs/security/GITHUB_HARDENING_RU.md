# Настройка безопасности GitHub для umakhanov/YumiScript — пошагово

Всё делается на сайте github.com под вашим аккаунтом (нужны права владельца). Названия пунктов меню — по документации
GitHub на декабрь 2026; если пункт называется чуть иначе, ищите его в том же разделе. Порядок важен: сначала
загрузите исходники и релиз (иначе правила помешают первой загрузке), затем включайте правила.

## 0. Аккаунт
1. Аватар → **Settings** → **Password and authentication** → включите **Two-factor authentication** (приложение-
   аутентификатор или ключ безопасности; SMS — только как запасной вариант). Сохраните коды восстановления офлайн.
2. Там же → **SSH and GPG keys**: удалите ключи, которыми не пользуетесь. Добавьте открытый ключ `yumiscript-release.pub`
   как **Signing key** (тип «Signing Key»), чтобы GitHub показывал подписанные теги как Verified.
3. **Settings** → **Code security** → включите **Push protection for yourself** (блокирует случайную отправку секретов
   в любые публичные репозитории).

## 1. Private Vulnerability Reporting
Репозиторий → **Settings** → в боковом меню раздел **Security and quality** (или **Security**) → **Advanced Security** →
**Private vulnerability reporting** → **Enable**. Проверка: вкладка **Security** → кнопка **Report a vulnerability**.

## 2. Secret Scanning и Push Protection (для публичных репозиториев — бесплатно)
Там же (**Advanced Security**): **Secret Protection** → **Enable**, затем в этом разделе **Push protection** → **Enable**.
Оповещения появятся во вкладке **Security** → **Secret scanning**.

## 3. Dependabot
**Advanced Security** → **Dependabot alerts** → **Enable**; **Dependabot security updates** → **Enable**. Файл
`.github/dependabot.yml` (уже в репозитории) раз в неделю предлагает обновления закреплённых GitHub Actions и
Rust-зависимостей вспомогательной Rust-VM. Каждое такое предложение проходит обычную проверку; сливаете вы.
Сам язык YumiScript внешних пакетов не использует.

## 4. Минимальные разрешения GitHub Actions
**Settings** → **Actions** → **General**:
1. **Actions permissions** → «Allow umakhanov, and select non-umakhanov, actions and reusable workflows» → отметьте
   «Allow actions created by GitHub» и в поле разрешённых впишите `dtolnay/rust-toolchain@*`. Если есть пункт
   **Require actions to be pinned to a full-length commit SHA** — включите (в наших файлах всё уже закреплено по SHA).
2. **Fork pull request workflows from outside collaborators** → «Require approval for all external contributors».
3. **Workflow permissions** → «Read repository contents and packages permissions»; снимите галочку «Allow GitHub
   Actions to create and approve pull requests».
4. Секреты (Settings → Secrets and variables → Actions) для YumiScript не нужны — не добавляйте их. Ключ подписи никогда не
   кладите в GitHub.

## 5. Защита ветки main — Ruleset
**Settings** → **Rules** → **Rulesets** → **New ruleset** → **New branch ruleset**:
- Name: `main protection`; Enforcement status: **Active**.
- Bypass list: никого (или только **Repository admin** — на случай аварии).
- Target branches: **Add target** → **Include default branch**.
- Включите правила: **Restrict deletions**; **Block force pushes**; **Require linear history**;
  **Require a pull request before merging** (Required approvals: 0, пока вы единственный разработчик; 1 — когда появится
  команда; отметьте «Require review from Code Owners» и «Dismiss stale pull request approvals when new commits are pushed»);
  **Require status checks to pass** → добавьте проверки (они появятся в списке после первого запуска workflows):
  `security-tests`, `test`, `checks` (точные имена — как показывает GitHub), отметьте «Require branches to be up to date
  before merging»; по желанию **Require signed commits** (тогда все коммиты нужно подписывать вашим SSH-ключом:
  `git config --global commit.gpgsign true`).
- **Create**.

## 6. Защита тегов релизов — Tag ruleset
**Settings** → **Rules** → **Rulesets** → **New ruleset** → **New tag ruleset**:
- Name: `release tags`; Enforcement: **Active**; Bypass list: **Repository admin** (это вы — чтобы вы могли создавать
  теги, а никто другой не мог).
- Target tags: **Add target** → **Include by pattern** → `v*`.
- Правила: **Restrict creations**, **Restrict updates**, **Restrict deletions**, **Block force pushes**.
- **Create**. Теги никогда не переносятся и не удаляются: исправление — только новая версия.

## 7. Релизы
**Settings** → **General** → **Releases**: если есть пункт **Enable release immutability** («неизменяемые релизы») —
включите: файлы опубликованного релиза нельзя будет подменить.

## 8. Обязательные проверки перед каждой публикацией (чек-лист)
1. Версия прошла полную проверку в приватном репозитории (G FINAL / cicheck, независимость, регрессия, сборка дважды
   байт-в-байт).
2. Экспорт `scripts/export_public.py` завершился с «0 problems»; `EXPORT_REPORT.md` просмотрен.
3. `tests/security` и `tests/fuzz` (регрессия) — зелёные; недельный фаззинг без новых находок или находки разобраны.
4. `SHA256SUMS` совпадает у двух независимых сборок; подпись `SHA256SUMS.sig` сделана на Mac и проверена
   `ssh-keygen -Y verify`.
5. SBOM (рабочие заметки проекта) пересоздан для этой версии и приложен к релизу.
6. Примечания к релизу содержат раздел **Security** (если есть исправления) и ссылки на advisories.
7. На GitHub: все проверки ветки `main` зелёные, тег создан подписанным (`git tag -s`), релиз помечен pre-release,
   пока версия < 1.0.
