# Verifying an official YumiScript release / Проверка подлинности официального выпуска YumiScript

Official releases are published only at https://github.com/umakhanov/YumiScript/releases.
Официальные выпуски публикуются только на https://github.com/umakhanov/YumiScript/releases.

**Official release key / Официальный ключ подписи выпусков** (also in the file `allowed_signers`):

```text
release@yumiscript ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPaSIjw4UGN1P9ec0nkVrk/fqowvcQulZ6Ota/e2NrTE
```

Fingerprint / отпечаток: `SHA256:UtCwg9iEZd8leNapbyqZ9JSEJzCtg3YitjwbZkl1Ig4` (ED25519). The private key is held only
by the Founder & Project Lead. / Закрытый ключ хранится только у основателя и руководителя проекта.

## English

Every official release contains `SHA256SUMS` and `SHA256SUMS.sig`, a signature made with the project's Ed25519 release
key using OpenSSH (`ssh-keygen -Y`), which is available on Linux, macOS and Windows without extra tools.
No DRM, activation or telemetry is involved: verification is optional and works offline.

**1. Check the signature of the checksum list**
```sh
# allowed_signers is in the repository root (key above)
ssh-keygen -Y verify -f allowed_signers -I release@yumiscript -n yumiscript-release -s SHA256SUMS.sig < SHA256SUMS
```
Expected: `Good "yumiscript-release" signature for release@yumiscript`.

**2. Check the files** (`--ignore-missing`: only those that you have downloaded)
```sh
sha256sum -c SHA256SUMS --ignore-missing
```

**3. Check the tag** (from a clone of the official repository): `git tag -v vX.Y.Z` with the same key configured as a
git signing key.

Official public key: see the top of this page and `allowed_signers`.

**For the release manager:** `ssh-keygen -t ed25519 -C release@yumiscript -f yumiscript-release` (keep the private key offline,
with a passphrase and a backup); sign with
`ssh-keygen -Y sign -f yumiscript-release -n yumiscript-release SHA256SUMS`. Third-party builds are simply not signed with this
key; that is how they differ from official ones.

Release v1.0.0, the first official one, is signed with this key (`SHA256SUMS.sig` on the release page).

## Русский

Каждый официальный выпуск содержит `SHA256SUMS` и подпись `SHA256SUMS.sig`, сделанную ключом выпусков проекта
(Ed25519) средствами OpenSSH (`ssh-keygen -Y`). Никакого DRM, активации или телеметрии: проверка добровольная и
работает без сети. Порядок: (1) `ssh-keygen -Y verify …` — проверка подписи списка сумм; (2) `sha256sum -c SHA256SUMS
--ignore-missing` — проверка скачанных файлов; (3) `git tag -v vX.Y.Z` — проверка тега. Сторонние сборки не подписаны ключом проекта — по этому их
и отличают от официальных. Открытый ключ — в начале этой страницы и в файле `allowed_signers`; выпуск v1.0.0, первый официальный, подписан им.
