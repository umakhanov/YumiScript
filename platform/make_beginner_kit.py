#!/usr/bin/env python3
"""Build the kits for living testers (kits/beginners) with everything inside: one zip for Mac, Windows and Linux each, started with one line or one double click.

    python3 platform/make_beginner_kit.py OUTPUT_DIRECTORY yumiscript-VERSION-macos-arm64.tar.gz yumiscript-VERSION-windows-x86_64.zip yumiscript-VERSION-linux-x86_64.tar.gz

The archives are those of the page of the release.  Development tool (not shipped)."""
import hashlib
import html
from pathlib import Path
import re
import shutil
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "kits" / "beginners"
PARTS = ROOT / "platform" / "beginner_kit"
SYSTEMS = {"macos-arm64": ("mac", "START.command"), "windows-x86_64": ("windows", "START.cmd"), "linux-x86_64": ("linux", "START.sh")}
HOW = {
    "mac": """Нужен Mac с процессором Apple (M1 или новее). Откройте программу «Терминал»: Cmd+пробел, введите Терминал, нажмите Enter.
Вставьте эту строку и нажмите Enter:

    cd ~/Downloads; [ -d yumiscript-beginner-mac ] || unzip -oq yumiscript-beginner-mac.zip; sh yumiscript-beginner-mac/START.command
""",
    "windows": """Нажмите на скачанный файл правой кнопкой, выберите «Извлечь все…», потом «Извлечь». В новой папке дважды нажмите START.
Windows предупредит о неизвестной программе. Синее окно: «Подробнее», затем «Выполнить в любом случае». Другое окно: «Запустить».
Кнопки нет или антивирус удалил файл? Ничего не отключайте, напишите тому, кто вас попросил.
""",
    "linux": """В терминале, в папке этого набора:   sh START.sh
""",
}
STYLE = """body{font:17px/1.55 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#1d2330;background:#fff}pre{background:#f3f4f8;border-radius:8px;padding:.8rem 1rem;overflow:auto;font-size:15px}
code{font-family:ui-monospace,Consolas,monospace;background:#f3f4f8;border-radius:4px;padding:.1em .3em}pre code{padding:0}table{border-collapse:collapse}td,th{border:1px solid #d5d9e4;padding:.35rem .6rem;text-align:left;vertical-align:top}
@media(prefers-color-scheme:dark){body{background:#15171d;color:#e7e9ef}pre,code{background:#23262f}td,th{border-color:#3a3f4c}}"""


def inline(text):
    parts = re.split(r"(`[^`]+`)", text)
    out = []
    for part in parts:
        if part.startswith("`") and len(part) > 1:
            out.append("<code>%s</code>" % html.escape(part[1:-1]))
            continue
        part = html.escape(part, quote=False)
        part = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', part)
        part = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", part)                      # another page of the repository is not in the kit
        out.append(re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", part))
    return "".join(out)


def page(text):
    """the Markdown that our guides use, as one page: headings, paragraphs, lists, tables, code"""
    out, lines, i, title = [], text.splitlines(), 0, "YumiScript"
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            end = next(k for k in range(i + 1, len(lines)) if lines[k].startswith("```"))
            out.append("<pre><code>%s</code></pre>" % html.escape("\n".join(lines[i + 1:end])))
            i = end + 1
        elif re.match(r"#+ ", line):
            depth, words = line.split(" ", 1)
            if len(depth) == 1:
                title = words
            out.append("<h%d>%s</h%d>" % (len(depth), inline(words), len(depth)))
            i += 1
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", lines[i].strip()[1:-1])])
                i += 1
            head = "".join("<th>%s</th>" % inline(c) for c in rows[0])
            out.append("<table><tr>%s</tr>%s</table>" % (head, "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % inline(c) for c in row) for row in rows[2:])))
        elif re.match(r"([-*]|\d+\.) ", line):
            kind = "ol" if line[0].isdigit() else "ul"
            items = []
            while i < len(lines) and lines[i].strip():
                m = re.match(r"(?:[-*]|\d+\.) (.*)", lines[i])
                if m:
                    items.append(m[1])
                else:
                    items[-1] += " " + lines[i].strip()
                i += 1
            out.append("<%s>%s</%s>" % (kind, "".join("<li>%s</li>" % inline(x) for x in items), kind))
        elif line.strip():
            words = []
            while i < len(lines) and lines[i].strip() and not re.match(r"```|#+ |\||[-*] |\d+\. ", lines[i]):
                words.append(lines[i].strip())
                i += 1
            if not words:
                sys.exit("a line that make_beginner_kit.py does not read: " + line)
            out.append("<p>%s</p>" % inline(" ".join(words)))
        else:
            i += 1
    return '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>%s</title><style>%s</style><body>%s</body></html>\n' % (html.escape(title), STYLE, "\n".join(out))


def make(out, archives):
    made = []
    for archive in map(Path, archives):
        version, target = re.search(r"yumiscript-(.+?)-((?:macos|windows|linux)-\w+)\.(?:tar\.gz|zip)$", archive.name).groups()
        system, start = SYSTEMS[target]
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            if archive.suffix == ".zip":
                with zipfile.ZipFile(archive) as z:
                    z.extractall(work / "a")
            else:
                with tarfile.open(archive) as t:
                    t.extractall(work / "a", filter="data")
            kit = work / ("yumiscript-beginner-" + system)
            kit.mkdir()
            shutil.move(next((work / "a").glob("yumiscript-*")), kit / "yumiscript")
            for name in ("kit.yus", "tasks.yus"):
                shutil.copy(KIT / name, kit)
            crlf = (lambda s: s.replace("\n", "\r\n")) if system == "windows" else (lambda s: s)
            (kit / "VERSION").write_bytes(crlf(version + "\n").encode())
            (kit / "first-day.html").write_text(page((ROOT / "docs" / "FIRST_DAY_RU.md").read_text(encoding="utf-8")), encoding="utf-8")
            (kit / "README.txt").write_bytes(crlf((PARTS / "README_RU.txt").read_text(encoding="utf-8").replace("@@HOW@@", HOW[system])).encode())
            (kit / start).write_bytes(crlf((PARTS / ("START.cmd" if system == "windows" else "START.command")).read_text(encoding="utf-8")).encode())
            if system == "windows":
                for name in ("stopped.txt", "end.txt"):
                    (kit / name).write_bytes(crlf((PARTS / name).read_text(encoding="utf-8")).encode())
            target_file = Path(out) / (kit.name + ".zip")
            target_file.unlink(missing_ok=True)
            with zipfile.ZipFile(target_file, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
                for f in sorted(kit.rglob("*")):
                    if f.is_file():
                        info = zipfile.ZipInfo(str(f.relative_to(work)), (2026, 1, 1, 0, 0, 0))
                        runs = f.name == start or f.read_bytes()[:4] in (b"\x7fELF", b"\xcf\xfa\xed\xfe")
                        info.external_attr = (0o100755 if runs else 0o100644) << 16
                        info.compress_type = zipfile.ZIP_DEFLATED
                        z.writestr(info, f.read_bytes())
            made.append(target_file)
            print("%s  %d bytes  sha256 %s" % (target_file, target_file.stat().st_size, hashlib.sha256(target_file.read_bytes()).hexdigest()))
    return made


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    make(sys.argv[1], sys.argv[2:])
