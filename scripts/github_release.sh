#!/bin/sh
# Создаёт теги и GitHub Releases для версий YumiScript. Запускать владельцу на своём компьютере: сначала `gh auth login` (официальная авторизация GitHub).
#   scripts/github_release.sh 0.5.0 /путь/к/папке/с/артефактами
# Репозиторий: YUMI_GITHUB_REPO=владелец/имя, иначе репозиторий текущего клона (`gh repo view`).
# В папке: YumiScript-X.Y.Z.zip, yumiscript_language-X.Y.Z-py3-none-any.whl, yumiscript-linux-x86_64, yumiscript-rt-linux-x86_64, yumic-linux-x86_64,
# elf-examples.tar.gz, SHA256SUMS, RELEASE_NOTES.md. Начиная с решения 2026-12-07 yumiscript-linux-x86_64, yumiscript-rt-linux-x86_64 и yumic-linux-x86_64 — сборки YumiScript (CLI, VM, компилятор; `artifacts`); файлы reference-rust-* необязательны и не загружаются. Тег ставится на текущий коммит ветки main; существующие теги и релизы не перезаписываются.
set -eu
version="$1"; dir="$2"; repo="${YUMI_GITHUB_REPO:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}"; tag="v$version"
# PEP 440 spelling in the wheel name: 0.6.0-dev.4 -> 0.6.0.dev4 (pip refuses "-dev.4"); release versions are unchanged
wheel_version=$(printf %s "$version" | sed -e 's/-dev\./.dev/' -e 's/-rc\./rc/' -e 's/-a\./a/' -e 's/-b\./b/')
if gh release view "$tag" --repo "$repo" >/dev/null 2>&1; then echo "release $tag already exists: nothing to do"; exit 0; fi
(cd "$dir" && sha256sum -c SHA256SUMS)
gh release create "$tag" --repo "$repo" --target main --title "YumiScript $version" --notes-file "$dir/RELEASE_NOTES.md" \
   "$dir"/YumiScript-"$version".zip "$dir"/yumiscript_language-"$wheel_version"-py3-none-any.whl "$dir"/yumiscript-linux-x86_64 "$dir"/yumiscript-rt-linux-x86_64 \
   "$dir"/yumic-linux-x86_64 "$dir"/elf-examples.tar.gz "$dir"/SHA256SUMS
# the archives that are only unpacked and started, for Linux, macOS on Apple processors and Windows (`release archives VERSION --yumiscript TOOL -o DIR`), when they are there
[ ! -f "$dir/yumiscript.vsix" ] || gh release upload "$tag" --repo "$repo" "$dir/yumiscript.vsix"
if [ -f "$dir/ARCHIVES.sha256" ]; then
    (cd "$dir" && sha256sum -c ARCHIVES.sha256)
    gh release upload "$tag" --repo "$repo" "$dir/yumiscript-$version-linux-x86_64.tar.gz" "$dir/yumiscript-$version-macos-arm64.tar.gz" "$dir/yumiscript-$version-windows-x86_64.zip" "$dir/ARCHIVES.sha256"
fi
