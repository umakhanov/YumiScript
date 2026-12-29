# Branch protection and repository settings (to apply when the public repository is created)
# Защита веток и настройки репозитория (применить при создании публичного репозитория)

Apply in GitHub → Settings → Branches → Add rule for `main` (or Rulesets):
- Require a pull request before merging; required approvals: 1 (2 for `selfhost/`, `bootstrap/`, `LANGUAGE_SPEC.md`).
- Require review from Code Owners (`.github/CODEOWNERS`).
- Dismiss stale approvals when new commits are pushed.
- Require status checks: the CI job running `cicheck --native --yumiscript-only`.
- Require signed commits (optional at first) and linear history.
- Do not allow force pushes or deletions; include administrators.
- Restrict who can push tags `v*` to the Project Lead (Rulesets → Tag rules).
- Enable: Settings → Advanced Security → Private vulnerability reporting → Enable; Dependabot alerts, secret scanning with push protection.

The deploy key used during development must not be added to the public repository. These settings need the owner's
account; they are not applied automatically.
Ключ развёртывания, использовавшийся при разработке, в публичный репозиторий не добавляется. Настройки требуют
аккаунта владельца и автоматически не применяются.
